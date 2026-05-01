"""
db_manager.py
Gestione della connessione a Firebase Firestore.
"""

import os
import firebase_admin
from firebase_admin import credentials, firestore
import datetime
from datetime import timezone, timedelta
import threading

# ---------------------------------------------------------------------------
# Percorso credenziali – supporto variabile d'ambiente per GitHub Actions
# ---------------------------------------------------------------------------
_BASE_DIR = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
_DEFAULT_CRED_PATH = os.path.join(_BASE_DIR, "credentials", "firebase_key.json")
_CRED_PATH = os.getenv("FIREBASE_KEY_PATH", _DEFAULT_CRED_PATH)

# ---------------------------------------------------------------------------
# Inizializzazione Firebase (singleton: viene eseguita una sola volta)
# ---------------------------------------------------------------------------
def _init_firebase() -> firestore.Client:
    """Inizializza Firebase Admin SDK e restituisce il client Firestore."""
    if not firebase_admin._apps:
        cred_json = os.getenv("FIREBASE_CREDENTIALS_JSON")
        if cred_json:
            import json
            try:
                cred_dict = json.loads(cred_json)
                cred = credentials.Certificate(cred_dict)
                print("[Firestore] Inizializzazione tramite stringa JSON (Environment).")
            except Exception as e:
                print(f"[Firestore] Errore parsing JSON credenziali: {e}")
                cred = credentials.Certificate(_CRED_PATH)
        else:
            cred = credentials.Certificate(_CRED_PATH)
            
        firebase_admin.initialize_app(cred)
    return firestore.client()


# Client globale riutilizzabile
db: firestore.Client = _init_firebase()


# ---------------------------------------------------------------------------
# Funzioni di utilità Firestore
# ---------------------------------------------------------------------------

def upload_card(collection: str, card_data: dict) -> str:
    """
    Carica un documento nella collezione specificata.

    Args:
        collection: Nome della collezione Firestore (es. 'cards_prices').
        card_data:  Dizionario con i dati della carta.

    Returns:
        ID del documento creato.
    """
    _, doc_ref = db.collection(collection).add(card_data)
    increment_quota(writes=1)
    print(f"[Firestore] Documento creato: {doc_ref.id}")
    return doc_ref.id


def get_cards(collection: str) -> list[dict]:
    """Legge tutti i documenti di una collezione."""
    docs = list(db.collection(collection).stream())
    increment_quota(reads=len(docs))
    return [{"id": doc.id, **doc.to_dict()} for doc in docs]


def save_blueprints_batch(game_id: int, expansion_id: int, blueprints: list, expansion_name: str = None) -> None:
    """
    Salva o aggiorna un elenco di blueprints per una specifica espansione di un gioco
    utilizzando batch writes per ottimizzare le chiamate a Firestore.
    
    Struttura target: games/{game_id}/expansions/{expansion_id}/cards/{blueprint_id}
    """
    if not blueprints:
        return
        
    expansion_ref = db.collection("games").document(str(game_id)) \
                      .collection("expansions").document(str(expansion_id))
    
    # Marca l'espansione come sincronizzata e visibile di default
    exp_data = {
        "synced": True, 
        "last_sync": firestore.SERVER_TIMESTAMP,
        "card_count": len(blueprints)
    }
    if expansion_name:
        exp_data["name"] = expansion_name
        
    expansion_ref.set(exp_data, merge=True)
    
    cards_ref = expansion_ref.collection("cards")
                  
    # Firestore supporta masismo 500 operazioni per batch
    batch = db.batch()
    count = 0
    total_saved = 0
    reads_used = 0 
    
    for bp in blueprints:
        bp_id = str(bp.get("id"))
        doc_ref = cards_ref.document(bp_id)
        
        # Estrai campi di interesse (Difensivo contro valori nulli)
        props = bp.get("fixed_properties") or {}
        img = bp.get("image") or {}
        
        card_data = {
            "name": bp.get("name"),
            "number": props.get("collector_number"),
            "rarity": props.get("onepiece_rarity"),
            "image_url": img.get("url"),
            "tcgplayer_id": props.get("tcgplayer_id"),
            "cardmarket_id": props.get("cardmarket_id"),
            "cardmarket_url": "", # Placeholder
            "tcgplayer_url": "", # Placeholder
            "skyfall_url": "", # Placeholder
            "last_updated": firestore.SERVER_TIMESTAMP
        }
        
        batch.set(doc_ref, card_data, merge=True)
        count += 1
        total_saved += 1
        
        if count == 500:
            batch.commit()
            increment_quota(writes=count)
            count = 0
            
    if count > 0:
        batch.commit()
        increment_quota(writes=count)
    
    # NOVITA': Marciamo l'espansione come sincronizzata e visibile di default
    exp_doc_ref = db.collection("games").document(str(game_id)).collection("expansions").document(str(expansion_id))
    exp_doc_ref.set({"synced": True, "card_count": len(blueprints)}, merge=True)
    increment_quota(writes=1)
        
    print(f"[Firestore] Archiviati {total_saved} blueprints in games/{game_id}/expansions/{expansion_id}/cards/")


def get_synced_expansion_ids(game_id: int) -> list[int]:
    """
    Restituisce una lista di ID espansione già presenti e marcati come 'synced' in Firestore.
    """
    try:
        from google.cloud.firestore_v1.base_query import FieldFilter
        exp_refs = db.collection("games").document(str(game_id))\
                     .collection("expansions")\
                     .where(filter=FieldFilter("synced", "==", True))\
                     .stream()
        ids = [int(doc.id) for doc in exp_refs]
        increment_quota(reads=len(ids) if ids else 1)
        return ids
    except Exception as e:
        print(f"[Firestore] Errore recupero espansioni sincronizzate: {e}")
        return []


# ---------------------------------------------------------------------------
# Funzioni per il sistema di Controllo e Quota
# ---------------------------------------------------------------------------

def get_server_status() -> bool:
    """Legge lo stato del server (Master Switch) da Firestore. Restituisce True se ON, False se OFF."""
    try:
        doc = db.collection("system").document("status").get()
        if doc.exists:
            status = doc.to_dict().get("is_running", False)
            increment_quota(reads=1)
            return status
        else:
            # Crea il documento se non esiste, mettendo a False di default per sicurezza
            db.collection("system").document("status").set({"is_running": False})
            increment_quota(writes=1)
            return False
    except Exception as e:
        print(f"[Firestore] Errore lettura stato: {e}")
        return False

def set_server_status(status: bool):
    """Imposta lo stato del server (Master Switch) su Firestore."""
    try:
        db.collection("system").document("status").set({"is_running": status}, merge=True)
        increment_quota(writes=1)
    except Exception as e:
        print(f"[Firestore] Errore scrittura stato: {e}")

def get_daily_quota() -> dict:
    """Recupera la quota giornaliera utilizzata da Firestore."""
    try:
        doc = db.collection("system").document("quota").get()
        increment_quota(reads=1)
        if doc.exists:
            data = doc.to_dict()
            return {
                "reads": data.get("reads", 0),
                "writes": data.get("writes", 0)
            }
        return {"reads": 0, "writes": 0}
    except Exception as e:
        print(f"[Firestore] Errore lettura quota: {e}")
        return {"reads": 0, "writes": 0}

# ---------------------------------------------------------------------------
# Sistema di Quota Bufferizzato (Ottimizzato)
# ---------------------------------------------------------------------------
_quota_buffer = {"reads": 0, "writes": 0}
_quota_lock = threading.RLock()

def increment_quota(reads: int = 0, writes: int = 0, immediate: bool = False):
    """Accumula le operazioni in memoria per ridurre le scritture su Firestore."""
    global _quota_buffer
    with _quota_lock:
        _quota_buffer["reads"] += reads
        _quota_buffer["writes"] += writes
        
        # Flusshiamo ogni 50 operazioni totali o se richiesto (immediate)
        if immediate or (_quota_buffer["reads"] + _quota_buffer["writes"] >= 50):
            flush_quota()

def flush_quota():
    """Invia i conteggi accumulati al database Firestore."""
    global _quota_buffer
    with _quota_lock:
        r = _quota_buffer["reads"]
        w = _quota_buffer["writes"]
        if r == 0 and w == 0:
            return
            
        try:
            ref = db.collection("system").document("quota")
            updates = {
                "reads": firestore.Increment(r),
                "writes": firestore.Increment(w),
                "last_update": firestore.SERVER_TIMESTAMP
            }
            ref.set(updates, merge=True)
            # Reset solo dopo successo
            _quota_buffer = {"reads": 0, "writes": 0}
        except Exception as e:
            print(f"[Firestore] Errore flush quota: {e}")

def reset_daily_quota():
    """Azzera i contatori di quota (chiamata automaticamente o dal crawler)."""
    try:
        db.collection("system").document("quota").set({
            "reads": 0, 
            "writes": 0,
            "last_reset": firestore.SERVER_TIMESTAMP
        }, merge=True)
        global _quota_buffer
        with _quota_lock:
            _quota_buffer = {"reads": 0, "writes": 0}
        print("[Firestore] Quota giornaliera resettata.")
    except Exception as e:
        print(f"[Firestore] Errore reset quota: {e}")

def _should_reset_quota(data: dict) -> bool:
    """Verifica se la quota deve essere resettata (nuovo giorno in Pacific Time)."""
    last_reset = data.get("last_reset")
    if not last_reset:
        return True # Mai resettato
        
    # Firebase Spark resetta alle 00:00 PT (UTC-7 o UTC-8)
    # Usiamo UTC-7 (PDT) come riferimento standard per semplicità
    now_pt = datetime.datetime.now(timezone(timedelta(hours=-7)))
    
    # Se last_reset è un datetime aware (da Firestore), lo convertiamo in PT
    if hasattr(last_reset, "astimezone"):
        reset_pt = last_reset.astimezone(timezone(timedelta(hours=-7)))
    else:
        # Fallback (non dovrebbe succedere)
        return True
        
    return now_pt.date() > reset_pt.date()

def get_quota_usage() -> dict:
    """Restituisce il consumo attuale della quota, con reset automatico se necessario."""
    try:
        doc = db.collection("system").document("quota").get()
        if doc.exists:
            data = doc.to_dict()
            if _should_reset_quota(data):
                reset_daily_quota()
                return {"reads": 0, "writes": 0}
            return data
        else:
            # Se non esiste, lo creiamo col reset
            reset_daily_quota()
            return {"reads": 0, "writes": 0}
    except Exception as e:
        print(f"[Firestore] Errore lettura quota: {e}")
        return {"reads": 0, "writes": 0}

    except Exception as e:
        print(f"[Monitoring] Errore recupero metriche reali: {e}")
        # In caso di errore (es. permessi mancanti), restituiamo 0 per non bloccare la UI
        return {"reads": 0, "writes": 0}

def get_crawler_settings() -> dict:
    """Recupera le impostazioni globali del crawler da Firestore."""
    defaults = {
        "cycle_pause_hours": 6,          # Default 6 ore
        "expansion_pause_seconds": 2,
        "quota_write_limit": 18000,
        "quota_read_limit": 48000,
        "is_verbose": True,
        "execution_mode": "continuous",
        "daily_sync_time": "03:00",
        "min_gap_euro": 100,           
        "min_gap_pct": 150,
        "use_visibility_filter": True,
        "force_run_trigger": False,     # Flag per trigger manuale
        "only_zero": False,             # New: Solo CardTrader Zero
        "shipping_tier1": 3.60,         # Soglia < 20
        "shipping_tier2": 7.90,         # Soglia 20-100
        "shipping_tier3": 16.60,        # Soglia > 100
        "available_languages": ["en", "jp", "zh-CN", "kr", "fr", "it"],
        "global_filters": {
            "languages": ["en", "it", "jp", "fr"],
            "min_price": 1.0,
            "max_price": 9999.0,
            "exclude_graded": True
        }
    }
    try:
        doc = db.collection("system").document("settings").get()
        increment_quota(reads=1)
        if doc.exists:
            # Uniamo i default con i valori trovati in caso di chiavi mancanti
            settings = doc.to_dict()
            for k, v in defaults.items():
                if k not in settings:
                    settings[k] = v
            return settings
        else:
            # Crea documento default se non esiste
            db.collection("system").document("settings").set(defaults)
            increment_quota(writes=1)
            return defaults
    except Exception as e:
        print(f"[Firestore] Errore lettura settings: {e}")
        return defaults

def set_crawler_settings(settings: dict):
    """Aggiorna le impostazioni globali del crawler su Firestore."""
    try:
        db.collection("system").document("settings").set(settings, merge=True)
        increment_quota(writes=1)
    except Exception as e:
        print(f"[Firestore] Errore salvataggio settings: {e}")

def update_available_languages(langs: list):
    """Aggiorna l'array delle lingue disponibili su Firestore."""
    try:
        db.collection("system").document("settings").set({"available_languages": langs}, merge=True)
        increment_quota(writes=1)
    except Exception as e:
        print(f"[Firestore] Errore aggiornamento lingue: {e}")


# ---------------------------------------------------------------------------
# Test di upload
# ---------------------------------------------------------------------------

def test_upload() -> None:
    """Carica una carta di esempio in 'cards_prices' e ne stampa l'ID."""
    sample_card = {
        "name": "Luffy Romance Dawn",
        "price": 50.0,
        "currency": "EUR",
        "set": "Romance Dawn",
        "language": "IT",
        "condition": "NM",
        "timestamp": firestore.SERVER_TIMESTAMP,
    }

    print("[Test] Caricamento carta di esempio su Firestore...")
    doc_id = upload_card("cards_prices", sample_card)
    print(f"[Test] ✅ Carta caricata con successo! Document ID: {doc_id}")


# ---------------------------------------------------------------------------
# NUOVE FUNZIONI SNIPER BOT
# ---------------------------------------------------------------------------

def set_expansion_visibility(game_id: int, expansion_id: int, hidden: bool) -> None:
    """Imposta se un'espansione deve essere nascosta al crawler."""
    try:
        exp_ref = db.collection("games").document(str(game_id)) \
                    .collection("expansions").document(str(expansion_id))
        exp_ref.set({"hidden": hidden}, merge=True)
        increment_quota(writes=1)
    except Exception as e:
        print(f"[Firestore] Errore visibilità: {e}")

def get_active_expansions(game_id: int, only_visible: bool = False) -> list:
    """Recupera la lista delle espansioni sincronizzate da Firestore."""
    try:
        from google.cloud.firestore_v1.base_query import FieldFilter
        # Recuperiamo tutte le espansioni sincronizzate del gioco
        exp_ref = db.collection("games").document(str(game_id)).collection("expansions")
        docs = list(exp_ref.where(filter=FieldFilter("synced", "==", True)).stream())
        
        results = []
        for doc in docs:
            data = doc.to_dict()
            # Se only_visible è True, saltiamo quelle espressamente segnate come hidden
            if only_visible and data.get("hidden", False) == True:
                continue
                
            results.append({
                "id": int(doc.id), 
                "name": data.get("name", doc.id),
                "card_count": data.get("card_count", 0)
            })
            
        increment_quota(reads=len(docs))
        return results
    except Exception as e:
        print(f"[Firestore] Errore get_active_expansions: {e}")
        return []

def is_alert_new(blueprint_id: int, language: str, p1: float) -> bool:
    """
    Verifica se un alert è già stato inviato per questo prezzo.
    Ritorna True se l'alert è NUOVO (o prezzo cambiato), False se duplicato.
    """
    try:
        doc_id = f"{blueprint_id}_{language}"
        alert_ref = db.collection("alerts_sent").document(doc_id)
        doc = alert_ref.get()
        increment_quota(reads=1)
        
        if doc.exists:
            old_p1 = doc.to_dict().get("last_p1", 0)
            if old_p1 == p1:
                return False # Già inviato ad identico prezzo
        
        # Se non esiste o il prezzo è cambiato, aggiorniamo il log
        alert_ref.set({
            "last_p1": p1,
            "last_notified": firestore.SERVER_TIMESTAMP
        }, merge=True)
        increment_quota(writes=1)
        return True
    except Exception as e:
        print(f"[Firestore] Errore is_alert_new: {e}")
        return True # In caso d'errore, meglio mandare l'alert

def update_last_run() -> None:
    """Registra l'ora dell'ultimo successo nel database."""
    try:
        db.collection("system").document("status").set({
            "last_run": firestore.SERVER_TIMESTAMP,
            "status": "idle"
        }, merge=True)
        increment_quota(writes=1)
    except Exception as e:
        print(f"[Firestore] Errore update_last_run: {e}")

def update_crawler_activity(message: str, status: str = "running") -> None:
    """Aggiorna lo stato di attività del crawler (cosa sta facendo ora)."""
    try:
        db.collection("system").document("status").set({
            "current_msg": message,
            "current_status": status,
            "last_update": firestore.SERVER_TIMESTAMP
        }, merge=True)
    except Exception as e:
        print(f"[Firestore] Errore update_crawler_activity: {e}")

def add_remote_log(message: str, log_type: str = "info") -> None:
    """Aggiunge un log remoto per la Admin Console. Mantiene gli ultimi 50."""
    try:
        log_ref = db.collection("system").document("logs").collection("entries").document()
        log_ref.set({
            "msg": message,
            "type": log_type,
            "timestamp": firestore.SERVER_TIMESTAMP
        })
        
        # Pulizia periodica (ogni tanto) per non accumulare migliaia di log
        # In un sistema reale useremmo Cloud Functions, qui facciamo un check randomico 1/10
        import random
        if random.random() < 0.1:
            old_logs = db.collection("system").document("logs").collection("entries")\
                         .order_by("timestamp", direction=firestore.Query.DESCENDING)\
                         .offset(50).stream()
            for old in old_logs:
                old.reference.delete()
                
    except Exception as e:
        print(f"[Firestore] Errore add_remote_log: {e}")

def get_crawler_status() -> dict:
    """Recupera lo stato attuale del crawler (last_run, etc.)."""
    try:
        doc = db.collection("system").document("status").get()
        increment_quota(reads=1)
        if doc.exists:
            return doc.to_dict()
        return {}
    except Exception as e:
        print(f"[Firestore] Errore get_crawler_status: {e}")
        return {}

def update_last_catalog_sync() -> None:
    """Aggiorna il timestamp dell'ultimo sync globale del catalogo."""
    try:
        db.collection("system").document("status").set({
            "last_catalog_sync": firestore.SERVER_TIMESTAMP
        }, merge=True)
        increment_quota(writes=1)
    except Exception as e:
        print(f"[Firestore] Errore update_last_catalog_sync: {e}")

def get_last_catalog_sync():
    """Recupera la data dell'ultimo sync globale del catalogo (ritorna datetime o None)."""
    try:
        doc = db.collection("system").document("status").get()
        increment_quota(reads=1)
        if doc.exists:
            val = doc.to_dict().get("last_catalog_sync")
            if val:
                return val
        return None
    except Exception as e:
        print(f"[Firestore] Errore get_last_catalog_sync: {e}")
        return None

def set_force_run(status: bool) -> None:
    """Attiva o disattiva il trigger per la scansione manuale immediata."""
    try:
        db.collection("system").document("settings").set({
            "force_run_trigger": status
        }, merge=True)
        increment_quota(writes=1)
    except Exception as e:
        print(f"[Firestore] Errore set_force_run: {e}")


# ---------------------------------------------------------------------------
# TELEGRAM BOT SUBSYSTEM
# ---------------------------------------------------------------------------

_TELEGRAM_BOT_DEFAULTS = {
    "is_active": False,
    "check_interval_hours": 3,
    "publish_delay_seconds": 1.0,
    "filter_mode": "both",          # "diff_euro", "diff_pct", "both"
    "min_gap_pct": 150,
    "min_gap_euro": 100,
    "only_zero": False,
    "exclude_graded": False,
    "shipping_tier1": 3.60,
    "shipping_tier2": 7.90,
    "shipping_tier3": 16.60,
    "use_visibility_filter": True,
    "last_run": None,
    "last_published_count": 0,
    "global_filters": {
        "languages": ["en", "it", "jp", "fr"],
        "min_price": 1.0,
        "max_price": 9999.0
    },
    "available_languages": ["en", "jp", "zh-CN", "kr", "fr", "it"],
}

def get_telegram_bot_settings() -> dict:
    """Recupera le impostazioni del bot Telegram da Firestore."""
    defaults = dict(_TELEGRAM_BOT_DEFAULTS)
    try:
        doc = db.collection("system").document("telegram_bot_settings").get()
        increment_quota(reads=1)
        if doc.exists:
            settings = doc.to_dict()
            for k, v in defaults.items():
                if k not in settings:
                    settings[k] = v
            return settings
        else:
            db.collection("system").document("telegram_bot_settings").set(defaults)
            increment_quota(writes=1)
            return defaults
    except Exception as e:
        print(f"[Firestore] Errore lettura telegram_bot_settings: {e}")
        return defaults


def set_telegram_bot_settings(settings: dict):
    """Aggiorna le impostazioni del bot Telegram su Firestore."""
    try:
        db.collection("system").document("telegram_bot_settings").set(settings, merge=True)
        increment_quota(writes=1)
    except Exception as e:
        print(f"[Firestore] Errore salvataggio telegram_bot_settings: {e}")


def get_telegram_bot_status() -> bool:
    """Legge lo stato on/off del bot Telegram. Indipendente dal crawler."""
    try:
        doc = db.collection("system").document("telegram_bot_status").get()
        increment_quota(reads=1)
        if doc.exists:
            return doc.to_dict().get("is_active", False)
        else:
            db.collection("system").document("telegram_bot_status").set({"is_active": False})
            increment_quota(writes=1)
            return False
    except Exception as e:
        print(f"[Firestore] Errore lettura telegram_bot_status: {e}")
        return False


def set_telegram_bot_status(is_active: bool):
    """Imposta lo stato on/off del bot Telegram su Firestore."""
    try:
        db.collection("system").document("telegram_bot_status").set({
            "is_active": is_active,
            "last_toggle": firestore.SERVER_TIMESTAMP
        }, merge=True)
        increment_quota(writes=1)
    except Exception as e:
        print(f"[Firestore] Errore scrittura telegram_bot_status: {e}")


def is_deal_already_published(deal_key: str) -> bool:
    """Controlla se un deal è già stato pubblicato sul canale Telegram.
    deal_key format: '{blueprint_id}_{language}_{price1}'
    """
    try:
        doc = db.collection("telegram_published_deals").document(deal_key).get()
        increment_quota(reads=1)
        return doc.exists
    except Exception as e:
        print(f"[Firestore] Errore check deal pubblicato: {e}")
        return False  # In caso di errore, pubblica comunque


def mark_deal_published(deal_key: str, deal_info: dict = None):
    """Marca un deal come pubblicato sul canale Telegram."""
    try:
        data = {
            "published_at": firestore.SERVER_TIMESTAMP,
        }
        if deal_info:
            data["card_name"] = deal_info.get("card_name", "")
            data["price1"] = deal_info.get("price1", 0)
            data["price2"] = deal_info.get("price2", 0)
            data["language"] = deal_info.get("language", "")
        db.collection("telegram_published_deals").document(deal_key).set(data)
        increment_quota(writes=1)
    except Exception as e:
        print(f"[Firestore] Errore mark deal pubblicato: {e}")


def clear_published_deals() -> int:
    """Pulisce il registro dei deal già pubblicati. Restituisce il numero rimosso."""
    try:
        docs = list(db.collection("telegram_published_deals").stream())
        count = len(docs)
        batch = db.batch()
        batch_count = 0
        for doc in docs:
            batch.delete(doc.reference)
            batch_count += 1
            if batch_count == 500:
                batch.commit()
                increment_quota(writes=batch_count)
                batch = db.batch()
                batch_count = 0
        if batch_count > 0:
            batch.commit()
            increment_quota(writes=batch_count)
        increment_quota(reads=count)
        return count
    except Exception as e:
        print(f"[Firestore] Errore pulizia deal pubblicati: {e}")
        return 0


def get_published_deals_count() -> int:
    """Restituisce il numero di deal attualmente nel registro pubblicati."""
    try:
        docs = list(db.collection("telegram_published_deals").stream())
        increment_quota(reads=max(len(docs), 1))
        return len(docs)
    except Exception as e:
        print(f"[Firestore] Errore conteggio deal pubblicati: {e}")
        return 0


def update_telegram_bot_last_run():
    """Aggiorna il timestamp dell'ultimo ciclo del bot Telegram."""
    try:
        db.collection("system").document("telegram_bot_settings").set({
            "last_run": firestore.SERVER_TIMESTAMP
        }, merge=True)
        increment_quota(writes=1)
    except Exception as e:
        print(f"[Firestore] Errore update telegram_bot_last_run: {e}")



# ---------------------------------------------------------------------------
# PRICE CACHE — Scrittura e lettura prezzi per carta
# ---------------------------------------------------------------------------

def upsert_card_prices(game_id: int, exp_id: int, blueprint_id: int, lang: str, price_data: dict) -> bool:
    """
    Salva o aggiorna i prezzi per una specifica carta+lingua.
    
    price_data deve contenere:
      - p1 (float): prezzo minimo offerta
      - p2 (float): secondo prezzo (benchmark)
      - offers_count (int): numero totale offerte trovate
      - price_cents (int): prezzo grezzo in centesimi (per confronto anti-scrittura)
    
    Struttura: games/{game_id}/expansions/{exp_id}/cards/{blueprint_id}/prices/{lang}
    
    Restituisce True se la scrittura è avvenuta, False se saltata (prezzo invariato).
    """
    try:
        prices_ref = (
            db.collection("games").document(str(game_id))
              .collection("expansions").document(str(exp_id))
              .collection("cards").document(str(blueprint_id))
              .collection("prices").document(lang)
        )
        
        # Leggi il documento corrente per confronto anti-scrittura
        current = prices_ref.get()
        increment_quota(reads=1)
        
        new_p1_cents = int(price_data.get("p1", 0) * 100)
        
        if current.exists:
            old_cents = current.to_dict().get("last_price_cents", -1)
            if old_cents == new_p1_cents and old_cents != -1:
                return False  # Prezzo invariato, skip
        
        now_ts = firestore.SERVER_TIMESTAMP
        
        snapshot = {
            "ts": datetime.datetime.utcnow().isoformat(),
            "p1": round(price_data.get("p1", 0), 2),
            "p2": round(price_data.get("p2", 0), 2),
            "offers_count": price_data.get("offers_count", 0),
        }
        
        prices_ref.set({
            "lang": lang,
            "p1": round(price_data.get("p1", 0), 2),
            "p2": round(price_data.get("p2", 0), 2),
            "offers_count": price_data.get("offers_count", 0),
            "last_price_cents": new_p1_cents,
            "last_updated": now_ts,
            "blueprint_id": blueprint_id,
            "expansion_id": exp_id,
            "game_id": game_id,
        }, merge=True)
        increment_quota(writes=1)
        
        # Aggiungi snapshot alla history (manteniamo max 24 voci → ~24h di dati orari)
        # Usiamo ArrayUnion per aggiungere, poi trimmiamo periodicamente
        history_ref = prices_ref  # stesso documento, campo array
        current_data = prices_ref.get().to_dict() if prices_ref.get().exists else {}
        increment_quota(reads=1)
        history = current_data.get("price_history", [])
        history.append(snapshot)
        if len(history) > 24:
            history = history[-24:]  # Tieni solo gli ultimi 24
        prices_ref.set({"price_history": history}, merge=True)
        increment_quota(writes=1)
        
        return True
    except Exception as e:
        print(f"[PriceCache] Errore upsert_card_prices({blueprint_id},{lang}): {e}")
        return False


def upsert_card_prices_batch(game_id: int, exp_id: int, price_records: list) -> int:
    """
    Scrittura batch di prezzi per più carte/lingue contemporaneamente.
    
    price_records: lista di dict con chiavi:
      blueprint_id, lang, p1, p2, offers_count
    
    Restituisce il numero di record scritti effettivamente.
    """
    written = 0
    batch = db.batch()
    batch_ops = 0
    
    try:
        for rec in price_records:
            bp_id = str(rec["blueprint_id"])
            lang = rec["lang"]
            
            prices_ref = (
                db.collection("games").document(str(game_id))
                  .collection("expansions").document(str(exp_id))
                  .collection("cards").document(bp_id)
                  .collection("prices").document(lang)
            )
            
            snapshot = {
                "ts": datetime.datetime.utcnow().isoformat(),
                "p1": round(rec.get("p1", 0), 2),
                "p2": round(rec.get("p2", 0), 2),
                "offers_count": rec.get("offers_count", 0),
            }
            
            doc_data = {
                "lang": lang,
                "p1": round(rec.get("p1", 0), 2),
                "p2": round(rec.get("p2", 0), 2),
                "offers_count": rec.get("offers_count", 0),
                "last_price_cents": int(rec.get("p1", 0) * 100),
                "last_updated": firestore.SERVER_TIMESTAMP,
                "blueprint_id": int(bp_id),
                "expansion_id": exp_id,
                "game_id": game_id,
                # Nota: price_history viene gestita separatamente per limitare i batch
            }
            
            batch.set(prices_ref, doc_data, merge=True)
            batch_ops += 1
            written += 1
            
            if batch_ops >= 400:  # Margine di sicurezza sotto i 500 di Firestore
                batch.commit()
                increment_quota(writes=batch_ops)
                batch = db.batch()
                batch_ops = 0
        
        if batch_ops > 0:
            batch.commit()
            increment_quota(writes=batch_ops)
            
        return written
    except Exception as e:
        print(f"[PriceCache] Errore upsert_card_prices_batch: {e}")
        if batch_ops > 0:
            try:
                batch.commit()
                increment_quota(writes=batch_ops)
            except:
                pass
        return written


def get_card_latest_prices(game_id: int, exp_id: int, blueprint_id: int) -> dict:
    """
    Restituisce i prezzi più recenti per tutte le lingue di una carta.
    
    Formato restituito: {'en': {'p1': 1.50, 'p2': 3.00, ...}, 'jp': {...}, ...}
    """
    try:
        prices_col = (
            db.collection("games").document(str(game_id))
              .collection("expansions").document(str(exp_id))
              .collection("cards").document(str(blueprint_id))
              .collection("prices")
        )
        docs = list(prices_col.stream())
        increment_quota(reads=len(docs) if docs else 1)
        return {doc.id: doc.to_dict() for doc in docs}
    except Exception as e:
        print(f"[PriceCache] Errore get_card_latest_prices({blueprint_id}): {e}")
        return {}


def clear_deal_registry() -> int:
    """Alias di clear_published_deals — svuota il registro anti-spam Telegram."""
    return clear_published_deals()


# Riferimenti per Listener Real-time
settings_ref = db.collection("system").document("settings")
status_ref = db.collection("system").document("status")
server_status_ref = db.collection("system").document("server_status")
telegram_bot_settings_ref = db.collection("system").document("telegram_bot_settings")
telegram_bot_status_ref = db.collection("system").document("telegram_bot_status")

if __name__ == "__main__":
    test_upload()


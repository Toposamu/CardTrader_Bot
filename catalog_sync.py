import os
import httpx
import json
import asyncio
from dotenv import load_dotenv
from runtime_paths import ensure_app_workdir, env_file_path

ensure_app_workdir()
load_dotenv(env_file_path())

import db_manager
from engine_async import fetch_blueprints_for_expansion, fetch_expansion_products

API_KEY = os.getenv("CARDTRADER_API_KEY")

# game_id CardTrader
GAME_ONE_PIECE = 15
GAME_POKEMON = 5

# Singles category ids (filtri lingue/rarità)
SINGLES_CATEGORY_IDS = {
    GAME_ONE_PIECE: 192,  # One Piece Single Card
    GAME_POKEMON: 73,     # Pokémon Singles
}


def check_new_expansions(game_id: int, synced_ids: list[int] = None):
    """
    Controlla le API per ottenere tutte le espansioni.
    Aggiorna il file JSON locale e restituisce (tutte_espansioni, nuove_espansioni).
    Le nuove espansioni sono quelle non presenti nel local_file o non presenti in synced_ids (DB locale).
    """
    url = "https://api.cardtrader.com/api/v2/expansions"
    headers = {"Authorization": f"Bearer {API_KEY}", "Accept": "application/json"}
    
    try:
        resp = httpx.get(url, headers=headers, timeout=15.0)
        resp.raise_for_status()
        data = resp.json()
        
        server_expansions = [e for e in data if e.get("game_id") == game_id]
        
        # Carica espansioni locali per confronto
        local_file = f"expansions_game_{game_id}.json"
        if game_id == 15 and not os.path.exists(local_file) and os.path.exists("expansions_op.json"):
            local_file = "expansions_op.json"
            
        local_expansions = []
        if os.path.exists(local_file):
            try:
                with open(local_file, "r", encoding="utf-8") as f:
                    local_expansions = json.load(f)
            except Exception:
                local_expansions = []
                
        local_ids = {e["id"] for e in local_expansions}
        
        # Identifica cosa manca (locale o DB sync)
        if synced_ids is not None:
            synced_set = set(synced_ids)
            # Nuove = Non in file locale OPPURE non in DB sync
            new_expansions = [e for e in server_expansions if e["id"] not in local_ids or e["id"] not in synced_set]
        else:
            new_expansions = [e for e in server_expansions if e["id"] not in local_ids]
        
        # Aggiorna SEMPRE il file locale con i dati più recenti del server
        with open(local_file, "w", encoding="utf-8") as f:
            json.dump(server_expansions, f, indent=4)
                
        return server_expansions, new_expansions
    except Exception as e:
        print(f"Errore durante il controllo espansioni: {e}")
        return [], []


def _is_singles_category(cat: dict, game_id: int) -> bool:
    name = cat.get("name") or ""
    cid = cat.get("id")
    expected = SINGLES_CATEGORY_IDS.get(int(game_id))
    if expected is not None and cid == expected:
        return True
    if int(game_id) == GAME_POKEMON:
        return "Singles" in name or "Single" in name
    return "Single Card" in name or "Singles" in name


def fetch_category_filters(game_id: int) -> tuple[list, list]:
    """
    Lingue e rarità dalle categorie CT (singles). Nessun download catalogo carte.
    """
    url = f"https://api.cardtrader.com/api/v2/categories?game_id={game_id}"
    headers = {"Authorization": f"Bearer {API_KEY}", "Accept": "application/json"}
    lang_list, rarity_list = [], []
    try:
        resp = httpx.get(url, headers=headers, timeout=10.0)
        resp.raise_for_status()
        cats = resp.json()
        for c in cats:
            if not _is_singles_category(c, game_id):
                continue
            for p in c.get("properties", []) or []:
                pname = (p.get("name") or "").lower()
                vals = p.get("possible_values") or []
                if not vals:
                    continue
                if "language" in pname:
                    lang_list = list(vals)
                if "rarity" in pname:
                    rarity_list = list(vals)
            break
    except Exception as e:
        print(f"[Catalog Sync] Errore fetch categorie game {game_id}: {e}")
    return lang_list, rarity_list


def refresh_game_meta(game_id: int) -> dict:
    """
    Sync leggero all'apertura:
    - aggiorna lista espansioni (JSON + metadati DB, senza blueprints)
    - aggiorna lingue/rarità categorie in settings locali
    Non scarica il catalogo carte di tutte le espansioni.
    """
    synced_ids = db_manager.get_synced_expansion_ids(game_id)
    all_exps, new_exps = check_new_expansions(game_id, synced_ids)
    listed = db_manager.upsert_expansion_list(game_id, all_exps)

    lang_list, rarity_list = fetch_category_filters(game_id)
    if lang_list:
        db_manager.update_available_languages(lang_list, game_id=game_id)
    if rarity_list:
        db_manager.update_available_rarities(rarity_list, game_id=game_id)

    # Nuove rispetto al DB sync (carte), non solo al JSON
    synced_set = set(synced_ids)
    unsynced = [e for e in all_exps if e["id"] not in synced_set]

    report = {
        "expansions_total": len(all_exps),
        "expansions_listed": listed,
        "new_vs_json": len(new_exps),
        "unsynced_blueprints": len(unsynced),
        "languages": lang_list,
        "rarities": rarity_list,
    }
    print(
        f"[Catalog Sync] Meta game {game_id}: {len(all_exps)} espansioni, "
        f"{len(lang_list)} lingue, {len(rarity_list)} rarità "
        f"(blueprints non scaricati in blocco)."
    )
    return report, all_exps, new_exps


async def sync_expansion_cards(game_id: int, expansion_id: int, expansion_name: str = None):
    """
    Scarica i blueprints per un'espansione e li manda al db_manager per il salvataggio in batch.
    """
    print(f"[Catalog Sync] Inizio sincronizzazione espansione {expansion_name or expansion_id} per game {game_id}...")
    try:
        # Riutilizzo la funzione asincrona esistente del motore
        blueprints = await fetch_blueprints_for_expansion(expansion_id)
        if blueprints:
            print(f"[Catalog Sync] Trovati {len(blueprints)} blueprints. Avvio salvataggio database...")
            db_manager.save_blueprints_batch(game_id, expansion_id, blueprints, expansion_name=expansion_name)
            print("[Catalog Sync] Sincronizzazione completata.")
            return len(blueprints)
        else:
            print("[Catalog Sync] Nessun blueprint trovato.")
            return 0
    except Exception as e:
        print(f"[Catalog Sync] Errore sincronizzazione: {e}")
        return 0


async def discover_languages(game_id: int):
    """
    Analizza un campione di espansioni per scoprire le lingue supportate dal gioco.
    Aggiorna le impostazioni locali con i risultati.
    Preferire refresh_game_meta (categorie) quando possibile; questo è un fallback marketplace.
    """
    print(f"[Language Discovery] Avvio scansione lingue per game {game_id}...")
    # Prende tutte le espansioni (dal file locale appena aggiornato)
    all_exps, _ = check_new_expansions(game_id)
    if not all_exps:
        return
    
    # Campiona le prime 5 espansioni per velocità
    sample = all_exps[:5]
    discovered_langs = set()
    
    for exp in sample:
        try:
            products_data = await fetch_expansion_products(exp["id"])
            # products_data è un dizionario: blueprint_id -> lista prodotti
            for products in products_data.values():
                for p in products:
                    props = p.get("properties_hash", {}) or {}
                    lang = (
                        props.get("onepiece_language")
                        or props.get("pokemon_language")
                        or props.get("mtg_language")
                        or props.get("language")
                    )
                    if lang:
                        discovered_langs.add(str(lang).lower())
        except Exception as e:
            print(f"[Language Discovery] Salto espansione {exp.get('id')}: {e}")
            continue
            
    if discovered_langs:
        langs_list = sorted(list(discovered_langs))
        print(f"[Language Discovery] Lingue rilevate: {langs_list}")
        db_manager.update_available_languages(langs_list, game_id=game_id)
    else:
        print("[Language Discovery] Nessuna lingua trovata nel campione.")


async def perform_global_catalog_sync(game_id: int, force_update_all: bool = False) -> dict:
    """
    Ciclo catalogo:
    - Sempre: meta (lista espansioni + lingue/rarità).
    - One Piece: sync blueprints delle nuove (e force_update_all sulle esistenti).
    - Pokémon (~863 set): NON scarica tutti i blueprints; solo meta.
      I blueprints si aggiornano on-demand alla ricerca prezzi sull'espansione.
    """
    print(f"[Global Catalog Sync] Avvio per il gioco {game_id}. Force All: {force_update_all}...")
    meta_report, all_exps, new_exps = refresh_game_meta(game_id)
    report = {
        "new_exps": [],
        "updated_exps": [],
        "meta": meta_report,
        "skipped_full_blueprint_sync": False,
    }

    # Pokémon: evita sync di massa (~863 espansioni)
    if int(game_id) == GAME_POKEMON:
        report["skipped_full_blueprint_sync"] = True
        report["new_exps"] = [
            {"name": e.get("name", str(e["id"])), "count": 0, "pending": True}
            for e in new_exps[:50]
        ]
        db_manager.update_last_catalog_sync()
        print(
            "[Global Catalog Sync] Pokémon: solo meta/lista espansioni. "
            "Blueprints al momento della ricerca prezzi per set."
        )
        return report

    if new_exps:
        print(f"[Global Catalog Sync] Trovate {len(new_exps)} nuove espansioni da sincronizzare.")
        for exp in new_exps:
            count = await sync_expansion_cards(game_id, exp["id"], expansion_name=exp.get("name"))
            report["new_exps"].append({"name": exp.get("name", str(exp["id"])), "count": count})
    else:
        print("[Global Catalog Sync] Nessuna nuova espansione trovata.")

    if force_update_all:
        print(f"[Global Catalog Sync] Controllo aggiornamenti carte nelle espansioni esistenti...")
        active_exps = db_manager.get_active_expansions(game_id, only_visible=False)
        local_counts = {e["id"]: e.get("card_count", 0) for e in active_exps}
        
        # Filtriamo per togliere quelle già processate come nuove
        new_exps_ids = {e["id"] for e in new_exps}
        exps_to_check = [e for e in all_exps if e["id"] not in new_exps_ids]
        
        for idx, exp in enumerate(exps_to_check):
            exp_id = exp["id"]
            old_count = local_counts.get(exp_id, 0)
            
            # Non facciamo stampe per ogni espansione per non intasare, se non ci sono novità
            blueprints = await fetch_blueprints_for_expansion(exp_id)
            new_count = len(blueprints) if blueprints else 0
            
            # Se ci sono più carte di prima, o prima era 0 (es. vecchio database senza card_count)
            if new_count > old_count and new_count > 0:
                diff = new_count - old_count
                exp_name = exp.get("name", str(exp_id))
                print(f"[Global Catalog Sync] 🔄 Aggiornamento per '{exp_name}': trovate {diff} nuove carte (Tot: {new_count}).")
                db_manager.save_blueprints_batch(game_id, exp_id, blueprints, expansion_name=exp_name)
                report["updated_exps"].append({"name": exp_name, "added_cards": diff})
    
    # Aggiorniamo la data dell'ultimo controllo
    db_manager.update_last_catalog_sync()
    
    # Fallback lingue da marketplace (categorie già aggiornate in refresh_game_meta)
    if not (meta_report.get("languages") or []):
        await discover_languages(game_id)
    
    print("[Global Catalog Sync] Sincronizzazione globale completata!")
    return report


if __name__ == "__main__":
    # Test
    new_exps = check_new_expansions(15)
    print(f"Nuove espansioni trovate: {len(new_exps)}")

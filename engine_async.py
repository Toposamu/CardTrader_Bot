"""
engine_async.py
Motore di ricerca asincrono (bulk) tramite API CardTrader per individuare affari
e salvarli nella cache prezzi locale (SQLite).
"""

import os
import time
import asyncio
from datetime import datetime, timezone
import httpx
from dotenv import load_dotenv
from runtime_paths import ensure_app_workdir, env_file_path

# .env accanto all'exe / root progetto (prima di db_manager se non già caricato dall'entrypoint)
ensure_app_workdir()
load_dotenv(env_file_path())

import db_manager  # Persistenza locale SQLite (USB)

API_KEY = os.getenv("CARDTRADER_API_KEY")
if not API_KEY:
    raise ValueError("API Key non trovata. Imposta CARDTRADER_API_KEY tramite variabili d'ambiente o in un file .env")

# --------------------------------------------------------------------------- #
# CLASSE RATE LIMITER PER CARDTRADER (200 req / 10s)                          #
# --------------------------------------------------------------------------- #
class RateLimiter:
    """Limita le chiamate a un numero max_calls in un periodo in secondi."""
    def __init__(self, max_calls: int, period_seconds: float):
        self.max_calls = max_calls
        self.period = period_seconds
        self.calls = []
        self.lock = asyncio.Lock()

    async def wait(self):
        async with self.lock:
            now = time.time()
            # Conserva solo le chiamate vecchie rimaste nel periodo considerato
            self.calls = [t for t in self.calls if now - t < self.period]
            if len(self.calls) >= self.max_calls:
                # Dormi per il tempo necessario a sbloccare lo slot più vecchio
                sleep_time = self.period - (now - self.calls[0])
                if sleep_time > 0:
                    await asyncio.sleep(sleep_time)
            self.calls.append(time.time())

# Istanziamo Rate Limiter (~190 a scopo precauzionale per 10s) e Semaforo (5)
rate_limiter = RateLimiter(190, 10.0)
semaphore = asyncio.Semaphore(5)

# --------------------------------------------------------------------------- #
# FUNZIONI DI SUPPORTO E RETRY                                                #
# --------------------------------------------------------------------------- #

async def _safe_get(client: httpx.AsyncClient, url: str, params: dict = None, max_retries: int = 3):
    """Esegue una GET con retry in caso di errore temporaneo (429, 5xx)."""
    headers = {"Authorization": f"Bearer {API_KEY}", "Accept": "application/json"}
    for attempt in range(max_retries):
        try:
            await rate_limiter.wait()
            resp = await client.get(url, headers=headers, params=params, timeout=20.0)
            
            if resp.status_code == 429:
                wait_time = int(resp.headers.get("Retry-After", 10))
                print(f"[Engine] ⚠️ Rate limit raggiunto (429). Attesa {wait_time}s...")
                await asyncio.sleep(wait_time)
                continue
                
            resp.raise_for_status()
            return resp.json()
        except (httpx.HTTPStatusError, httpx.RequestError) as e:
            if attempt == max_retries - 1:
                print(f"[Engine] ❌ Fallimento definitivo dopo {max_retries} tentativi: {e}")
                raise
            wait = (attempt + 1) * 2
            print(f"[Engine] 🔄 Tentativo {attempt + 1} fallito ({e}). Riprovo in {wait}s...")
            await asyncio.sleep(wait)
    return None

# --------------------------------------------------------------------------- #
# FUNZIONI DI SCANSIONE                                                       #
# --------------------------------------------------------------------------- #

async def fetch_expansion_products(expansion_or_bp_id: int, use_blueprint: bool = False) -> dict:
    """Scarica i listing marketplace per espansione o (opzionale) singolo blueprint."""
    url = "https://api.cardtrader.com/api/v2/marketplace/products"
    params = (
        {"blueprint_id": expansion_or_bp_id}
        if use_blueprint
        else {"expansion_id": expansion_or_bp_id}
    )

    async with httpx.AsyncClient() as client:
        try:
            data = await _safe_get(client, url, params=params)
            return data if isinstance(data, dict) else {}
        except Exception:
            return {}


async def fetch_blueprints_for_expansion(expansion_id: int) -> list:
    """Scarica tutti i blueprints (metadati carte) per un'espansione in bulk."""
    url = f"https://api.cardtrader.com/api/v2/blueprints/export?expansion_id={expansion_id}"
    
    async with httpx.AsyncClient() as client:
        try:
            data = await _safe_get(client, url)
            return data if isinstance(data, list) else []
        except Exception:
            return []


def _get_shipping_cost(price_euros: float, t1: float, t2: float, t3: float) -> float:
    """Calculates tiered shipping cost for non-CardTrader Zero products."""
    if price_euros < 20.0:
        return t1
    elif price_euros <= 100.0:
        return t2
    else:
        return t3


def _normalize_condition(cond: str) -> str:
    """Homogenizes common condition strings (Near Mint, NM, etc)."""
    if not cond: return ""
    c = cond.upper().strip()
    if c in ["NM", "NEAR MINT", "MINT", "M"]:
        return "NEAR MINT"
    if c in ["EX", "EXCELLENT"]:
        return "EXCELLENT"
    if c in ["GD", "G", "GOOD"]:
        return "GOOD"
    return c


def _normalize_language(lang_raw: str) -> str:
    """Normalizza i nomi delle lingue (es. English -> en) per compatibilità filtri."""
    if not lang_raw:
        return ""
    l = lang_raw.lower().strip()
    mapping = {
        "english": "en",
        "italian": "it",
        "japanese": "jp",
        "french": "fr",
        "german": "de",
        "spanish": "es",
        "portuguese": "pt",
        "korean": "kr",
        "chinese": "zh",
        "simplified chinese": "zh-cn",
    }
    return mapping.get(l, l)


def _product_price_cents(product: dict) -> int:
    """
    Prezzo in centesimi dal listing marketplace.

    L'API attuale espone il prezzo in `price.cents`; `price_cents` top-level
    è spesso null/0 (formato legacy). Fallback all'intero price_cents se > 0.
    """
    if not isinstance(product, dict):
        return 0
    price_obj = product.get("price")
    if isinstance(price_obj, dict):
        cents = price_obj.get("cents")
        if cents is not None:
            try:
                return int(cents)
            except (TypeError, ValueError):
                pass
    legacy = product.get("price_cents")
    if legacy is None:
        return 0
    try:
        return int(legacy)
    except (TypeError, ValueError):
        return 0


def _extract_rarity(props: dict, bp_info: dict = None) -> str:
    """Rarità da properties del prodotto o, in fallback, dal blueprint."""
    props = props or {}
    rarity = (
        props.get("onepiece_rarity")
        or props.get("pokemon_rarity")
        or props.get("mtg_rarity")
        or props.get("rarity")
        or ""
    )
    if rarity:
        return str(rarity).strip()
    bp_info = bp_info or {}
    bp_props = bp_info.get("fixed_properties") or {}
    return str(
        bp_props.get("onepiece_rarity")
        or bp_props.get("pokemon_rarity")
        or bp_props.get("mtg_rarity")
        or bp_props.get("rarity")
        or bp_info.get("rarity")
        or ""
    ).strip()


def _as_bool(val) -> bool:
    """Normalizza boolean API (true/false, 1/0, stringhe)."""
    if isinstance(val, bool):
        return val
    if val is None:
        return False
    if isinstance(val, (int, float)):
        return bool(val)
    s = str(val).strip().lower()
    return s in ("1", "true", "yes", "y")


def _is_ct_zero(user_or_product) -> bool:
    """
    True se il listing è acquistabile via CardTrader Zero.

    Docs API: `user.can_sell_via_hub` = "You can purchase this Product via CardTrader Zero".
    Non usare `can_sell_sealed_with_ct_zero` (solo sealed) né user_type.
    """
    if not isinstance(user_or_product, dict):
        return False
    user = user_or_product.get("user") if "user" in user_or_product else user_or_product
    if not isinstance(user, dict):
        return False
    return _as_bool(user.get("can_sell_via_hub"))


def _listing_language(props: dict) -> str:
    props = props or {}
    raw = (
        props.get("onepiece_language")
        or props.get("mtg_language")
        or props.get("pokemon_language")
        or props.get("language")
        or ""
    )
    return _normalize_language(raw)


def _pokemon_variant_flags(props: dict) -> tuple[bool, bool]:
    """(is_reverse, is_first_edition) da properties_hash listing."""
    props = props or {}
    return _as_bool(props.get("pokemon_reverse")), _as_bool(props.get("first_edition"))


def _price_group_key(lang: str, props: dict, split_variants: bool) -> str:
    """
    Chiave di raggruppamento prezzi.
    Su Pokémon reverse e first_edition NON devono mescolarsi con le versioni normali.
    """
    if not split_variants:
        return lang
    is_rev, is_1st = _pokemon_variant_flags(props)
    parts = [lang]
    if is_rev:
        parts.append("rev")
    if is_1st:
        parts.append("1st")
    return "|".join(parts)


def _passes_variant_mode(flag: bool, mode: str) -> bool:
    """mode: all | only | exclude."""
    mode = (mode or "all").strip().lower()
    if mode == "only":
        return flag
    if mode == "exclude":
        return not flag
    return True


def _format_lang_label(lang: str, is_reverse: bool = False, is_first_edition: bool = False) -> str:
    label = (lang or "").upper()
    if is_first_edition:
        label = f"{label}·1st"
    if is_reverse:
        label = f"{label}·R"
    return label


def resolve_card_image_url(blueprint_or_deal) -> str:
    """
    Costruisce l'URL pubblico CardTrader dal path blueprint (contiene l'id CT),
    come nel codice storico — NON usare il campo API grezzo `image_url`
    (preview su host senza www).

    Storico: image.url relativo → https://www.cardtrader.com{path}
    Preferenza UI: image.show.url (thumbnail) se presente.
    """
    if not blueprint_or_deal or not isinstance(blueprint_or_deal, dict):
        return ""

    def _to_www(path: str) -> str:
        path = (path or "").strip()
        if not path:
            return ""
        if path.startswith("http://") or path.startswith("https://"):
            return (
                path.replace("https://cardtrader.com/", "https://www.cardtrader.com/")
                .replace("http://cardtrader.com/", "https://www.cardtrader.com/")
                .replace("http://www.cardtrader.com/", "https://www.cardtrader.com/")
            )
        if not path.startswith("/"):
            path = "/" + path
        return f"https://www.cardtrader.com{path}"

    # 1) Metodo storico: nested image (path /uploads/blueprints/image/{ct_id}/...)
    img = blueprint_or_deal.get("image")
    if isinstance(img, dict):
        show = img.get("show") if isinstance(img.get("show"), dict) else {}
        for path in (show.get("url"), img.get("url")):
            abs_url = _to_www(path or "")
            if abs_url:
                return abs_url

    # 2) Deal/DB già con path relativo (stesso schema CT id nel path)
    for key in ("image_url", "img_url"):
        existing = blueprint_or_deal.get(key) or ""
        if not existing:
            continue
        url = _to_www(existing)
        # Se era il preview API top-level, promuovi a show_ (stesso id CT)
        if "/preview_" in url:
            url = url.replace("/preview_", "/show_")
        if url:
            return url

    # 3) Fallback: costruisci da id CT + slug
    bp_id = blueprint_or_deal.get("id") or blueprint_or_deal.get("blueprint_id")
    slug = blueprint_or_deal.get("slug") or blueprint_or_deal.get("meta_name")
    if bp_id and slug:
        return f"https://www.cardtrader.com/uploads/blueprints/image/{bp_id}/show_{slug}.jpg"
    return ""


def analyze_products(prices_data: dict, blueprints_map: dict, selected_languages: list, selected_rarities: list, 
                     min_price: float, max_price: float, min_diff: float, min_diff_pct: float, only_zero: bool,
                     shipping_t1: float = 0.0, shipping_t2: float = 0.0, shipping_t3: float = 0.0,
                     exclude_graded: bool = False, split_variants: bool = False,
                     reverse_mode: str = "all", first_edition_mode: str = "all"):
    """
    Analizza i prodotti per trovare affari (price_gap), con protezione outlier e filtro carte gradate.

    split_variants=True (Pokémon): raggruppa per lingua + pokemon_reverse + first_edition
    così i prezzi reverse non si mescolano con i non-reverse.

    price1/price2 nel deal = prezzi di listino CT (base), allineati al sito.
    La spedizione tier (non-Zero) pesa solo sul ranking landed interno e su
    price1_landed/price2_landed — non gonfia Min/P2 né crea gap finti = T1.
    """
    # Force condition to Near Mint
    norm_selected = ["NEAR MINT"]
    only_zero = _as_bool(only_zero)
    
    deals = []
    selected_lang_norm = [_normalize_language(l) for l in (selected_languages or []) if str(l).strip()]
    rarity_needles = [str(r).strip().lower() for r in (selected_rarities or []) if str(r).strip()]
    
    for blueprint_id_str, products in prices_data.items():
        bp_info = blueprints_map.get(blueprint_id_str, {}) or {}
        group_items = {}
        
        for product in products:
            props = product.get('properties_hash') or {}
            
            # Condition filter (with normalization)
            raw_cond = props.get('condition', '') or ''
            condition = _normalize_condition(raw_cond)
            if norm_selected and condition not in norm_selected:
                continue
                
            # CardTrader Zero: solo listing davvero acquistabili via hub/Zero
            user_info = product.get('user') or {}
            if _as_bool(user_info.get('on_vacation')):
                continue

            is_zero = _is_ct_zero(user_info)
            if only_zero and not is_zero:
                continue
                
            # Language filter
            lang = _listing_language(props)
            if not lang:
                continue
            if selected_lang_norm and lang not in selected_lang_norm:
                continue

            is_reverse, is_first_edition = _pokemon_variant_flags(props)
            if split_variants:
                if not _passes_variant_mode(is_reverse, reverse_mode):
                    continue
                if not _passes_variant_mode(is_first_edition, first_edition_mode):
                    continue

            # Rarity filter (prodotto + fallback blueprint; match flessibile)
            rarity = _extract_rarity(props, bp_info)
            if rarity_needles and rarity:
                rarity_l = rarity.lower()
                if not any(needle in rarity_l or rarity_l in needle for needle in rarity_needles):
                    continue

            # Graded early-out on listing (top-level graded flag from API)
            if exclude_graded and product.get('graded', False):
                continue
                
            # Price: API attuale → price.cents (price_cents top-level spesso 0/null)
            price_cents = _product_price_cents(product)
            if price_cents <= 0:
                continue
            base = price_cents / 100.0
            # Landed = listing + tier spedizione solo se NON CT Zero (confronto fair Zero vs seller).
            # Min/P2 in UI devono restare il prezzo di listino (base), non landed.
            landed = base
            if not is_zero:
                landed = base + _get_shipping_cost(base, shipping_t1, shipping_t2, shipping_t3)

            group_key = _price_group_key(lang, props, split_variants)
            group_items.setdefault(group_key, []).append({
                "landed": landed,
                "base": base,
                "product": product,
                "lang": lang,
                "is_reverse": is_reverse,
                "is_first_edition": is_first_edition,
                "is_zero": is_zero,
            })
            
        # Deal detection per gruppo (lingua ± varianti Pokémon)
        for _group_key, items in group_items.items():
            if len(items) < 2:
                continue
                
            # Ordina per landed (costo reale d'acquisto), ma esponi sempre i listini (base).
            sorted_items = sorted(items, key=lambda x: x['landed'])
            
            p1_pos = -1
            # 1. Trova il Prezzo 1 (NM, non gradato; se Solo Zero → solo listing Zero)
            for i, item in enumerate(sorted_items):
                prod = item['product']
                if exclude_graded and prod.get('graded', False):
                    continue
                if only_zero and not item.get('is_zero'):
                    continue
                p1_pos = i
                break
                
            if p1_pos == -1:
                continue # Nessuna carta valida trovata per p1
                
            item1 = sorted_items[p1_pos]
            # Cintura di sicurezza: Min non può essere un non-Zero se Solo Zero è attivo
            if only_zero and not item1.get('is_zero'):
                continue
            price1 = item1['base']          # Min UI = listino CT
            price1_landed = item1['landed']
            cheapest_product = item1['product']
            lang = item1['lang']
            is_reverse = item1['is_reverse']
            is_first_edition = item1['is_first_edition']
            
            # 2. Trova il Prezzo 2 (diverso venditore; stesso vincolo Zero se attivo)
            price2 = None
            price2_landed = None
            deal_discarded = False
            
            for i in range(p1_pos + 1, len(sorted_items)):
                item2 = sorted_items[i]
                prod2 = item2['product']
                
                # Deve essere un venditore diverso
                if prod2['user']['id'] == cheapest_product['user']['id']:
                    continue

                if only_zero and not item2.get('is_zero'):
                    continue
                    
                # Se è gradata e exclude_graded=True -> scartiamo l'intero affare
                if exclude_graded and prod2.get('graded', False):
                    deal_discarded = True
                    break
                    
                candidate_base = item2['base']
                candidate_landed = item2['landed']
                
                # --- OUTLIER FILTER (su listino, allineato al sito CT) ---
                if len(sorted_items) >= 3:
                    median_base = sorted(
                        (x['base'] for x in sorted_items),
                    )
                    median = median_base[len(median_base) // 2]
                    if candidate_base > median * 5 and candidate_base > price1 * 3:
                        continue # Skip troll listing

                # Gap listino troppo piccolo: prova il prossimo seller (non uccidere il deal)
                if (candidate_base - price1) < 0.05:
                    continue
                
                price2 = candidate_base
                price2_landed = candidate_landed
                break
                
            if deal_discarded or price2 is None:
                continue
            
            # Evita deal artificiali da sola spedizione:
            # - P1 listino più alto di P2 (Zero "caro" vs seller "cheap"+ship)
            # - gap listino assente/rumore mentre il gap landed è solo T1/T2/T3
            if price1 > price2:
                continue
            
            diff_abs = price2 - price1
            diff_pct = (diff_abs / price1) * 100 if price1 != 0 else 0
            
            # Minimum deal verification sul listino (non sul landed)
            if diff_abs < 0.05:
                continue
            
            product_id = cheapest_product['id']
            
            # Blueprint info extraction
            card_name = bp_info.get("name") or cheapest_product.get("name_en") or "Unknown"
            
            props_bp = bp_info.get("fixed_properties") or {}
            card_number = (
                props_bp.get("collector_number")
                or (cheapest_product.get("properties_hash") or {}).get("collector_number")
                or ""
            )
            
            img_url = resolve_card_image_url(bp_info)
            cm_ids = bp_info.get("card_market_ids") or []
            if not isinstance(cm_ids, list):
                cm_ids = [cm_ids] if cm_ids else []
            
            # Final threshold check sui listini (Min/P2 come sul sito)
            if (price1 >= min_price and price2 <= max_price and 
                diff_abs >= min_diff and diff_pct >= min_diff_pct):
                
                # Fetch original IDs for archive
                game_id = bp_info.get("game_id", 0)
                expansion_id = bp_info.get("expansion_id", 0) or (
                    (cheapest_product.get("expansion") or {}).get("id") or 0
                )

                deals.append({
                    "blueprint_id": blueprint_id_str,
                    "product_id": product_id,
                    "game_id": game_id,
                    "expansion_id": expansion_id,
                    "card_name": card_name,
                    "card_number": card_number,
                    "image_url": img_url,
                    "card_market_ids": [str(x) for x in cm_ids if x is not None and str(x).strip()],
                    "language": lang,
                    "language_label": _format_lang_label(lang, is_reverse, is_first_edition),
                    "pokemon_reverse": bool(is_reverse),
                    "first_edition": bool(is_first_edition),
                    "price1": round(price1, 2),
                    "price2": round(price2, 2),
                    "price1_landed": round(price1_landed, 2),
                    "price2_landed": round(price2_landed, 2),
                    "diff_abs": round(diff_abs, 2),
                    "diff_pct": round(diff_pct, 2),
                    "url": f"https://www.cardtrader.com/cards/{blueprint_id_str}?product_id={product_id}",
                    "timestamp": datetime.now(timezone.utc).isoformat(),
                })
            elif price1 >= min_price:
                # Optional: log why it failed (too small gap, etc)
                pass
    
    return deals



async def run_scan_for_expansion(expansion_id: int, filters: dict = None):
    """Svolge l'intero loop: scarica i prodotti, raccoglie i prezzi completi, esegue l'algoritmo Sniper e ritorna i deals."""
    if filters is None:
        filters = {}
    
    print(f"[Engine] --------- Inizio scansione per espansione: {expansion_id} ---------")
    try:
        print(f"[Engine] Scarico blueprints per espansione {expansion_id}...")
        blueprints_list = await fetch_blueprints_for_expansion(expansion_id)
        blueprints_map = {str(bp["id"]): bp for bp in blueprints_list} if blueprints_list else {}

        products_dict = await fetch_expansion_products(expansion_id)
        if not products_dict:
            print(f"[Engine] Nessun prodotto per l'espansione {expansion_id}")
            return []
            
        game_id = 15
        if blueprints_list:
            game_id = blueprints_list[0].get("game_id", 15)
        split_variants = bool(filters.get("split_variants", int(game_id) == 5))

        # 1. RACCOLTA PREZZI COMPLETA (DB CACHE)
        print(f"[Engine] Raccolta di tutti i prezzi per l'espansione {expansion_id}...")
        all_prices = collect_all_prices(products_dict, blueprints_map, split_variants=split_variants)
        if all_prices:
            written = db_manager.upsert_card_prices_batch(game_id, expansion_id, all_prices)
            print(f"[Engine] [DB] Salvati/Aggiornati {written}/{len(all_prices)} record di prezzo per l'espansione {expansion_id}")
            
        # 2. RICERCA SNIPER DEAL
        print(f"[Engine] Analisi Sniper in corso...")
        deals = analyze_products(
            prices_data=products_dict,
            blueprints_map=blueprints_map,
            selected_languages=filters.get("languages", ["en", "it"]),
            selected_rarities=filters.get("rarities", []),
            min_price=float(filters.get("min_price", 1.0)),
            max_price=float(filters.get("max_price", 9999.0)),
            min_diff=float(filters.get("min_diff", 2.0)),
            min_diff_pct=float(filters.get("min_diff_pct", 25.0)),
            only_zero=filters.get("only_zero", False),
            shipping_t1=float(filters.get("shipping_tier1", 3.6)),
            shipping_t2=float(filters.get("shipping_tier2", 7.9)),
            shipping_t3=float(filters.get("shipping_tier3", 16.6)),
            exclude_graded=filters.get("exclude_graded", False),
            split_variants=split_variants,
            reverse_mode=filters.get("reverse_mode", "all"),
            first_edition_mode=filters.get("first_edition_mode", "all"),
        )
        
        print(f"[Engine] Trovati {len(deals)} potenziali affari!")
        return deals
            
    except httpx.HTTPStatusError as http_err:
        print(f"[Engine] Errore API HTTP: {http_err}")
        return []
    except Exception as e:
        print(f"[Engine] Errore imprevisto: {e}")
        import traceback
        traceback.print_exc()
        return []

# --------------------------------------------------------------------------- #
# PRICE CACHE — Raccolta completa prezzi (non solo deal)                      #
# --------------------------------------------------------------------------- #

def collect_all_prices(prices_data: dict, blueprints_map: dict, split_variants: bool = False) -> list:
    """
    Raccoglie TUTTI i prezzi di tutte le carte/lingue senza filtri di "deal".
    
    Per ogni blueprint_id e per ogni lingua trovata, calcola:
    - p1: prezzo minimo NM disponibile (costo base)
    - p2: secondo prezzo più basso NM (benchmark di mercato)
    - offers_count: quante offerte NM esistono per quella lingua
    
    Con split_variants (Pokémon) la chiave `lang` include suffissi |rev / |1st
    per non mischiare reverse e non-reverse nella cache prezzi.

    Restituisce una lista di dict pronti per upsert_card_prices_batch:
    [
      {blueprint_id, lang, p1, p2, offers_count, card_name, expansion_id},
      ...
    ]
    """
    records = []
    
    for blueprint_id_str, products in prices_data.items():
        lang_items = {}
        
        for product in products:
            props = product.get('properties_hash') or {}
            
            # Solo NM (condizione standard)
            raw_cond = props.get('condition', '') or ''
            if _normalize_condition(raw_cond) != "NEAR MINT":
                continue
            
            user_info = product.get('user') or {}
            if user_info.get('on_vacation', False):
                continue
            
            lang = _listing_language(props)
            if not lang:
                continue
            
            price_cents = _product_price_cents(product)
            if price_cents <= 0:
                continue

            group_key = _price_group_key(lang, props, split_variants)
            lang_items.setdefault(group_key, []).append(price_cents)
        
        # Per ogni gruppo raccolta, calcola p1 e p2
        for lang, cents_list in lang_items.items():
            if not cents_list:
                continue
            
            cents_list.sort()
            p1 = cents_list[0] / 100.0
            p2 = cents_list[1] / 100.0 if len(cents_list) > 1 else p1
            
            # Nome carta (da blueprints_map se disponibile)
            bp = blueprints_map.get(blueprint_id_str, {})
            card_name = bp.get("name") or bp.get("name_en") or f"BP-{blueprint_id_str}"
            
            records.append({
                "blueprint_id": int(blueprint_id_str),
                "lang": lang,
                "p1": round(p1, 2),
                "p2": round(p2, 2),
                "offers_count": len(cents_list),
                "card_name": card_name,
            })
    
    return records


async def run_collect_for_expansion(expansion_id: int) -> list:
    """
    Entry point per la raccolta completa prezzi di una singola espansione.
    Non filtra per deal: restituisce TUTTI i prezzi NM trovati.
    """
    print(f"[PriceCache] Raccolta prezzi per espansione {expansion_id}...")
    try:
        blueprints_list = await fetch_blueprints_for_expansion(expansion_id)
        blueprints_map = {str(bp["id"]): bp for bp in blueprints_list} if blueprints_list else {}
        
        products_dict = await fetch_expansion_products(expansion_id)
        if not products_dict:
            print(f"[PriceCache] Nessun prodotto per espansione {expansion_id}")
            return []
        
        records = collect_all_prices(products_dict, blueprints_map)
        print(f"[PriceCache] ✅ Trovati {len(records)} record di prezzi per espansione {expansion_id}")
        return records
    
    except Exception as e:
        print(f"[PriceCache] Errore raccolta prezzi espansione {expansion_id}: {e}")
        return []


# --------------------------------------------------------------------------- #
# TEST MAIN LOOP                                                              #
# --------------------------------------------------------------------------- #
if __name__ == "__main__":
    # Test esecuzione usando la prima espansione di One Piece OP-01 (ID 3323)
    asyncio.run(run_scan_for_expansion(3323))


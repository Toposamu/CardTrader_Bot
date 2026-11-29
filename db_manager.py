"""
db_manager.py
Persistenza locale USB-portabile (SQLite in data/) — niente Firebase/Firestore.
"""

from __future__ import annotations

import json
import os
import random
import sqlite3
import threading
import uuid
from datetime import datetime, timezone, timedelta
from typing import Any, Callable, Optional

from runtime_paths import ensure_data_dir, sqlite_db_path

# ---------------------------------------------------------------------------
# Tempo / serializzazione
# ---------------------------------------------------------------------------

def _utcnow() -> datetime:
    return datetime.now(timezone.utc)


def _iso_now() -> str:
    return _utcnow().isoformat()


def _parse_ts(val: Any) -> Optional[datetime]:
    if val is None:
        return None
    if isinstance(val, datetime):
        if val.tzinfo is None:
            return val.replace(tzinfo=timezone.utc)
        return val
    if isinstance(val, (int, float)):
        return datetime.fromtimestamp(val, tz=timezone.utc)
    if isinstance(val, str):
        try:
            # Supporta ISO con/senza Z
            s = val.replace("Z", "+00:00")
            dt = datetime.fromisoformat(s)
            if dt.tzinfo is None:
                dt = dt.replace(tzinfo=timezone.utc)
            return dt
        except ValueError:
            return None
    return None


# ---------------------------------------------------------------------------
# SQLite connection (thread-local + check_same_thread=False)
# ---------------------------------------------------------------------------

_DB_PATH = sqlite_db_path()
_write_lock = threading.RLock()
_local = threading.local()
_schema_ready = False
_schema_lock = threading.Lock()


def _connect() -> sqlite3.Connection:
    ensure_data_dir()
    conn = sqlite3.connect(_DB_PATH, check_same_thread=False, timeout=30.0)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA journal_mode=WAL")
    conn.execute("PRAGMA foreign_keys=ON")
    return conn


def _get_conn() -> sqlite3.Connection:
    conn = getattr(_local, "conn", None)
    if conn is None:
        conn = _connect()
        _local.conn = conn
    return conn


def _ensure_schema() -> None:
    global _schema_ready
    if _schema_ready:
        return
    with _schema_lock:
        if _schema_ready:
            return
        conn = _get_conn()
        with _write_lock:
            conn.executescript(
                """
                CREATE TABLE IF NOT EXISTS expansions (
                    game_id INTEGER NOT NULL,
                    expansion_id INTEGER NOT NULL,
                    name TEXT,
                    synced INTEGER NOT NULL DEFAULT 0,
                    hidden INTEGER NOT NULL DEFAULT 0,
                    card_count INTEGER NOT NULL DEFAULT 0,
                    last_sync TEXT,
                    PRIMARY KEY (game_id, expansion_id)
                );

                CREATE TABLE IF NOT EXISTS cards (
                    game_id INTEGER NOT NULL,
                    expansion_id INTEGER NOT NULL,
                    blueprint_id INTEGER NOT NULL,
                    name TEXT,
                    number TEXT,
                    rarity TEXT,
                    image_url TEXT,
                    tcgplayer_id TEXT,
                    cardmarket_id TEXT,
                    cardmarket_url TEXT,
                    tcgplayer_url TEXT,
                    skyfall_url TEXT,
                    last_updated TEXT,
                    PRIMARY KEY (game_id, expansion_id, blueprint_id)
                );

                CREATE TABLE IF NOT EXISTS card_prices (
                    game_id INTEGER NOT NULL,
                    expansion_id INTEGER NOT NULL,
                    blueprint_id INTEGER NOT NULL,
                    lang TEXT NOT NULL,
                    p1 REAL,
                    p2 REAL,
                    offers_count INTEGER,
                    last_price_cents INTEGER,
                    last_updated TEXT,
                    price_history TEXT,
                    PRIMARY KEY (game_id, expansion_id, blueprint_id, lang)
                );

                CREATE TABLE IF NOT EXISTS system_docs (
                    doc_id TEXT PRIMARY KEY,
                    data TEXT NOT NULL
                );

                CREATE TABLE IF NOT EXISTS alerts_sent (
                    doc_id TEXT PRIMARY KEY,
                    last_p1 REAL,
                    last_notified TEXT
                );

                CREATE TABLE IF NOT EXISTS remote_logs (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    msg TEXT NOT NULL,
                    type TEXT NOT NULL,
                    timestamp TEXT NOT NULL
                );

                CREATE TABLE IF NOT EXISTS misc_docs (
                    collection TEXT NOT NULL,
                    doc_id TEXT NOT NULL,
                    data TEXT NOT NULL,
                    PRIMARY KEY (collection, doc_id)
                );

                CREATE INDEX IF NOT EXISTS idx_expansions_synced
                    ON expansions(game_id, synced);
                CREATE INDEX IF NOT EXISTS idx_remote_logs_ts
                    ON remote_logs(timestamp DESC);
                """
            )
            conn.commit()
        _schema_ready = True
        print(f"[LocalDB] SQLite pronto: {_DB_PATH}")


# ---------------------------------------------------------------------------
# Document helpers + listener compatibile con on_snapshot Firestore
# ---------------------------------------------------------------------------

class _DocSnapshot:
    """Compatibile con DocumentSnapshot (exists / to_dict / id)."""

    def __init__(self, doc_id: str, data: Optional[dict]):
        self.id = doc_id
        self._data = data

    @property
    def exists(self) -> bool:
        return self._data is not None

    def to_dict(self) -> dict:
        return dict(self._data) if self._data else {}


_STATUS_TS_KEYS = ("last_run", "last_update", "last_catalog_sync", "last_reset")


def _hydrate_doc_for_ui(doc_id: str, data: Optional[dict]) -> Optional[dict]:
    """Converte timestamp ISO in datetime per compatibilità UI Tk."""
    if data is None:
        return None
    out = dict(data)
    if doc_id in ("status", "quota"):
        for key in _STATUS_TS_KEYS:
            if key in out and isinstance(out[key], str):
                parsed = _parse_ts(out[key])
                if parsed:
                    out[key] = parsed
    return out


class LocalDocRef:
    """
    Riferimento a un documento system_* con on_snapshot via polling locale.
    Unifica status e server_status sullo stesso doc 'status' (fix del mismatch Firestore).
    """

    def __init__(self, doc_id: str):
        # server_status → stesso storage di status
        self.doc_id = "status" if doc_id == "server_status" else doc_id
        self._listeners: list[tuple[Callable, threading.Event]] = []

    def get(self) -> _DocSnapshot:
        _ensure_schema()
        data = _hydrate_doc_for_ui(self.doc_id, _read_system_doc(self.doc_id))
        return _DocSnapshot(self.doc_id, data)

    def set(self, data: dict, merge: bool = False) -> None:
        _ensure_schema()
        if merge:
            current = _read_system_doc(self.doc_id) or {}
            current.update(data)
            _write_system_doc(self.doc_id, current)
        else:
            _write_system_doc(self.doc_id, data)
        _notify_doc(self.doc_id)

    def update(self, data: dict) -> None:
        self.set(data, merge=True)

    def on_snapshot(self, callback: Callable) -> Callable[[], None]:
        """
        Avvia un poller (1s) che richiama callback([DocSnapshot], changes, read_time)
        come l'SDK Firestore. Restituisce una funzione di unsubscribe.
        """
        stop = threading.Event()
        last_json = {"v": None}

        def _loop():
            while not stop.is_set():
                try:
                    snap = self.get()
                    payload = json.dumps(snap.to_dict(), sort_keys=True, default=str)
                    if payload != last_json["v"]:
                        last_json["v"] = payload
                        callback([snap], [], _utcnow())
                except Exception as e:
                    print(f"[LocalDB] Listener {self.doc_id}: {e}")
                stop.wait(1.0)

        t = threading.Thread(target=_loop, daemon=True, name=f"localdb-{self.doc_id}")
        t.start()
        self._listeners.append((callback, stop))

        def unsubscribe():
            stop.set()

        return unsubscribe


class _CollectionProxy:
    def __init__(self, name: str):
        self.name = name

    def document(self, doc_id: str) -> LocalDocRef:
        if self.name == "system":
            return LocalDocRef(doc_id)
        raise AttributeError(
            f"Accesso diretto a collection '{self.name}' non supportato; "
            "usa le API di db_manager."
        )

    def add(self, card_data: dict):
        """Compat upload_card: inserisce in misc_docs."""
        _ensure_schema()
        doc_id = uuid.uuid4().hex
        data = dict(card_data)
        # Sostituisci eventuali placeholder timestamp
        for k, v in list(data.items()):
            if v is SERVER_TIMESTAMP:
                data[k] = _iso_now()
        with _write_lock:
            conn = _get_conn()
            conn.execute(
                "INSERT OR REPLACE INTO misc_docs(collection, doc_id, data) VALUES (?,?,?)",
                (self.name, doc_id, json.dumps(data, default=str)),
            )
            conn.commit()
        return None, _DocSnapshot(doc_id, data)

    def stream(self):
        _ensure_schema()
        conn = _get_conn()
        rows = conn.execute(
            "SELECT doc_id, data FROM misc_docs WHERE collection=?",
            (self.name,),
        ).fetchall()
        for row in rows:
            yield _DocSnapshot(row["doc_id"], json.loads(row["data"]))


class _LocalDb:
    def collection(self, name: str) -> _CollectionProxy:
        return _CollectionProxy(name)


# Sentinel stile Firestore
class _ServerTimestamp:
    def __repr__(self) -> str:
        return "SERVER_TIMESTAMP"


SERVER_TIMESTAMP = _ServerTimestamp()


class _Increment:
    def __init__(self, amount: int):
        self.amount = amount


class Increment:
    def __new__(cls, amount: int):
        return _Increment(amount)


# Esposto per compatibilità con codice che faceva `from firebase_admin import firestore`
class firestore:  # noqa: N801 — mirror del modulo Firebase
    SERVER_TIMESTAMP = SERVER_TIMESTAMP

    @staticmethod
    def Increment(amount: int):
        return _Increment(amount)


db = _LocalDb()


def _read_system_doc(doc_id: str) -> Optional[dict]:
    _ensure_schema()
    conn = _get_conn()
    row = conn.execute(
        "SELECT data FROM system_docs WHERE doc_id=?", (doc_id,)
    ).fetchone()
    if not row:
        return None
    return json.loads(row["data"])


def _write_system_doc(doc_id: str, data: dict) -> None:
    _ensure_schema()
    cleaned = _resolve_specials(data, _read_system_doc(doc_id) or {})
    with _write_lock:
        conn = _get_conn()
        conn.execute(
            "INSERT OR REPLACE INTO system_docs(doc_id, data) VALUES (?,?)",
            (doc_id, json.dumps(cleaned, default=str)),
        )
        conn.commit()


def _resolve_specials(incoming: dict, existing: dict) -> dict:
    """Applica merge + SERVER_TIMESTAMP + Increment su un dict documento."""
    out = dict(existing)
    for k, v in incoming.items():
        if isinstance(v, _ServerTimestamp):
            out[k] = _iso_now()
        elif isinstance(v, _Increment):
            out[k] = int(existing.get(k, 0) or 0) + int(v.amount)
        elif isinstance(v, dict) and isinstance(existing.get(k), dict):
            # merge superficiale un livello (global_filters ecc.)
            nested = dict(existing.get(k) or {})
            nested.update(v)
            out[k] = nested
        else:
            out[k] = v
    return out


_notify_lock = threading.Lock()
# doc_id → list of weak callbacks already handled by LocalDocRef pollers;
# kept for API symmetry if needed later.
def _notify_doc(doc_id: str) -> None:
    # I listener LocalDocRef fanno già poll; niente da fare.
    return


# Inizializza schema all'import (senza credenziali esterne)
_ensure_schema()

# Riferimenti listener (API pubblica invariata)
settings_ref = LocalDocRef("settings")
status_ref = LocalDocRef("status")
server_status_ref = LocalDocRef("server_status")  # alias → status


# ---------------------------------------------------------------------------
# API pubblica (stessa superficie di prima)
# ---------------------------------------------------------------------------

def upload_card(collection: str, card_data: dict) -> str:
    _, doc_ref = db.collection(collection).add(card_data)
    increment_quota(writes=1)
    print(f"[LocalDB] Documento creato: {doc_ref.id}")
    return doc_ref.id


def get_cards(collection: str) -> list[dict]:
    docs = list(db.collection(collection).stream())
    increment_quota(reads=len(docs))
    return [{"id": doc.id, **doc.to_dict()} for doc in docs]


def _cardmarket_ids_for_storage(bp: dict) -> Optional[str]:
    """ID MKM dal blueprint: preferisci card_market_ids (top-level), non fixed_properties."""
    ids = bp.get("card_market_ids")
    if isinstance(ids, list) and ids:
        cleaned = [str(x).strip() for x in ids if x is not None and str(x).strip()]
        if cleaned:
            return ",".join(cleaned)
    # Legacy: chiave singola top-level o in fixed_properties (spesso vuota)
    for raw in (bp.get("cardmarket_id"), (bp.get("fixed_properties") or {}).get("cardmarket_id")):
        if raw is not None and str(raw).strip():
            return str(raw).strip()
    return None


def save_blueprints_batch(
    game_id: int, expansion_id: int, blueprints: list, expansion_name: str = None
) -> None:
    if not blueprints:
        return

    _ensure_schema()
    now = _iso_now()
    with _write_lock:
        conn = _get_conn()
        conn.execute(
            """
            INSERT INTO expansions(game_id, expansion_id, name, synced, card_count, last_sync)
            VALUES (?,?,?,?,?,?)
            ON CONFLICT(game_id, expansion_id) DO UPDATE SET
                name=COALESCE(excluded.name, expansions.name),
                synced=1,
                card_count=excluded.card_count,
                last_sync=excluded.last_sync
            """,
            (
                game_id,
                expansion_id,
                expansion_name,
                1,
                len(blueprints),
                now,
            ),
        )

        rows = []
        for bp in blueprints:
            bp_id = int(bp.get("id"))
            props = bp.get("fixed_properties") or {}
            img = bp.get("image") or {}
            rarity = (
                props.get("onepiece_rarity")
                or props.get("pokemon_rarity")
                or props.get("mtg_rarity")
                or props.get("rarity")
            )
            rows.append(
                (
                    game_id,
                    expansion_id,
                    bp_id,
                    bp.get("name"),
                    props.get("collector_number"),
                    rarity,
                    img.get("url"),
                    str(props.get("tcgplayer_id") or "") or None,
                    _cardmarket_ids_for_storage(bp),
                    "",
                    "",
                    "",
                    now,
                )
            )

        conn.executemany(
            """
            INSERT INTO cards(
                game_id, expansion_id, blueprint_id, name, number, rarity,
                image_url, tcgplayer_id, cardmarket_id, cardmarket_url,
                tcgplayer_url, skyfall_url, last_updated
            ) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?)
            ON CONFLICT(game_id, expansion_id, blueprint_id) DO UPDATE SET
                name=excluded.name,
                number=excluded.number,
                rarity=excluded.rarity,
                image_url=excluded.image_url,
                tcgplayer_id=excluded.tcgplayer_id,
                cardmarket_id=excluded.cardmarket_id,
                last_updated=excluded.last_updated
            """,
            rows,
        )
        conn.commit()

    increment_quota(writes=1 + len(blueprints))
    print(
        f"[LocalDB] Archiviati {len(blueprints)} blueprints in "
        f"games/{game_id}/expansions/{expansion_id}/cards/"
    )


def get_synced_expansion_ids(game_id: int) -> list[int]:
    try:
        _ensure_schema()
        conn = _get_conn()
        rows = conn.execute(
            "SELECT expansion_id FROM expansions WHERE game_id=? AND synced=1",
            (game_id,),
        ).fetchall()
        ids = [int(r["expansion_id"]) for r in rows]
        increment_quota(reads=len(ids) if ids else 1)
        return ids
    except Exception as e:
        print(f"[LocalDB] Errore recupero espansioni sincronizzate: {e}")
        return []


def get_server_status() -> bool:
    try:
        data = _read_system_doc("status")
        if data is not None:
            increment_quota(reads=1)
            return bool(data.get("is_running", False))
        _write_system_doc("status", {"is_running": False})
        increment_quota(writes=1)
        return False
    except Exception as e:
        print(f"[LocalDB] Errore lettura stato: {e}")
        return False


def set_server_status(status: bool):
    try:
        cur = _read_system_doc("status") or {}
        cur["is_running"] = bool(status)
        _write_system_doc("status", cur)
        increment_quota(writes=1)
    except Exception as e:
        print(f"[LocalDB] Errore scrittura stato: {e}")


def get_daily_quota() -> dict:
    try:
        data = _read_system_doc("quota") or {}
        increment_quota(reads=1)
        return {"reads": data.get("reads", 0), "writes": data.get("writes", 0)}
    except Exception as e:
        print(f"[LocalDB] Errore lettura quota: {e}")
        return {"reads": 0, "writes": 0}


_quota_buffer = {"reads": 0, "writes": 0}
_quota_lock = threading.RLock()


def increment_quota(reads: int = 0, writes: int = 0, immediate: bool = False):
    global _quota_buffer
    with _quota_lock:
        _quota_buffer["reads"] += reads
        _quota_buffer["writes"] += writes
        if immediate or (_quota_buffer["reads"] + _quota_buffer["writes"] >= 50):
            flush_quota()


def flush_quota():
    global _quota_buffer
    with _quota_lock:
        r = _quota_buffer["reads"]
        w = _quota_buffer["writes"]
        if r == 0 and w == 0:
            return
        try:
            cur = _read_system_doc("quota") or {}
            cur["reads"] = int(cur.get("reads", 0) or 0) + r
            cur["writes"] = int(cur.get("writes", 0) or 0) + w
            cur["last_update"] = _iso_now()
            _write_system_doc("quota", cur)
            _quota_buffer = {"reads": 0, "writes": 0}
        except Exception as e:
            print(f"[LocalDB] Errore flush quota: {e}")


def reset_daily_quota():
    try:
        _write_system_doc(
            "quota",
            {
                "reads": 0,
                "writes": 0,
                "last_reset": _iso_now(),
            },
        )
        global _quota_buffer
        with _quota_lock:
            _quota_buffer = {"reads": 0, "writes": 0}
        print("[LocalDB] Quota giornaliera resettata.")
    except Exception as e:
        print(f"[LocalDB] Errore reset quota: {e}")


def _should_reset_quota(data: dict) -> bool:
    last_reset = _parse_ts(data.get("last_reset"))
    if not last_reset:
        return True
    now_pt = datetime.now(timezone(timedelta(hours=-7)))
    reset_pt = last_reset.astimezone(timezone(timedelta(hours=-7)))
    return now_pt.date() > reset_pt.date()


def get_quota_usage() -> dict:
    try:
        data = _read_system_doc("quota")
        if data:
            if _should_reset_quota(data):
                reset_daily_quota()
                return {"reads": 0, "writes": 0}
            return data
        reset_daily_quota()
        return {"reads": 0, "writes": 0}
    except Exception as e:
        print(f"[LocalDB] Errore lettura quota: {e}")
        return {"reads": 0, "writes": 0}


_DEFAULT_SETTINGS = {
    "cycle_pause_hours": 6,
    "expansion_pause_seconds": 2,
    "quota_write_limit": 18000,
    "quota_read_limit": 48000,
    "is_verbose": True,
    "execution_mode": "continuous",
    "daily_sync_time": "03:00",
    "min_gap_euro": 100,
    "min_gap_pct": 150,
    "use_visibility_filter": True,
    "force_run_trigger": False,
    "only_zero": False,
    "shipping_tier1": 3.60,
    "shipping_tier2": 7.90,
    "shipping_tier3": 16.60,
    "available_languages": ["en", "jp", "zh-CN", "kr", "fr", "it"],
    "global_filters": {
        "languages": ["en", "it", "jp", "fr"],
        "min_price": 1.0,
        "max_price": 9999.0,
        "exclude_graded": True,
    },
}


def get_crawler_settings() -> dict:
    defaults = dict(_DEFAULT_SETTINGS)
    defaults["global_filters"] = dict(_DEFAULT_SETTINGS["global_filters"])
    try:
        data = _read_system_doc("settings")
        increment_quota(reads=1)
        if data:
            settings = dict(data)
            for k, v in defaults.items():
                if k not in settings:
                    settings[k] = v
            return settings
        _write_system_doc("settings", defaults)
        increment_quota(writes=1)
        return defaults
    except Exception as e:
        print(f"[LocalDB] Errore lettura settings: {e}")
        return defaults


def set_crawler_settings(settings: dict):
    try:
        cur = _read_system_doc("settings") or {}
        cur.update(settings)
        _write_system_doc("settings", cur)
        increment_quota(writes=1)
    except Exception as e:
        print(f"[LocalDB] Errore salvataggio settings: {e}")


def update_available_languages(langs: list, game_id: int = None):
    """Persiste lingue disponibili; con game_id le salva anche per-gioco."""
    try:
        cur = _read_system_doc("settings") or {}
        langs_clean = [str(x) for x in (langs or []) if str(x).strip()]
        if game_id is None:
            cur["available_languages"] = langs_clean
        else:
            by_game = cur.get("available_languages_by_game") or {}
            by_game[str(int(game_id))] = langs_clean
            cur["available_languages_by_game"] = by_game
            # Retrocompat: One Piece resta anche sul campo globale
            if int(game_id) == 15:
                cur["available_languages"] = langs_clean
        _write_system_doc("settings", cur)
        increment_quota(writes=1)
    except Exception as e:
        print(f"[LocalDB] Errore aggiornamento lingue: {e}")


def get_available_languages(game_id: int = None) -> list:
    """Lingue salvate in locale (per gioco se disponibile)."""
    try:
        cur = _read_system_doc("settings") or {}
        if game_id is not None:
            by_game = cur.get("available_languages_by_game") or {}
            langs = by_game.get(str(int(game_id)))
            if langs:
                return list(langs)
        return list(cur.get("available_languages") or [])
    except Exception as e:
        print(f"[LocalDB] Errore get_available_languages: {e}")
        return []


def update_available_rarities(rarities: list, game_id: int):
    """Persiste rarità categorie/API per gioco (filtri dinamici)."""
    try:
        cur = _read_system_doc("settings") or {}
        by_game = cur.get("available_rarities_by_game") or {}
        by_game[str(int(game_id))] = [str(x) for x in (rarities or []) if str(x).strip()]
        cur["available_rarities_by_game"] = by_game
        _write_system_doc("settings", cur)
        increment_quota(writes=1)
    except Exception as e:
        print(f"[LocalDB] Errore aggiornamento rarità: {e}")


def get_available_rarities(game_id: int) -> list:
    try:
        cur = _read_system_doc("settings") or {}
        by_game = cur.get("available_rarities_by_game") or {}
        return list(by_game.get(str(int(game_id))) or [])
    except Exception as e:
        print(f"[LocalDB] Errore get_available_rarities: {e}")
        return []


def upsert_expansion_list(game_id: int, expansions: list) -> int:
    """
    Registra metadati espansioni (id/nome) senza marcare synced né scaricare blueprints.
    Usato all'apertura Pokémon: lista completa locale, catalogo carte on-demand.
    """
    if not expansions:
        return 0
    _ensure_schema()
    written = 0
    with _write_lock:
        conn = _get_conn()
        for exp in expansions:
            try:
                exp_id = int(exp.get("id"))
            except (TypeError, ValueError):
                continue
            name = exp.get("name") or str(exp_id)
            conn.execute(
                """
                INSERT INTO expansions(game_id, expansion_id, name, synced, card_count)
                VALUES (?,?,?,?,?)
                ON CONFLICT(game_id, expansion_id) DO UPDATE SET
                    name=COALESCE(excluded.name, expansions.name)
                """,
                (int(game_id), exp_id, name, 0, 0),
            )
            written += 1
        conn.commit()
    if written:
        increment_quota(writes=written)
    return written


def test_upload() -> None:
    sample_card = {
        "name": "Luffy Romance Dawn",
        "price": 50.0,
        "currency": "EUR",
        "set": "Romance Dawn",
        "language": "IT",
        "condition": "NM",
        "timestamp": _iso_now(),
    }
    print("[Test] Caricamento carta di esempio su LocalDB...")
    doc_id = upload_card("cards_prices", sample_card)
    print(f"[Test] ✅ Carta caricata con successo! Document ID: {doc_id}")


def set_expansion_visibility(game_id: int, expansion_id: int, hidden: bool) -> None:
    try:
        _ensure_schema()
        with _write_lock:
            conn = _get_conn()
            # Assicura riga espansione
            conn.execute(
                """
                INSERT INTO expansions(game_id, expansion_id, hidden)
                VALUES (?,?,?)
                ON CONFLICT(game_id, expansion_id) DO UPDATE SET hidden=excluded.hidden
                """,
                (game_id, expansion_id, 1 if hidden else 0),
            )
            conn.commit()
        increment_quota(writes=1)
    except Exception as e:
        print(f"[LocalDB] Errore visibilità: {e}")


def get_active_expansions(game_id: int, only_visible: bool = False) -> list:
    try:
        _ensure_schema()
        conn = _get_conn()
        rows = conn.execute(
            """
            SELECT expansion_id, name, card_count, hidden
            FROM expansions
            WHERE game_id=? AND synced=1
            """,
            (game_id,),
        ).fetchall()
        results = []
        for row in rows:
            hidden = int(row["hidden"] or 0) == 1
            if only_visible and hidden:
                continue
            results.append(
                {
                    "id": int(row["expansion_id"]),
                    "name": row["name"] or str(row["expansion_id"]),
                    "card_count": row["card_count"] or 0,
                    "hidden": hidden,
                }
            )
        increment_quota(reads=len(rows))
        return results
    except Exception as e:
        print(f"[LocalDB] Errore get_active_expansions: {e}")
        return []


def get_hidden_expansion_ids(game_id: int) -> set[int]:
    """ID espansioni marcate hidden nel DB locale."""
    try:
        _ensure_schema()
        conn = _get_conn()
        rows = conn.execute(
            "SELECT expansion_id FROM expansions WHERE game_id=? AND hidden=1",
            (game_id,),
        ).fetchall()
        increment_quota(reads=len(rows) if rows else 1)
        return {int(r["expansion_id"]) for r in rows}
    except Exception as e:
        print(f"[LocalDB] Errore get_hidden_expansion_ids: {e}")
        return set()


def get_cardmarket_ids(blueprint_id: int) -> list[str]:
    """ID CardMarket salvati in locale per un blueprint (lista, può essere vuota)."""
    try:
        _ensure_schema()
        conn = _get_conn()
        row = conn.execute(
            """
            SELECT cardmarket_id FROM cards
            WHERE blueprint_id=? AND cardmarket_id IS NOT NULL AND TRIM(cardmarket_id) != ''
            LIMIT 1
            """,
            (int(blueprint_id),),
        ).fetchone()
        increment_quota(reads=1)
        if not row or not row[0]:
            return []
        return [p.strip() for p in str(row[0]).split(",") if p.strip()]
    except Exception as e:
        print(f"[LocalDB] Errore get_cardmarket_ids({blueprint_id}): {e}")
        return []


def get_local_image_url(blueprint_id: int) -> str:
    """Path/URL immagine salvato in SQLite (spesso relativo con id CT nel path)."""
    try:
        _ensure_schema()
        conn = _get_conn()
        row = conn.execute(
            """
            SELECT image_url FROM cards
            WHERE blueprint_id=? AND image_url IS NOT NULL AND TRIM(image_url) != ''
            LIMIT 1
            """,
            (int(blueprint_id),),
        ).fetchone()
        increment_quota(reads=1)
        return (row[0] if row else "") or ""
    except Exception as e:
        print(f"[LocalDB] Errore get_local_image_url({blueprint_id}): {e}")
        return ""


def get_known_rarities(game_id: int) -> list[str]:
    """Rarità distinte già presenti nel catalogo locale (per filtri dinamici)."""
    try:
        _ensure_schema()
        conn = _get_conn()
        rows = conn.execute(
            """
            SELECT DISTINCT rarity FROM cards
            WHERE game_id=? AND rarity IS NOT NULL AND TRIM(rarity) != ''
            ORDER BY rarity COLLATE NOCASE
            """,
            (game_id,),
        ).fetchall()
        increment_quota(reads=len(rows) if rows else 1)
        return [str(r["rarity"]) for r in rows]
    except Exception as e:
        print(f"[LocalDB] Errore get_known_rarities: {e}")
        return []


def is_alert_new(blueprint_id: int, language: str, p1: float) -> bool:
    try:
        _ensure_schema()
        doc_id = f"{blueprint_id}_{language}"
        conn = _get_conn()
        row = conn.execute(
            "SELECT last_p1 FROM alerts_sent WHERE doc_id=?", (doc_id,)
        ).fetchone()
        increment_quota(reads=1)
        if row is not None and float(row["last_p1"]) == float(p1):
            return False
        with _write_lock:
            conn.execute(
                """
                INSERT INTO alerts_sent(doc_id, last_p1, last_notified)
                VALUES (?,?,?)
                ON CONFLICT(doc_id) DO UPDATE SET
                    last_p1=excluded.last_p1,
                    last_notified=excluded.last_notified
                """,
                (doc_id, p1, _iso_now()),
            )
            conn.commit()
        increment_quota(writes=1)
        return True
    except Exception as e:
        print(f"[LocalDB] Errore is_alert_new: {e}")
        return True


def update_last_run() -> None:
    try:
        cur = _read_system_doc("status") or {}
        cur["last_run"] = _iso_now()
        cur["status"] = "idle"
        _write_system_doc("status", cur)
        increment_quota(writes=1)
    except Exception as e:
        print(f"[LocalDB] Errore update_last_run: {e}")


def update_crawler_activity(message: str, status: str = "running") -> None:
    try:
        cur = _read_system_doc("status") or {}
        cur["current_msg"] = message
        cur["current_status"] = status
        cur["last_update"] = _iso_now()
        _write_system_doc("status", cur)
    except Exception as e:
        print(f"[LocalDB] Errore update_crawler_activity: {e}")


def add_remote_log(message: str, log_type: str = "info") -> None:
    try:
        _ensure_schema()
        with _write_lock:
            conn = _get_conn()
            conn.execute(
                "INSERT INTO remote_logs(msg, type, timestamp) VALUES (?,?,?)",
                (message, log_type, _iso_now()),
            )
            if random.random() < 0.1:
                conn.execute(
                    """
                    DELETE FROM remote_logs
                    WHERE id NOT IN (
                        SELECT id FROM remote_logs ORDER BY id DESC LIMIT 50
                    )
                    """
                )
            conn.commit()
    except Exception as e:
        print(f"[LocalDB] Errore add_remote_log: {e}")


def get_crawler_status() -> dict:
    try:
        data = _read_system_doc("status") or {}
        increment_quota(reads=1)
        # Converti ISO last_run in datetime se presente (UI)
        out = dict(data)
        for key in ("last_run", "last_update", "last_catalog_sync"):
            if key in out and isinstance(out[key], str):
                parsed = _parse_ts(out[key])
                if parsed:
                    out[key] = parsed
        return out
    except Exception as e:
        print(f"[LocalDB] Errore get_crawler_status: {e}")
        return {}


def update_last_catalog_sync() -> None:
    try:
        cur = _read_system_doc("status") or {}
        cur["last_catalog_sync"] = _iso_now()
        _write_system_doc("status", cur)
        increment_quota(writes=1)
    except Exception as e:
        print(f"[LocalDB] Errore update_last_catalog_sync: {e}")


def get_last_catalog_sync():
    try:
        data = _read_system_doc("status") or {}
        increment_quota(reads=1)
        val = data.get("last_catalog_sync")
        if val:
            return _parse_ts(val) or val
        return None
    except Exception as e:
        print(f"[LocalDB] Errore get_last_catalog_sync: {e}")
        return None


def set_force_run(status: bool) -> None:
    try:
        cur = _read_system_doc("settings") or {}
        cur["force_run_trigger"] = status
        _write_system_doc("settings", cur)
        increment_quota(writes=1)
    except Exception as e:
        print(f"[LocalDB] Errore set_force_run: {e}")


def upsert_card_prices(
    game_id: int, exp_id: int, blueprint_id: int, lang: str, price_data: dict
) -> bool:
    try:
        _ensure_schema()
        conn = _get_conn()
        new_p1_cents = int(price_data.get("p1", 0) * 100)
        row = conn.execute(
            """
            SELECT last_price_cents, price_history FROM card_prices
            WHERE game_id=? AND expansion_id=? AND blueprint_id=? AND lang=?
            """,
            (game_id, exp_id, blueprint_id, lang),
        ).fetchone()
        increment_quota(reads=1)

        if row is not None:
            old_cents = row["last_price_cents"]
            if old_cents == new_p1_cents and old_cents != -1:
                return False

        snapshot = {
            "ts": datetime.utcnow().isoformat(),
            "p1": round(price_data.get("p1", 0), 2),
            "p2": round(price_data.get("p2", 0), 2),
            "offers_count": price_data.get("offers_count", 0),
        }
        history = []
        if row is not None and row["price_history"]:
            try:
                history = json.loads(row["price_history"])
            except json.JSONDecodeError:
                history = []
        history.append(snapshot)
        if len(history) > 24:
            history = history[-24:]

        with _write_lock:
            conn.execute(
                """
                INSERT INTO card_prices(
                    game_id, expansion_id, blueprint_id, lang,
                    p1, p2, offers_count, last_price_cents, last_updated, price_history
                ) VALUES (?,?,?,?,?,?,?,?,?,?)
                ON CONFLICT(game_id, expansion_id, blueprint_id, lang) DO UPDATE SET
                    p1=excluded.p1,
                    p2=excluded.p2,
                    offers_count=excluded.offers_count,
                    last_price_cents=excluded.last_price_cents,
                    last_updated=excluded.last_updated,
                    price_history=excluded.price_history
                """,
                (
                    game_id,
                    exp_id,
                    blueprint_id,
                    lang,
                    round(price_data.get("p1", 0), 2),
                    round(price_data.get("p2", 0), 2),
                    price_data.get("offers_count", 0),
                    new_p1_cents,
                    _iso_now(),
                    json.dumps(history),
                ),
            )
            conn.commit()
        increment_quota(writes=1)
        return True
    except Exception as e:
        print(f"[PriceCache] Errore upsert_card_prices({blueprint_id},{lang}): {e}")
        return False


def upsert_card_prices_batch(game_id: int, exp_id: int, price_records: list) -> int:
    written = 0
    try:
        _ensure_schema()
        now = _iso_now()
        rows = []
        for rec in price_records:
            bp_id = int(rec["blueprint_id"])
            lang = rec["lang"]
            rows.append(
                (
                    game_id,
                    exp_id,
                    bp_id,
                    lang,
                    round(rec.get("p1", 0), 2),
                    round(rec.get("p2", 0), 2),
                    rec.get("offers_count", 0),
                    int(rec.get("p1", 0) * 100),
                    now,
                    None,
                )
            )
            written += 1

        with _write_lock:
            conn = _get_conn()
            conn.executemany(
                """
                INSERT INTO card_prices(
                    game_id, expansion_id, blueprint_id, lang,
                    p1, p2, offers_count, last_price_cents, last_updated, price_history
                ) VALUES (?,?,?,?,?,?,?,?,?,?)
                ON CONFLICT(game_id, expansion_id, blueprint_id, lang) DO UPDATE SET
                    p1=excluded.p1,
                    p2=excluded.p2,
                    offers_count=excluded.offers_count,
                    last_price_cents=excluded.last_price_cents,
                    last_updated=excluded.last_updated
                """,
                rows,
            )
            conn.commit()
        increment_quota(writes=written)
        return written
    except Exception as e:
        print(f"[PriceCache] Errore upsert_card_prices_batch: {e}")
        return written


def get_card_latest_prices(game_id: int, exp_id: int, blueprint_id: int) -> dict:
    try:
        _ensure_schema()
        conn = _get_conn()
        rows = conn.execute(
            """
            SELECT lang, p1, p2, offers_count, last_price_cents, last_updated,
                   blueprint_id, expansion_id, game_id, price_history
            FROM card_prices
            WHERE game_id=? AND expansion_id=? AND blueprint_id=?
            """,
            (game_id, exp_id, blueprint_id),
        ).fetchall()
        increment_quota(reads=len(rows) if rows else 1)
        result = {}
        for row in rows:
            d = dict(row)
            lang = d.pop("lang")
            if d.get("price_history"):
                try:
                    d["price_history"] = json.loads(d["price_history"])
                except json.JSONDecodeError:
                    pass
            result[lang] = d
        return result
    except Exception as e:
        print(f"[PriceCache] Errore get_card_latest_prices({blueprint_id}): {e}")
        return {}


if __name__ == "__main__":
    test_upload()

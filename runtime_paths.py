"""
Percorsi runtime per avvio da sorgente e da eseguibile PyInstaller (onedir).

- Cartella app = directory dell'exe (frozen) oppure root del progetto (sorgente).
- .env, data/, config.json e JSON espansioni vanno accanto all'exe / nella root.
"""

from __future__ import annotations

import os
import sys


def get_app_dir() -> str:
    """Directory utente dell'app (accanto all'exe oppure root progetto)."""
    if getattr(sys, "frozen", False):
        return os.path.dirname(os.path.abspath(sys.executable))
    return os.path.dirname(os.path.abspath(__file__))


def get_bundle_dir() -> str:
    """Directory risorse impacchettate (_MEIPASS) oppure root progetto."""
    if getattr(sys, "frozen", False) and hasattr(sys, "_MEIPASS"):
        return sys._MEIPASS  # type: ignore[attr-defined]
    return get_app_dir()


def ensure_app_workdir() -> str:
    """Imposta la cwd sulla cartella app così i path relativi (.env, config.json) funzionano."""
    app_dir = get_app_dir()
    try:
        os.chdir(app_dir)
    except OSError:
        pass
    return app_dir


def env_file_path() -> str:
    return os.path.join(get_app_dir(), ".env")


def data_dir() -> str:
    """Cartella dati locali USB-portabile (SQLite, ecc.)."""
    return os.path.join(get_app_dir(), "data")


def ensure_data_dir() -> str:
    path = data_dir()
    os.makedirs(path, exist_ok=True)
    return path


def sqlite_db_path() -> str:
    return os.path.join(data_dir(), "cardtrader.db")

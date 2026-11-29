# -*- mode: python ; coding: utf-8 -*-
"""
PyInstaller onedir spec per Master Dashboard (Tk).

Eseguire su Windows (non produce .exe Windows da Linux):
  build_windows.bat
oppure:
  pyinstaller --noconfirm CardTrader_Sniper.spec

Output: dist\\CardTrader_Sniper\\CardTrader_Sniper.exe
Accanto all'exe l'utente mette .env; i dati vanno in data\\cardtrader.db.
"""

from PyInstaller.utils.hooks import collect_all

block_cipher = None

datas = []
binaries = []
hiddenimports = [
    "runtime_paths",
    "db_manager",
    "engine_async",
    "catalog_sync",
    "PIL",
    "PIL._tkinter_finder",
    "dotenv",
    "httpx",
    "certifi",
    "sqlite3",
]

for pkg in (
    "httpx",
    "certifi",
    "httpcore",
    "anyio",
):
    try:
        pkg_datas, pkg_binaries, pkg_hidden = collect_all(pkg)
        datas += pkg_datas
        binaries += pkg_binaries
        hiddenimports += pkg_hidden
    except Exception:
        pass

# JSON espansioni di seed (copiato anche da build_windows.bat nella cartella dist)
datas += [("expansions_op.json", ".")]
# Loghi schermata gioco (GameLauncher)
datas += [("assets", "assets")]

a = Analysis(
    ["master_dashboard.py"],
    pathex=[],
    binaries=binaries,
    datas=datas,
    hiddenimports=hiddenimports,
    hookspath=[],
    hooksconfig={},
    runtime_hooks=[],
    excludes=[
        "telegram",
        "telebot",
        "firebase_admin",
        "google.cloud.firestore",
        "google.cloud.storage",
        "grpc",
        "matplotlib",
        "numpy",
        "pandas",
        "scipy",
        "IPython",
        "jupyter",
    ],
    win_no_prefer_redirects=False,
    win_private_assemblies=False,
    cipher=block_cipher,
    noarchive=False,
)

pyz = PYZ(a.pure, a.zipped_data, cipher=block_cipher)

exe = EXE(
    pyz,
    a.scripts,
    [],
    exclude_binaries=True,
    name="CardTrader_Sniper",
    debug=False,
    bootloader_ignore_signals=False,
    strip=False,
    upx=True,
    console=False,  # GUI Tk: niente console nera
    disable_windowed_traceback=False,
    argv_emulation=False,
    target_arch=None,
    codesign_identity=None,
    entitlements_file=None,
)

coll = COLLECT(
    exe,
    a.binaries,
    a.zipfiles,
    a.datas,
    strip=False,
    upx=True,
    upx_exclude=[],
    name="CardTrader_Sniper",
)

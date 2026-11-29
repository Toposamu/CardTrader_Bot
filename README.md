# CardTrader Sniper

App desktop (Windows) per cercare offerte anomale su CardTrader (One Piece TCG). **Solo avvio manuale** — nessun servizio, task pianificato o bot in background.

## Requisiti

- File **`.env`** (vedi `.env.example`) con almeno:
  - `CARDTRADER_API_KEY` — obbligatorio
- **Firebase / Firestore** — obbligatorio all’import di `db_manager.py`. Una di:
  - file `credentials/firebase_key.json` (accanto all’exe / nella root progetto), oppure
  - variabile `FIREBASE_KEY_PATH`, oppure
  - variabile `FIREBASE_CREDENTIALS_JSON`

Opzionale: `config.json` (creato dalle UI) per preferenze locali di ricerca.

**Non committare** `.env` né `credentials/` (già in `.gitignore`).

## Avvio con EXE (consigliato, cartella portatile)

1. Su un PC Windows, builda con `build_windows.bat` (dettagli in [`docs/BUILD_WINDOWS.md`](docs/BUILD_WINDOWS.md)).
2. Copia l’intera cartella `dist\CardTrader_Sniper\`.
3. Configura `.env` e `credentials\firebase_key.json` **nella stessa cartella dell’exe**.
4. Doppio clic su **`CardTrader_Sniper.exe`**.

> L’ambiente CI Linux di questo repo **non** produce l’artefatto `.exe`: la build va fatta su Windows.

## Avvio con run.bat (fallback, richiede Python)

1. Copia l’intera cartella del progetto.
2. Crea/configura `.env` e le credenziali Firebase.
3. Serve **Python 3.12+** nel PATH.
4. Doppio clic su **`run.bat`**.

Lo script crea `.venv`, installa `requirements.txt` e avvia **`master_dashboard.py`**.

## Altri entrypoint (opzionali, da sorgente)

```bat
.venv\Scripts\python.exe admin_console.py
.venv\Scripts\python.exe test_console.py
.venv\Scripts\python.exe crawler_service.py --once
```

## Note

- Telegram è stato rimosso: i deal restano nei log / nella UI.
- Nessun cron automatico: se esiste un workflow GitHub Actions, è solo **manuale** (`workflow_dispatch`).
- Packaging: PyInstaller **onedir** (cartella con exe + `_internal`), non onefile — più affidabile con Firebase/certificati.

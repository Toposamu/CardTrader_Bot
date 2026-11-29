# CardTrader Sniper

App desktop (Windows) per cercare offerte anomale su CardTrader (One Piece TCG). **Solo avvio manuale** — nessun servizio, task pianificato o bot in background.

## Requisiti

- **Python 3.12+** installato e nel PATH
- File **`.env`** (o variabili d’ambiente) con almeno:
  - `CARDTRADER_API_KEY` — obbligatorio (usato da `engine_async.py`)
- **Firebase / Firestore** — obbligatorio: all’import di `db_manager.py` l’app inizializza subito Firebase. Serve una di queste opzioni:
  - file `credentials/firebase_key.json`, oppure
  - variabile `FIREBASE_KEY_PATH` (percorso al JSON), oppure
  - variabile `FIREBASE_CREDENTIALS_JSON` (contenuto JSON della service account)

Opzionale: `config.json` (creato dalle UI) per preferenze locali di ricerca.

## Avvio rapido (Windows)

1. Copia l’intera cartella del progetto dove preferisci.
2. Crea/configura `.env` e le credenziali Firebase come sopra.
3. Fai **doppio clic su `run.bat`**.

Lo script:

1. verifica che Python sia disponibile (altrimenti messaggio chiaro);
2. crea `.venv` se manca;
3. esegue `pip install -r requirements.txt`;
4. avvia **`master_dashboard.py`** (UI principale: catalogo, ricerca, controllo crawler).

## Altri entrypoint (opzionali)

```bat
.venv\Scripts\python.exe admin_console.py
.venv\Scripts\python.exe test_console.py
.venv\Scripts\python.exe crawler_service.py --once
```

## Note

- Telegram è stato rimosso: i deal restano nei log / nella UI.
- Nessun cron automatico: se esiste un workflow GitHub Actions, è solo **manuale** (`workflow_dispatch`).

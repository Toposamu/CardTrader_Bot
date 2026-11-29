# Build Windows portatile (EXE)

Questo repository **non** produce l’artefatto `.exe` in CI Linux: PyInstaller deve girare su **Windows** (o cross-compile dedicato, non configurato qui). Gli script e lo spec sono riproducibili in locale.

## Requisiti build

- Windows 10/11
- Python 3.12+ nel PATH
- Connessione per `pip install`

## Build (consigliata)

Doppio clic / da prompt nella root del repo:

```bat
build_windows.bat
```

Lo script:

1. crea `.venv` se manca
2. installa `requirements.txt` + `pyinstaller`
3. esegue `CardTrader_Sniper.spec` in modalità **onedir**
4. copia `expansions_op.json`, `.env.example` e crea `credentials\` vuota in `dist\CardTrader_Sniper\`

Output:

```text
dist\CardTrader_Sniper\
  CardTrader_Sniper.exe   ← doppio clic
  _internal\              ← dipendenze PyInstaller (non separare)
  .env.example
  expansions_op.json
  credentials\            ← metti qui firebase_key.json
```

## Uso della cartella dist

1. Copia l’intera cartella `CardTrader_Sniper` dove vuoi (USB, Desktop, …).
2. Crea `.env` (da `.env.example`) con `CARDTRADER_API_KEY`.
3. Metti la service account in `credentials\firebase_key.json` (oppure usa `FIREBASE_KEY_PATH` / `FIREBASE_CREDENTIALS_JSON` nel `.env`).
4. Doppio clic su `CardTrader_Sniper.exe`.

L’exe carica `.env` e le credenziali **dalla cartella accanto all’exe**, non da percorsi hardcoded nel PC di build.

## Fallback senza EXE

Se non hai ancora buildato l’exe, usa `run.bat` nella root del progetto (richiede Python installato): crea `.venv`, installa dipendenze e avvia `master_dashboard.py`.

## Perché onedir (non onefile)

Modalità **one-folder** (`COLLECT`): più affidabile con Firebase, certificati SSL (`certifi`) e gRPC rispetto al single-file estratto in temp.

## CI

Nessun job GitHub Actions genera oggi l’artefatto Windows. Per automatizzare servirebbe un runner `windows-latest` + upload artifact; fuori scope finché non richiesto.

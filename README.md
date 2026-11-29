# CardTrader Sniper

App desktop (Windows) per cercare offerte anomale su CardTrader (**One Piece TCG** e **Pokémon**). **Solo avvio manuale** — nessun servizio, task pianificato o bot in background.

## Requisiti

- File **`.env`** (vedi `.env.example`) con almeno:
  - `CARDTRADER_API_KEY` — obbligatorio

I dati (catalogo, prezzi, impostazioni, stato, visibilità espansioni) sono **solo locali** in `data/cardtrader.db` (SQLite), nella cartella dell’app — USB-portabile, **niente Firebase/Firestore**.

Opzionale: `config.json` (creato dalle UI) per preferenze locali di ricerca.

**Non committare** `.env` (già in `.gitignore`).

## Avvio con EXE (consigliato, cartella portatile)

1. Su un PC Windows, builda con `build_windows.bat` (dettagli in [`docs/BUILD_WINDOWS.md`](docs/BUILD_WINDOWS.md)).
2. Copia l’intera cartella `dist\CardTrader_Sniper\`.
3. Configura `.env` **nella stessa cartella dell’exe**.
4. Doppio clic su **`CardTrader_Sniper.exe`**.

> L’ambiente CI Linux di questo repo **non** produce l’artefatto `.exe`: la build va fatta su Windows.

## Avvio con run.bat (fallback, richiede Python)

1. Copia l’intera cartella del progetto.
2. Crea/configura `.env` con `CARDTRADER_API_KEY`.
3. Serve **Python 3.12+** nel PATH.
4. Doppio clic su **`run.bat`**.

Lo script crea `.venv`, installa `requirements.txt` e avvia **`master_dashboard.py`** (UI unica: click sul logo gioco → Catalogo / Ricerca).

Al lancio clicca il logo (**One Piece TCG** o **Pokémon** attivi; Magic resta stub). `admin_console.py` / `test_console.py` sono alias deprecati verso la stessa UI.

Flusso: apri l’app → **Catalogo** (lista espansioni + filtri) → **Ricerca** con filtri → risultati live. «Vedi su MKM» apre CardMarket con l’ID locale (click utente). Niente crawler né scrape MKM.

**Pokémon (game_id=5):** all’apertura aggiorna solo lista espansioni e lingue/rarità; i blueprints del set si scaricano quando avvii una ricerca su quell’espansione. Il motore non mescola prezzi reverse e non-reverse.

## Note

- Telegram è stato rimosso: i deal restano nei log / nella UI.
- Nessuna automazione remota / GitHub Actions crawler.
- Packaging: PyInstaller **onedir** (cartella con exe + `_internal`).
- Rate limit CardTrader client invariati (~190/10s + semaphore + gestione 429).

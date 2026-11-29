@echo off
setlocal EnableExtensions
cd /d "%~dp0"

echo ========================================
echo  CardTrader Sniper - Avvio portatile
echo ========================================
echo.

where py >nul 2>&1
if %ERRORLEVEL%==0 (
    set "PY_CMD=py -3"
) else (
    where python >nul 2>&1
    if %ERRORLEVEL%==0 (
        set "PY_CMD=python"
    ) else (
        echo [ERRORE] Python non trovato.
        echo Installa Python 3.12 o superiore da https://www.python.org/downloads/
        echo Durante l'installazione spunta "Add python.exe to PATH".
        echo.
        pause
        exit /b 1
    )
)

echo Uso: %PY_CMD%
%PY_CMD% --version
if errorlevel 1 (
    echo [ERRORE] Impossibile eseguire Python.
    pause
    exit /b 1
)

if not exist ".venv\Scripts\python.exe" (
    echo.
    echo Creazione ambiente virtuale .venv ...
    %PY_CMD% -m venv .venv
    if errorlevel 1 (
        echo [ERRORE] Creazione .venv fallita.
        pause
        exit /b 1
    )
)

set "VENV_PY=%~dp0.venv\Scripts\python.exe"

echo.
echo Installazione dipendenze (requirements.txt) ...
"%VENV_PY%" -m pip install --upgrade pip
if errorlevel 1 (
    echo [ERRORE] Aggiornamento pip fallito.
    pause
    exit /b 1
)
"%VENV_PY%" -m pip install -r requirements.txt
if errorlevel 1 (
    echo [ERRORE] Installazione dipendenze fallita.
    pause
    exit /b 1
)

echo.
echo Avvio UI unica (master_dashboard.py) ...
echo Prima schermata: scelta gioco (One Piece attivo; Pokemon/Magic predisposti).
echo Poi: filtri in Ricerca e ricerca manuale (niente crawler in background).
echo.
"%VENV_PY%" master_dashboard.py
set "EXIT_CODE=%ERRORLEVEL%"

if not "%EXIT_CODE%"=="0" (
    echo.
    echo [ERRORE] L'applicazione e' terminata con codice %EXIT_CODE%.
    echo Controlla .env ^(CARDTRADER_API_KEY^). I dati locali sono in data\.
    pause
)


endlocal & exit /b %EXIT_CODE%

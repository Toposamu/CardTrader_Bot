@echo off
setlocal EnableExtensions EnableDelayedExpansion
cd /d "%~dp0"

echo ========================================
echo  CardTrader Sniper - Avvio portatile
echo ========================================
echo.

set "PY_CMD="

REM Preferisci 3.12 / 3.11 (stabili). Evita py -3 se punta a un runtime rotto/non installato.
where py >nul 2>&1
if %ERRORLEVEL%==0 (
    py -3.12 -c "import sys" >nul 2>&1
    if not errorlevel 1 (
        set "PY_CMD=py -3.12"
        goto :py_found
    )
    py -3.11 -c "import sys" >nul 2>&1
    if not errorlevel 1 (
        set "PY_CMD=py -3.11"
        goto :py_found
    )
    py -3 -c "import sys" >nul 2>&1
    if not errorlevel 1 (
        set "PY_CMD=py -3"
        goto :py_found
    )
)

where python >nul 2>&1
if %ERRORLEVEL%==0 (
    python -c "import sys" >nul 2>&1
    if not errorlevel 1 (
        set "PY_CMD=python"
        goto :py_found
    )
)

echo [ERRORE] Python non trovato o non eseguibile.
echo Installa Python 3.12 o 3.11 da https://www.python.org/downloads/
echo Durante l'installazione spunta "Add python.exe to PATH".
echo.
pause
exit /b 1

:py_found
echo Uso: %PY_CMD%
%PY_CMD% --version
if errorlevel 1 (
    echo [ERRORE] Impossibile eseguire Python.
    pause
    exit /b 1
)

set "VENV_PY=%~dp0.venv\Scripts\python.exe"
set "NEED_VENV=0"

if not exist "%VENV_PY%" (
    set "NEED_VENV=1"
) else (
    REM Ricrea se il .venv non corrisponde al Python scelto
    for /f "delims=" %%V in ('call "%VENV_PY%" -c "import sys; print(str(sys.version_info[0])+chr(46)+str(sys.version_info[1]))" 2^>nul') do set "VENV_VER=%%V"
    for /f "delims=" %%H in ('%PY_CMD% -c "import sys; print(str(sys.version_info[0])+chr(46)+str(sys.version_info[1]))" 2^>nul') do set "HOST_VER=%%H"
    if not defined VENV_VER set "NEED_VENV=1"
    if not defined HOST_VER set "NEED_VENV=1"
    if defined VENV_VER if defined HOST_VER if /I not "!VENV_VER!"=="!HOST_VER!" (
        echo .venv Python !VENV_VER! != host !HOST_VER! — ricreo.
        set "NEED_VENV=1"
    )

    REM Ricrea se pip e' rotto
    if "!NEED_VENV!"=="0" (
        "%VENV_PY%" -m pip --version >nul 2>&1
        if errorlevel 1 (
            echo pip del .venv non funziona — ricreo.
            set "NEED_VENV=1"
        )
    )

    REM SEMPRE: se PIL non importa ^(mismatch Core/package^) → nuke .venv
    if "!NEED_VENV!"=="0" (
        "%VENV_PY%" -c "from PIL import Image" >nul 2>&1
        if errorlevel 1 (
            echo Pillow nel .venv non importa ^(mismatch Core/package^) — elimino e ricreo .venv.
            set "NEED_VENV=1"
        )
    )
)

if "!NEED_VENV!"=="1" (
    echo.
    echo Ricreo ambiente virtuale .venv ...
    if exist ".venv" (
        rmdir /s /q ".venv" 2>nul
        if exist ".venv" (
            echo [ERRORE] Impossibile eliminare .venv. Chiudi Python/l'app e riprova.
            pause
            exit /b 1
        )
    )
    %PY_CMD% -m venv .venv
    if errorlevel 1 (
        echo [ERRORE] Creazione .venv fallita.
        pause
        exit /b 1
    )

    echo Bootstrap pip con ensurepip ^(niente pip install --upgrade pip^) ...
    "%VENV_PY%" -m ensurepip --upgrade >nul 2>&1
    if errorlevel 1 (
        echo [AVVISO] ensurepip non riuscito, provo get-pip.py ...
        "%VENV_PY%" -c "import urllib.request; urllib.request.urlretrieve('https://bootstrap.pypa.io/get-pip.py', '_get_pip.py')"
        if errorlevel 1 (
            echo [ERRORE] Download get-pip.py fallito.
            pause
            exit /b 1
        )
        "%VENV_PY%" _get_pip.py
        del /q _get_pip.py 2>nul
        if errorlevel 1 (
            echo [ERRORE] Installazione pip fallita.
            pause
            exit /b 1
        )
    )
)

echo.
echo Installazione dipendenze (requirements.txt) ...
"%VENV_PY%" -m pip install -r requirements.txt
if errorlevel 1 (
    echo [ERRORE] Installazione dipendenze fallita.
    echo Se pip e' ancora rotto, cancella la cartella .venv e rilancia run.bat.
    pause
    exit /b 1
)

REM Sempre: force-reinstall SOLO Pillow==13.0.0 (evita Core 13 + package 12)
echo.
echo Force-reinstall Pillow==13.0.0 ...
"%VENV_PY%" -m pip uninstall -y Pillow pillow 2>nul
if exist ".venv\Lib\site-packages\PIL" rmdir /s /q ".venv\Lib\site-packages\PIL" 2>nul
for /d %%D in (".venv\Lib\site-packages\pillow-*.dist-info") do rmdir /s /q "%%D" 2>nul
for /d %%D in (".venv\Lib\site-packages\Pillow-*.dist-info") do rmdir /s /q "%%D" 2>nul
"%VENV_PY%" -m pip install --force-reinstall --no-cache-dir "Pillow==13.0.0"
if errorlevel 1 (
    echo [ERRORE] Reinstall Pillow fallita.
    pause
    exit /b 1
)

REM Pre-launch: se PIL ancora fallisce → nuke completo e riprova una volta
"%VENV_PY%" -c "from PIL import Image; assert Image.__version__=='13.0.0'" >nul 2>&1
if errorlevel 1 (
    echo.
    echo [AVVISO] Pillow ancora rotto prima del launch — nuke .venv e rebuild completo ...
    rmdir /s /q ".venv" 2>nul
    if exist ".venv" (
        echo [ERRORE] Impossibile eliminare .venv. Chiudi Python/l'app e riprova.
        pause
        exit /b 1
    )
    %PY_CMD% -m venv .venv
    if errorlevel 1 (
        echo [ERRORE] Creazione .venv fallita.
        pause
        exit /b 1
    )
    "%VENV_PY%" -m ensurepip --upgrade >nul 2>&1
    "%VENV_PY%" -m pip install -r requirements.txt
    if errorlevel 1 (
        echo [ERRORE] Reinstall dipendenze fallita.
        pause
        exit /b 1
    )
    "%VENV_PY%" -m pip uninstall -y Pillow pillow 2>nul
    if exist ".venv\Lib\site-packages\PIL" rmdir /s /q ".venv\Lib\site-packages\PIL" 2>nul
    for /d %%D in (".venv\Lib\site-packages\pillow-*.dist-info") do rmdir /s /q "%%D" 2>nul
    for /d %%D in (".venv\Lib\site-packages\Pillow-*.dist-info") do rmdir /s /q "%%D" 2>nul
    "%VENV_PY%" -m pip install --force-reinstall --no-cache-dir "Pillow==13.0.0"
    if errorlevel 1 (
        echo [ERRORE] Reinstall Pillow fallita.
        pause
        exit /b 1
    )
    "%VENV_PY%" -c "from PIL import Image; assert Image.__version__=='13.0.0'; print('Pillow OK', Image.__version__)"
    if errorlevel 1 (
        echo [ERRORE] Pillow ancora rotto dopo rebuild. Controlla Python e riprova.
        pause
        exit /b 1
    )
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
    echo Se vedi errore Pillow Core/package, cancella .venv e rilancia run.bat.
    pause
)

endlocal & exit /b %EXIT_CODE%

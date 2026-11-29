@echo off
setlocal EnableExtensions
cd /d "%~dp0"

echo ========================================
echo  CardTrader Sniper - Build Windows EXE
echo  (PyInstaller onedir)
echo ========================================
echo.
echo NOTA: questo script va eseguito su Windows con Python 3.12+.
echo Su Linux/macOS non produce un .exe Windows utilizzabile.
echo.

where py >nul 2>&1
if %ERRORLEVEL%==0 (
    set "PY_CMD=py -3"
) else (
    where python >nul 2>&1
    if %ERRORLEVEL%==0 (
        set "PY_CMD=python"
    ) else (
        echo [ERRORE] Python non trovato. Installa Python 3.12+ e riprova.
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
set "VENV_PIP=%~dp0.venv\Scripts\pip.exe"

echo.
echo Installazione dipendenze runtime + PyInstaller ...
"%VENV_PY%" -m pip install --upgrade pip
if errorlevel 1 goto :fail
"%VENV_PIP%" install -r requirements.txt
if errorlevel 1 goto :fail
"%VENV_PIP%" install "pyinstaller>=6.0"
if errorlevel 1 goto :fail

echo.
echo Avvio PyInstaller (spec onedir) ...
"%VENV_PY%" -m PyInstaller --noconfirm --clean CardTrader_Sniper.spec
if errorlevel 1 goto :fail

set "DIST_DIR=%~dp0dist\CardTrader_Sniper"
if not exist "%DIST_DIR%\CardTrader_Sniper.exe" (
    echo [ERRORE] EXE non trovato in %DIST_DIR%
    goto :fail
)

echo.
echo Copia file di supporto nella cartella dist ...
if exist "expansions_op.json" copy /Y "expansions_op.json" "%DIST_DIR%\expansions_op.json" >nul
if exist ".env.example" copy /Y ".env.example" "%DIST_DIR%\.env.example" >nul
if not exist "%DIST_DIR%\credentials" mkdir "%DIST_DIR%\credentials"

echo.
echo ========================================
echo  Build completata
echo ========================================
echo.
echo Cartella portatile:
echo   %DIST_DIR%
echo.
echo Prima dell'uso:
echo   1. Copia .env.example come .env e compila CARDTRADER_API_KEY
echo   2. Metti firebase_key.json in credentials\
echo   3. Doppio clic su CardTrader_Sniper.exe
echo.
echo Fallback senza EXE: run.bat (richiede Python installato).
echo.
pause
endlocal & exit /b 0

:fail
echo.
echo [ERRORE] Build fallita.
pause
endlocal & exit /b 1

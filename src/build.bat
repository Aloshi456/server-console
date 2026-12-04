@echo off
rem ======================================================================
rem  Server Console - one-time build of dist\ServerConsole\ServerConsole.exe
rem  Works only inside this folder. Does not need admin rights,
rem  does not touch the registry or install anything system-wide.
rem ======================================================================
setlocal
cd /d "%~dp0"
title Server Console - build
echo ============================================================
echo  Building ServerConsole.exe  (takes about 2 minutes)
echo ============================================================

rem ---- Step 0: find Python (the included "python" folder first) ----------
set "PY="
if exist "python\python.exe" set "PY=python\python.exe"
if not defined PY py -3 -c "import sys; sys.exit(0 if sys.version_info >= (3,10) else 1)" >nul 2>nul && set "PY=py -3"
if not defined PY python -c "import sys; sys.exit(0 if sys.version_info >= (3,10) else 1)" >nul 2>nul && set "PY=python"
if not defined PY (
    echo ERROR: no Python 3.10+ found. Keep the "python" folder from the zip next to this file.
    goto :fail
)
echo [0/4] Using Python: %PY%

rem ---- Step 1: private environment --------------------------------------
if not exist ".venv\Scripts\python.exe" (
    echo [1/4] Creating .venv ...
    %PY% -m venv .venv || (echo ERROR creating .venv. & goto :fail)
) else (
    echo [1/4] .venv already exists.
)
set "VPY=.venv\Scripts\python.exe"

rem ---- Step 2: packages (offline wheels first, internet as fallback) -----
echo [2/4] Installing flask, paramiko, pyinstaller ...
%VPY% -m pip install --disable-pip-version-check --no-index --find-links wheels -r requirements.txt
if errorlevel 1 (
    echo Offline install failed - trying the internet ^(pypi.org^) ...
    %VPY% -m pip install --disable-pip-version-check -r requirements.txt || (
        echo ERROR: could not install packages. If you see SSL or proxy errors, the company
        echo firewall blocks pypi.org. Use run.bat instead - it needs no build.
        goto :fail
    )
)

rem ---- keep settings/history from a previous build -----------------------
if exist "_keep" rmdir /s /q "_keep"
mkdir "_keep"
for %%F in (config.json audit.log history.db known_hosts) do (
    if exist "dist\ServerConsole\%%F" copy /y "dist\ServerConsole\%%F" "_keep\%%F" >nul
)

rem ---- Step 3: build -----------------------------------------------------
echo [3/4] Building the exe with PyInstaller ...
%VPY% -m PyInstaller --noconfirm --clean --onedir --console --name ServerConsole server_console.py
if errorlevel 1 (
    echo ERROR: PyInstaller failed. "Access is denied" or a vanishing file usually means
    echo antivirus / AppLocker blocked it. Ask IT for an exception, or use run.bat.
    goto :fail
)

rem ---- Step 4: copy config + readme next to the exe ----------------------
echo [4/4] Copying config.json and README.txt ...
copy /y config.json "dist\ServerConsole\config.json" >nul
copy /y README.txt "dist\ServerConsole\README.txt" >nul
for %%F in (config.json audit.log history.db known_hosts) do (
    if exist "_keep\%%F" copy /y "_keep\%%F" "dist\ServerConsole\%%F" >nul
)
rmdir /s /q "_keep"

echo.
echo ============================================================
echo  DONE.  dist\ServerConsole\ServerConsole.exe
echo  Copy the whole dist\ServerConsole folder to any Windows PC.
echo ============================================================
start "" explorer "dist\ServerConsole"
pause
exit /b 0

:fail
echo.
echo Build stopped. Scroll up for the first error message.
pause
exit /b 1

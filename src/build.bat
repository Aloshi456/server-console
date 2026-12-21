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
rem  PyInstaller empties dist\ServerConsole, so these files wait in _keep meanwhile. When _keep is
rem  already there, the last build did not finish and _keep may hold the ONLY copy: nothing in it
rem  is overwritten or deleted. If dist has a different version, both are kept: the one in dist
rem  stays in use, the one from _keep gets _kept_<date> in its name.
set "APP=dist\ServerConsole"
set "STAMP=old"
for /f %%T in ('%VPY% -c "import time; print(time.strftime('%%Y-%%m-%%d_%%H%%M%%S'))"') do set "STAMP=%%T"
if not exist "_keep\" mkdir "_keep"
if not exist "_keep\" (echo ERROR: could not create the _keep folder. & goto :fail)
dir /b /a-d "_keep" 2>nul | findstr "^" >nul && echo The last build did not finish. Its saved settings and history in _keep will be put back.
for %%F in (config.json audit.log known_hosts history.db) do (call :save "%%F" || goto :fail)
for %%F in ("%APP%\*_kept_*.json" "%APP%\*_kept_*.log" "%APP%\*_kept_*.db" "%APP%\known_hosts_kept_*") do (call :save "%%~nxF" || goto :fail)
del /q "_keep\*.part" >nul 2>nul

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
copy /y README.txt "%APP%\README.txt" >nul || (echo ERROR: could not copy README.txt to %APP%. & goto :fail)
if not exist "_keep\config.json" (
    copy /y config.json "%APP%\config.json" >nul || (echo ERROR: could not copy config.json to %APP%. & goto :fail)
)
rem  history.db-wal and -shm go first: a history.db without them looks complete but is not.
for /f "delims=" %%F in ('dir /b /a-d "_keep\*-wal" "_keep\*-shm" 2^>nul') do (call :restore "%%F" || goto :fail)
for /f "delims=" %%F in ('dir /b /a-d "_keep" 2^>nul') do (call :restore "%%F" || goto :fail)
rem  Every file is back and compared: only now is _keep not needed any more.
for /f "delims=" %%F in ('dir /b /a-d "_keep" 2^>nul') do del /f /q "_keep\%%F"
rmdir "_keep"
if exist "_keep\" echo NOTE: your files were put back, but the _keep folder could not be removed.
if exist "%APP%\*_kept_*" (
    echo.
    echo NOTE: there were two different versions of these files, so both were kept. The app uses
    echo the ones without _kept_ in the name. Check these, and delete them if you do not need them:
    dir /b "%APP%\*_kept_*"
)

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
dir /b /a-d "_keep" 2>nul | findstr "^" >nul && (
    echo Your settings and history are safe in the _keep folder. Do not delete it: fix the problem
    echo and run build.bat again, it puts them back.
)
pause
exit /b 1

rem ---- helpers: they return 1 when a file could not be copied -------------
:save
rem  dist -> _keep. A database is history.db plus history.db-wal and -shm: they belong together.
set "DIFF="
if exist "%APP%\%~1" for %%S in ("" "-wal") do (
    if exist "_keep\%~1%%~S" (fc /b "%APP%\%~1%%~S" "_keep\%~1%%~S" >nul 2>nul || set "DIFF=1")
)
if defined DIFF (call :set_aside "%~1" || exit /b 1)
for %%S in ("-wal" "-shm" "") do (
    if exist "%APP%\%~1%%~S" if not exist "_keep\%~1%%~S" (call :copy_checked "%APP%\%~1%%~S" "_keep\%~1%%~S" || exit /b 1)
)
exit /b 0

:set_aside
rem  give the version in _keep a name that is not used yet
set "TRY=0"
set "NEW=%~n1_kept_%STAMP%"
:set_aside_next
if not exist "_keep\%NEW%%~x1" if not exist "%APP%\%NEW%%~x1" goto :set_aside_ok
set /a TRY+=1
set "NEW=%~n1_kept_%STAMP%_%TRY%"
goto :set_aside_next
:set_aside_ok
for %%S in ("-wal" "-shm" "") do (
    if exist "_keep\%~1%%~S" (ren "_keep\%~1%%~S" "%NEW%%~x1%%~S" || (echo ERROR: could not rename _keep\%~1%%~S. & exit /b 1))
)
exit /b 0

:restore
rem  _keep -> dist
if not exist "%APP%\%~1" (call :copy_checked "_keep\%~1" "%APP%\%~1" || exit /b 1)
fc /b "_keep\%~1" "%APP%\%~1" >nul 2>nul && exit /b 0
echo ERROR: %APP%\%~1 is already there and is not the same as _keep\%~1.
exit /b 1

:copy_checked
rem  under a temporary name first, so a half-written copy never looks like the real file
copy /b /y "%~1" "%~2.part" >nul && fc /b "%~1" "%~2.part" >nul && move /y "%~2.part" "%~2" >nul && exit /b 0
echo ERROR: could not copy %~1 to %~2.
echo Close Server Console if it is running, and check the free disk space.
exit /b 1

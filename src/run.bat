@echo off
rem ======================================================================
rem  Server Console - start the app WITHOUT building an .exe
rem  1) Uses the Python that ships in the "python" folder (nothing to install)
rem  2) If that folder is missing, uses Python installed on this PC
rem  Works only inside this folder. No admin rights needed.
rem ======================================================================
setlocal
cd /d "%~dp0"
title Server Console

if exist "python\python.exe" (
    "python\python.exe" server_console.py %*
    goto :finished
)

echo The built-in "python" folder is missing, so using Python from this PC.
set "PY="
py -3 -c "import sys; sys.exit(0 if sys.version_info >= (3,10) else 1)" >nul 2>nul && set "PY=py -3"
if not defined PY python -c "import sys; sys.exit(0 if sys.version_info >= (3,10) else 1)" >nul 2>nul && set "PY=python"
if not defined PY (
    echo.
    echo ERROR: Python 3.10 or newer was not found on this PC.
    echo Fix: put the "python" folder from the original zip next to this file,
    echo      or install Python from Company Portal / Software Center.
    goto :finished
)

if not exist ".venv\Scripts\python.exe" (
    echo Creating a private Python environment in .venv ...
    %PY% -m venv .venv
)
if exist ".venv\Scripts\python.exe" (
    set "RUNPY=.venv\Scripts\python.exe"
) else (
    echo Could not create .venv - installing packages for your user only instead.
    set "RUNPY=%PY%"
)

%RUNPY% -c "import flask, paramiko" >nul 2>nul
if errorlevel 1 (
    echo Installing flask + paramiko from the included "wheels" folder ...
    %RUNPY% -m pip install --disable-pip-version-check --no-index --find-links wheels flask paramiko colorama >nul 2>nul
    %RUNPY% -c "import flask, paramiko" >nul 2>nul || (
        echo Not in the wheels folder for this Python version - downloading from the internet ...
        %RUNPY% -m pip install --disable-pip-version-check flask paramiko
    )
)
%RUNPY% server_console.py %*

:finished
echo.
echo Server Console has stopped.
pause

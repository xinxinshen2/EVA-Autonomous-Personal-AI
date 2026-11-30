@echo off
setlocal
cd /d "%~dp0"
if not exist "secrets" mkdir "secrets"
where py >nul 2>&1
if errorlevel 1 (
  echo Please install Python 3.11 or 3.12 first.
  pause
  exit /b 1
)
if not exist .venv\Scripts\python.exe py -3 -m venv .venv
if errorlevel 1 goto fail
rem Check for pip updates at most once a week; a failed update must not block EVA.
set "PIP_DISABLE_PIP_VERSION_CHECK=1"
if not exist "data" mkdir "data"
.venv\Scripts\python.exe -c "import os,time,sys; p='data/pip-update.stamp'; sys.exit(1 if os.path.isfile(p) and 0 <= time.time()-os.path.getmtime(p) < 604800 else 0)"
if not errorlevel 1 (
  echo Checking for pip updates...
  .venv\Scripts\python.exe -m pip install --upgrade pip --retries 1 --timeout 10
  if not errorlevel 1 (
    type nul > "data\pip-update.stamp"
  ) else (
    echo Pip update unavailable; continuing with the installed version.
  )
)
.venv\Scripts\python.exe -m pip install -r requirements.txt
if errorlevel 1 goto fail
echo Checking local AI runtime and models...
.venv\Scripts\python.exe setup_ollama.py
if errorlevel 1 goto fail
if /i "%~1"=="web" goto web
if exist "secrets\discord.json" goto discord
:web
start "" http://127.0.0.1:8765
.venv\Scripts\python.exe -m uvicorn eva:app --host 127.0.0.1 --port 8765
goto end
:discord
echo Starting EVA in private Discord mode. No browser or web server.
.venv\Scripts\python.exe -m pip install -r requirements-discord.txt
if errorlevel 1 goto fail
.venv\Scripts\python.exe discord_bridge.py
if errorlevel 1 goto fail
goto end
:fail
echo EVA startup failed.
pause
exit /b 1
:end
pause

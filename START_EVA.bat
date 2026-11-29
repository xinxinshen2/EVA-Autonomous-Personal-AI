@echo off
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
.venv\Scripts\python.exe -m pip install -r requirements.txt
if errorlevel 1 goto fail
echo Checking local AI runtime and models...
.venv\Scripts\python.exe setup_ollama.py
if errorlevel 1 goto fail
start "" http://127.0.0.1:8765
.venv\Scripts\python.exe -m uvicorn eva:app --host 127.0.0.1 --port 8765
:fail
pause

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
if not exist "skills\router.py" goto skills
if not exist "skills\gemini\gemini.py" goto skills
if not exist "skills\grass\grass.py" goto skills
if not exist "skills\weather\weather.py" goto skills
goto environment
:skills
echo Private skills are required. Installing using your GitHub account...
py -3 -m setup.sync_private_skills
if errorlevel 1 goto fail
:environment
if not exist .venv\Scripts\python.exe py -3 -m venv .venv
if errorlevel 1 goto fail
rem Repair a missing pip before installing dependencies. Do not self-upgrade on every startup.
set "PIP_DISABLE_PIP_VERSION_CHECK=1"
.venv\Scripts\python.exe -m pip --version >nul 2>&1
if errorlevel 1 (
  echo Repairing missing pip in EVA's virtual environment...
  .venv\Scripts\python.exe -m ensurepip --upgrade
  if errorlevel 1 goto pipfail
)
.venv\Scripts\python.exe -m pip --version >nul 2>&1
if errorlevel 1 goto pipfail
.venv\Scripts\python.exe -m pip install -r setup\requirements.txt
if errorlevel 1 goto fail
echo Checking local AI runtime and models...
.venv\Scripts\python.exe -m setup.setup_ollama
if errorlevel 1 goto fail
if /i "%~1"=="web" goto web
if exist "secrets\discord.json" goto discord
:web
start "" http://127.0.0.1:8765
.venv\Scripts\python.exe -m uvicorn core.eva:app --host 127.0.0.1 --port 8765
goto end
:discord
echo Starting EVA in private Discord mode. No browser or web server.
.venv\Scripts\python.exe -m pip install -r setup\requirements-discord.txt
if errorlevel 1 goto fail
.venv\Scripts\python.exe -m integrations.discord_bridge
if errorlevel 1 goto fail
goto end
:pipfail
echo Pip recovery failed. Close EVA, rename .venv to an unused backup name, then start EVA again.
goto fail
:fail
echo EVA startup failed.
pause
exit /b 1
:end
pause

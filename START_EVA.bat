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
rem Public edition needs no private GitHub access.
set "EVA_PRIVATE="
if exist "secrets\private_skills_enabled" set "EVA_PRIVATE=1"
if exist "secrets\grass_extension_enabled" set "EVA_PRIVATE=1"
if exist ".eva-private-skills\.git" set "EVA_PRIVATE=1"
if exist ".eva-private-skills-manifest.json" set "EVA_PRIVATE=1"
set "EVA_SKILLS_MISSING="
if not exist "skills\grass\grass.py" set "EVA_SKILLS_MISSING=1"
if not exist "skills\alas\alas.py" set "EVA_SKILLS_MISSING=1"
if not exist "skills\browser_bridge\bridge.py" set "EVA_SKILLS_MISSING=1"
if defined EVA_PRIVATE if defined EVA_SKILLS_MISSING (
  echo Installing enabled private skills...
  py -3 -m setup.sync_private_skills
  if errorlevel 1 echo Private skill installation unavailable. Starting public capabilities only.
)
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

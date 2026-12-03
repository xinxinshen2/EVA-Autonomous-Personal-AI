@echo off
setlocal
cd /d "%~dp0..\.."
if not exist ".venv\Scripts\python.exe" (
  echo Start EVA once to create the Python environment.
  pause
  exit /b 1
)
.venv\Scripts\python.exe -m skills.browser_bridge.setup_bridge
set "EVA_EXIT=%ERRORLEVEL%"
pause
exit /b %EVA_EXIT%

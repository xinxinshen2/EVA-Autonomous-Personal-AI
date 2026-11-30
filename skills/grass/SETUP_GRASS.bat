@echo off
setlocal
cd /d "%~dp0..\.."
if not exist ".venv\Scripts\python.exe" (
  echo Start EVA once first to create its Python environment.
  pause
  exit /b 1
)
echo Close EVA before pairing the Grass extension.
.venv\Scripts\python.exe skills\grass\grass.py --setup
set "EVA_EXIT=%ERRORLEVEL%"
pause
exit /b %EVA_EXIT%

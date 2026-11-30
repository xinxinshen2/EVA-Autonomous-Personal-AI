@echo off
setlocal
cd /d "%~dp0"
if not exist ".venv\Scripts\python.exe" (
  echo Start EVA once first to create its Python environment.
  pause
  exit /b 1
)
echo Close EVA before pairing the Grass extension.
.venv\Scripts\python.exe grass.py --setup
pause

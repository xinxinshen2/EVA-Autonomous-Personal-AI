@echo off
setlocal
cd /d "%~dp0..\.."
if not exist .venv\Scripts\python.exe (
  echo Start EVA once to install its Python environment.
  pause
  exit /b 1
)
.venv\Scripts\python.exe -m skills.gemini.gemini --limits
pause

@echo off
setlocal
cd /d "%~dp0..\.."
if not exist .venv\Scripts\python.exe (
  echo Start EVA once to install its Python environment.
  pause
  exit /b 1
)
.venv\Scripts\python.exe -m skills.gemini.gemini --setup
if errorlevel 1 goto end
choice /m "Make one billable API connection test now"
if errorlevel 2 goto end
.venv\Scripts\python.exe -m skills.gemini.gemini --test
:end
pause

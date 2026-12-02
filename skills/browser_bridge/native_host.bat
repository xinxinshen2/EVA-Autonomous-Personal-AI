@echo off
cd /d "%~dp0..\.."
".venv\Scripts\python.exe" -u -m skills.browser_bridge.bridge %*

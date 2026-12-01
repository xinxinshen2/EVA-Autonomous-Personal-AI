@echo off
setlocal
cd /d "%~dp0"
echo Close EVA before updating its private skills.
where git >nul 2>&1
if errorlevel 1 goto fail
py -3 -m setup.sync_private_skills
if errorlevel 1 goto fail
pause
exit /b 0
:fail
echo Private skills not updated. Check GitHub access and the error above.
pause
exit /b 1

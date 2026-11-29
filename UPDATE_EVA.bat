@echo off
setlocal
cd /d "%~dp0"
echo ==========================================
echo EVA - Safe Source Update
echo ==========================================
echo Please close EVA before continuing.
where git >nul 2>&1
if errorlevel 1 (
  echo Git is not installed or is not in PATH.
  goto fail
)
git rev-parse --is-inside-work-tree >nul 2>&1
if errorlevel 1 (
  echo This folder is not a Git clone. Clone the repository first.
  goto fail
)
git diff --quiet
if errorlevel 1 goto dirty
git diff --cached --quiet
if errorlevel 1 goto dirty
git symbolic-ref --quiet --short HEAD | findstr /x /c:"main" >nul
if errorlevel 1 (
  echo Please switch to the main branch first.
  goto fail
)
echo Checking remote updates...
git fetch https://github.com/xinxinshen2/EVA-Autonomous-Personal-AI.git main
if errorlevel 1 goto fail
git merge-base --is-ancestor HEAD FETCH_HEAD
if errorlevel 1 (
  echo Local branch has diverged. No changes were made.
  goto fail
)
rem Refuse incoming tracked private paths or credentials, including existing ignored files.
git ls-tree -r --name-only FETCH_HEAD | findstr /i /r /c:"^secrets/" /c:"^data/" /c:"^\.venv/" /c:"\.pem$" /c:"\.key$" /c:"\.pfx$" /c:"\.p12$" /c:"\.db$" /c:"\.sqlite" /c:"^\.env" >nul
if not errorlevel 1 (
  echo Update blocked: incoming source contains a protected local path.
  goto fail
)
git merge --ff-only --no-overwrite-ignore FETCH_HEAD
if errorlevel 1 goto fail
if not exist "secrets" mkdir "secrets"
echo.
echo Update complete. Local memories and keys were not intentionally modified.
echo Start EVA using START_EVA.bat.
pause
exit /b 0
:dirty
echo Local tracked files have changes. Update stopped to avoid losing your edits.
:fail
echo Update not completed. No reset or clean was performed.
pause
exit /b 1

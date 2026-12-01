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
set "EVA_BRANCH="
for /f "delims=" %%B in ('git symbolic-ref --quiet --short HEAD 2^>nul') do set "EVA_BRANCH=%%B"
if not defined EVA_BRANCH (
  echo Detached HEAD or no current branch. Run git status to inspect.
  goto fail
)
echo Current branch: %EVA_BRANCH%
if /i not "%EVA_BRANCH%"=="main" if /i not "%EVA_BRANCH%"=="master" (
  echo This updater supports main and master only. Switch to your main development branch.
  goto fail
)
echo Checking remote updates...
git fetch https://github.com/xinxinshen2/EVA-Autonomous-Personal-AI.git main
if errorlevel 1 goto fail
git merge-base --is-ancestor HEAD FETCH_HEAD
if errorlevel 1 (
  echo Local branch is ahead of or diverged from remote main. No changes were made.
  goto fail
)
rem Refuse incoming tracked private paths or credentials, including existing ignored files.
git ls-tree -r --name-only FETCH_HEAD | findstr /i /r /c:"^secrets/" /c:"^data/" /c:"^\.venv/" /c:"\.pem$" /c:"\.key$" /c:"\.pfx$" /c:"\.p12$" /c:"\.db$" /c:"\.sqlite" /c:"^\.env" >nul
if not errorlevel 1 (
  echo Update blocked: incoming source contains a protected local path.
  goto fail
)
rem Preserve compatible old overlay files before restoring public skills.
if exist "setup\migrate_skill_layout.py" (
  py -3 -m setup.migrate_skill_layout
  if errorlevel 1 goto fail
)
git merge --ff-only --no-overwrite-ignore FETCH_HEAD
if errorlevel 1 goto fail
if not exist "secrets" mkdir "secrets"
echo Updating private skills...
py -3 -m setup.sync_private_skills
if errorlevel 1 (
  echo Public source updated, but private skill installation failed.
  echo Run SYNC_PRIVATE_SKILLS.bat after signing in to GitHub.
  goto fail
)
echo.
echo Update complete. Local memories and keys were not intentionally modified.
echo Installed source commit:
git log -1 --oneline
echo Start EVA using START_EVA.bat.
pause
exit /b 0
:dirty
echo Local tracked files have changes. Update stopped to avoid losing your edits.
:fail
echo Update not completed. No reset or clean was performed.
pause
exit /b 1

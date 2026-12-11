@echo off
setlocal
cd /d "%~dp0"

where git >nul 2>&1
if %ERRORLEVEL%==0 if exist ".git" (
    git pull --ff-only origin main >nul 2>&1
)

python -m render_studio.cli ui
if %ERRORLEVEL% NEQ 0 (
    echo.
    echo Failed to launch rak-render. Ensure Python 3.9+ is installed and available on PATH.
    pause
)

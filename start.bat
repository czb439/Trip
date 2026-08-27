@echo off
title Travel Tracker
cd /d "%~dp0"

echo ==========================================
echo   Travel Tracker
echo ==========================================
echo.

python --version >nul 2>&1
if errorlevel 1 (
    echo [ERROR] Python was not found. Please install Python 3.9 or newer.
    pause
    exit /b 1
)

if not exist "backend\venv\Scripts\python.exe" (
    echo [1/4] Creating Python virtual environment...
    python -m venv backend\venv
    if errorlevel 1 goto :failed
)

echo [2/4] Installing project dependencies...
"backend\venv\Scripts\python.exe" -m pip install -r requirements.txt --quiet --disable-pip-version-check
if errorlevel 1 goto :failed

echo [3/4] Initializing local database...
"backend\venv\Scripts\python.exe" -m backend.seed
if errorlevel 1 goto :failed

echo [4/4] Starting website...
powershell.exe -NoProfile -ExecutionPolicy Bypass -File "%~dp0scripts\start_server.ps1" -Port 8000 -OpenBrowser
if errorlevel 1 goto :failed

echo.
echo Website is running in the background: http://localhost:8000
echo Double-click stop.bat when you want to stop it.
echo.
exit /b 0

:failed
echo.
echo [ERROR] Startup failed. See runtime\server-error.log.
pause
exit /b 1

@echo off
title Stop Travel Tracker
cd /d "%~dp0"

powershell.exe -NoProfile -ExecutionPolicy Bypass -File "%~dp0scripts\stop_server.ps1" -Port 8000
if errorlevel 1 (
    echo.
    echo [ERROR] Stop failed. Check the message above.
    pause
    exit /b 1
)

echo.
echo Travel Tracker has stopped.

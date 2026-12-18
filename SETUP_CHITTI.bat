@echo off
setlocal
cd /d "%~dp0"
powershell -NoProfile -ExecutionPolicy Bypass -File "%~dp0SETUP_CHITTI.ps1"
if errorlevel 1 (
    echo.
    echo Setup encountered an issue. Review the message above or logs\setup.log.
    pause
    exit /b 1
)
echo.
pause

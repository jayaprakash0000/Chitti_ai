@echo off
setlocal
cd /d "%~dp0"
powershell -NoProfile -ExecutionPolicy Bypass -File "%~dp0START_CHITTI.ps1"
if errorlevel 1 (
    echo.
    echo Chitti AI failed to start. Check the error above or logs\chitti_startup.log.
    pause
    exit /b 1
)

@echo off
setlocal enabledelayedexpansion
cd /d "%~dp0"

if not exist "logs" mkdir "logs"
set "LOGFILE=%~dp0logs\startup_docker.log"
echo [%date% %time%] Starting Chitti AI via Docker > "%LOGFILE%"

echo ==================================================
echo   CHITTI AI - DOCKER LAUNCHER
echo ==================================================
echo.

where docker >nul 2>&1
if errorlevel 1 (
    if exist "%ProgramFiles%\Docker\Docker\resources\bin\docker.exe" (
        set "PATH=%ProgramFiles%\Docker\Docker\resources\bin;%PATH%"
    ) else (
        echo [ERROR] Docker CLI was not found on this computer.
        echo [ERROR] Docker CLI not found. >> "%LOGFILE%"
        echo.
        echo To use Docker mode on Windows:
        echo   1. Enable WSL 2: run PowerShell as Administrator and execute:
        echo        wsl --install
        echo      Then restart Windows if prompted.
        echo   2. Install Docker Desktop for Windows from:
        echo        https://www.docker.com/products/docker-desktop/
        echo   3. Open Docker Desktop and wait until it says "Engine running".
        echo.
        echo Or use the Native Windows launcher instead (no Docker required^):
        echo   START_CHITTI.bat
        echo.
        pause
        exit /b 1
    )
)

docker compose version >nul 2>&1
if errorlevel 1 (
    echo [ERROR] "docker compose" is not available. Ensure Docker Desktop v2+ is installed.
    echo [ERROR] docker compose unavailable. >> "%LOGFILE%"
    pause
    exit /b 1
)

docker info >nul 2>&1
if errorlevel 1 (
    echo [WARN] Docker Desktop is installed but the Docker engine is not running.
    if exist "%ProgramFiles%\Docker\Docker\Docker Desktop.exe" (
        echo Attempting to start Docker Desktop...
        start "" "%ProgramFiles%\Docker\Docker\Docker Desktop.exe"
        echo Please wait for Docker Desktop to finish starting, then re-run START_CHITTI_DOCKER.bat.
    ) else (
        echo Please open Docker Desktop and wait until the engine is running.
    )
    echo [ERROR] Docker daemon not running. >> "%LOGFILE%"
    pause
    exit /b 1
)

if not exist ".env" (
    echo [ERROR] .env file is missing in "%~dp0".
    echo Copy .env.example to .env, set POSTGRES_PASSWORD and at least one AI API key.
    echo [ERROR] .env missing. >> "%LOGFILE%"
    pause
    exit /b 1
)

findstr /R "^POSTGRES_PASSWORD=." ".env" >nul 2>&1
if errorlevel 1 (
    echo [ERROR] POSTGRES_PASSWORD is empty in .env. Set a password before starting Docker.
    echo [ERROR] POSTGRES_PASSWORD empty. >> "%LOGFILE%"
    pause
    exit /b 1
)

set "HAS_AI_KEY="
for %%K in (OPENAI_API_KEY GEMINI_API_KEY ANTHROPIC_API_KEY) do (
    findstr /R "^%%K=." ".env" >nul 2>&1 && set "HAS_AI_KEY=1"
)
if not defined HAS_AI_KEY (
    echo [WARN] No AI API key is set in .env (OPENAI_API_KEY, GEMINI_API_KEY, or ANTHROPIC_API_KEY^).
    echo        Chitti UI will open, but chat replies will require an API key in .env.
    echo [WARN] No AI API key configured. >> "%LOGFILE%"
)

echo Launching Chitti AI containers (db, backend, frontend)...
echo Press Ctrl+C to stop, or run "docker compose down" in this folder.
echo.
docker compose up --build
set "EXITCODE=%ERRORLEVEL%"
if not "%EXITCODE%"=="0" (
    echo.
    echo [ERROR] docker compose exited with code %EXITCODE%.
    echo [ERROR] docker compose failed with exit code %EXITCODE%. >> "%LOGFILE%"
    pause
)
exit /b %EXITCODE%

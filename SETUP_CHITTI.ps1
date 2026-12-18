param(
    [switch]$VerifyLaunch,
    [switch]$SkipBuild
)

$ErrorActionPreference = "Stop"
$Root = Split-Path -Parent $MyInvocation.MyCommand.Path
$BackendDir = Join-Path $Root "backend"
$FrontendDir = Join-Path $Root "frontend"
$LogsDir = Join-Path $Root "logs"

if (-not (Test-Path -LiteralPath $LogsDir)) {
    New-Item -ItemType Directory -Path $LogsDir | Out-Null
}
$SetupLog = Join-Path $LogsDir "setup.log"
"=== Chitti AI Native Windows 11 Setup ($(Get-Date -Format 'yyyy-MM-dd HH:mm:ss')) ===" | Out-File -LiteralPath $SetupLog -Encoding UTF8

function Step-Log {
    param([string]$Level, [string]$Msg)
    $line = "$(Get-Date -Format 'HH:mm:ss') [$Level] $Msg"
    Add-Content -LiteralPath $SetupLog -Value $line -Encoding UTF8
    switch ($Level) {
        "ERROR" { Write-Host "[$Level] $Msg" -ForegroundColor Red }
        "WARN"  { Write-Host "[$Level] $Msg" -ForegroundColor Yellow }
        "OK"    { Write-Host "[$Level] $Msg" -ForegroundColor Green }
        default { Write-Host "[$Level] $Msg" }
    }
}

Write-Host "==================================================" -ForegroundColor Cyan
Write-Host "  CHITTI AI - NATIVE WINDOWS 11 SETUP" -ForegroundColor Cyan
Write-Host "==================================================" -ForegroundColor Cyan

# 1. Check Python version (3.12+ recommended)
$pyCmd = Get-Command python -ErrorAction SilentlyContinue
if (-not $pyCmd) {
    Step-Log "ERROR" "Python was not found in PATH. Install Python 3.12+ from https://www.python.org/downloads/ and check 'Add python.exe to PATH'."
    exit 1
}
$pyVer = & python -c "import sys; print(f'{sys.version_info.major}.{sys.version_info.minor}.{sys.version_info.micro}')"
$pyOk = & python -c "import sys; print(int(sys.version_info >= (3, 12)))"
if ($pyOk -ne "1") {
    Step-Log "ERROR" "Python $pyVer detected, but Python 3.12+ is required."
    exit 1
}
Step-Log "OK" "Python $pyVer detected."

# 2. Create backend virtual environment
$VenvDir = Join-Path $BackendDir ".venv"
$VenvPython = Join-Path $VenvDir "Scripts\python.exe"
if (-not (Test-Path -LiteralPath $VenvPython)) {
    Step-Log "INFO" "Creating Python virtual environment at backend\.venv ..."
    & python -m venv $VenvDir
    if ($LASTEXITCODE -ne 0) {
        Step-Log "ERROR" "Failed to create virtual environment."
        exit 1
    }
}
Step-Log "OK" "Virtual environment ready: $VenvPython"

# 3. Install Python dependencies from backend\requirements.txt
Step-Log "INFO" "Checking/installing Python dependencies from backend\requirements.txt ..."
& $VenvPython -m pip install -r (Join-Path $BackendDir "requirements.txt") --quiet
if ($LASTEXITCODE -ne 0) {
    Step-Log "ERROR" "pip install failed. Check $SetupLog or run pip manually."
    exit 1
}
Step-Log "OK" "Backend Python packages installed."

# 4. Check Node.js, npm packages, and optional native tools
if (-not (Get-Command node -ErrorAction SilentlyContinue) -or -not (Get-Command npm.cmd -ErrorAction SilentlyContinue)) {
    Step-Log "ERROR" "Node.js 22+ is required. Download from https://nodejs.org/."
    exit 1
}
Step-Log "OK" "Node.js $(& node --version) detected."

if (-not (Test-Path -LiteralPath (Join-Path $FrontendDir "node_modules"))) {
    Step-Log "INFO" "Installing frontend packages (npm install) ..."
    Push-Location $FrontendDir
    try {
        & npm.cmd install
        if ($LASTEXITCODE -ne 0) { throw "npm install failed." }
    } finally { Pop-Location }
}
Step-Log "OK" "Frontend dependencies ready."

if (-not $SkipBuild -and -not (Test-Path -LiteralPath (Join-Path $FrontendDir ".next\BUILD_ID"))) {
    Step-Log "INFO" "Building Next.js frontend for fast native startup ..."
    Push-Location $FrontendDir
    try {
        & npm.cmd run build
        if ($LASTEXITCODE -ne 0) { throw "npm run build failed." }
    } finally { Pop-Location }
}
Step-Log "OK" "Frontend production build ready."

if (-not (Get-Command tesseract -ErrorAction SilentlyContinue)) {
    Step-Log "WARN" "Optional: 'tesseract' not installed (only needed for OCR on scanned PDFs/images)."
}
if (-not (Get-Command soffice -ErrorAction SilentlyContinue)) {
    Step-Log "WARN" "Optional: LibreOffice ('soffice') not installed (only needed for legacy .doc files)."
}

# 5. Create .env from .env.example ONLY if missing (never overwrite existing .env)
$EnvFile = Join-Path $Root ".env"
$EnvExample = Join-Path $Root ".env.example"
if (-not (Test-Path -LiteralPath $EnvFile)) {
    if (Test-Path -LiteralPath $EnvExample) {
        Copy-Item -LiteralPath $EnvExample -Destination $EnvFile
        Step-Log "WARN" "Created .env from .env.example. Add at least one AI key (GEMINI_API_KEY, OPENAI_API_KEY, or ANTHROPIC_API_KEY) to .env."
    } else {
        Step-Log "ERROR" ".env.example not found."
        exit 1
    }
} else {
    Step-Log "OK" "Existing .env preserved (not overwritten)."
}

# 6 & 7. Validate database schema initialization (non-destructive) and API keys via Python
Step-Log "INFO" "Initializing database schema (non-destructive) and validating configuration ..."
Push-Location $BackendDir
try {
    $initOut = & $VenvPython -c "import asyncio; from app.config import settings; from app.db import Base, engine; from app import models; from app.providers import PROVIDERS;
async def init():
    if engine.dialect.name == 'sqlite':
        async with engine.begin() as c:
            await c.run_sync(Base.metadata.create_all)
    await engine.dispose()
asyncio.run(init())
settings.upload_dir.mkdir(parents=True, exist_ok=True)
configured = [n for n, p in PROVIDERS.items() if p.configured()]
print('DIALECT=' + engine.dialect.name)
print('AI_PROVIDERS=' + (','.join(configured) if configured else 'NONE'))
" 2>&1
    if ($LASTEXITCODE -ne 0) {
        Step-Log "ERROR" "Database/app initialization failed: $initOut"
        exit 1
    }
    $initOut | ForEach-Object { Step-Log "OK" "$_" }
} finally { Pop-Location }

# 8. Create Desktop shortcut
    $ShortcutScript = Join-Path $Root "CREATE_DESKTOP_SHORTCUT.ps1"
if (Test-Path -LiteralPath $ShortcutScript) {
    & powershell -NoProfile -ExecutionPolicy Bypass -File "`"$ShortcutScript`"" | Out-Null
    Step-Log "OK" "Desktop shortcut 'Launch Chitti AI.lnk' verified."
}

# 9. Run pre-flight diagnostics (and optionally verify live launch)
$StartPs1 = Join-Path $Root "START_CHITTI.ps1"
& powershell -NoProfile -ExecutionPolicy Bypass -File "`"$StartPs1`"" -CheckOnly
if ($LASTEXITCODE -ne 0) {
    Step-Log "WARN" "Startup diagnostics reported warnings/port conflicts above."
    exit 1
}

if ($VerifyLaunch) {
    Step-Log "INFO" "Verifying live native startup..."
    $proc = Start-Process -FilePath "powershell" -ArgumentList "-NoProfile","-ExecutionPolicy","Bypass","-File","`"$StartPs1`"","-NoBrowser" -PassThru -NoNewWindow
    try {
        $ok = $false
        for ($i = 0; $i -lt 40; $i++) {
            Start-Sleep -Milliseconds 500
            try {
                $h = Invoke-RestMethod -Uri "http://127.0.0.1:8000/api/health" -TimeoutSec 2
                $p = Invoke-RestMethod -Uri "http://localhost:3000/api/health" -TimeoutSec 2
                if ($h.ok -and $p.ok) { $ok = $true; break }
            } catch {}
        }
        if (-not $ok) {
            Step-Log "ERROR" "Live verification failed. Check logs\backend.err.log and logs\frontend.err.log."
            exit 1
        }
        Step-Log "OK" "Live backend + frontend + proxy verified successfully."
    } finally {
        & powershell -NoProfile -ExecutionPolicy Bypass -File "`"$(Join-Path $Root 'STOP_CHITTI.ps1')`"" | Out-Null
        if ($proc -and -not $proc.HasExited) { Stop-Process -Id $proc.Id -Force -ErrorAction SilentlyContinue }
    }
}

Step-Log "OK" "Native Windows 11 setup complete! Launch Chitti anytime via START_CHITTI.bat or the Desktop shortcut."

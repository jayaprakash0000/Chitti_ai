param(
    [switch]$CheckOnly,
    [switch]$NoBrowser,
    [int]$BackendPort = 8000,
    [int]$FrontendPort = 3000
)

$ErrorActionPreference = "Stop"
$Root = Split-Path -Parent $MyInvocation.MyCommand.Path
$BackendDir = Join-Path $Root "backend"
$FrontendDir = Join-Path $Root "frontend"
$LogsDir = Join-Path $Root "logs"
$LogFile = Join-Path $LogsDir "chitti_startup.log"

if (-not (Test-Path -LiteralPath $LogsDir)) {
    New-Item -ItemType Directory -Path $LogsDir | Out-Null
}

function Write-Log {
    param([string]$Level, [string]$Message)
    $line = "$(Get-Date -Format 'yyyy-MM-dd HH:mm:ss') [$Level] $Message"
    Add-Content -LiteralPath $LogFile -Value $line -Encoding UTF8
    switch ($Level) {
        "ERROR" { Write-Host "[$Level] $Message" -ForegroundColor Red }
        "WARN"  { Write-Host "[$Level] $Message" -ForegroundColor Yellow }
        "OK"    { Write-Host "[$Level] $Message" -ForegroundColor Green }
        default { Write-Host "[$Level] $Message" }
    }
}

"=== Chitti AI Native Startup ($(Get-Date -Format 'yyyy-MM-dd HH:mm:ss')) ===" | Out-File -LiteralPath $LogFile -Encoding UTF8

Write-Host "==================================================" -ForegroundColor Cyan
Write-Host "  CHITTI AI - NATIVE WINDOWS LAUNCHER" -ForegroundColor Cyan
Write-Host "==================================================" -ForegroundColor Cyan

$fatal = $false

# 1. Check Python virtual environment & dependencies
$VenvPython = Join-Path $BackendDir ".venv\Scripts\python.exe"
if (-not (Test-Path -LiteralPath $VenvPython)) {
    Write-Log "ERROR" "Backend virtual environment not found at $VenvPython. Run: python -m venv backend\.venv; .\backend\.venv\Scripts\pip install -r backend\requirements.txt"
    $fatal = $true
} else {
    Write-Log "OK" "Python venv found: $VenvPython"
    $depCheck = & $VenvPython -c "import fastapi, uvicorn, sqlalchemy, aiosqlite, httpx, cryptography; print('DEPS_OK')" 2>&1
    if ($LASTEXITCODE -ne 0 -or ($depCheck -notmatch "DEPS_OK")) {
        Write-Log "ERROR" "Missing Python backend packages: $depCheck"
        $fatal = $true
    } else {
        Write-Log "OK" "Backend Python dependencies verified."
    }
}

# 2. Check Node.js / npm / frontend packages
$nodeCmd = Get-Command node -ErrorAction SilentlyContinue
$npmCmd = Get-Command npm.cmd -ErrorAction SilentlyContinue
if (-not $nodeCmd -or -not $npmCmd) {
    Write-Log "ERROR" "Node.js / npm not found in PATH. Install Node.js 22+."
    $fatal = $true
} else {
    Write-Log "OK" "Node.js $(& node --version) detected."
}
if (-not (Test-Path -LiteralPath (Join-Path $FrontendDir "node_modules"))) {
    Write-Log "ERROR" "frontend\node_modules missing. Run 'npm install' inside frontend\."
    $fatal = $true
} else {
    Write-Log "OK" "Frontend node_modules present."
}

# 3. Load .env safely (never overwriting .env, never printing secret values)
$EnvFile = Join-Path $Root ".env"
if (Test-Path -LiteralPath $EnvFile) {
    Write-Log "OK" "Loading environment variables from .env (values hidden)."
    foreach ($rawLine in (Get-Content -LiteralPath $EnvFile)) {
        $line = $rawLine.Trim()
        if (-not $line -or $line.StartsWith("#")) { continue }
        $parts = $line -split "=", 2
        if ($parts.Count -ne 2) { continue }
        $k = $parts[0].Trim()
        $v = $parts[1].Trim().Trim('"').Trim("'")
        if ($k -and $v) {
            [Environment]::SetEnvironmentVariable($k, $v, "Process")
        }
    }
} else {
    Write-Log "WARN" ".env file not found. Copy .env.example to .env and configure your AI API key."
}

# 4. Validate AI provider keys
$aiKeys = @("OPENAI_API_KEY", "GEMINI_API_KEY", "ANTHROPIC_API_KEY")
$configuredAI = @($aiKeys | Where-Object { [Environment]::GetEnvironmentVariable($_, "Process") })
if ($configuredAI.Count -eq 0) {
    Write-Log "WARN" "No AI API key found (OPENAI_API_KEY, GEMINI_API_KEY, or ANTHROPIC_API_KEY). UI will open, but chat requires at least one key in .env."
} else {
    Write-Log "OK" "Configured AI provider key(s): $($configuredAI -join ', ')"
}

# 5. Validate Database connectivity
$dbUrl = [Environment]::GetEnvironmentVariable("DATABASE_URL", "Process")
if (-not $dbUrl) {
    Write-Log "OK" "DATABASE_URL unset -> using native SQLite (backend\chitti.db)."
    if (Test-Path -LiteralPath $VenvPython) {
        $dbTest = & $VenvPython -c "import asyncio, sqlite3; from pathlib import Path; p=Path(r'$BackendDir')/'chitti.db'; c=sqlite3.connect(p); c.execute('SELECT 1'); c.close(); print('SQLITE_OK')" 2>&1
        if ($LASTEXITCODE -ne 0 -or ($dbTest -notmatch "SQLITE_OK")) {
            Write-Log "ERROR" "SQLite database check failed: $dbTest"
            $fatal = $true
        } else {
            Write-Log "OK" "SQLite database connectivity verified."
        }
    }
} elseif ($dbUrl -match "postgresql") {
    if ($dbUrl -match "@([^:/]+):(\d+)") {
        $pgHost = $Matches[1]; $pgPort = [int]$Matches[2]
        $tcp = Test-NetConnection -ComputerName $pgHost -Port $pgPort -WarningAction SilentlyContinue
        if (-not $tcp.TcpTestSucceeded) {
            Write-Log "ERROR" "PostgreSQL at ${pgHost}:${pgPort} is unreachable. Start PostgreSQL or remove DATABASE_URL to use SQLite."
            $fatal = $true
        } else {
            Write-Log "OK" "PostgreSQL connectivity verified at ${pgHost}:${pgPort}."
        }
    }
}

# 6. Check optional system tools
if (-not (Get-Command tesseract -ErrorAction SilentlyContinue)) {
    Write-Log "WARN" "Optional tool 'tesseract' not found (OCR for scanned PDFs/images disabled)."
}
if (-not (Get-Command soffice -ErrorAction SilentlyContinue)) {
    Write-Log "WARN" "Optional tool 'soffice' (LibreOffice) not found (legacy .doc conversion disabled)."
}

# 7. Check required ports & avoid duplicate Chitti instances
$alreadyBackend = $false
$alreadyFrontend = $false
try {
    $h = Invoke-RestMethod -Uri "http://127.0.0.1:$BackendPort/api/health" -TimeoutSec 2
    if ($h.ok -eq $true) { $alreadyBackend = $true }
} catch {}
try {
    $f = Invoke-WebRequest -Uri "http://127.0.0.1:$FrontendPort/" -UseBasicParsing -TimeoutSec 2
    if ($f.StatusCode -eq 200) { $alreadyFrontend = $true }
} catch {}

if (-not $CheckOnly -and $alreadyBackend -and $alreadyFrontend) {
    Write-Log "OK" "Chitti AI is already running at http://localhost:$FrontendPort (avoiding duplicate instance)."
    if (-not $NoBrowser) {
        Start-Process "http://localhost:$FrontendPort"
    }
    exit 0
}

foreach ($port in @($BackendPort, $FrontendPort)) {
    $listener = Get-NetTCPConnection -LocalPort $port -State Listen -ErrorAction SilentlyContinue | Select-Object -First 1
    if ($listener) {
        $proc = Get-Process -Id $listener.OwningProcess -ErrorAction SilentlyContinue
        $pname = if ($proc) { $proc.ProcessName } else { "unknown" }
        Write-Log "ERROR" "Port $port is already in use by PID $($listener.OwningProcess) ($pname). Stop it (or run STOP_CHITTI.bat) before launching Chitti."
        $fatal = $true
    } else {
        Write-Log "OK" "Port $port is free."
    }
}

if ($fatal) {
    Write-Log "ERROR" "Startup diagnostics failed. See $LogFile for details."
    exit 1
}

if ($CheckOnly) {
    Write-Log "OK" "All pre-flight startup diagnostics passed."
    exit 0
}

# 8. Launch Backend and Frontend
$beOut = Join-Path $LogsDir "backend.log"
$beErr = Join-Path $LogsDir "backend.err.log"
$feOut = Join-Path $LogsDir "frontend.log"
$feErr = Join-Path $LogsDir "frontend.err.log"

[Environment]::SetEnvironmentVariable("BACKEND_URL", "http://127.0.0.1:$BackendPort", "Process")
$useProd = Test-Path -LiteralPath (Join-Path $FrontendDir ".next\BUILD_ID")
$feArgs = if ($useProd) { "/c npm.cmd run start -- -p $FrontendPort" } else { "/c npm.cmd run dev -- -p $FrontendPort" }

Write-Log "INFO" "Starting FastAPI backend on http://127.0.0.1:$BackendPort ..."
$beProc = Start-Process -FilePath $VenvPython `
    -ArgumentList "-m", "uvicorn", "app.main:app", "--host", "127.0.0.1", "--port", "$BackendPort" `
    -WorkingDirectory $BackendDir `
    -RedirectStandardOutput $beOut -RedirectStandardError $beErr `
    -PassThru -NoNewWindow

Write-Log "INFO" "Starting Next.js frontend ($(if ($useProd) { 'production' } else { 'dev' })) on http://localhost:$FrontendPort ..."
$feProc = Start-Process -FilePath "cmd.exe" `
    -ArgumentList $feArgs `
    -WorkingDirectory $FrontendDir `
    -RedirectStandardOutput $feOut -RedirectStandardError $feErr `
    -PassThru -NoNewWindow

$PidFile = Join-Path $LogsDir "chitti.pids.json"
@{
    launcher_pid = $PID
    backend_pid  = $beProc.Id
    frontend_pid = $feProc.Id
} | ConvertTo-Json | Out-File -LiteralPath $PidFile -Encoding UTF8

function Wait-HttpReady {
    param([string]$Url, [System.Diagnostics.Process]$Proc, [string]$ErrLog, [string]$Name, [int]$TimeoutSec = 35)
    $deadline = (Get-Date).AddSeconds($TimeoutSec)
    while ((Get-Date) -lt $deadline) {
        if ($Proc.HasExited) {
            Write-Log "ERROR" "$Name exited unexpectedly (code $($Proc.ExitCode)). Last log lines:"
            if (Test-Path -LiteralPath $ErrLog) { Get-Content -LiteralPath $ErrLog -Tail 15 | ForEach-Object { Write-Host "  $_" -ForegroundColor Red } }
            return $false
        }
        try {
            $resp = Invoke-WebRequest -Uri $Url -UseBasicParsing -TimeoutSec 2
            if ($resp.StatusCode -ge 200 -and $resp.StatusCode -lt 500) {
                return $true
            }
        } catch {
            Start-Sleep -Milliseconds 400
        }
    }
    Write-Log "ERROR" "$Name did not respond at $Url within ${TimeoutSec}s."
    if (Test-Path -LiteralPath $ErrLog) { Get-Content -LiteralPath $ErrLog -Tail 15 | ForEach-Object { Write-Host "  $_" -ForegroundColor Red } }
    return $false
}

try {
    if (-not (Wait-HttpReady -Url "http://127.0.0.1:$BackendPort/api/health" -Proc $beProc -ErrLog $beErr -Name "Backend")) {
        exit 1
    }
    Write-Log "OK" "Backend is healthy at http://127.0.0.1:$BackendPort"

    if (-not (Wait-HttpReady -Url "http://127.0.0.1:$FrontendPort/" -Proc $feProc -ErrLog $feErr -Name "Frontend")) {
        exit 1
    }
    Write-Log "OK" "Frontend is ready at http://localhost:$FrontendPort"

    if (-not $NoBrowser) {
        Start-Process "http://localhost:$FrontendPort"
    }

    Write-Host ""
    Write-Host "Chitti AI is running at http://localhost:$FrontendPort" -ForegroundColor Green
    Write-Host "Logs: $LogsDir" -ForegroundColor DarkGray
    Write-Host "Press Ctrl+C to stop Chitti AI safely." -ForegroundColor Yellow

    while (-not $beProc.HasExited -and -not $feProc.HasExited) {
        Start-Sleep -Seconds 1
    }
    if ($beProc.HasExited) { Write-Log "ERROR" "Backend stopped unexpectedly (code $($beProc.ExitCode)). See $beErr" }
    if ($feProc.HasExited) { Write-Log "ERROR" "Frontend stopped unexpectedly (code $($feProc.ExitCode)). See $feErr" }
} finally {
    Write-Log "INFO" "Stopping Chitti AI processes..."
    foreach ($p in @($feProc, $beProc)) {
        if ($p -and -not $p.HasExited) {
            taskkill /PID $p.Id /T /F 2>$null | Out-Null
        }
    }
    Remove-Item -LiteralPath $PidFile -Force -ErrorAction SilentlyContinue
    Write-Log "OK" "Chitti AI stopped."
}

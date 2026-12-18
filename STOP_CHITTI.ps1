$ErrorActionPreference = "SilentlyContinue"
$Root = Split-Path -Parent $MyInvocation.MyCommand.Path
$PidFile = Join-Path $Root "logs\chitti.pids.json"
$stopped = @()

if (Test-Path -LiteralPath $PidFile) {
    $data = Get-Content -LiteralPath $PidFile -Raw | ConvertFrom-Json
    foreach ($id in @($data.frontend_pid, $data.backend_pid, $data.launcher_pid)) {
        if ($id) {
            $proc = Get-Process -Id $id -ErrorAction SilentlyContinue
            if ($proc) {
                taskkill /PID $id /T /F | Out-Null
                $stopped += "$($proc.ProcessName) (PID $id)"
            }
        }
    }
    Remove-Item -LiteralPath $PidFile -Force -ErrorAction SilentlyContinue
}

foreach ($port in @(8000, 3000)) {
    $conn = Get-NetTCPConnection -LocalPort $port -State Listen -ErrorAction SilentlyContinue | Select-Object -First 1
    if ($conn) {
        $proc = Get-Process -Id $conn.OwningProcess -ErrorAction SilentlyContinue
        if ($proc -and $proc.ProcessName -in @("python", "python3", "node")) {
            taskkill /PID $conn.OwningProcess /T /F | Out-Null
            $stopped += "$($proc.ProcessName) on port $port (PID $($conn.OwningProcess))"
        }
    }
}

if ($stopped.Count -gt 0) {
    Write-Host "Stopped Chitti AI processes: $($stopped -join ', ')" -ForegroundColor Green
} else {
    Write-Host "No running Chitti AI processes found." -ForegroundColor Yellow
}

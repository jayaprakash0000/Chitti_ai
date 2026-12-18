$Root = Split-Path -Parent $MyInvocation.MyCommand.Path
$Desktop = [Environment]::GetFolderPath("Desktop")
$LnkPath = Join-Path $Desktop "Launch Chitti AI.lnk"

$ws = New-Object -ComObject WScript.Shell
$sc = $ws.CreateShortcut($LnkPath)
$sc.TargetPath = Join-Path $Root "START_CHITTI.bat"
$sc.WorkingDirectory = $Root
$sc.Description = "Launch Chitti AI (Native Windows 11)"
$sc.IconLocation = "C:\Windows\System32\shell32.dll,21"
$sc.Save()

Write-Host "Created Desktop shortcut: $LnkPath" -ForegroundColor Green

$ErrorActionPreference = "Stop"

$repoRoot = (Resolve-Path (Join-Path $PSScriptRoot "..")).Path
$pythonw = Join-Path $repoRoot ".venv\Scripts\pythonw.exe"
if (-not (Test-Path $pythonw)) {
    throw "pythonw.exe not found at $pythonw. Ensure .venv is created first."
}

$startupDir = "$env:APPDATA\Microsoft\Windows\Start Menu\Programs\Startup"
$lnkPath = Join-Path $startupDir "TychoAlwaysOn.lnk"

$wsh = New-Object -ComObject WScript.Shell
$shortcut = $wsh.CreateShortcut($lnkPath)
$shortcut.TargetPath = $pythonw
$shortcut.Arguments = "-m tycho.desktop.standby"
$shortcut.WorkingDirectory = $repoRoot
$shortcut.Description = "TYCHO DRACONIS Always-On Desktop Node"
$shortcut.Save()

$desktopPath = Join-Path ([Environment]::GetFolderPath('Desktop')) "Tycho.lnk"
$desktop = $wsh.CreateShortcut($desktopPath)
$desktop.TargetPath = $pythonw
$desktop.Arguments = "-m tycho.desktop.main"
$desktop.WorkingDirectory = $repoRoot
$desktop.Description = "Start Tycho or bring the Draconis window forward"
$desktop.Save()

$skydivePath = Join-Path ([Environment]::GetFolderPath('Desktop')) "Skydive.lnk"
$skydive = $wsh.CreateShortcut($skydivePath)
$skydive.TargetPath = $pythonw
$skydive.Arguments = "-m tycho.desktop.skydive"
$skydive.WorkingDirectory = $repoRoot
$skydive.Description = "Open Skydive with the local Tycho desktop agent"
$skydive.Save()

Write-Host "Skydive launcher: $skydivePath"
Write-Host "Desktop launcher: $desktopPath"
Write-Host "Installed startup shortcut: $lnkPath" -ForegroundColor Green
Start-Process -FilePath $pythonw -ArgumentList $shortcut.Arguments -WorkingDirectory $repoRoot -WindowStyle Hidden
Write-Host "Ctrl+Space will reopen Tycho even after Exit."
Write-Host "Logs will be written to: $(Join-Path $repoRoot 'tycho.log')"

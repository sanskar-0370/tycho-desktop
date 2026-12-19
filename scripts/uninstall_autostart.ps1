$startupDir = "$env:APPDATA\Microsoft\Windows\Start Menu\Programs\Startup"
$lnkPath = Join-Path $startupDir "TychoAlwaysOn.lnk"

if (Test-Path $lnkPath) {
    Remove-Item $lnkPath -Force
    Write-Host "Removed startup shortcut: $lnkPath" -ForegroundColor Yellow
} else {
    Write-Host "No TychoAlwaysOn.lnk shortcut found."
}
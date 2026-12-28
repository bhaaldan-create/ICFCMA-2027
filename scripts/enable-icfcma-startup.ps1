# Optional Windows startup integration for the existing ICFCMA 2027 application.
# Starts the local backend only. Does not open a public tunnel.

$ErrorActionPreference = "Stop"
$Root = Split-Path -Parent $PSScriptRoot
$startup = [Environment]::GetFolderPath("Startup")
$shortcutPath = Join-Path $startup "ICFCMA 2027.lnk"
$target = Join-Path $Root "START_ICFCMA.bat"
if (-not (Test-Path -LiteralPath $target)) {
    throw "START_ICFCMA.bat was not found in $Root"
}
$shell = New-Object -ComObject WScript.Shell
$shortcut = $shell.CreateShortcut($shortcutPath)
$powershell = Join-Path $env:SystemRoot "System32\WindowsPowerShell\v1.0\powershell.exe"
$launcher = Join-Path $Root "START_ICFCMA.ps1"
$shortcut.TargetPath = $powershell
$shortcut.Arguments = "-NoProfile -ExecutionPolicy Bypass -File `"$launcher`" -NoBrowser"
$shortcut.WorkingDirectory = $Root
$shortcut.WindowStyle = 7
$shortcut.Description = "Start the local ICFCMA 2027 conference application"
$shortcut.Save()
Write-Output $shortcutPath

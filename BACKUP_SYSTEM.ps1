# Create a local ICFCMA 2027 backup archive.
# Compatible with Windows PowerShell 5.1.
# Does not upload the backup or print secrets.

$ErrorActionPreference = "Stop"
$Root = Split-Path -Parent $MyInvocation.MyCommand.Path
Set-Location $Root
. (Join-Path $Root "scripts\icfcma-common.ps1")

$venvPython = Get-IcfcmaPython
if (-not (Test-Path $venvPython)) {
    Write-Host "Virtual environment is missing. Run START_ICFCMA.bat first."
    exit 1
}

$backupJson = & $venvPython (Join-IcfcmaPath $Root "scripts\icfcma_ops.py") backup
if ($LASTEXITCODE -ne 0) {
    Write-Host "Backup failed: $backupJson"
    exit 1
}

$backup = $backupJson | ConvertFrom-Json
Write-Host ("Backup created: " + $backup.filename)
Write-Host ("Size bytes: " + $backup.size_bytes)
Write-Host "The archive remains in the local data\backups directory."
exit 0

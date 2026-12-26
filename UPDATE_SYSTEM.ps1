# Update local ICFCMA 2027 dependencies and migrate the database.
# Compatible with Windows PowerShell 5.1.
# Does not merge main, deploy, or activate unapproved integrations.

$ErrorActionPreference = "Stop"
$Root = Split-Path -Parent $MyInvocation.MyCommand.Path
Set-Location $Root
. (Join-Path $Root "scripts\icfcma-common.ps1")

$branch = (git rev-parse --abbrev-ref HEAD).Trim()
if ($branch -ne "development") {
    Write-Host "UPDATE_SYSTEM.ps1 runs only on the development branch. Current branch: $branch"
    exit 1
}

$pythonCmd = Get-Command python -ErrorAction SilentlyContinue
if (-not $pythonCmd) {
    Write-Host "Python was not found on PATH."
    exit 1
}

$venvPython = Get-IcfcmaPython
if (-not (Test-Path $venvPython)) {
    Write-Host "Creating virtual environment..."
    & python -m venv .venv
}

Write-Host "Installing required dependencies..."
& $venvPython -m pip install -r (Join-IcfcmaPath $Root "requirements.txt")
if ($LASTEXITCODE -ne 0) {
    Write-Host "Dependency update failed."
    exit 1
}

Write-Host "Migrating the local database..."
$migrateJson = & $venvPython (Join-IcfcmaPath $Root "scripts\icfcma_ops.py") migrate
if ($LASTEXITCODE -ne 0) {
    Write-Host "Database migration failed: $migrateJson"
    exit 1
}

Write-Host "Update complete."
Write-Host $migrateJson
Write-Host "No public tunnel was started. Unapproved integrations were not activated."
exit 0

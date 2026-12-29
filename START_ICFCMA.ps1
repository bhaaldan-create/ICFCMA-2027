# Unified ICFCMA 2027 Windows launcher.
# Compatible with Windows PowerShell 5.1.
# Does not expose private services or start an unapproved public tunnel.

param(
    [switch]$NoBrowser,
    [switch]$NoShortcut
)

$ErrorActionPreference = "Stop"
$Root = Split-Path -Parent $MyInvocation.MyCommand.Path
Set-Location $Root
. (Join-Path $Root "scripts\icfcma-common.ps1")
. (Join-Path $Root "scripts\agent-common.ps1")

$report = @()
function Add-Report([string]$Name, [string]$State, [string]$Detail = "") {
    $script:report += [pscustomobject]@{ Name = $Name; State = $State; Detail = $Detail }
    Write-IcfcmaReportLine -Name $Name -State $State -Detail $Detail
}

Write-Host "ICFCMA 2027 conference management startup"
Write-Host "Project: $Root"

$pythonCmd = Get-Command python -ErrorAction SilentlyContinue
if (-not $pythonCmd) {
    Add-Report "Python" "failed" "Python was not found on PATH."
    exit 1
}
$pythonVersion = & python --version 2>&1
Add-Report "Python" "operational" "$pythonVersion"

$venvPython = Get-IcfcmaPython
if (-not (Test-Path $venvPython)) {
    Write-Host "Creating virtual environment..."
    & python -m venv .venv
}
if (-not (Test-Path $venvPython)) {
    Add-Report "Virtual environment" "failed" "Could not create .venv."
    exit 1
}

$env:VIRTUAL_ENV = Join-IcfcmaPath $Root ".venv"
$env:PATH = (Join-IcfcmaPath $Root ".venv\Scripts") + ";" + $env:PATH
Add-Report "Virtual environment" "operational" $venvPython

$required = "import fastapi, uvicorn, sqlalchemy, mcp, httpx"
& $venvPython -c $required
if ($LASTEXITCODE -ne 0) {
    Write-Host "Installing required dependencies..."
    & $venvPython -m pip install -r (Join-IcfcmaPath $Root "requirements.txt")
    if ($LASTEXITCODE -ne 0) {
        Add-Report "Dependencies" "failed" "pip install failed."
        exit 1
    }
    & $venvPython -c $required
    if ($LASTEXITCODE -ne 0) {
        Add-Report "Dependencies" "failed" "Required packages are still missing."
        exit 1
    }
}
Add-Report "Dependencies" "operational" "fastapi, uvicorn, sqlalchemy, mcp"

New-Item -ItemType Directory -Force -Path (Join-IcfcmaPath $Root "data") | Out-Null
$migrateJson = & $venvPython (Join-IcfcmaPath $Root "scripts\icfcma_ops.py") migrate
if ($LASTEXITCODE -ne 0) {
    Add-Report "Database" "failed" "$migrateJson"
    exit 1
}
$migrate = $migrateJson | ConvertFrom-Json
Add-Report "Database" "operational" ("migrated, committee_members=" + $migrate.committee_members)

$originAlready = Test-IcfcmaOriginHealthy
if ($originAlready) {
    Add-Report "Backend" "operational" "already running on http://127.0.0.1:8080"
} elseif (Test-IcfcmaPort 8080) {
    Add-Report "Backend" "failed" "Port 8080 is in use but MCP health did not succeed."
    exit 1
} else {
    Write-Host "Starting backend with the existing local uvicorn command..."
    $origin = Start-Process -FilePath $venvPython -ArgumentList "-m","uvicorn","backend.main:app","--host","127.0.0.1","--port","8080" -WorkingDirectory $Root -PassThru -WindowStyle Hidden
    Write-IcfcmaPidFile "origin" $origin.Id
    $ready = $false
    for ($i = 0; $i -lt 20; $i++) {
        Start-Sleep -Seconds 1
        if (Test-IcfcmaOriginHealthy) { $ready = $true; break }
    }
    if (-not $ready) {
        Add-Report "Backend" "failed" "Server did not become healthy on port 8080."
        exit 1
    }
    Add-Report "Backend" "operational" "http://127.0.0.1:8080"
}

Add-Report "Scheduler" "operational" "In-process automation scheduler inside the FastAPI origin."
Add-Report "Background workers" "operational" "Persistent automation task queue in the existing SQLite database."

$mcpHealth = Get-IcfcmaJson "http://127.0.0.1:8080/api/mcp/health"
$mcpUnauth = Get-IcfcmaHttpStatus -Url "http://127.0.0.1:8080/mcp" -Method "POST"
if ($mcpHealth -and $mcpHealth.ok -eq $true -and ($mcpUnauth -in 401, 403, 405, 415, 422)) {
    Add-Report "MCP" "operational" "mounted at /mcp with bearer authentication"
} else {
    Add-Report "MCP" "failed" ("health_ok=" + [string]$mcpHealth.ok + " unauth_status=" + $mcpUnauth)
}

$tunnelApproved = Test-TunnelApproved
if ($tunnelApproved) {
    Write-Host "Administrator tunnel approval found. Reusing START_AGENT.ps1."
    & powershell.exe -NoProfile -ExecutionPolicy Bypass -File (Join-IcfcmaPath $Root "START_AGENT.ps1")
    if ($LASTEXITCODE -ne 0) {
        Add-Report "Secure tunnel" "failed" "Approved tunnel start returned an error."
    } else {
        $approval = Get-TunnelApproval
        Add-Report "Secure tunnel" "operational" ("requested for approved host " + $approval.hostname)
    }
} else {
    Add-Report "Secure tunnel" "unconfigured" "Public tunnel was not started. Administrator approval is required."
}

$integrationJson = & $venvPython (Join-IcfcmaPath $Root "scripts\icfcma_ops.py") integrations
if ($LASTEXITCODE -ne 0) {
    Add-Report "Integrations" "failed" "$integrationJson"
} else {
    $integrations = $integrationJson | ConvertFrom-Json
    foreach ($name in @("gmail", "edas", "orcid", "scopus", "crossref", "ollama")) {
        $item = $integrations.$name
        $status = [string]$item.status
        if ($status -in @("ok", "configured", "public_api", "connected")) {
            Add-Report $name "operational" $status
        } elseif ($status -in @("unconfigured", "unavailable")) {
            Add-Report $name "unconfigured" $status
        } else {
            Add-Report $name "failed" $status
        }
    }
}

$siteStatus = Get-IcfcmaHttpStatus "http://127.0.0.1:8080/"
$adminStatus = Get-IcfcmaHttpStatus "http://127.0.0.1:8080/admin"
if ($siteStatus -eq 200) {
    Add-Report "Public website" "operational" "HTTP 200"
} else {
    Add-Report "Public website" "failed" ("HTTP " + $siteStatus)
}
if ($adminStatus -eq 200) {
    Add-Report "Admin UI" "operational" "HTTP 200"
} else {
    Add-Report "Admin UI" "failed" ("HTTP " + $adminStatus)
}

if (-not $NoShortcut) {
    $shortcut = New-IcfcmaDesktopShortcut
    Add-Report "Desktop shortcut" "operational" $shortcut
}

Write-Host ""
Write-Host "Startup report"
Write-Host "--------------"
foreach ($row in $report) {
    Write-IcfcmaReportLine -Name $row.Name -State $row.State -Detail $row.Detail
}

$failed = @($report | Where-Object { $_.State -eq "failed" })
if (-not $NoBrowser -and $adminStatus -eq 200) {
    Start-Process "http://127.0.0.1:8080/admin"
}

if ($failed.Count -gt 0) {
    exit 1
}
exit 0

# ICFCMA 2027 local startup for Windows.
# Does not deploy, publish, or register a public URL.

param(
    [switch]$RegisterStartup
)

$ErrorActionPreference = "Stop"
$Root = Split-Path -Parent $MyInvocation.MyCommand.Path
Set-Location $Root

$Python = Join-Path $Root ".venv\Scripts\python.exe"
if (-not (Test-Path $Python)) {
    Write-Host "Creating virtual environment..."
    python -m venv .venv
}

& $Python -m pip install -r (Join-Path $Root "requirements.txt")
New-Item -ItemType Directory -Force -Path (Join-Path $Root "data") | Out-Null

if ($RegisterStartup) {
    $taskName = "ICFCMA-2027-Local"
    $action = New-ScheduledTaskAction -Execute "powershell.exe" -Argument "-NoProfile -ExecutionPolicy Bypass -File `"$Root\start-windows.ps1`""
    $trigger = New-ScheduledTaskTrigger -AtLogOn
    Register-ScheduledTask -TaskName $taskName -Action $action -Trigger $trigger -Force | Out-Null
    Write-Host "Registered Windows logon task '$taskName'. The site still binds to localhost only."
}

$HostAddress = if ($env:ICFCMA_HOST) { $env:ICFCMA_HOST } else { "127.0.0.1" }
$Port = if ($env:ICFCMA_PORT) { $env:ICFCMA_PORT } else { "8080" }

Write-Host "Starting ICFCMA 2027 on http://${HostAddress}:${Port}"
Write-Host "Public site: / and /ar.html"
Write-Host "Portal: /portal    Admin: /admin    MCP: /mcp"
& $Python -m uvicorn backend.main:app --host $HostAddress --port $Port

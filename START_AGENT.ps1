# Start the local MCP origin and restricted gateway.
# Public Cloudflare Tunnel exposure starts only after administrator approval.

$ErrorActionPreference = "Stop"
$Root = Split-Path -Parent $MyInvocation.MyCommand.Path
Set-Location $Root
. (Join-Path $Root "scripts\agent-common.ps1")

$Python = Get-PythonExe
New-Item -ItemType Directory -Force -Path (Join-Path $Root "data") | Out-Null

$cloudflared = Find-Cloudflared
if (-not $cloudflared) {
    Write-CloudflaredInstallHelp
} else {
    Write-Host "cloudflared found: $cloudflared"
}

if (-not (Test-LocalPort 8080)) {
    Write-Host "Starting local origin on http://127.0.0.1:8080"
    $origin = Start-Process -FilePath $Python -ArgumentList "-m","uvicorn","backend.main:app","--host","127.0.0.1","--port","8080" -WorkingDirectory $Root -PassThru -WindowStyle Hidden
    Write-PidFile "origin" $origin.Id
    Start-Sleep -Seconds 2
} else {
    Write-Host "Local origin already listening on 127.0.0.1:8080"
}

if (-not (Test-LocalPort 8081)) {
    Write-Host "Starting restricted gateway on http://127.0.0.1:8081"
    $env:ICFCMA_ORIGIN_URL = "http://127.0.0.1:8080"
    $gateway = Start-Process -FilePath $Python -ArgumentList "-m","uvicorn","backend.public_gateway:app","--host","127.0.0.1","--port","8081" -WorkingDirectory $Root -PassThru -WindowStyle Hidden
    Write-PidFile "gateway" $gateway.Id
    Start-Sleep -Seconds 2
} else {
    Write-Host "Restricted gateway already listening on 127.0.0.1:8081"
}

Write-Host "Local conference site remains on http://127.0.0.1:8080/"
Write-Host "Local MCP remains on http://127.0.0.1:8080/mcp"
Write-Host "Gateway MCP is http://127.0.0.1:8081/mcp and is bound to localhost only."

if (-not (Test-TunnelApproved)) {
    Write-Host "Public tunnel was not started."
    Write-Host "Administrator approval is required in data\tunnel-approval.json before any public HTTPS exposure."
    Write-Host "Review deploy\cloudflared\config.yml.example and CHATGPT_REMOTE_CONNECTION.md."
    exit 0
}

if (-not $cloudflared) {
    Write-Host "Approval is present, but cloudflared is missing. Public tunnel was not started."
    exit 1
}

$approval = Get-TunnelApproval
if (-not $approval.tunnel_id) {
    Write-Host "Approval file is missing tunnel_id. Public tunnel was not started."
    exit 1
}

$cred = Join-Path $env:USERPROFILE ".cloudflared\$($approval.tunnel_id).json"
if (-not (Test-Path $cred)) {
    Write-Host "Named tunnel credentials were not found in the user .cloudflared directory."
    Write-Host "Public tunnel was not started."
    exit 1
}

$hostname = [string]$approval.hostname
Write-Host "Administrator approval found for named host. Restarting origin with HTTPS issuer metadata."

Stop-AgentProcess "origin"
Get-NetTCPConnection -State Listen -ErrorAction SilentlyContinue |
    Where-Object { $_.LocalPort -eq 8080 } |
    ForEach-Object { Stop-Process -Id $_.OwningProcess -Force -ErrorAction SilentlyContinue }
Start-Sleep -Seconds 1

$env:ICFCMA_PUBLIC_BASE_URL = "https://$hostname"
$env:ICFCMA_MCP_RESOURCE_URL = "https://$hostname/mcp"
$env:ICFCMA_ALLOWED_HOSTS = $hostname
$env:ICFCMA_PUBLIC_DEPLOYMENT = "true"

$origin = Start-Process -FilePath $Python -ArgumentList "-m","uvicorn","backend.main:app","--host","127.0.0.1","--port","8080" -WorkingDirectory $Root -PassThru -WindowStyle Hidden
Write-PidFile "origin" $origin.Id
Start-Sleep -Seconds 2

$configPath = Write-LocalTunnelConfig $approval
Write-Host "Starting named Cloudflare Tunnel for the approved hostname."
$tunnel = Start-Process -FilePath $cloudflared -ArgumentList "tunnel","--config",$configPath,"run",$approval.tunnel_name -WorkingDirectory $Root -PassThru -WindowStyle Hidden
Write-PidFile "tunnel" $tunnel.Id
Write-Host "Requested HTTPS MCP endpoint: https://$hostname/mcp"
Write-Host "Run TEST_AGENT.ps1 after the tunnel reports healthy connections."

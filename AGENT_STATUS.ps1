# Report local agent, gateway, and tunnel status without printing secrets.

$ErrorActionPreference = "Stop"
$Root = Split-Path -Parent $MyInvocation.MyCommand.Path
Set-Location $Root
. (Join-Path $Root "scripts\agent-common.ps1")

$cloudflared = Find-Cloudflared
$approval = Get-TunnelApproval
$approved = Test-TunnelApproved
$originUp = Test-LocalPort 8080
$gatewayUp = Test-LocalPort 8081
$tunnelPid = Read-PidFile "tunnel"
$tunnelUp = $tunnelPid -and (Test-PidRunning $tunnelPid)

Write-Host "ICFCMA 2027 agent status"
Write-Host "Branch: $((git rev-parse --abbrev-ref HEAD).Trim())"
Write-Host "cloudflared installed: $([bool]$cloudflared)"
if ($cloudflared) { Write-Host "cloudflared path: $cloudflared" }
Write-Host "Administrator tunnel approval: $approved"
Write-Host "Local origin 127.0.0.1:8080: $originUp"
Write-Host "Restricted gateway 127.0.0.1:8081: $gatewayUp"
Write-Host "Named tunnel process: $tunnelUp"

if ($originUp) {
    try {
        $health = Invoke-RestMethod -Uri "http://127.0.0.1:8080/api/mcp/health" -TimeoutSec 5
        Write-Host "Local MCP health: ok=$($health.ok) public_deployment=$($health.public_deployment)"
        Write-Host "Local MCP resource: $($health.resource)"
    } catch {
        Write-Host "Local MCP health: unavailable"
    }
}

if ($gatewayUp) {
    try {
        $gatewayHealth = Invoke-WebRequest -Uri "http://127.0.0.1:8081/api/mcp/health" -TimeoutSec 5 -UseBasicParsing
        Write-Host "Gateway MCP health HTTP: $($gatewayHealth.StatusCode)"
    } catch {
        Write-Host "Gateway MCP health: unavailable"
    }
    try {
        $blocked = Invoke-WebRequest -Uri "http://127.0.0.1:8081/admin" -TimeoutSec 5 -UseBasicParsing
        Write-Host "Gateway /admin HTTP: $($blocked.StatusCode)"
    } catch {
        if ($_.Exception.Response) {
            Write-Host "Gateway /admin HTTP: $([int]$_.Exception.Response.StatusCode)"
        } else {
            Write-Host "Gateway /admin: blocked or unreachable"
        }
    }
}

if ($tunnelUp -and $approved) {
    $endpoint = "https://$($approval.hostname)/mcp"
    Write-Host "Configured HTTPS MCP endpoint: $endpoint"
    try {
        $remote = Invoke-RestMethod -Uri "https://$($approval.hostname)/api/mcp/health" -TimeoutSec 10
        Write-Host "Remote MCP health: ok=$($remote.ok) public_deployment=$($remote.public_deployment)"
    } catch {
        Write-Host "Remote HTTPS health check failed. Do not treat the endpoint as verified."
    }
} else {
    Write-Host "Public HTTPS MCP endpoint: not activated"
}

Write-Host "ChatGPT remote connectivity: not claimed until a real remote connection is verified."

# Stop the restricted gateway and Cloudflare Tunnel.
# The local conference origin on port 8080 is left running unless -StopOrigin is set.

param(
    [switch]$StopOrigin
)

$ErrorActionPreference = "Stop"
$Root = Split-Path -Parent $MyInvocation.MyCommand.Path
Set-Location $Root
. (Join-Path $Root "scripts\agent-common.ps1")

Stop-AgentProcess "tunnel"
Get-Process cloudflared -ErrorAction SilentlyContinue | Stop-Process -Force -ErrorAction SilentlyContinue
Stop-AgentProcess "gateway"

if (Test-LocalPort 8081) {
    Get-NetTCPConnection -State Listen -ErrorAction SilentlyContinue |
        Where-Object { $_.LocalPort -eq 8081 } |
        ForEach-Object { Stop-Process -Id $_.OwningProcess -Force -ErrorAction SilentlyContinue }
}

if ($StopOrigin) {
    Stop-AgentProcess "origin"
    Write-Host "Stopped tunnel, gateway, and local origin."
} else {
    Write-Host "Stopped tunnel and restricted gateway. Local site on port 8080 was left running."
}

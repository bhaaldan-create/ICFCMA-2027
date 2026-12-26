# Stop ICFCMA 2027 local services started by the unified launcher.
# Compatible with Windows PowerShell 5.1.
# Does not stop Ollama or delete conference data.

$ErrorActionPreference = "Stop"
$Root = Split-Path -Parent $MyInvocation.MyCommand.Path
Set-Location $Root
. (Join-Path $Root "scripts\icfcma-common.ps1")
. (Join-Path $Root "scripts\agent-common.ps1")

Write-Host "Stopping ICFCMA 2027 services"

Stop-AgentProcess "tunnel"
Get-Process cloudflared -ErrorAction SilentlyContinue | Stop-Process -Force -ErrorAction SilentlyContinue

$gatewayPid = Read-IcfcmaPidFile "gateway"
if (-not $gatewayPid) { $gatewayPid = Read-PidFile "gateway" }
Stop-IcfcmaPid $gatewayPid
Stop-AgentProcess "gateway"
foreach ($pidValue in (Get-IcfcmaPortPids 8081)) {
    Stop-IcfcmaPid $pidValue
}

$originPid = Read-IcfcmaPidFile "origin"
if (-not $originPid) { $originPid = Read-PidFile "origin" }
Stop-IcfcmaPid $originPid
Stop-AgentProcess "origin"
foreach ($pidValue in (Get-IcfcmaPortPids 8080)) {
    Stop-IcfcmaPid $pidValue
}

Start-Sleep -Seconds 1
$originUp = Test-IcfcmaPort 8080
$gatewayUp = Test-IcfcmaPort 8081
if ($originUp -or $gatewayUp) {
    Write-Host "Shutdown incomplete. origin_listening=$originUp gateway_listening=$gatewayUp"
    exit 1
}

Write-Host "Stopped backend, MCP, gateway, and tunnel processes."
Write-Host "Ollama was left running because it is a separate local service."
Write-Host "Conference data in data\ was not deleted."
exit 0

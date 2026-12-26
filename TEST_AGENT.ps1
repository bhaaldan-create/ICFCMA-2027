# Verify local website, MCP auth, gateway isolation, and HTTPS only if the tunnel is active.
# Does not print tokens, passwords, or administrator credentials.

$ErrorActionPreference = "Stop"
$Root = Split-Path -Parent $MyInvocation.MyCommand.Path
Set-Location $Root
. (Join-Path $Root "scripts\agent-common.ps1")

$failures = @()

function Assert-True([bool]$Condition, [string]$Message) {
    if ($Condition) {
        Write-Host "PASS  $Message"
    } else {
        Write-Host "FAIL  $Message"
        $script:failures += $Message
    }
}

function Get-StatusCode([string]$Url, [string]$Method = "GET") {
    try {
        $response = Invoke-WebRequest -Uri $Url -Method $Method -TimeoutSec 10 -UseBasicParsing -MaximumRedirection 0
        return [int]$response.StatusCode
    } catch {
        if ($_.Exception.Response) {
            return [int]$_.Exception.Response.StatusCode
        }
        return 0
    }
}

Write-Host "ICFCMA 2027 agent tests"
$cloudflared = Find-Cloudflared
Write-Host "cloudflared installed: $([bool]$cloudflared)"

Assert-True (Test-LocalPort 8080) "Local origin is listening on 8080"

$english = Invoke-WebRequest -Uri "http://127.0.0.1:8080/" -TimeoutSec 10 -UseBasicParsing
$arabic = Invoke-WebRequest -Uri "http://127.0.0.1:8080/ar.html" -TimeoutSec 10 -UseBasicParsing
Assert-True ($english.StatusCode -eq 200 -and $english.Content -match "From Application to Impact") "English conference website is functional"
Assert-True ($arabic.StatusCode -eq 200 -and $arabic.Content -match "جامعة المعارف") "Arabic conference website is functional"

$health = Invoke-RestMethod -Uri "http://127.0.0.1:8080/api/mcp/health" -TimeoutSec 10
Assert-True ($health.ok -eq $true) "Local MCP health reports ok"
Assert-True ($health.resource -like "*/mcp") "Local MCP resource metadata is present"

$meta = Invoke-RestMethod -Uri "http://127.0.0.1:8080/.well-known/oauth-authorization-server" -TimeoutSec 10
Assert-True ($meta.code_challenge_methods_supported -contains "S256") "OAuth metadata advertises PKCE S256"
Assert-True ($meta.authorization_endpoint -like "*/oauth/authorize") "OAuth authorization endpoint is advertised"

$unauth = Get-StatusCode "http://127.0.0.1:8080/mcp" "POST"
Assert-True ($unauth -in 401, 403, 405, 415, 422) "Unauthenticated local MCP access is rejected"

if (-not (Test-LocalPort 8081)) {
    Write-Host "Restricted gateway is not running. Starting it for isolation tests."
    $Python = Get-PythonExe
    $env:ICFCMA_ORIGIN_URL = "http://127.0.0.1:8080"
    $gateway = Start-Process -FilePath $Python -ArgumentList "-m","uvicorn","backend.public_gateway:app","--host","127.0.0.1","--port","8081" -WorkingDirectory $Root -PassThru -WindowStyle Hidden
    Write-PidFile "gateway" $gateway.Id
    Start-Sleep -Seconds 2
}

Assert-True (Test-LocalPort 8081) "Restricted gateway is listening on localhost:8081"
Assert-True ((Get-StatusCode "http://127.0.0.1:8081/api/mcp/health") -eq 200) "Gateway exposes MCP health"
Assert-True ((Get-StatusCode "http://127.0.0.1:8081/.well-known/oauth-protected-resource") -eq 200) "Gateway exposes OAuth protected-resource metadata"
Assert-True ((Get-StatusCode "http://127.0.0.1:8081/oauth/authorize") -in 200, 400, 422) "Gateway exposes OAuth authorize"
Assert-True ((Get-StatusCode "http://127.0.0.1:8081/admin") -eq 404) "Gateway blocks /admin"
Assert-True ((Get-StatusCode "http://127.0.0.1:8081/portal") -eq 404) "Gateway blocks /portal"
Assert-True ((Get-StatusCode "http://127.0.0.1:8081/api/admin/audit") -eq 404) "Gateway blocks administrative APIs"
Assert-True ((Get-StatusCode "http://127.0.0.1:8081/api/docs") -eq 404) "Gateway blocks API docs"
Assert-True ((Get-StatusCode "http://127.0.0.1:8081/") -eq 404) "Gateway does not publish the conference homepage"
Assert-True ((Get-StatusCode "http://127.0.0.1:8081/static/admin/admin.js") -eq 404) "Gateway blocks admin static files"
Assert-True ((Get-StatusCode "http://127.0.0.1:8081/api/tags") -eq 404) "Gateway does not expose Ollama"

$gatewayUnauth = Get-StatusCode "http://127.0.0.1:8081/mcp" "POST"
Assert-True ($gatewayUnauth -in 401, 403, 405, 415, 422) "Unauthenticated gateway MCP access is rejected"

if ((Test-TunnelApproved) -and (Read-PidFile "tunnel") -and (Test-PidRunning (Read-PidFile "tunnel"))) {
    $approval = Get-TunnelApproval
    $base = "https://$($approval.hostname)"
    Write-Host "Testing approved HTTPS endpoint $base"
    try {
        $remoteHealth = Invoke-RestMethod -Uri "$base/api/mcp/health" -TimeoutSec 15
        Assert-True ($remoteHealth.ok -eq $true) "HTTPS MCP health reports ok"
        $remoteMeta = Invoke-RestMethod -Uri "$base/.well-known/oauth-authorization-server" -TimeoutSec 15
        Assert-True ($remoteMeta.issuer -eq $base) "HTTPS OAuth issuer matches the approved host"
        Assert-True ($remoteMeta.code_challenge_methods_supported -contains "S256") "HTTPS OAuth metadata advertises S256"
        $resource = Invoke-RestMethod -Uri "$base/.well-known/oauth-protected-resource" -TimeoutSec 15
        Assert-True ($resource.resource -eq "$base/mcp") "HTTPS protected-resource metadata points at /mcp"
        Assert-True ((Get-StatusCode "$base/admin") -eq 404) "Public tunnel blocks /admin"
        Assert-True ((Get-StatusCode "$base/portal") -eq 404) "Public tunnel blocks /portal"
        Assert-True ((Get-StatusCode "$base/api/docs") -eq 404) "Public tunnel blocks API docs"
        $remoteUnauth = Get-StatusCode "$base/mcp" "POST"
        Assert-True ($remoteUnauth -in 401, 403, 405, 415, 422) "Unauthenticated HTTPS MCP access is rejected"
    } catch {
        Assert-True $false "Approved HTTPS endpoint checks failed"
    }
} else {
    Write-Host "SKIP  Public HTTPS endpoint tests: tunnel is not approved and active"
    Write-Host "Public HTTPS MCP endpoint: not activated"
}

if ($failures.Count -gt 0) {
    Write-Host "Agent tests failed: $($failures.Count)"
    exit 1
}

Write-Host "Agent tests passed."
Write-Host "ChatGPT remote connectivity was not claimed."
exit 0

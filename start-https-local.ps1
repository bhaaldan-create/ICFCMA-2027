# Optional local HTTPS for development. Does not deploy a public hostname.
# Provide certificate files through ICFCMA_TLS_CERTFILE and ICFCMA_TLS_KEYFILE.

$ErrorActionPreference = "Stop"
$Root = Split-Path -Parent $MyInvocation.MyCommand.Path
Set-Location $Root

$Python = Join-Path $Root ".venv\Scripts\python.exe"
if (-not (Test-Path $Python)) {
    python -m venv .venv
}
& $Python -m pip install -r (Join-Path $Root "requirements.txt")

$Cert = $env:ICFCMA_TLS_CERTFILE
$Key = $env:ICFCMA_TLS_KEYFILE
if (-not $Cert -or -not $Key -or -not (Test-Path $Cert) -or -not (Test-Path $Key)) {
    Write-Host "Set ICFCMA_TLS_CERTFILE and ICFCMA_TLS_KEYFILE to existing certificate files."
    Write-Host "Public HTTPS deployment still requires explicit approval."
    exit 1
}

$HostAddress = if ($env:ICFCMA_HOST) { $env:ICFCMA_HOST } else { "127.0.0.1" }
$Port = if ($env:ICFCMA_PORT) { $env:ICFCMA_PORT } else { "8443" }
Write-Host "Starting local HTTPS on https://${HostAddress}:${Port} (not a public deployment)"
& $Python -m uvicorn backend.main:app --host $HostAddress --port $Port --ssl-certfile $Cert --ssl-keyfile $Key

# Shared helpers for the ICFCMA ChatGPT agent tunnel scripts.
# This file does not start a public tunnel by itself.

$ErrorActionPreference = "Stop"

function Get-AgentRoot {
    if ($PSScriptRoot) {
        return (Split-Path -Parent $PSScriptRoot)
    }
    return (Get-Location).Path
}

function Find-Cloudflared {
    $command = Get-Command cloudflared -ErrorAction SilentlyContinue
    if ($command -and $command.Source) {
        return $command.Source
    }
    $candidates = @(
        "$env:ProgramFiles\cloudflared\cloudflared.exe",
        "${env:ProgramFiles(x86)}\cloudflared\cloudflared.exe",
        "$env:LOCALAPPDATA\cloudflared\cloudflared.exe",
        "$env:USERPROFILE\cloudflared.exe",
        (Join-Path (Get-AgentRoot) "cloudflared.exe")
    )
    foreach ($candidate in $candidates) {
        if ($candidate -and (Test-Path $candidate)) {
            return $candidate
        }
    }
    return $null
}

function Write-CloudflaredInstallHelp {
    Write-Host "cloudflared is not installed."
    Write-Host "Install it on Windows with one of these methods, then reopen the terminal:"
    Write-Host "  winget install --id Cloudflare.cloudflared --exact"
    Write-Host "  or download the official Windows installer from Cloudflare."
    Write-Host "See deploy\cloudflared\INSTALL_WINDOWS.md"
    Write-Host "Do not start a public tunnel until an administrator approves the configuration."
}

function Get-TunnelApproval {
    $path = Join-Path (Get-AgentRoot) "data\tunnel-approval.json"
    if (-not (Test-Path $path)) {
        return $null
    }
    try {
        return Get-Content -Raw -Path $path | ConvertFrom-Json
    } catch {
        return $null
    }
}

function Test-TunnelApproved {
    $approval = Get-TunnelApproval
    if (-not $approval) { return $false }
    if (-not $approval.approved) { return $false }
    if (-not $approval.hostname) { return $false }
    if ($approval.hostname -match "example\.edu|localhost|127\.0\.0\.1") { return $false }
    if (-not $approval.tunnel_name) { return $false }
    return $true
}

function Get-PidFile([string]$Name) {
    return (Join-Path (Get-AgentRoot) "data\agent-$Name.pid")
}

function Read-PidFile([string]$Name) {
    $path = Get-PidFile $Name
    if (-not (Test-Path $path)) { return $null }
    $raw = (Get-Content -Path $path -ErrorAction SilentlyContinue | Select-Object -First 1)
    if (-not $raw) { return $null }
    $parsed = 0
    if ([int]::TryParse($raw.Trim(), [ref]$parsed)) { return $parsed }
    return $null
}

function Write-PidFile([string]$Name, [int]$ProcessId) {
    $dir = Join-Path (Get-AgentRoot) "data"
    New-Item -ItemType Directory -Force -Path $dir | Out-Null
    Set-Content -Path (Get-PidFile $Name) -Value $ProcessId -Encoding ascii
}

function Test-PidRunning([int]$ProcessId) {
    if (-not $ProcessId) { return $false }
    try {
        $null = Get-Process -Id $ProcessId -ErrorAction Stop
        return $true
    } catch {
        return $false
    }
}

function Test-LocalPort([int]$Port) {
    $conn = Get-NetTCPConnection -State Listen -ErrorAction SilentlyContinue |
        Where-Object { $_.LocalPort -eq $Port -and $_.LocalAddress -in @("127.0.0.1", "::1", "0.0.0.0") }
    return [bool]$conn
}

function Stop-AgentProcess([string]$Name) {
    $processId = Read-PidFile $Name
    if ($processId -and (Test-PidRunning $processId)) {
        Stop-Process -Id $processId -Force -ErrorAction SilentlyContinue
        Start-Sleep -Milliseconds 400
    }
    $path = Get-PidFile $Name
    if (Test-Path $path) {
        Remove-Item $path -Force -ErrorAction SilentlyContinue
    }
}

function Get-PythonExe {
    $python = Join-Path (Get-AgentRoot) ".venv\Scripts\python.exe"
    if (-not (Test-Path $python)) {
        throw "Virtual environment is missing. Run start-windows.ps1 once to create it."
    }
    return $python
}

function Write-LocalTunnelConfig($Approval) {
    $root = Get-AgentRoot
    $configPath = Join-Path $root "deploy\cloudflared\config.yml"
    $cred = Join-Path $env:USERPROFILE ".cloudflared\$($Approval.tunnel_id).json"
    $hostname = [string]$Approval.hostname
    $tunnelId = [string]$Approval.tunnel_id
    @"
tunnel: $tunnelId
credentials-file: $cred

ingress:
  - hostname: $hostname
    path: ^/mcp(/.*)?$
    service: http://127.0.0.1:8081
  - hostname: $hostname
    path: ^/\.well-known/(oauth-authorization-server|openid-configuration|oauth-protected-resource|oauth-protected-resource/mcp)$
    service: http://127.0.0.1:8081
  - hostname: $hostname
    path: ^/oauth/(authorize|token|register)$
    service: http://127.0.0.1:8081
  - hostname: $hostname
    path: ^/api/mcp/health$
    service: http://127.0.0.1:8081
  - hostname: $hostname
    path: ^/static/oauth/oauth\.css$
    service: http://127.0.0.1:8081
  - hostname: $hostname
    service: http_status:404
  - service: http_status:404
"@ | Set-Content -Path $configPath -Encoding ascii
    return $configPath
}

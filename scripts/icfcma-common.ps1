# Shared Windows helpers for ICFCMA 2027 launchers.
# Compatible with Windows PowerShell 5.1.

$ErrorActionPreference = "Stop"

function Get-IcfcmaRoot {
    if ($PSScriptRoot) {
        $scriptDir = $PSScriptRoot
        if ((Split-Path -Leaf $scriptDir) -eq "scripts") {
            return (Split-Path -Parent $scriptDir)
        }
        return $scriptDir
    }
    return (Get-Location).Path
}

function Join-IcfcmaPath {
    param(
        [Parameter(Mandatory = $true)][string]$Root,
        [Parameter(Mandatory = $true)][string]$Relative
    )
    return [System.IO.Path]::Combine($Root, $Relative)
}

function Get-IcfcmaPython {
    $root = Get-IcfcmaRoot
    return (Join-IcfcmaPath $root ".venv\Scripts\python.exe")
}

function Test-IcfcmaPort {
    param([Parameter(Mandatory = $true)][int]$Port)
    try {
        $conn = Get-NetTCPConnection -State Listen -ErrorAction SilentlyContinue |
            Where-Object { $_.LocalPort -eq $Port }
        if ($conn) { return $true }
    } catch {
        # Fall back to netstat on older hosts or restricted sessions.
    }
    $lines = netstat -ano | Select-String -Pattern (":{0}\s" -f $Port)
    foreach ($line in $lines) {
        if ($line.Line -match "LISTENING") { return $true }
    }
    return $false
}

function Get-IcfcmaPortPids {
    param([Parameter(Mandatory = $true)][int]$Port)
    $pids = @()
    try {
        $conn = Get-NetTCPConnection -State Listen -ErrorAction SilentlyContinue |
            Where-Object { $_.LocalPort -eq $Port }
        foreach ($item in $conn) {
            if ($item.OwningProcess) { $pids += [int]$item.OwningProcess }
        }
    } catch {
    }
    if ($pids.Count -eq 0) {
        $lines = netstat -ano | Select-String -Pattern (":{0}\s" -f $Port)
        foreach ($line in $lines) {
            if ($line.Line -match "LISTENING\s+(\d+)\s*$") {
                $pids += [int]$Matches[1]
            }
        }
    }
    return ($pids | Select-Object -Unique)
}

function Get-IcfcmaPidFile {
    param([Parameter(Mandatory = $true)][string]$Name)
    return (Join-IcfcmaPath (Get-IcfcmaRoot) ("data\icfcma-" + $Name + ".pid"))
}

function Read-IcfcmaPidFile {
    param([Parameter(Mandatory = $true)][string]$Name)
    $path = Get-IcfcmaPidFile $Name
    if (-not (Test-Path $path)) { return $null }
    $raw = (Get-Content -Path $path -ErrorAction SilentlyContinue | Select-Object -First 1)
    if (-not $raw) { return $null }
    $parsed = 0
    if ([int]::TryParse($raw.Trim(), [ref]$parsed)) { return $parsed }
    return $null
}

function Write-IcfcmaPidFile {
    param(
        [Parameter(Mandatory = $true)][string]$Name,
        [Parameter(Mandatory = $true)][int]$ProcessId
    )
    $dataDir = Join-IcfcmaPath (Get-IcfcmaRoot) "data"
    New-Item -ItemType Directory -Force -Path $dataDir | Out-Null
    Set-Content -Path (Get-IcfcmaPidFile $Name) -Value $ProcessId -Encoding ASCII
}

function Test-IcfcmaPidRunning {
    param([int]$ProcessId)
    if (-not $ProcessId) { return $false }
    try {
        $null = Get-Process -Id $ProcessId -ErrorAction Stop
        return $true
    } catch {
        return $false
    }
}

function Stop-IcfcmaPid {
    param([int]$ProcessId)
    if ($ProcessId -and (Test-IcfcmaPidRunning $ProcessId)) {
        Stop-Process -Id $ProcessId -Force -ErrorAction SilentlyContinue
        Start-Sleep -Milliseconds 400
    }
}

function Get-IcfcmaHttpStatus {
    param(
        [Parameter(Mandatory = $true)][string]$Url,
        [string]$Method = "GET"
    )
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

function Get-IcfcmaJson {
    param([Parameter(Mandatory = $true)][string]$Url)
    try {
        return Invoke-RestMethod -Uri $Url -TimeoutSec 10
    } catch {
        return $null
    }
}

function Test-IcfcmaOriginHealthy {
    $health = Get-IcfcmaJson "http://127.0.0.1:8080/api/mcp/health"
    if ($health -and $health.ok -eq $true) { return $true }
    return $false
}

function Write-IcfcmaReportLine {
    param(
        [Parameter(Mandatory = $true)][string]$Name,
        [Parameter(Mandatory = $true)][string]$State,
        [string]$Detail = ""
    )
    $label = $State.ToUpper()
    if ($Detail) {
        Write-Host ("[{0}] {1}: {2}" -f $label, $Name, $Detail)
    } else {
        Write-Host ("[{0}] {1}" -f $label, $Name)
    }
}

function New-IcfcmaDesktopShortcut {
    $root = Get-IcfcmaRoot
    $desktop = [Environment]::GetFolderPath("Desktop")
    $shortcutPath = Join-IcfcmaPath $desktop "ICFCMA 2027 - Conference Management.lnk"
    $masterLauncher = Join-IcfcmaPath (Split-Path -Parent $root) "START_CONFERENCE.bat"
    if ((Split-Path -Leaf $root) -eq "ICFCMA-2027" -and (Test-Path -LiteralPath $masterLauncher)) {
        $target = $masterLauncher
        $working = Split-Path -Parent $root
    } else {
        $target = Join-IcfcmaPath $root "START_ICFCMA.bat"
        $working = $root
    }
    $shell = New-Object -ComObject WScript.Shell
    $shortcut = $shell.CreateShortcut($shortcutPath)
    # WScript.Shell rejects some Unicode targets. Launch through cmd.exe instead.
    $shortcut.TargetPath = Join-Path $env:SystemRoot "System32\cmd.exe"
    $shortcut.Arguments = '/c "' + $target + '"'
    $shortcut.WorkingDirectory = $working
    $shortcut.WindowStyle = 1
    $shortcut.Description = "Start the ICFCMA 2027 conference management system"
    $icon = Join-IcfcmaPath $root "logo.png"
    if (Test-Path $icon) {
        $shortcut.IconLocation = $icon
    }
    $shortcut.Save()
    return $shortcutPath
}

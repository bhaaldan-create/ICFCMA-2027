# Report ICFCMA 2027 service and integration status without printing secrets.
# Compatible with Windows PowerShell 5.1.

$ErrorActionPreference = "Stop"
$Root = Split-Path -Parent $MyInvocation.MyCommand.Path
Set-Location $Root
. (Join-Path $Root "scripts\icfcma-common.ps1")
. (Join-Path $Root "scripts\agent-common.ps1")

Write-Host "ICFCMA 2027 system status"
Write-Host ("Branch: " + ((git rev-parse --abbrev-ref HEAD).Trim()))
Write-Host ("PowerShell: " + $PSVersionTable.PSVersion.ToString())

$venvPython = Get-IcfcmaPython
if (Test-Path $venvPython) {
    Write-IcfcmaReportLine "Virtual environment" "operational" $venvPython
} else {
    Write-IcfcmaReportLine "Virtual environment" "failed" "missing"
}

if (Test-IcfcmaOriginHealthy) {
    $health = Get-IcfcmaJson "http://127.0.0.1:8080/api/mcp/health"
    Write-IcfcmaReportLine "Backend" "operational" ("public_deployment=" + $health.public_deployment)
    Write-IcfcmaReportLine "MCP" "operational" $health.resource
} elseif (Test-IcfcmaPort 8080) {
    Write-IcfcmaReportLine "Backend" "failed" "port 8080 is listening but health failed"
    Write-IcfcmaReportLine "MCP" "failed" "origin unhealthy"
} else {
    Write-IcfcmaReportLine "Backend" "unconfigured" "not running"
    Write-IcfcmaReportLine "MCP" "unconfigured" "not running"
}

if (Test-IcfcmaOriginHealthy) {
    Write-IcfcmaReportLine "Scheduler" "operational" "in-process automation scheduler"
    Write-IcfcmaReportLine "Background workers" "operational" "persistent automation task queue"
} else {
    Write-IcfcmaReportLine "Scheduler" "unconfigured" "origin is not running"
    Write-IcfcmaReportLine "Background workers" "unconfigured" "origin is not running"
}

if (Test-TunnelApproved) {
    $approval = Get-TunnelApproval
    $tunnelPid = Read-PidFile "tunnel"
    if ($tunnelPid -and (Test-PidRunning $tunnelPid)) {
        Write-IcfcmaReportLine "Secure tunnel" "operational" $approval.hostname
    } else {
        Write-IcfcmaReportLine "Secure tunnel" "unconfigured" "approved but not running"
    }
} else {
    Write-IcfcmaReportLine "Secure tunnel" "unconfigured" "administrator approval is not present"
}

if (Test-IcfcmaPort 8081) {
    Write-IcfcmaReportLine "Local gateway" "operational" "127.0.0.1:8081"
} else {
    Write-IcfcmaReportLine "Local gateway" "unconfigured" "not running"
}

if (Test-Path $venvPython) {
    $integrationJson = & $venvPython (Join-IcfcmaPath $Root "scripts\icfcma_ops.py") integrations
    if ($LASTEXITCODE -eq 0) {
        $integrations = $integrationJson | ConvertFrom-Json
        foreach ($name in @("gmail", "edas", "orcid", "scopus", "crossref", "ollama")) {
            $item = $integrations.$name
            $status = [string]$item.status
            if ($status -in @("ok", "configured", "public_api")) {
                Write-IcfcmaReportLine $name "operational" $status
            } elseif ($status -in @("unconfigured", "unavailable")) {
                Write-IcfcmaReportLine $name "unconfigured" $status
            } else {
                Write-IcfcmaReportLine $name "failed" $status
            }
        }
    } else {
        Write-IcfcmaReportLine "Integrations" "failed" "$integrationJson"
    }
}

$shortcut = Join-IcfcmaPath ([Environment]::GetFolderPath("Desktop")) "ICFCMA 2027 - Conference Management.lnk"
if (Test-Path $shortcut) {
    Write-IcfcmaReportLine "Desktop shortcut" "operational" $shortcut
} else {
    Write-IcfcmaReportLine "Desktop shortcut" "unconfigured" "not created yet"
}

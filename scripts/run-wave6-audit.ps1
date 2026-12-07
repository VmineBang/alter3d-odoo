#Requires -Version 5.1
<#
.SYNOPSIS
    Runs the Wave 6 twelve-scenario reconciliation audit against the disposable alter3d_test database.
.DESCRIPTION
    Executes TestWave6ReconciliationAudit (addons/alter3d_analytics) through the odoo-test container and writes
    runtime/logs/wave6-reconciliation-audit.log with a commit-pinned evidence header. Run scripts/test-odoo.ps1
    first so alter3d_test already holds the full install. Refuses to stamp a log on a dirty working tree unless
    -AllowDirtyGit is passed for local WIP runs.
#>

[CmdletBinding()]
param(
    [switch]$AllowDirtyGit
)

Set-StrictMode -Version Latest
$ErrorActionPreference = "Stop"

$workspaceRoot = (Resolve-Path (Join-Path $PSScriptRoot "..")).Path
$envPath = Join-Path $workspaceRoot ".env"
$composeFile = Join-Path $workspaceRoot "compose.yaml"
if (-not (Test-Path $envPath)) { throw ".env is missing at $envPath." }

$envMap = @{}
foreach ($line in (Get-Content $envPath)) {
    if ($line -match '^\s*(#|$)') { continue }
    if ($line -match '^\s*([A-Za-z_][A-Za-z0-9_]*)\s*=\s*(.*)\s*$') { $envMap[$Matches[1]] = $Matches[2].Trim() }
}
$env:EVOLUTION_API_KEY = $envMap["EVOLUTION_API_KEY"]
$testDb = $envMap["ODOO_TEST_DB"]

function Protect-LogText {
    param([string]$Text)
    $clean = $Text
    foreach ($secretKey in @("POSTGRES_PASSWORD", "ODOO_ADMIN_PASSWD", "ODOO_SYNTHETIC_ADMIN_PASSWORD", "ODOO_SYNTHETIC_DEMO_PASSWORD", "EVOLUTION_API_KEY", "EVOLUTION_WEBHOOK_SECRET")) {
        if ($envMap.ContainsKey($secretKey) -and $envMap[$secretKey].Length -ge 4) {
            $clean = $clean.Replace($envMap[$secretKey], "[REDACTED_$secretKey]")
        }
    }
    return $clean
}

$stLines = @(& git -C $workspaceRoot status --porcelain | Where-Object { -not [string]::IsNullOrWhiteSpace($_) })
$isDirty = ($stLines.Count -gt 0)
if ($isDirty -and -not $AllowDirtyGit) {
    throw "Evidence Guard: refusing to stamp the audit log on a dirty working tree ($($stLines.Count) path(s)). Commit first or pass -AllowDirtyGit."
}
$sha = (& git -C $workspaceRoot rev-parse HEAD).Trim()
$treeSha = (& git -C $workspaceRoot rev-parse "HEAD^{tree}").Trim()
$gitStatus = if ($isDirty) { "dirty ($($stLines.Count) path(s))" } else { "clean" }

$prev = $ErrorActionPreference
$ErrorActionPreference = "Continue"
try {
    $output = & docker compose -f $composeFile --profile test run --rm --no-deps odoo-test `
        odoo -c /etc/odoo/odoo.conf -d $testDb -u alter3d_analytics --without-demo=True --test-enable `
        --test-tags "/alter3d_analytics:TestWave6ReconciliationAudit" --stop-after-init 2>&1 | ForEach-Object { $_.ToString() }
    $exitCode = $LASTEXITCODE
} finally {
    $ErrorActionPreference = $prev
}
$text = Protect-LogText ($output -join "`n")
$auditLines = @($text -split "`r?`n" | Where-Object { $_ -match 'WAVE6-AUDIT|odoo\.tests\.result' })

$tsUtc = (Get-Date).ToUniversalTime().ToString("yyyy-MM-ddTHH:mm:ssZ")
$header = "Candidate-SHA : $sha`nTree-SHA      : $treeSha`nGit-Status    : $gitStatus`nTimestamp-UTC : $tsUtc`nPhase         : wave6-reconciliation-audit ($testDb)`n---`n"
$logDir = Join-Path $workspaceRoot "runtime\logs"
if (-not (Test-Path $logDir)) { New-Item -ItemType Directory -Path $logDir -Force | Out-Null }
$logPath = Join-Path $logDir "wave6-reconciliation-audit.log"
[System.IO.File]::WriteAllText($logPath, ($header + ($auditLines -join "`n") + "`n"), [System.Text.UTF8Encoding]::new($false))

$summaryOk = $text -match 'WAVE6-AUDIT SUMMARY 12/12 PASS \| DRIFT=0\.00 DA \| PART_B_ROLLBACK=CLEAN'
$testsOk = $text -match '0 failed, 0 error\(s\) of [1-9]\d* tests'
if ($exitCode -ne 0 -or -not $summaryOk -or -not $testsOk) {
    Write-Host ($auditLines -join "`n")
    throw "Wave 6 reconciliation audit FAILED (exit $exitCode). See $logPath."
}
Write-Host "[PASS] 12/12 PASS | DRIFT=0.00 DA | PART_B_ROLLBACK=CLEAN  -> $logPath" -ForegroundColor Green
exit 0

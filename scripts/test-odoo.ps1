#Requires -Version 5.1
<#
.SYNOPSIS
    Runs the Phases 0-24 Odoo 19.0 test suite and idempotency upgrade check against isolated alter3d_test.
.DESCRIPTION
    Executes fresh install (-i <all Phase 0-24 alter3d_* modules> --without-demo=True --test-enable --stop-after-init)
    and idempotent upgrade (-u <all Phase 0-24 alter3d_* modules> --without-demo=True --test-enable --stop-after-init)
    across all 26 Phases 0-24 custom add-ons against the disposable alter3d_test database and
    alter3d_odoo_filestore_test volume.
    Asserts exit code 0, non-zero tests executed, 0 failed/0 error(s)/0 skipped, and zero ERROR/FAIL/Traceback lines.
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

if (-not (Test-Path $envPath)) {
    throw ".env is missing at $envPath."
}

$envMap = @{}
foreach ($line in (Get-Content $envPath)) {
    if ($line -match '^\s*(#|$)') { continue }
    if ($line -match '^\s*([A-Za-z_][A-Za-z0-9_]*)\s*=\s*(.*)\s*$') {
        $envMap[$Matches[1]] = $Matches[2].Trim()
    }
}
$needEvoKey = (-not $envMap.ContainsKey("EVOLUTION_API_KEY")) -or
    [string]::IsNullOrWhiteSpace($envMap["EVOLUTION_API_KEY"]) -or
    $envMap["EVOLUTION_API_KEY"].StartsWith("CHANGE_ME") -or
    ($envMap["EVOLUTION_API_KEY"] -eq "evolution_local_dry_run_placeholder")
if ($needEvoKey) {
    $rngBytes = New-Object byte[] 16
    $rng = [System.Security.Cryptography.RandomNumberGenerator]::Create()
    try { $rng.GetBytes($rngBytes) } finally { $rng.Dispose() }
    $genEvoKey = -join ($rngBytes | ForEach-Object { $_.ToString("x2") })
    $envMap["EVOLUTION_API_KEY"] = $genEvoKey
    $rawDotEnv = [System.IO.File]::ReadAllText($envPath).Replace("`r`n", "`n")
    if ($rawDotEnv -match '(?m)^\s*EVOLUTION_API_KEY\s*=.*$') {
        $rawDotEnv = [regex]::Replace($rawDotEnv, '(?m)^\s*EVOLUTION_API_KEY\s*=.*$', "EVOLUTION_API_KEY=$genEvoKey")
    } else {
        if (-not $rawDotEnv.EndsWith("`n")) { $rawDotEnv += "`n" }
        $rawDotEnv += "EVOLUTION_API_KEY=$genEvoKey`n"
    }
    [System.IO.File]::WriteAllText($envPath, $rawDotEnv, [System.Text.UTF8Encoding]::new($false))
}
$env:EVOLUTION_API_KEY = $envMap["EVOLUTION_API_KEY"]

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

function Invoke-DockerCommand {
    param([string[]]$DockerArgs, [switch]$AllowNonZero)
    $prev = $ErrorActionPreference
    $ErrorActionPreference = "Continue"
    try {
        $output = & docker @DockerArgs 2>&1 | ForEach-Object { $_.ToString() }
        $exitCode = $LASTEXITCODE
    } finally {
        $ErrorActionPreference = $prev
    }
    if (-not $AllowNonZero -and $exitCode -ne 0) {
        throw "docker $($DockerArgs -join ' ') failed with exit code $exitCode`n$(Protect-LogText ($output -join "`n"))"
    }
    return @{ ExitCode = $exitCode; Output = ($output -join "`n") }
}

foreach ($sub in @("runtime\config", "runtime\logs")) {
    $dir = Join-Path $workspaceRoot $sub
    if (-not (Test-Path $dir)) { New-Item -ItemType Directory -Path $dir -Force | Out-Null }
}

# Ensure test config is freshly rendered
$testConfRaw = [System.IO.File]::ReadAllText((Join-Path $workspaceRoot "config\odoo.test.conf.template"))
$testConfRendered = $testConfRaw.
    Replace("__ODOO_ADMIN_PASSWD__", $envMap["ODOO_ADMIN_PASSWD"]).
    Replace("__POSTGRES_USER__", $envMap["POSTGRES_USER"]).
    Replace("__POSTGRES_PASSWORD__", $envMap["POSTGRES_PASSWORD"]).
    Replace("__ODOO_TEST_DB__", $envMap["ODOO_TEST_DB"]).
    Replace("`r`n", "`n")
[System.IO.File]::WriteAllText((Join-Path $workspaceRoot "runtime\config\odoo.test.conf"), $testConfRendered, [System.Text.UTF8Encoding]::new($false))

# Ensure postgres is healthy
[void](Invoke-DockerCommand -DockerArgs @("compose", "-f", $composeFile, "up", "-d", "postgres"))
for ($i = 0; $i -lt 30; $i++) {
    $hc = Invoke-DockerCommand -DockerArgs @("compose", "-f", $composeFile, "exec", "-T", "postgres", "pg_isready", "-U", $envMap["POSTGRES_USER"], "-d", $envMap["POSTGRES_DB"]) -AllowNonZero
    if ($hc.ExitCode -eq 0) { break }
    Start-Sleep -Seconds 2
}

$testDb = $envMap["ODOO_TEST_DB"]
$pgUser = $envMap["POSTGRES_USER"]
$pgDb = $envMap["POSTGRES_DB"]

Write-Host "=== Step 1: Clean Reset of Disposable Test DB ($testDb) & Test Filestore ===" -ForegroundColor Cyan
[void](Invoke-DockerCommand -DockerArgs @(
    "compose", "-f", $composeFile, "exec", "-T", "postgres",
    "psql", "-U", $pgUser, "-d", $pgDb, "-c",
    "SELECT pg_terminate_backend(pid) FROM pg_stat_activity WHERE datname = '$testDb' AND pid <> pg_backend_pid();"
))
[void](Invoke-DockerCommand -DockerArgs @(
    "compose", "-f", $composeFile, "exec", "-T", "postgres",
    "psql", "-U", $pgUser, "-d", $pgDb, "-c",
    "DROP DATABASE IF EXISTS $testDb;"
))
[void](Invoke-DockerCommand -DockerArgs @(
    "compose", "-f", $composeFile, "exec", "-T", "postgres",
    "psql", "-U", $pgUser, "-d", $pgDb, "-c",
    "CREATE DATABASE $testDb OWNER $pgUser;"
))
[void](Invoke-DockerCommand -DockerArgs @(
    "compose", "-f", $composeFile, "--profile", "test", "run", "--rm", "--no-deps", "--entrypoint", "/bin/sh", "odoo-test",
    "-c", "rm -rf /var/lib/odoo/filestore/$testDb"
))

function Assert-OdooTestLog {
    param([string]$LogText, [string]$PhaseLabel)
    $lines = $LogText -split "`r?`n"
    $badLines = @($lines | Where-Object { $_ -match '(^\d{4}-\d{2}-\d{2}.*\s(ERROR|CRITICAL)\s|^FAIL:|^ERROR:|^Traceback)' })
    if ($badLines.Count -gt 0) {
        throw "$PhaseLabel detected ERROR/FAIL/Traceback lines:`n$($badLines -join "`n")"
    }
    $skipLines = @($lines | Where-Object { $_ -match '(\bskipped\b|\bSKIP\b)' })
    if ($skipLines.Count -gt 0) {
        throw "$PhaseLabel detected skipped tests:`n$($skipLines -join "`n")"
    }
    $countMatch = [regex]::Match($LogText, '0 failed, 0 error\(s\) of ([1-9]\d*) tests')
    if (-not $countMatch.Success) {
        throw "$PhaseLabel did not execute a non-zero test count with 0 failed, 0 error(s)."
    }
    Write-Host "[PASS] $PhaseLabel assertions passed ($($countMatch.Value), 0 skipped)." -ForegroundColor Green
}

$modules = @(
    "alter3d_core",
    "alter3d_security",
    "alter3d_contacts",
    "alter3d_inventory",
    "alter3d_files",
    "alter3d_finance",
    "alter3d_sales",
    "alter3d_print_engine",
    "alter3d_filament",
    "alter3d_printer_hub",
    "alter3d_bambu_iot",
    "alter3d_molds",
    "alter3d_maintenance",
    "alter3d_candles",
    "alter3d_shipping",
    "alter3d_whatsapp",
    "alter3d_documents",
    "alter3d_analytics",
    "alter3d_ai_copilot",
    "alter3d_ops_hardening",
    "alter3d_workspace_ui",
    "alter3d_ecommerce",
    "alter3d_landing_cod",
    "alter3d_ads_roi",
    "alter3d_social_hub",
    "alter3d_export"
)
$modulesCsv = $modules -join ","
$testTags = ($modules | ForEach-Object { "/$_" }) -join ","

function Get-LogEvidenceHeader {
    param([string]$RepoRoot, [string]$PhaseName, [switch]$AllowDirty)
    $sha = "unknown"
    $treeSha = "unknown"
    $gitStatusSummary = "unknown"
    $isDirty = $false
    $prev = $ErrorActionPreference
    $ErrorActionPreference = "Continue"
    try {
        $revOut = & git -C $RepoRoot rev-parse HEAD 2>$null
        if ($LASTEXITCODE -eq 0 -and -not [string]::IsNullOrWhiteSpace(($revOut -join "").Trim())) {
            $sha = ($revOut -join "").Trim()
        }
        $treeOut = & git -C $RepoRoot rev-parse "HEAD^{tree}" 2>$null
        if ($LASTEXITCODE -eq 0 -and -not [string]::IsNullOrWhiteSpace(($treeOut -join "").Trim())) {
            $treeSha = ($treeOut -join "").Trim()
        }
        $stLines = @(& git -C $RepoRoot status --porcelain 2>$null | Where-Object { -not [string]::IsNullOrWhiteSpace($_) })
        if ($LASTEXITCODE -eq 0) {
            $isDirty = ($stLines.Count -gt 0)
            $gitStatusSummary = if (-not $isDirty) { "clean" } else { "dirty ($($stLines.Count) path(s))" }
        }
    } finally {
        $ErrorActionPreference = $prev
    }
    if ($isDirty -and -not $AllowDirty) {
        throw "SEC3-M3 Evidence Guard: Refusing to stamp PASS log for '$PhaseName' on a dirty working tree ($gitStatusSummary). Commit cleanly first or pass -AllowDirtyGit for local WIP runs."
    }
    $odooImg = "unknown"
    $pgImg = "unknown"
    $prevImg = $ErrorActionPreference
    $ErrorActionPreference = "Continue"
    try {
        $oOut = & docker image inspect "odoo:19.0@sha256:03a47921f9eef2c225ded1167fe7828465d2b3177883f30d173bb1c3c792949b" --format "{{index .RepoDigests 0}}" 2>$null
        if ($LASTEXITCODE -ne 0 -or [string]::IsNullOrWhiteSpace(($oOut -join "").Trim())) {
            $oOut = & docker image inspect "odoo:19.0" --format "{{index .RepoDigests 0}}" 2>$null
        }
        if ($LASTEXITCODE -eq 0 -and -not [string]::IsNullOrWhiteSpace(($oOut -join "").Trim())) {
            $odooImg = ($oOut -join "").Trim()
        }
        $pOut = & docker image inspect "postgres:16@sha256:3950ad7c3148ca2175ef1b6c36c9efbf78957ae8fbe8b3a5d7c35af50500382f" --format "{{index .RepoDigests 0}}" 2>$null
        if ($LASTEXITCODE -ne 0 -or [string]::IsNullOrWhiteSpace(($pOut -join "").Trim())) {
            $pOut = & docker image inspect "postgres:16" --format "{{index .RepoDigests 0}}" 2>$null
        }
        if ($LASTEXITCODE -eq 0 -and -not [string]::IsNullOrWhiteSpace(($pOut -join "").Trim())) {
            $pgImg = ($pOut -join "").Trim()
        }
    } finally {
        $ErrorActionPreference = $prevImg
    }
    $tsUtc = (Get-Date).ToUniversalTime().ToString("yyyy-MM-ddTHH:mm:ssZ")
    return ("Candidate-SHA : $sha`nTree-SHA      : $treeSha`nGit-Status    : $gitStatusSummary`nOdoo-Image    : $odooImg`nPostgres-Image: $pgImg`nTimestamp-UTC : $tsUtc`nPhase         : $PhaseName`n---`n")
}

# SEC3-M3: Fail fast BEFORE spending 5 minutes running tests if clean-tree evidence is required
[void](Get-LogEvidenceHeader -RepoRoot $workspaceRoot -PhaseName "pre-check" -AllowDirty:$AllowDirtyGit)

Write-Host "=== Step 2: Fresh Install & Test Run (-i $modulesCsv --test-enable) ===" -ForegroundColor Cyan
$installRes = Invoke-DockerCommand -DockerArgs @(
    "compose", "-f", $composeFile, "--profile", "test", "run", "--rm", "--no-deps", "odoo-test",
    "odoo", "-c", "/etc/odoo/odoo.conf", "-d", $testDb,
    "-i", $modulesCsv, "--without-demo=True", "--test-enable", "--test-tags", $testTags, "--stop-after-init"
)
$installLog = (Protect-LogText $installRes.Output).Replace("`r`n", "`n")
$installHeader = Get-LogEvidenceHeader -RepoRoot $workspaceRoot -PhaseName "fresh-install" -AllowDirty:$AllowDirtyGit
[System.IO.File]::WriteAllText((Join-Path $workspaceRoot "runtime\logs\test-install.log"), ($installHeader + $installLog), [System.Text.UTF8Encoding]::new($false))
Assert-OdooTestLog -LogText $installLog -PhaseLabel "Fresh Install Test Run"

Write-Host "=== Step 3: Idempotency Upgrade & Test Run (-u $modulesCsv --without-demo=True --test-enable) ===" -ForegroundColor Cyan
$upgradeRes = Invoke-DockerCommand -DockerArgs @(
    "compose", "-f", $composeFile, "--profile", "test", "run", "--rm", "--no-deps", "odoo-test",
    "odoo", "-c", "/etc/odoo/odoo.conf", "-d", $testDb,
    "-u", $modulesCsv, "--without-demo=True", "--test-enable", "--test-tags", $testTags, "--stop-after-init"
)
$upgradeLog = (Protect-LogText $upgradeRes.Output).Replace("`r`n", "`n")
$upgradeHeader = Get-LogEvidenceHeader -RepoRoot $workspaceRoot -PhaseName "idempotent-upgrade" -AllowDirty:$AllowDirtyGit
[System.IO.File]::WriteAllText((Join-Path $workspaceRoot "runtime\logs\test-upgrade.log"), ($upgradeHeader + $upgradeLog), [System.Text.UTF8Encoding]::new($false))
Assert-OdooTestLog -LogText $upgradeLog -PhaseLabel "Idempotent Upgrade Test Run"

Write-Host ""
Write-Host "ALL ODOO 19.0 PHASES 0-24 TESTS PASSED (install + upgrade, 0 skipped)." -ForegroundColor Green
exit 0

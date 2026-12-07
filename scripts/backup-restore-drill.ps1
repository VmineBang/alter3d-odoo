#Requires -Version 5.1
<#
.SYNOPSIS
    Phase 0 Backup & Isolated Restore Verification Drill (P0-06 foundation).
.DESCRIPTION
    Seeds a deterministic synthetic sentinel row & filestore file in alter3d_test,
    dumps alter3d_test via pg_dump and archives alter3d_odoo_filestore_test into
    runtime/backups/, restores into disposable alter3d_restore_verify DB and temp
    directory, verifies row counts, sentinel values, and hashes, then cleans up
    alter3d_restore_verify and logs sanitized proof to runtime/logs/backup-restore-drill.log.
#>

[CmdletBinding()]
param(
    [switch]$AllowDirtyGit,
    [string]$AppRole = ""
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

function Protect-LogText {
    param([string]$Text)
    $clean = $Text
    foreach ($secretKey in @(
        "POSTGRES_PASSWORD",
        "ODOO_DB_PASSWORD",
        "EVOLUTION_DB_PASSWORD",
        "EVOLUTION_DATABASE_URI",
        "ODOO_ADMIN_PASSWD",
        "ODOO_SYNTHETIC_ADMIN_PASSWORD"
    )) {
        if ($envMap.ContainsKey($secretKey) -and $envMap[$secretKey].Length -ge 4) {
            $rawSecret = $envMap[$secretKey]
            $clean = $clean.Replace($rawSecret, "[REDACTED_$secretKey]")
            $escSecret = [System.Uri]::EscapeDataString($rawSecret)
            if ($escSecret -ne $rawSecret -and $escSecret.Length -ge 4) {
                $clean = $clean.Replace($escSecret, "[REDACTED_$secretKey]")
            }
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

foreach ($sub in @("runtime\backups", "runtime\logs")) {
    $dir = Join-Path $workspaceRoot $sub
    if (-not (Test-Path $dir)) { New-Item -ItemType Directory -Path $dir -Force | Out-Null }
}

$testDb = $envMap["ODOO_TEST_DB"]
$pgUser = $envMap["POSTGRES_USER"]
$pgDb = $envMap["POSTGRES_DB"]
$restoreDb = "alter3d_restore_verify"
$stamp = (Get-Date).ToUniversalTime().ToString("yyyyMMddTHHmmssZ")
$dumpFile = Join-Path $workspaceRoot "runtime\backups\alter3d_test_$stamp.dump"
$fsArchive = Join-Path $workspaceRoot "runtime\backups\alter3d_filestore_test_$stamp.tar.gz"
$sentinelCode = "P0-DRILL-SENTINEL-$stamp"

$swTotal = [System.Diagnostics.Stopwatch]::StartNew()

# Ensure alter3d_test exists and is initialized
$dbExists = Invoke-DockerCommand -DockerArgs @(
    "compose", "-f", $composeFile, "exec", "-T", "postgres",
    "psql", "-U", $pgUser, "-d", $pgDb, "-tAc",
    "SELECT 1 FROM pg_database WHERE datname = '$testDb';"
)
if ($dbExists.Output.Trim() -ne "1") {
    throw "Test DB $testDb does not exist. Run scripts/test-odoo.ps1 first."
}

# 1. Seed synthetic sentinel row + attachment in alter3d_test (stored outside TransactionCase rollback)
Write-Host "Seeding synthetic sentinel record & filestore attachment in $testDb..." -ForegroundColor Cyan
$seedScript = @"
comp_a = env.ref('alter3d_core.company_alter_3d_print_synthetic')
probe_model = env['alter3d.phase.probe'].with_company(comp_a)
probe = probe_model.create({
    'name': 'Phase 0 Backup Sentinel (Synthetic)',
    'probe_code': '$sentinelCode',
    'company_id': comp_a.id,
    'notes': 'Synthetic drill verification record',
})
att = env['ir.attachment'].create({
    'name': 'p0_drill_sentinel.txt',
    'res_model': 'alter3d.phase.probe',
    'res_id': probe.id,
    'company_id': comp_a.id,
    'raw': b'ALTER3D_P0_FILESTORE_SENTINEL_$stamp',
    'mimetype': 'text/plain',
})
env.cr.commit()
print(f'SEEDED probe_id={probe.id} att_id={att.id} checksum={att.checksum}')
"@
$prev = $ErrorActionPreference
$ErrorActionPreference = "Continue"
try {
    $seedOut = $seedScript | & docker compose -f $composeFile --profile test run --rm --no-deps -T odoo-test `
        odoo shell -c /etc/odoo/odoo.conf -d $testDb --no-http 2>&1 | ForEach-Object { $_.ToString() }
    $seedExit = $LASTEXITCODE
} finally {
    $ErrorActionPreference = $prev
}
$seedText = Protect-LogText ($seedOut -join "`n")
if ($seedExit -ne 0 -or $seedText -notmatch 'SEEDED probe_id=(\d+) att_id=(\d+) checksum=([0-9a-f]+)') {
    throw "Failed seeding sentinel into $testDb (exit=$seedExit):`n$seedText"
}
$expectedChecksum = $Matches[3]

$srcCounts = Invoke-DockerCommand -DockerArgs @(
    "compose", "-f", $composeFile, "exec", "-T", "postgres",
    "psql", "-U", $pgUser, "-d", $testDb, "-tAc",
    "SELECT (SELECT COUNT(*) FROM alter3d_phase_probe) || '|' || (SELECT COUNT(*) FROM res_company) || '|' || (SELECT COUNT(*) FROM ir_attachment WHERE store_fname IS NOT NULL);"
)
$expectedCounts = $srcCounts.Output.Trim()

# 2. Backup DB via pg_dump -Fc + archive filestore volume
Write-Host "Creating pg_dump archive and filestore tarball..." -ForegroundColor Cyan
$swBackup = [System.Diagnostics.Stopwatch]::StartNew()
$pgContainerId = (Invoke-DockerCommand -DockerArgs @("compose", "-f", $composeFile, "ps", "-q", "postgres")).Output.Trim()
if ([string]::IsNullOrWhiteSpace($pgContainerId)) {
    throw "Postgres container not found."
}

$prev = $ErrorActionPreference
$ErrorActionPreference = "Continue"
try {
    & docker exec $pgContainerId pg_dump -U $pgUser -Fc -f "/tmp/alter3d_drill.dump" $testDb
    if ($LASTEXITCODE -ne 0) { throw "pg_dump failed with exit code $LASTEXITCODE" }
    & docker cp "${pgContainerId}:/tmp/alter3d_drill.dump" $dumpFile
    if ($LASTEXITCODE -ne 0) { throw "docker cp dump failed with exit code $LASTEXITCODE" }
    & docker exec $pgContainerId rm -f "/tmp/alter3d_drill.dump"
} finally {
    $ErrorActionPreference = $prev
}

$backupBindDir = (Join-Path $workspaceRoot "runtime\backups").Replace('\', '/')
$archiveName = Split-Path $fsArchive -Leaf
[void](Invoke-DockerCommand -DockerArgs @(
    "run", "--rm",
    "-v", "alter3d_odoo_filestore_test:/source_fs:ro",
    "-v", "${backupBindDir}:/backups",
    "postgres:16@sha256:3950ad7c3148ca2175ef1b6c36c9efbf78957ae8fbe8b3a5d7c35af50500382f", "tar", "-czf", "/backups/$archiveName", "-C", "/source_fs", "."
))
$swBackup.Stop()

$dumpHash = (Get-FileHash -Path $dumpFile -Algorithm SHA256).Hash.ToLowerInvariant()
$fsHash = (Get-FileHash -Path $fsArchive -Algorithm SHA256).Hash.ToLowerInvariant()
$dumpBytes = (Get-Item $dumpFile).Length
$fsBytes = (Get-Item $fsArchive).Length

# 3. Restore into isolated disposable database alter3d_restore_verify & verify filestore extraction
Write-Host "Restoring into disposable DB $restoreDb and verifying integrity..." -ForegroundColor Cyan
$resolvedAppRole = $pgUser
if (-not [string]::IsNullOrWhiteSpace($AppRole)) {
    $resolvedAppRole = $AppRole.Trim()
    if ($resolvedAppRole -notmatch '^[A-Za-z_][A-Za-z0-9_]*$') {
        throw "Invalid restore AppRole SQL identifier: '$resolvedAppRole'"
    }
} elseif ($envMap.ContainsKey("ODOO_DB_USER") -and -not [string]::IsNullOrWhiteSpace($envMap["ODOO_DB_USER"])) {
    $candRole = $envMap["ODOO_DB_USER"].Trim()
    if ($candRole -notmatch '^[A-Za-z_][A-Za-z0-9_]*$') {
        throw "Invalid ODOO_DB_USER SQL identifier in .env: '$candRole'"
    }
    $roleExists = (Invoke-DockerCommand -DockerArgs @(
        "compose", "-f", $composeFile, "exec", "-T", "postgres",
        "psql", "-U", $pgUser, "-d", $pgDb, "-tAc",
        "SELECT 1 FROM pg_roles WHERE rolname = '$candRole';"
    )).Output.Trim()
    if ($roleExists -ne "1") {
        throw "SEC-R12 N2 Guard: Configured ODOO_DB_USER '$candRole' does not exist in PostgreSQL pg_roles (refusing silent superuser fallback)."
    }
    $resolvedAppRole = $candRole
}
if ($resolvedAppRole -notmatch '^[A-Za-z_][A-Za-z0-9_]*$') {
    throw "Invalid restore AppRole SQL identifier: '$resolvedAppRole'"
}
$swRestore = [System.Diagnostics.Stopwatch]::StartNew()
try {
    [void](Invoke-DockerCommand -DockerArgs @(
        "compose", "-f", $composeFile, "exec", "-T", "postgres",
        "psql", "-U", $pgUser, "-d", $pgDb, "-c",
        "DROP DATABASE IF EXISTS $restoreDb;"
    ))
    [void](Invoke-DockerCommand -DockerArgs @(
        "compose", "-f", $composeFile, "exec", "-T", "postgres",
        "psql", "-U", $pgUser, "-d", $pgDb, "-c",
        "CREATE DATABASE $restoreDb OWNER $resolvedAppRole;"
    ))

    $prev = $ErrorActionPreference
    $ErrorActionPreference = "Continue"
    try {
        & docker cp $dumpFile "${pgContainerId}:/tmp/alter3d_restore.dump"
        if ($LASTEXITCODE -ne 0) { throw "docker cp restore dump failed" }
        $restoreOut = & docker exec $pgContainerId pg_restore -U $pgUser -d $restoreDb --no-owner --role=$resolvedAppRole "/tmp/alter3d_restore.dump" 2>&1
        if ($LASTEXITCODE -ne 0) { throw "pg_restore failed: $($restoreOut -join "`n")" }
        & docker exec $pgContainerId rm -f "/tmp/alter3d_restore.dump"
    } finally {
        $ErrorActionPreference = $prev
    }

    # SEC-R11 NEW-L2: Verify 0 public tables remain owned by a different role (protects NOSUPERUSER Odoo role in prod)
    $wrongOwners = (Invoke-DockerCommand -DockerArgs @(
        "compose", "-f", $composeFile, "exec", "-T", "postgres",
        "psql", "-U", $pgUser, "-d", $restoreDb, "-tAc",
        "SELECT COUNT(*) FROM pg_tables WHERE schemaname = 'public' AND tableowner <> '$resolvedAppRole';"
    )).Output.Trim()
    if ($wrongOwners -ne "0") {
        throw "Restore ownership check failed: $wrongOwners public table(s) not owned by $resolvedAppRole!"
    }

    # Verify DB row counts and sentinel record in alter3d_restore_verify
    $restoredCounts = (Invoke-DockerCommand -DockerArgs @(
        "compose", "-f", $composeFile, "exec", "-T", "postgres",
        "psql", "-U", $pgUser, "-d", $restoreDb, "-tAc",
        "SELECT (SELECT COUNT(*) FROM alter3d_phase_probe) || '|' || (SELECT COUNT(*) FROM res_company) || '|' || (SELECT COUNT(*) FROM ir_attachment WHERE store_fname IS NOT NULL);"
    )).Output.Trim()

    $sentinelVerify = (Invoke-DockerCommand -DockerArgs @(
        "compose", "-f", $composeFile, "exec", "-T", "postgres",
        "psql", "-U", $pgUser, "-d", $restoreDb, "-tAc",
        "SELECT p.probe_code || '|' || c.name || '|' || a.store_fname FROM alter3d_phase_probe p JOIN res_company c ON c.id = p.company_id JOIN ir_attachment a ON a.res_model = 'alter3d.phase.probe' AND a.res_id = p.id WHERE p.probe_code = '$sentinelCode';"
    )).Output.Trim()

    if ($restoredCounts -ne $expectedCounts) {
        throw "Row count mismatch after restore! Expected=$expectedCounts Restored=$restoredCounts"
    }
    if ($sentinelVerify -notmatch "^$([regex]::Escape($sentinelCode))\|Alter 3D Print \(Synthetic\)\|") {
        throw "Sentinel verification failed in restored DB! Got: $sentinelVerify"
    }
    $storeFname = ($sentinelVerify -split '\|')[2]

    # Verify filestore tarball extraction contains exact sentinel file and SHA-1/SHA-256 readability
    $fsExtractCheck = (Invoke-DockerCommand -DockerArgs @(
        "run", "--rm",
        "-v", "${backupBindDir}:/backups:ro",
        "postgres:16@sha256:3950ad7c3148ca2175ef1b6c36c9efbf78957ae8fbe8b3a5d7c35af50500382f", "/bin/sh", "-c",
        "mkdir -p /tmp/verify_fs && tar -xzf /backups/$archiveName -C /tmp/verify_fs && cat /tmp/verify_fs/filestore/$testDb/$storeFname"
    )).Output.Trim()

    if ($fsExtractCheck -ne "ALTER3D_P0_FILESTORE_SENTINEL_$stamp") {
        throw "Filestore sentinel content mismatch after tarball extract! Got: $fsExtractCheck"
    }
} finally {
    # Always drop disposable restore verification DB
    [void](Invoke-DockerCommand -DockerArgs @(
        "compose", "-f", $composeFile, "exec", "-T", "postgres",
        "psql", "-U", $pgUser, "-d", $pgDb, "-c",
        "DROP DATABASE IF EXISTS $restoreDb;"
    ) -AllowNonZero)
}
$swRestore.Stop()
$swTotal.Stop()

$candidateSha = "unknown"
$treeSha = "unknown"
$gitStatusSummary = "unknown"
$isDirty = $false
$prevGit = $ErrorActionPreference
$ErrorActionPreference = "Continue"
try {
    $revOut = & git -C $workspaceRoot rev-parse HEAD 2>$null
    if ($LASTEXITCODE -eq 0 -and -not [string]::IsNullOrWhiteSpace(($revOut -join "").Trim())) {
        $candidateSha = ($revOut -join "").Trim()
    }
    $treeOut = & git -C $workspaceRoot rev-parse "HEAD^{tree}" 2>$null
    if ($LASTEXITCODE -eq 0 -and -not [string]::IsNullOrWhiteSpace(($treeOut -join "").Trim())) {
        $treeSha = ($treeOut -join "").Trim()
    }
    $stLines = @(& git -C $workspaceRoot status --porcelain 2>$null | Where-Object { -not [string]::IsNullOrWhiteSpace($_) })
    if ($LASTEXITCODE -eq 0) {
        $isDirty = ($stLines.Count -gt 0)
        $gitStatusSummary = if (-not $isDirty) { "clean" } else { "dirty ($($stLines.Count) path(s))" }
    }
} finally {
    $ErrorActionPreference = $prevGit
}
if ($isDirty -and -not $AllowDirtyGit) {
    throw "SEC3-M3 Evidence Guard: Refusing to stamp backup-restore-drill PASS on a dirty working tree ($gitStatusSummary). Commit cleanly first or pass -AllowDirtyGit for local WIP runs."
}
$timestampUtc = (Get-Date).ToUniversalTime().ToString("yyyy-MM-ddTHH:mm:ssZ")
$odooImg = "unknown"
$pgImg = "unknown"
$prevImg = $ErrorActionPreference
$ErrorActionPreference = "Continue"
try {
    $oOut = & docker image inspect "odoo:19.0@sha256:03a47921f9eef2c225ded1167fe7828465d2b3177883f30d173bb1c3c792949b" --format "{{index .RepoDigests 0}}" 2>$null
    if ($LASTEXITCODE -ne 0 -or [string]::IsNullOrWhiteSpace(($oOut -join "").Trim())) { $oOut = & docker image inspect "odoo:19.0" --format "{{index .RepoDigests 0}}" 2>$null }
    if ($LASTEXITCODE -eq 0 -and -not [string]::IsNullOrWhiteSpace(($oOut -join "").Trim())) { $odooImg = ($oOut -join "").Trim() }
    $pOut = & docker image inspect "postgres:16@sha256:3950ad7c3148ca2175ef1b6c36c9efbf78957ae8fbe8b3a5d7c35af50500382f" --format "{{index .RepoDigests 0}}" 2>$null
    if ($LASTEXITCODE -ne 0 -or [string]::IsNullOrWhiteSpace(($pOut -join "").Trim())) { $pOut = & docker image inspect "postgres:16" --format "{{index .RepoDigests 0}}" 2>$null }
    if ($LASTEXITCODE -eq 0 -and -not [string]::IsNullOrWhiteSpace(($pOut -join "").Trim())) { $pgImg = ($pOut -join "").Trim() }
} finally {
    $ErrorActionPreference = $prevImg
}

$summary = @"
ALTER3D Odoo 19.0 Phase 0 Backup & Restore Drill Proof (Synthetic)
Candidate-SHA        : $candidateSha
Tree-SHA             : $treeSha
Git-Status           : $gitStatusSummary
Odoo-Image           : $odooImg
Postgres-Image       : $pgImg
Timestamp-UTC        : $timestampUtc
Timestamp (UTC)      : $stamp
Source Database      : $testDb
Restore-App-Role     : $resolvedAppRole (0 mismatched public table owners)
Disposable Restore DB: $restoreDb (verified & dropped cleanly)
DB Dump Artifact     : runtime/backups/$(Split-Path $dumpFile -Leaf) ($dumpBytes bytes)
DB Dump SHA-256      : $dumpHash
Filestore Tarball    : runtime/backups/$archiveName ($fsBytes bytes)
Filestore SHA-256    : $fsHash
Counts Match (probe|company|att): $restoredCounts == $expectedCounts
Sentinel Code        : $sentinelCode (Company: Alter 3D Print (Synthetic))
Attachment Checksum  : $expectedChecksum (Filestore path: filestore/$testDb/$storeFname)
Backup Duration      : $([math]::Round($swBackup.Elapsed.TotalSeconds, 2))s
Restore+Verify Time  : $([math]::Round($swRestore.Elapsed.TotalSeconds, 2))s
Total Drill Duration : $([math]::Round($swTotal.Elapsed.TotalSeconds, 2))s
Result               : PASS
"@

[System.IO.File]::WriteAllText((Join-Path $workspaceRoot "runtime\logs\backup-restore-drill.log"), $summary.Replace("`r`n", "`n"), [System.Text.UTF8Encoding]::new($false))
Write-Host $summary -ForegroundColor Green
exit 0

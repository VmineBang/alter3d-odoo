#Requires -Version 5.1
<#
.SYNOPSIS
    SEC-R10 M1 / SEC-R11 NEW-L2 / SEC-R12 L1-L2-N2 Reproducible Production M1 Drill.
.DESCRIPTION
    Exercises the literal compose.prod.yaml stack (--profile whatsapp) on fresh empty
    Docker volumes (refusing to run if alter3d_odoo_prod_pgdata already exists):
      1. Boot postgres:16 + evolution-api:v2.2.3 + odoo:19.0 from pinned @sha256 digests.
      2. Confirm /docker-entrypoint-initdb.d/10-init-prod-roles.sh executes cleanly ([M1-OK]),
         both app roles have rolsuper|createrole|createdb|replication|bypassrls = f|f|f|f|f,
         COPY TO PROGRAM is refused, and bidirectional cross-DB CONNECT is refused.
      3. Confirm Evolution API completes Prisma PostgreSQL migrations as NOSUPERUSER
         alter3d_evolution (all public tables owned by alter3d_evolution, 0 mismatches).
      4. Install base,alter3d_core,alter3d_security,alter3d_ops_hardening via odoo-prod
         connecting strictly as alter3d_odoo and verify rolsuper = False inside Odoo env.cr.
      5. Execute the Playbook Section 1.4 online prod backup (scripts/backup-split-online.ps1
         with -ComposeFilePath compose.prod.yaml -ServiceName odoo-prod -TargetDb alter3d_prod
         -FilestoreVolume alter3d_odoo_prod_filestore -IncludeNightlyMedia -SkipOffsite).
      6. Execute and time (< 180s local cached-image window; excludes git checkout and network
         docker compose pull) the local Playbook Section 1.6 M1-aware rollback steps:
         pre-drop .sha256 verification + docker compose cp + pg_restore -l + tar -tzf check,
         stop odoo-prod, DROP/CREATE OWNER alter3d_odoo + REVOKE/GRANT, pg_restore --no-owner
         --role=alter3d_odoo --exit-on-error, filestore restore, up -d --force-recreate,
         0 mismatched owners, HTTP 200, and Odoo R/W.
      7. Execute the Playbook Section 2 password-rotation sequence (up -d --wait postgres,
         10-init-prod-roles.sh, render-prod-config.ps1, up -d --force-recreate odoo-prod &
         evolution-api) and prove old passwords are REFUSED while rotated credentials serve 200.
      8. Tear down all disposable prod containers, volumes, networks, and temporary files,
         and write sanitized clean-tree proof to runtime/logs/postgres-m1-isolation.log.
#>

[CmdletBinding()]
param(
    [switch]$AllowDirtyGit
)

Set-StrictMode -Version Latest
$ErrorActionPreference = "Stop"

$workspaceRoot = (Resolve-Path (Join-Path $PSScriptRoot "..")).Path
$composeProd   = Join-Path $workspaceRoot "compose.prod.yaml"
$pgImgPinned   = "postgres:16@sha256:3950ad7c3148ca2175ef1b6c36c9efbf78957ae8fbe8b3a5d7c35af50500382f"
$odooImgPinned = "odoo:19.0@sha256:03a47921f9eef2c225ded1167fe7828465d2b3177883f30d173bb1c3c792949b"
$evoImgPinned  = "evoapicloud/evolution-api:v2.2.3@sha256:7e5aab8844cadf499bd8afe4b15e3fde3f0f85de6ab4ccae611197af03ab11ef"

# Safety guard: NEVER touch an existing real production volume on this host
$existingProdVols = @(& docker volume ls --format "{{.Name}}" | Where-Object { $_ -match '^alter3d_odoo_prod_' })
if ($existingProdVols.Count -gt 0) {
    throw "Safety Guard: Refusing to run disposable M1 prod drill because production volume(s) already exist: $($existingProdVols -join ', ')"
}

# Clean-tree git identity guard (SEC3-M3)
$candidateSha = (git -C $workspaceRoot rev-parse HEAD).Trim()
$treeSha      = (git -C $workspaceRoot rev-parse "HEAD^{tree}").Trim()
$porcLines    = @(& git -C $workspaceRoot status --porcelain | Where-Object { -not [string]::IsNullOrWhiteSpace($_) })
$isDirty      = ($porcLines.Count -gt 0)
$gitStatus    = if (-not $isDirty) { "clean" } else { "dirty ($($porcLines.Count) path(s))" }
if ($isDirty -and -not $AllowDirtyGit) {
    throw "SEC3-M3 Evidence Guard: Refusing to stamp postgres-m1-isolation.log PASS on a dirty tree ($gitStatus). Commit cleanly first or pass -AllowDirtyGit."
}

$pgImgRepo   = (& docker image inspect --format "{{index .RepoDigests 0}}" $pgImgPinned).Trim()
$odooImgRepo = (& docker image inspect --format "{{index .RepoDigests 0}}" $odooImgPinned).Trim()
$evoImgRepo  = (& docker image inspect --format "{{index .RepoDigests 0}}" $evoImgPinned).Trim()

$adminPass   = "SynthAdminProd_2026!"
$odooPass1   = "SynthOdooProd1_2026!"
$evoPass1    = "SynthEvoProd1_2026!"
$odooPass2   = "SynthOdooRot2_2026!"
$evoPass2    = "SynthEvoRot2_2026!"
$masterPass  = "SynthMasterProd_2026!"
$evoApiKey   = "SynthEvoDrillKey2026_32chars_ok_01"
$secretsList = @($adminPass, $odooPass1, $evoPass1, $odooPass2, $evoPass2, $masterPass, $evoApiKey)

$logLines = New-Object System.Collections.Generic.List[string]
function Protect-Text([string]$s) {
    $clean = $s
    foreach ($sec in $secretsList) {
        if ($sec.Length -ge 6) {
            $clean = $clean.Replace($sec, "[REDACTED]")
            $clean = $clean.Replace([System.Uri]::EscapeDataString($sec), "[REDACTED_URLENC]")
        }
    }
    return $clean
}
function Log([string]$s) {
    $safe = Protect-Text $s
    $logLines.Add($safe)
    Write-Output $safe
}

function Invoke-Exec {
    param([string]$File, [string[]]$CmdArgs, [switch]$AllowNonZero)
    $prev = $ErrorActionPreference
    $ErrorActionPreference = "Continue"
    try {
        $out = & $File @CmdArgs 2>&1 | ForEach-Object { $_.ToString() }
        $code = $LASTEXITCODE
    } finally {
        $ErrorActionPreference = $prev
    }
    $text = ($out -join "`n").Trim()
    if (-not $AllowNonZero -and $code -ne 0) {
        throw "Command failed (exit=$code): $File $($CmdArgs -join ' ')`n$(Protect-Text $text)"
    }
    return @{ ExitCode = $code; Output = $text }
}

function Write-DrillEnv {
    param([string]$Path, [string]$OdooPw, [string]$EvoPw)
    $evoPwEnc = [System.Uri]::EscapeDataString($EvoPw)
    $content = @"
POSTGRES_USER=alter3d_pg_admin
POSTGRES_PASSWORD=$adminPass
POSTGRES_DB=postgres
POSTGRES_PROD_PORT=25493
ODOO_DB_USER=alter3d_odoo
ODOO_DB_PASSWORD=$OdooPw
ODOO_PROD_DB=alter3d_prod
ODOO_PROD_HTTP_PORT=28969
ODOO_PROD_GEVENT_PORT=28972
ODOO_PROD_HTTP_INTERFACE=0.0.0.0
ODOO_PROD_SECRETS_GID=2101
ODOO_ADMIN_PASSWD=$masterPass
EVOLUTION_DB_USER=alter3d_evolution
EVOLUTION_DB_PASSWORD=$EvoPw
EVOLUTION_PROD_DB=alter3d_evolution
EVOLUTION_PROD_HTTP_PORT=28980
EVOLUTION_DATABASE_URI=postgresql://alter3d_evolution:${evoPwEnc}@postgres:5432/alter3d_evolution?schema=public
EVOLUTION_API_KEY=$evoApiKey
"@
    [System.IO.File]::WriteAllText($Path, $content.Replace("`r`n", "`n"), [System.Text.UTF8Encoding]::new($false))
}

function Wait-Http200 {
    param([string]$Url, [int]$MaxSeconds = 60)
    for ($i = 0; $i -lt $MaxSeconds; $i++) {
        try {
            $r = Invoke-WebRequest -Uri $Url -UseBasicParsing -TimeoutSec 5
            if ([int]$r.StatusCode -eq 200) { return $true }
        } catch { }
        Start-Sleep -Seconds 1
    }
    return $false
}

$utcStart      = (Get-Date).ToUniversalTime().ToString("yyyy-MM-ddTHH:mm:ssZ")
$drillEnv      = Join-Path ([System.IO.Path]::GetTempPath()) ("alter3d_m1_prod_drill_" + [guid]::NewGuid().ToString("N").Substring(0, 8) + ".env")
$prodConf      = Join-Path $workspaceRoot "runtime\config\odoo.prod.conf"
$savedProdConf = if (Test-Path $prodConf) { [System.IO.File]::ReadAllBytes($prodConf) } else { $null }
$bkpLogPath    = Join-Path $workspaceRoot "runtime\logs\backup-split-online.log"
$savedBkpLog   = if (Test-Path $bkpLogPath) { [System.IO.File]::ReadAllBytes($bkpLogPath) } else { $null }
$createdBackups = New-Object System.Collections.Generic.List[string]

Log "=== ALTER3D Reproducible Production M1, Evolution Prisma, Backup/Rollback & Password Rotation Drill ==="
Log "Timestamp-UTC   : $utcStart"
Log "Commit          : $candidateSha"
Log "Tree            : $treeSha"
Log "Worktree        : $gitStatus"
Log "Odoo-Image      : $odooImgRepo"
Log "Postgres-Image  : $pgImgRepo"
Log "Evolution-Image : $evoImgRepo"
Log "Compose-File    : compose.prod.yaml (--profile whatsapp)"
Log ""

$dcBase = @("compose", "--env-file", $drillEnv, "-f", $composeProd)

try {
    # 1. Render runtime/config/odoo.prod.conf via render-prod-config.ps1
    Log "--- Step 1: Render odoo.prod.conf & Boot Fresh compose.prod.yaml Stack ---"
    Write-DrillEnv -Path $drillEnv -OdooPw $odooPass1 -EvoPw $evoPass1
    $renderRes = Invoke-Exec -File "powershell" -CmdArgs @("-ExecutionPolicy", "Bypass", "-File", (Join-Path $workspaceRoot "scripts\render-prod-config.ps1"), "-EnvFilePath", $drillEnv)
    Log "CMD: scripts/render-prod-config.ps1 -EnvFilePath <drill.env> -> EXIT=$($renderRes.ExitCode)"

    # Boot postgres first to confirm fresh empty-volume /docker-entrypoint-initdb.d/10-init-prod-roles.sh
    [void](Invoke-Exec -File "docker" -CmdArgs ($dcBase + @("up", "-d", "postgres")))
    $pgReady = $false
    $pgLogs = ""
    for ($i = 0; $i -lt 45; $i++) {
        $pgLogs = (Invoke-Exec -File "docker" -CmdArgs ($dcBase + @("logs", "postgres")) -AllowNonZero).Output
        $rdy = Invoke-Exec -File "docker" -CmdArgs ($dcBase + @("exec", "-T", "postgres", "pg_isready", "-h", "127.0.0.1", "-U", "alter3d_pg_admin", "-d", "postgres")) -AllowNonZero
        if ($rdy.ExitCode -eq 0 -and $pgLogs -match '\[M1-OK\]' -and ($pgLogs -split 'ready to accept connections').Count -ge 3) {
            $pgReady = $true
            break
        }
        Start-Sleep -Seconds 1
    }
    if (-not $pgReady) { throw "postgres did not finish fresh-volume initdb.d:`n$pgLogs" }
    $initLines = (($pgLogs -split "`n") | Where-Object { $_ -match '10-init-prod-roles\.sh|\[M1-OK\]' } | ForEach-Object { $_.Trim() }) -join " | "
    Log "FRESH_VOLUME_INITDB: $initLines"

    # 2. Prove M1 role flags, COPY TO PROGRAM refusal, and bidirectional cross-DB isolation
    Log "--- Step 2: Verify M1 Role Flags, COPY TO PROGRAM Refusal & Cross-DB Isolation ---"
    $flagsOdoo = (Invoke-Exec -File "docker" -CmdArgs ($dcBase + @("exec", "-T", "-e", "PGPASSWORD=$odooPass1", "postgres", "psql", "-h", "127.0.0.1", "-U", "alter3d_odoo", "-d", "alter3d_prod", "-tAc", "SELECT rolsuper, rolcreaterole, rolcreatedb, rolreplication, rolbypassrls FROM pg_roles WHERE rolname = current_user;"))).Output
    $flagsEvo  = (Invoke-Exec -File "docker" -CmdArgs ($dcBase + @("exec", "-T", "-e", "PGPASSWORD=$evoPass1", "postgres", "psql", "-h", "127.0.0.1", "-U", "alter3d_evolution", "-d", "alter3d_evolution", "-tAc", "SELECT rolsuper, rolcreaterole, rolcreatedb, rolreplication, rolbypassrls FROM pg_roles WHERE rolname = current_user;"))).Output
    Log "ROLE_FLAGS: alter3d_odoo=$flagsOdoo alter3d_evolution=$flagsEvo"
    if ($flagsOdoo -ne "f|f|f|f|f" -or $flagsEvo -ne "f|f|f|f|f") { throw "Unexpected M1 role flags!" }

    $copyRes = Invoke-Exec -File "docker" -CmdArgs ($dcBase + @("exec", "-T", "-e", "PGPASSWORD=$odooPass1", "postgres", "psql", "-h", "127.0.0.1", "-U", "alter3d_odoo", "-d", "alter3d_prod", "-v", "ON_ERROR_STOP=1", "-c", "COPY (SELECT 1) TO PROGRAM 'id';")) -AllowNonZero
    $c1Res   = Invoke-Exec -File "docker" -CmdArgs ($dcBase + @("exec", "-T", "-e", "PGPASSWORD=$evoPass1", "postgres", "psql", "-h", "127.0.0.1", "-U", "alter3d_evolution", "-d", "alter3d_prod", "-c", "SELECT 1;")) -AllowNonZero
    $c2Res   = Invoke-Exec -File "docker" -CmdArgs ($dcBase + @("exec", "-T", "-e", "PGPASSWORD=$odooPass1", "postgres", "psql", "-h", "127.0.0.1", "-U", "alter3d_odoo", "-d", "alter3d_evolution", "-c", "SELECT 1;")) -AllowNonZero
    Log "COPY_TO_PROGRAM: EXIT=$($copyRes.ExitCode) :: $(($copyRes.Output -split "`n")[0])"
    Log "CROSS_DB_EVO_TO_ODOO: EXIT=$($c1Res.ExitCode) :: $(($c1Res.Output -split "`n")[0])"
    Log "CROSS_DB_ODOO_TO_EVO: EXIT=$($c2Res.ExitCode) :: $(($c2Res.Output -split "`n")[0])"
    if ($copyRes.ExitCode -eq 0 -or $c1Res.ExitCode -eq 0 -or $c2Res.ExitCode -eq 0) { throw "M1 isolation check failed!" }

    # 3. Boot evolution-api (--profile whatsapp) and confirm Prisma PostgreSQL migrations as NOSUPERUSER alter3d_evolution
    Log "--- Step 3: Boot evolution-api & Verify Prisma Migrations as NOSUPERUSER alter3d_evolution ---"
    [void](Invoke-Exec -File "docker" -CmdArgs ($dcBase + @("--profile", "whatsapp", "up", "-d", "evolution-api")))
    $evoReady = $false
    $evoTables = "0"
    $evoBadOwners = "0"
    for ($i = 0; $i -lt 75; $i++) {
        $evoTables = (Invoke-Exec -File "docker" -CmdArgs ($dcBase + @("exec", "-T", "postgres", "psql", "-U", "alter3d_pg_admin", "-d", "alter3d_evolution", "-tAc", "SELECT COUNT(*) FROM pg_tables WHERE schemaname = 'public' AND tableowner = 'alter3d_evolution';")) -AllowNonZero).Output
        if ($evoTables -match '^\d+$' -and [int]$evoTables -ge 10) {
            try {
                $er = Invoke-WebRequest -Uri "http://127.0.0.1:28980/" -UseBasicParsing -TimeoutSec 4
                if ([int]$er.StatusCode -eq 200) { $evoReady = $true; break }
            } catch { }
        }
        Start-Sleep -Seconds 2
    }
    if (-not $evoReady) {
        $elogs = (Invoke-Exec -File "docker" -CmdArgs ($dcBase + @("--profile", "whatsapp", "logs", "--tail", "40", "evolution-api")) -AllowNonZero).Output
        throw "evolution-api did not finish Prisma migrations / HTTP 200:`n$elogs"
    }
    $evoBadOwners = (Invoke-Exec -File "docker" -CmdArgs ($dcBase + @("exec", "-T", "postgres", "psql", "-U", "alter3d_pg_admin", "-d", "alter3d_evolution", "-tAc", "SELECT COUNT(*) FROM pg_tables WHERE schemaname = 'public' AND tableowner <> 'alter3d_evolution';"))).Output
    Log "EVOLUTION_PRISMA_MIGRATIONS: HTTP=200 alter3d_evolution_tables=$evoTables mismatched_owners=$evoBadOwners"
    if ($evoBadOwners -ne "0") { throw "Evolution tables had non-alter3d_evolution owners: $evoBadOwners" }

    # 4. Initialize alter3d_prod via odoo-prod strictly as NOSUPERUSER alter3d_odoo
    Log "--- Step 4: Initialize alter3d_prod via odoo-prod & Verify Odoo env.cr rolsuper=False ---"
    [void](Invoke-Exec -File "docker" -CmdArgs ($dcBase + @("run", "--rm", "--no-deps", "-T", "odoo-prod", "odoo", "-c", "/etc/odoo/odoo.conf", "-d", "alter3d_prod", "-i", "base,alter3d_core,alter3d_security,alter3d_ops_hardening", "--without-demo=True", "--stop-after-init")))
    [void](Invoke-Exec -File "docker" -CmdArgs ($dcBase + @("up", "-d", "odoo-prod")))
    if (-not (Wait-Http200 -Url "http://127.0.0.1:28969/web/login" -MaxSeconds 60)) {
        throw "odoo-prod did not serve HTTP 200 on http://127.0.0.1:28969/web/login"
    }
    $pyRoleCheck = "import odoo; from odoo import SUPERUSER_ID, api; odoo.tools.config.parse_config(['-c','/etc/odoo/odoo.conf','-d','alter3d_prod']); reg=odoo.modules.registry.Registry('alter3d_prod'); cr=reg.cursor(); env=api.Environment(cr, SUPERUSER_ID, {}); env.cr.execute('SELECT current_user, rolsuper FROM pg_roles WHERE rolname = current_user'); u, sup = env.cr.fetchone(); c = env['res.company'].search([], order='id asc', limit=1); orig_phone = c.phone or ''; print(f'ODOO_CR_ROLE={u}|rolsuper={sup}|company_id={c.id}|orig_phone={orig_phone}'); assert u=='alter3d_odoo' and sup is False; cr.close()"
    $roleRes = Invoke-Exec -File "docker" -CmdArgs ($dcBase + @("exec", "-T", "odoo-prod", "python3", "-c", $pyRoleCheck))
    Log (($roleRes.Output -split "`n") | Where-Object { $_ -match 'ODOO_CR_ROLE=' } | Select-Object -Last 1)

    # 5. Execute local Playbook Section 1.4 online prod backup (Windows PowerShell with -EnvFilePath and -SkipOffsite)
    Log "--- Step 5: Execute Local Playbook Section 1.4 Online Prod Backup (Windows PowerShell with -EnvFilePath and -SkipOffsite) ---"
    $bkpCmd = "scripts/backup-split-online.ps1 -EnvFilePath <drill.env> -ComposeFilePath compose.prod.yaml -ServiceName odoo-prod -TargetDb alter3d_prod -FilestoreVolume alter3d_odoo_prod_filestore -IncludeNightlyMedia -SkipOffsite"
    Log "CMD: $bkpCmd"
    $bkpRes = Invoke-Exec -File "powershell" -CmdArgs @(
        "-ExecutionPolicy", "Bypass", "-File", (Join-Path $workspaceRoot "scripts\backup-split-online.ps1"),
        "-EnvFilePath", $drillEnv,
        "-ComposeFilePath", $composeProd,
        "-ServiceName", "odoo-prod",
        "-TargetDb", "alter3d_prod",
        "-FilestoreVolume", "alter3d_odoo_prod_filestore",
        "-IncludeNightlyMedia", "-SkipOffsite"
    )
    $dumpMatch = [regex]::Match($bkpRes.Output, 'runtime/backups/(alter3d_prod_online_([0-9TZ]+)\.dump)')
    if (-not $dumpMatch.Success) { throw "Expected alter3d_prod_online_*.dump in backup output:`n$($bkpRes.Output)" }
    $dumpLeaf  = $dumpMatch.Groups[1].Value
    $bkpStamp  = $dumpMatch.Groups[2].Value
    $dumpHost  = Join-Path $workspaceRoot "runtime\backups\$dumpLeaf"
    $createdBackups.Add($dumpHost)
    $createdBackups.Add("$dumpHost.sha256")
    $candMediaLeaf = "alter3d_prod_media_2am_$bkpStamp.tar.gz"
    $candMediaHost = Join-Path $workspaceRoot "runtime\backups\$candMediaLeaf"
    if (-not (Test-Path $candMediaHost)) {
        throw "Expected nightly media tarball '$candMediaHost' from -IncludeNightlyMedia, but file was not created!"
    }
    $mediaLeaf = $candMediaLeaf
    $createdBackups.Add($candMediaHost)
    Log "PROD_ONLINE_BACKUP: EXIT=0 dump=runtime/backups/$dumpLeaf media=$mediaLeaf"

    # 6. Execute & time (< 180s local cached-image window) the local Playbook Section 1.6 M1-aware rollback steps
    Log "--- Step 6: Execute Local Playbook Section 1.6 M1-Aware Rollback (Pre-Drop .sha256/TOC/tar + Marker -> Restore -> Recreate; excludes git checkout & docker pull) ---"
    $pyMutate = "import odoo; from odoo import SUPERUSER_ID, api; odoo.tools.config.parse_config(['-c','/etc/odoo/odoo.conf','-d','alter3d_prod']); reg=odoo.modules.registry.Registry('alter3d_prod'); cr=reg.cursor(); env=api.Environment(cr, SUPERUSER_ID, {}); c = env['res.company'].search([], order='id asc', limit=1); c.write({'phone': '+213550000999'}); cr.commit(); print(f'MUTATED_PHONE={c.phone}'); cr.close()"
    $mutRes = Invoke-Exec -File "docker" -CmdArgs ($dcBase + @("exec", "-T", "odoo-prod", "python3", "-c", $pyMutate))
    Log (($mutRes.Output -split "`n") | Where-Object { $_ -match 'MUTATED_PHONE=' } | Select-Object -Last 1)

    $swRollback = [System.Diagnostics.Stopwatch]::StartNew()
    $bkpBind = (Join-Path $workspaceRoot "runtime\backups").Replace('\', '/')
    # 6a) Pre-drop .sha256 checksum, copy, pg_restore -l TOC verification, tar -tzf filestore check, AND /tmp/alter3d_restore.verified marker BEFORE stopping odoo-prod or dropping DB!
    [void](Invoke-Exec -File "docker" -CmdArgs ($dcBase + @("exec", "-T", "postgres", "rm", "-f", "/tmp/alter3d_restore.verified")))
    $shaSidecar = "$dumpHost.sha256"
    if (-not (Test-Path $shaSidecar)) { throw "Expected dump checksum sidecar '$shaSidecar' missing!" }
    $expectedShaLine = ([System.IO.File]::ReadAllText($shaSidecar)).Trim()
    $actualDumpSha = (Get-FileHash -Path $dumpHost -Algorithm SHA256).Hash.ToLowerInvariant()
    if ($expectedShaLine -ne "$actualDumpSha  $dumpLeaf") {
        throw "Pre-drop .sha256 verification failed! Sidecar='$expectedShaLine' Actual='$actualDumpSha  $dumpLeaf'"
    }
    Log "CMD: docker compose -f compose.prod.yaml cp runtime/backups/$dumpLeaf postgres:/tmp/alter3d_restore.dump"
    [void](Invoke-Exec -File "docker" -CmdArgs ($dcBase + @("cp", $dumpHost, "postgres:/tmp/alter3d_restore.dump")))
    Log "CMD: docker compose -f compose.prod.yaml exec -T postgres pg_restore -l /tmp/alter3d_restore.dump"
    $tocRes = Invoke-Exec -File "docker" -CmdArgs ($dcBase + @("exec", "-T", "postgres", "pg_restore", "-l", "/tmp/alter3d_restore.dump"))
    $tocLines = ($tocRes.Output -split "`n").Count
    $tarTocRes = Invoke-Exec -File "docker" -CmdArgs @("run", "--rm", "-v", "${bkpBind}:/backups:ro", $pgImgPinned, "tar", "-tzf", "/backups/$mediaLeaf")
    $tarEntries = ($tarTocRes.Output -split "`n" | Where-Object { -not [string]::IsNullOrWhiteSpace($_) }).Count
    [void](Invoke-Exec -File "docker" -CmdArgs ($dcBase + @("exec", "-T", "postgres", "touch", "/tmp/alter3d_restore.verified")))
    Log "PRE_DROP_DUMP_VERIFY: EXIT=0 sha256_ok=True marker_ok=True toc_entries=$tocLines media_tar_entries=$tarEntries"

    # 6b) Verify marker, stop odoo-prod, DROP/CREATE OWNER alter3d_odoo, REVOKE/GRANT, pg_restore --no-owner --role=alter3d_odoo --exit-on-error
    [void](Invoke-Exec -File "docker" -CmdArgs ($dcBase + @("exec", "-T", "postgres", "test", "-f", "/tmp/alter3d_restore.verified")))
    Log "CMD: docker compose -f compose.prod.yaml stop odoo-prod"
    [void](Invoke-Exec -File "docker" -CmdArgs ($dcBase + @("stop", "odoo-prod")))
    [void](Invoke-Exec -File "docker" -CmdArgs ($dcBase + @("exec", "-T", "postgres", "psql", "-U", "alter3d_pg_admin", "-d", "postgres", "-v", "ON_ERROR_STOP=1", "-c", "DROP DATABASE IF EXISTS alter3d_prod;")))
    [void](Invoke-Exec -File "docker" -CmdArgs ($dcBase + @("exec", "-T", "postgres", "psql", "-U", "alter3d_pg_admin", "-d", "postgres", "-v", "ON_ERROR_STOP=1", "-c", "CREATE DATABASE alter3d_prod OWNER alter3d_odoo;")))
    [void](Invoke-Exec -File "docker" -CmdArgs ($dcBase + @("exec", "-T", "postgres", "psql", "-U", "alter3d_pg_admin", "-d", "postgres", "-v", "ON_ERROR_STOP=1", "-c", "REVOKE ALL ON DATABASE alter3d_prod FROM PUBLIC, alter3d_evolution; GRANT CONNECT, TEMPORARY ON DATABASE alter3d_prod TO alter3d_odoo;")))
    Log "CMD: docker compose -f compose.prod.yaml exec -T postgres pg_restore -U alter3d_pg_admin -d alter3d_prod --no-owner --role=alter3d_odoo --exit-on-error /tmp/alter3d_restore.dump"
    $restRes = Invoke-Exec -File "docker" -CmdArgs ($dcBase + @("exec", "-T", "postgres", "pg_restore", "-U", "alter3d_pg_admin", "-d", "alter3d_prod", "--no-owner", "--role=alter3d_odoo", "--exit-on-error", "/tmp/alter3d_restore.dump"))
    $restErrLines = @(($restRes.Output -split "`n") | Where-Object { $_ -match 'ERROR:' })
    Log "PG_RESTORE_RESULT: EXIT=$($restRes.ExitCode) error_lines=$($restErrLines.Count)"
    [void](Invoke-Exec -File "docker" -CmdArgs ($dcBase + @("exec", "-T", "postgres", "rm", "-f", "/tmp/alter3d_restore.dump", "/tmp/alter3d_restore.verified")))

    [void](Invoke-Exec -File "docker" -CmdArgs @("run", "--rm", "-v", "alter3d_odoo_prod_filestore:/target_fs", "-v", "${bkpBind}:/backups:ro", $pgImgPinned, "sh", "-c", "tar -tzf /backups/$mediaLeaf > /dev/null && rm -rf /target_fs/filestore/alter3d_prod && tar -xzf /backups/$mediaLeaf -C /target_fs"))
    Log "FILESTORE_RESTORE: EXIT=0 archive=$mediaLeaf"

    Log "CMD: docker compose -f compose.prod.yaml up -d --force-recreate postgres odoo-prod"
    [void](Invoke-Exec -File "docker" -CmdArgs ($dcBase + @("up", "-d", "--force-recreate", "postgres", "odoo-prod")))
    if (-not (Wait-Http200 -Url "http://127.0.0.1:28969/web/login" -MaxSeconds 60)) {
        throw "odoo-prod did not return HTTP 200 after M1 rollback!"
    }
    $swRollback.Stop()
    $rbSec = [math]::Round($swRollback.Elapsed.TotalSeconds, 2)

    $ownedTables = (Invoke-Exec -File "docker" -CmdArgs ($dcBase + @("exec", "-T", "postgres", "psql", "-U", "alter3d_pg_admin", "-d", "alter3d_prod", "-tAc", "SELECT COUNT(*) FROM pg_tables WHERE schemaname = 'public' AND tableowner = 'alter3d_odoo';"))).Output
    $badTables   = (Invoke-Exec -File "docker" -CmdArgs ($dcBase + @("exec", "-T", "postgres", "psql", "-U", "alter3d_pg_admin", "-d", "alter3d_prod", "-tAc", "SELECT COUNT(*) FROM pg_tables WHERE schemaname = 'public' AND tableowner <> 'alter3d_odoo';"))).Output
    Log "ROLLBACK_VERIFY: cached_local_duration=${rbSec}s (excludes git_checkout_and_docker_pull) alter3d_odoo_tables=$ownedTables mismatched_owners=$badTables http_login=200"
    if ($badTables -ne "0" -or $rbSec -ge 180) { throw "Rollback verification failed (mismatched=$badTables duration=${rbSec}s)" }

    $pyPostRb = "import odoo; from odoo import SUPERUSER_ID, api; odoo.tools.config.parse_config(['-c','/etc/odoo/odoo.conf','-d','alter3d_prod']); reg=odoo.modules.registry.Registry('alter3d_prod'); cr=reg.cursor(); env=api.Environment(cr, SUPERUSER_ID, {}); env.cr.execute('SELECT current_user, rolsuper FROM pg_roles WHERE rolname = current_user'); u, sup = env.cr.fetchone(); c = env['res.company'].search([], order='id asc', limit=1); reverted_phone = c.phone or ''; assert reverted_phone != '+213550000999', f'Mutation was not reverted: {reverted_phone}'; c.write({'phone': '+213550000188'}); cr.commit(); print(f'POST_ROLLBACK_ODOO_RW={u}|rolsuper={sup}|reverted_ok=True|write_ok=True'); assert u=='alter3d_odoo' and sup is False; cr.close()"
    $postRbRes = Invoke-Exec -File "docker" -CmdArgs ($dcBase + @("exec", "-T", "odoo-prod", "python3", "-c", $pyPostRb))
    Log (($postRbRes.Output -split "`n") | Where-Object { $_ -match 'POST_ROLLBACK_ODOO_RW=' } | Select-Object -Last 1)

    # 7. Execute local Playbook Section 2 password-rotation sequence (Windows PowerShell with -EnvFilePath) & prove old passwords are REFUSED
    Log "--- Step 7: Execute Local Playbook Section 2 Password Rotation (Windows PowerShell with -EnvFilePath) & Prove Old Passwords Refused (RC12-L2) ---"
    Write-DrillEnv -Path $drillEnv -OdooPw $odooPass2 -EvoPw $evoPass2
    Log "CMD: docker compose -f compose.prod.yaml up -d --wait postgres"
    [void](Invoke-Exec -File "docker" -CmdArgs ($dcBase + @("up", "-d", "--wait", "postgres")))
    $rotPgReady = $false
    for ($i = 0; $i -lt 30; $i++) {
        $r = Invoke-Exec -File "docker" -CmdArgs ($dcBase + @("exec", "-T", "postgres", "pg_isready", "-h", "127.0.0.1", "-U", "alter3d_pg_admin", "-d", "postgres")) -AllowNonZero
        if ($r.ExitCode -eq 0) { $rotPgReady = $true; break }
        Start-Sleep -Seconds 1
    }
    if (-not $rotPgReady) { throw "postgres did not pass pg_isready after password-rotation recreate!" }
    Log "CMD: docker compose -f compose.prod.yaml exec -T postgres bash /docker-entrypoint-initdb.d/10-init-prod-roles.sh"
    $rotInit = Invoke-Exec -File "docker" -CmdArgs ($dcBase + @("exec", "-T", "postgres", "bash", "/docker-entrypoint-initdb.d/10-init-prod-roles.sh"))
    Log "ROTATE_INIT_OUTPUT: $(($rotInit.Output -split "`n")[-1])"

    Log "CMD: scripts/render-prod-config.ps1 -EnvFilePath <drill.env>"
    [void](Invoke-Exec -File "powershell" -CmdArgs @("-ExecutionPolicy", "Bypass", "-File", (Join-Path $workspaceRoot "scripts\render-prod-config.ps1"), "-EnvFilePath", $drillEnv))
    Log "CMD: docker compose -f compose.prod.yaml up -d --force-recreate odoo-prod"
    [void](Invoke-Exec -File "docker" -CmdArgs ($dcBase + @("up", "-d", "--force-recreate", "odoo-prod")))
    Log "CMD: docker compose -f compose.prod.yaml --profile whatsapp up -d --force-recreate evolution-api"
    [void](Invoke-Exec -File "docker" -CmdArgs ($dcBase + @("--profile", "whatsapp", "up", "-d", "--force-recreate", "evolution-api")))

    # Old passwords MUST fail with password authentication failed (via Docker network host 'postgres' -> scram-sha-256)
    Log "CMD: docker compose -f compose.prod.yaml exec -T -e PGPASSWORD=<OLD_ODOO_PW> postgres psql -h postgres -U alter3d_odoo -d alter3d_prod -c 'SELECT 1;'"
    Log "CMD: docker compose -f compose.prod.yaml exec -T -e PGPASSWORD=<OLD_EVO_PW> postgres psql -h postgres -U alter3d_evolution -d alter3d_evolution -c 'SELECT 1;'"
    $oldOdooRes = Invoke-Exec -File "docker" -CmdArgs ($dcBase + @("exec", "-T", "-e", "PGPASSWORD=$odooPass1", "postgres", "psql", "-h", "postgres", "-U", "alter3d_odoo", "-d", "alter3d_prod", "-c", "SELECT 1;")) -AllowNonZero
    $oldEvoRes  = Invoke-Exec -File "docker" -CmdArgs ($dcBase + @("exec", "-T", "-e", "PGPASSWORD=$evoPass1", "postgres", "psql", "-h", "postgres", "-U", "alter3d_evolution", "-d", "alter3d_evolution", "-c", "SELECT 1;")) -AllowNonZero
    Log "OLD_ODOO_PASSWORD_REFUSED: EXIT=$($oldOdooRes.ExitCode) :: $(($oldOdooRes.Output -split "`n")[0])"
    Log "OLD_EVO_PASSWORD_REFUSED: EXIT=$($oldEvoRes.ExitCode) :: $(($oldEvoRes.Output -split "`n")[0])"
    if ($oldOdooRes.ExitCode -eq 0 -or $oldOdooRes.Output -notmatch 'password authentication failed') { throw "Old Odoo password still accepted!" }
    if ($oldEvoRes.ExitCode -eq 0 -or $oldEvoRes.Output -notmatch 'password authentication failed') { throw "Old Evolution password still accepted!" }

    # New passwords MUST work over scram-sha-256 & services return HTTP 200
    $newOdooRes = Invoke-Exec -File "docker" -CmdArgs ($dcBase + @("exec", "-T", "-e", "PGPASSWORD=$odooPass2", "postgres", "psql", "-h", "postgres", "-U", "alter3d_odoo", "-d", "alter3d_prod", "-tAc", "SELECT current_user;"))
    $newEvoRes  = Invoke-Exec -File "docker" -CmdArgs ($dcBase + @("exec", "-T", "-e", "PGPASSWORD=$evoPass2", "postgres", "psql", "-h", "postgres", "-U", "alter3d_evolution", "-d", "alter3d_evolution", "-tAc", "SELECT current_user;"))
    if (-not (Wait-Http200 -Url "http://127.0.0.1:28969/web/login" -MaxSeconds 60)) { throw "odoo-prod failed HTTP 200 after password rotation!" }
    if (-not (Wait-Http200 -Url "http://127.0.0.1:28980/" -MaxSeconds 60)) { throw "evolution-api failed HTTP 200 after password rotation!" }
    Log "ROTATED_SERVICES_OK: odoo_psql=$($newOdooRes.Output) evo_psql=$($newEvoRes.Output) odoo_http=200 evo_http=200"
} finally {
    Log "--- Step 8: Cleanup Disposable Prod Stack, Volumes & Temporary Artifacts ---"
    $ErrorActionPreference = "Continue"
    & docker @($dcBase + @("--profile", "whatsapp", "down", "-v", "--remove-orphans")) > $null 2>&1
    Remove-Item -Force -ErrorAction SilentlyContinue $drillEnv
    if ($null -ne $savedProdConf) {
        [System.IO.File]::WriteAllBytes($prodConf, $savedProdConf)
    } else {
        Remove-Item -Force -ErrorAction SilentlyContinue $prodConf
    }
    foreach ($f in $createdBackups) {
        Remove-Item -Force -ErrorAction SilentlyContinue $f
    }
    if ($null -ne $savedBkpLog) {
        [System.IO.File]::WriteAllBytes($bkpLogPath, $savedBkpLog)
    } else {
        Remove-Item -Force -ErrorAction SilentlyContinue $bkpLogPath
    }
    $leftVols = @(& docker volume ls --format "{{.Name}}" | Where-Object { $_ -match '^alter3d_odoo_prod_' })
    $leftNets = @(& docker network ls --format "{{.Name}}" | Where-Object { $_ -match '^alter3d_odoo_prod_' })
    Log "CLEANUP_VERIFY: remaining_prod_volumes=$($leftVols.Count) remaining_prod_networks=$($leftNets.Count)"
    $ErrorActionPreference = "Stop"
}

if ($leftVols.Count -ne 0 -or $leftNets.Count -ne 0) {
    throw "Incomplete cleanup: volumes=$($leftVols -join ',') networks=$($leftNets -join ',')"
}

Log ""
Log "RESULT: PASS"
$outDir = Join-Path $workspaceRoot "runtime\logs"
New-Item -ItemType Directory -Force -Path $outDir | Out-Null
[System.IO.File]::WriteAllText((Join-Path $outDir "postgres-m1-isolation.log"), ($logLines -join "`n") + "`n", [System.Text.UTF8Encoding]::new($false))
Write-Host "WROTE runtime/logs/postgres-m1-isolation.log (RESULT: PASS)" -ForegroundColor Green
exit 0

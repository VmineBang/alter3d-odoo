#Requires -Version 5.1
<#
.SYNOPSIS
    Initializes a strictly isolated standalone Layl (Candle ERP) Odoo 19.0 database (`layl_dev`) when Layl comes off hold.
.DESCRIPTION
    Layl / Alter Candle is strictly ON HOLD inside the active Alter 3D Print ERP (`alter3d_dev`).
    When the Owner decides to launch Layl as its own independent business ERP, this script
    provisions a completely separate PostgreSQL database (`layl_dev`), separate Odoo runtime config
    (`runtime/config/odoo.layl.conf`), separate filestore volume, and dedicated loopback HTTP port
    (default 127.0.0.1:28269) with ZERO shared state, records, or active-company bleed with `alter3d_dev`.

    Safety gate: running this script without `-ConfirmActivate` prints the isolated launch plan
    and exits without modifying PostgreSQL, Docker, or runtime configs.
.PARAMETER DatabaseName
    Target standalone PostgreSQL database name for Layl (default: `layl_dev`). Cannot match `alter3d_dev` or `alter3d_test`.
.PARAMETER HttpPort
    Dedicated loopback HTTP port for Layl standalone preview (default: 28269). Must avoid Alter 3D Print (28069/28169) and legacy ranges (18000-19091).
.PARAMETER GeventPort
    Dedicated loopback gevent/websocket port for Layl standalone preview (default: 28272).
.PARAMETER ConfirmActivate
    Explicit Owner confirmation switch required to create the isolated Layl database and runtime configuration.
#>

[CmdletBinding()]
param(
    [string]$DatabaseName = "layl_dev",
    [int]$HttpPort = 28269,
    [int]$GeventPort = 28272,
    [switch]$ConfirmActivate
)

Set-StrictMode -Version Latest
$ErrorActionPreference = "Stop"

$workspaceRoot = (Resolve-Path (Join-Path $PSScriptRoot "..")).Path
$envPath = Join-Path $workspaceRoot ".env"
$composeFile = Join-Path $workspaceRoot "compose.yaml"

if (-not (Test-Path $envPath)) {
    throw ".env is missing at $envPath. Copy .env.example to .env and populate strong secrets first."
}

function Read-DotEnv {
    param([string]$Path)
    $map = @{}
    foreach ($line in (Get-Content $Path)) {
        if ($line -match '^\s*(#|$)') { continue }
        if ($line -match '^\s*([A-Za-z_][A-Za-z0-9_]*)\s*=\s*(.*)\s*$') {
            $map[$Matches[1]] = $Matches[2].Trim()
        }
    }
    return $map
}

function Protect-LogText {
    param([string]$Text, [hashtable]$EnvMap)
    $clean = $Text
    foreach ($secretKey in @("POSTGRES_PASSWORD", "ODOO_ADMIN_PASSWD", "ODOO_SYNTHETIC_ADMIN_PASSWORD", "ODOO_SYNTHETIC_DEMO_PASSWORD", "EVOLUTION_API_KEY", "EVOLUTION_WEBHOOK_SECRET")) {
        if ($EnvMap.ContainsKey($secretKey) -and $EnvMap[$secretKey].Length -ge 4) {
            $clean = $clean.Replace($EnvMap[$secretKey], "[REDACTED_$secretKey]")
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
        throw "docker $($DockerArgs -join ' ') failed with exit code $exitCode`n$($output -join "`n")"
    }
    return @{ ExitCode = $exitCode; Output = ($output -join "`n") }
}

$envMap = Read-DotEnv -Path $envPath
foreach ($req in @("POSTGRES_USER", "POSTGRES_PASSWORD", "POSTGRES_DB", "ODOO_DEV_DB", "ODOO_TEST_DB", "ODOO_ADMIN_PASSWD", "ODOO_SYNTHETIC_ADMIN_LOGIN", "ODOO_SYNTHETIC_ADMIN_PASSWORD")) {
    if (-not $envMap.ContainsKey($req) -or [string]::IsNullOrWhiteSpace($envMap[$req]) -or $envMap[$req].StartsWith("CHANGE_ME")) {
        throw "Missing or placeholder .env variable: $req"
    }
}

# Strict database & port isolation guards (never touch alter3d_dev, alter3d_test, or reserved port ranges)
if ($DatabaseName -notmatch '^[a-z][a-z0-9_]{1,40}$') {
    throw "Invalid DatabaseName '$DatabaseName'. Use lowercase letters, digits, and underscores only."
}
$forbiddenDbs = @("postgres", "template0", "template1", "alter3d_dev", "alter3d_test", $envMap["ODOO_DEV_DB"], $envMap["ODOO_TEST_DB"])
if ($forbiddenDbs -contains $DatabaseName) {
    throw "Refused: '$DatabaseName' is reserved for Alter 3D Print or PostgreSQL system databases. Choose an isolated Layl DB such as 'layl_dev'."
}
foreach ($portVal in @($HttpPort, $GeventPort)) {
    if (($portVal -ge 18000 -and $portVal -le 19091) -or (@(28069, 28072, 28169, 28172, 25432, 28080) -contains $portVal)) {
        throw "Refused: port $portVal overlaps reserved legacy or Alter 3D Print ERP ports."
    }
}
if ($HttpPort -eq $GeventPort) {
    throw "HttpPort and GeventPort must be distinct."
}

if (-not $ConfirmActivate) {
    Write-Host "=== Layl Standalone ERP Provisioner (ON HOLD -- Dry-Run Notice) ===" -ForegroundColor Yellow
    Write-Host "Layl / Candle ERP is currently ON HOLD and hidden from Alter 3D Print (alter3d_dev)."
    Write-Host "Target isolated database : $DatabaseName (separate from $($envMap['ODOO_DEV_DB']))"
    Write-Host "Target runtime config    : runtime/config/odoo.layl.conf (dbfilter = ^$DatabaseName`$)"
    Write-Host "Target loopback preview  : http://127.0.0.1:$HttpPort/web/login (gevent: $GeventPort)"
    Write-Host "Target filestore volume  : layl_odoo_filestore (strictly isolated from alter3d_odoo_filestore_dev)"
    Write-Host ""
    Write-Host "To provision Layl standalone ERP once off hold, re-run with:" -ForegroundColor Cyan
    Write-Host "  .\scripts\init-layl-erp.ps1 -DatabaseName $DatabaseName -HttpPort $HttpPort -GeventPort $GeventPort -ConfirmActivate" -ForegroundColor Cyan
    exit 0
}

foreach ($sub in @("runtime\config", "runtime\logs")) {
    $dir = Join-Path $workspaceRoot $sub
    if (-not (Test-Path $dir)) {
        New-Item -ItemType Directory -Path $dir -Force | Out-Null
    }
}

$listeners = Get-NetTCPConnection -State Listen -ErrorAction SilentlyContinue | Where-Object { @($HttpPort, $GeventPort) -contains $_.LocalPort }
foreach ($l in $listeners) {
    throw "Port $($l.LocalPort) on $($l.LocalAddress) is already occupied by PID $($l.OwningProcess)."
}

# Render isolated Layl Odoo config from template (bound strictly to $DatabaseName)
$templatePath = Join-Path $workspaceRoot "config\odoo.dev.conf.template"
$laylConfPath = Join-Path $workspaceRoot "runtime\config\odoo.layl.conf"
$rawConf = [System.IO.File]::ReadAllText($templatePath)
$renderedConf = $rawConf.
    Replace("__ODOO_ADMIN_PASSWD__", $envMap["ODOO_ADMIN_PASSWD"]).
    Replace("__POSTGRES_USER__", $envMap["POSTGRES_USER"]).
    Replace("__POSTGRES_PASSWORD__", $envMap["POSTGRES_PASSWORD"]).
    Replace("__ODOO_DEV_DB__", $DatabaseName).
    Replace("__ODOO_TEST_DB__", $DatabaseName).
    Replace("`r`n", "`n")
[System.IO.File]::WriteAllText($laylConfPath, $renderedConf, [System.Text.UTF8Encoding]::new($false))
Write-Host "[PASS] Rendered isolated runtime/config/odoo.layl.conf for database '$DatabaseName'." -ForegroundColor Green

# Ensure PostgreSQL 16 service is running and healthy
[void](Invoke-DockerCommand -DockerArgs @("compose", "-f", $composeFile, "up", "-d", "postgres"))
$pgHealthy = $false
for ($i = 0; $i -lt 30; $i++) {
    $hc = Invoke-DockerCommand -DockerArgs @("compose", "-f", $composeFile, "exec", "-T", "postgres", "pg_isready", "-U", $envMap["POSTGRES_USER"], "-d", $envMap["POSTGRES_DB"]) -AllowNonZero
    if ($hc.ExitCode -eq 0) {
        $pgHealthy = $true
        break
    }
    Start-Sleep -Seconds 2
}
if (-not $pgHealthy) {
    throw "PostgreSQL 16 failed health check."
}

$laylModules = @(
    "web_responsive",
    "web_company_context_highlight",
    "web_notify",
    "contacts",
    "account",
    "stock",
    "sale_management",
    "purchase",
    "mrp",
    "maintenance",
    "l10n_dz",
    "alter3d_core",
    "alter3d_security",
    "alter3d_contacts",
    "alter3d_inventory",
    "alter3d_files",
    "alter3d_finance",
    "alter3d_sales",
    "alter3d_molds",
    "alter3d_maintenance",
    "alter3d_candles",
    "alter3d_shipping",
    "alter3d_whatsapp",
    "alter3d_documents",
    "alter3d_analytics",
    "alter3d_ops_hardening",
    "alter3d_workspace_ui"
)
$laylModulesCsv = $laylModules -join ","

$dbCheck = Invoke-DockerCommand -DockerArgs @(
    "compose", "-f", $composeFile, "exec", "-T", "postgres",
    "psql", "-U", $envMap["POSTGRES_USER"], "-d", $envMap["POSTGRES_DB"], "-tAc",
    "SELECT 1 FROM pg_database WHERE datname = '$DatabaseName';"
)
$laylConfMount = $laylConfPath.Replace('\', '/')
$addonsMount = (Join-Path $workspaceRoot "addons").Replace('\', '/')
$ocaMount = (Join-Path $workspaceRoot "oca-addons").Replace('\', '/')

if ($dbCheck.Output.Trim() -ne "1") {
    Write-Host "Creating isolated PostgreSQL database '$DatabaseName'..." -ForegroundColor Cyan
    [void](Invoke-DockerCommand -DockerArgs @(
        "compose", "-f", $composeFile, "exec", "-T", "postgres",
        "psql", "-U", $envMap["POSTGRES_USER"], "-d", $envMap["POSTGRES_DB"], "-c",
        "CREATE DATABASE $DatabaseName OWNER $($envMap['POSTGRES_USER']);"
    ))
    $initRes = Invoke-DockerCommand -DockerArgs @(
        "run", "--rm", "--network", "alter3d_odoo_net",
        "-v", "layl_odoo_filestore:/var/lib/odoo",
        "-v", "${addonsMount}:/mnt/extra-addons:ro",
        "-v", "${ocaMount}:/mnt/oca-addons:ro",
        "-v", "${laylConfMount}:/etc/odoo/odoo.conf:ro",
        "odoo:19.0",
        "odoo", "-c", "/etc/odoo/odoo.conf", "-d", $DatabaseName,
        "-i", "base,web,$laylModulesCsv", "--without-demo=True", "--stop-after-init"
    )
    $sanitizedInit = Protect-LogText -Text $initRes.Output -EnvMap $envMap
    [System.IO.File]::WriteAllText((Join-Path $workspaceRoot "runtime\logs\layl-init.log"), $sanitizedInit, [System.Text.UTF8Encoding]::new($false))
    Write-Host "[PASS] Initialized isolated Layl database '$DatabaseName' (log: runtime/logs/layl-init.log)." -ForegroundColor Green
} else {
    Write-Host "Database '$DatabaseName' already exists; upgrading Layl modules..." -ForegroundColor Cyan
    $updRes = Invoke-DockerCommand -DockerArgs @(
        "run", "--rm", "--network", "alter3d_odoo_net",
        "-v", "layl_odoo_filestore:/var/lib/odoo",
        "-v", "${addonsMount}:/mnt/extra-addons:ro",
        "-v", "${ocaMount}:/mnt/oca-addons:ro",
        "-v", "${laylConfMount}:/etc/odoo/odoo.conf:ro",
        "odoo:19.0",
        "odoo", "-c", "/etc/odoo/odoo.conf", "-d", $DatabaseName,
        "-u", $laylModulesCsv, "--without-demo=True", "--stop-after-init"
    )
    $sanitizedUpd = Protect-LogText -Text $updRes.Output -EnvMap $envMap
    [System.IO.File]::WriteAllText((Join-Path $workspaceRoot "runtime\logs\layl-upgrade.log"), $sanitizedUpd, [System.Text.UTF8Encoding]::new($false))
    Write-Host "[PASS] Upgraded Layl modules on '$DatabaseName'." -ForegroundColor Green
}

$demoPass = if ($envMap.ContainsKey("ODOO_SYNTHETIC_DEMO_PASSWORD") -and -not [string]::IsNullOrWhiteSpace($envMap["ODOO_SYNTHETIC_DEMO_PASSWORD"])) {
    $envMap["ODOO_SYNTHETIC_DEMO_PASSWORD"]
} else {
    $envMap["ODOO_SYNTHETIC_ADMIN_PASSWORD"]
}

$laylSeedPy = @'
import os
from odoo import Command, api

admin = env.ref('base.user_admin')
admin.write({
    'name': 'Layl Bootstrap Admin (Synthetic)',
    'login': os.environ['BOOT_LOGIN'],
    'password': os.environ['BOOT_PASS'],
    'email': 'bootstrap.admin@synthetic.layl.local',
})

co_layl = env.ref('alter3d_core.company_alter_candle_synthetic')
co_3d = env.ref('alter3d_core.company_alter_3d_print_synthetic', raise_if_not_found=False)
dz_country = env.ref('base.dz', raise_if_not_found=False)

co_vals = {
    'name': 'Layl',
    'alter3d_fiscal_mode': 'standard_private',
}
if dz_country:
    co_vals['country_id'] = dz_country.id
co_layl.sudo().write(co_vals)
if hasattr(co_layl, '_alter3d_chart_ref') and not co_layl._alter3d_chart_ref('l10n_dz_411'):
    env['account.chart.template'].try_loading('dz', company=co_layl, install_demo=False)
if hasattr(co_layl, '_alter3d_apply_scf_fixups'):
    co_layl._alter3d_apply_scf_fixups()
if hasattr(co_layl, '_alter3d_ensure_custody_journals'):
    co_layl._alter3d_ensure_custody_journals()

env['stock.warehouse']._bootstrap_company_warehouses_and_zones()

grp_owner = env.ref('alter3d_security.group_alter3d_owner')
grp_candle_ui = env.ref('alter3d_candles.group_alter3d_candle_ui_enabled')

admin.write({
    'company_id': co_layl.id,
    'company_ids': [Command.set([co_layl.id])],
    'group_ids': [Command.link(grp_candle_ui.id)],
})

Users = env['res.users']
owner1 = Users.with_context(active_test=False).search([('login', '=', 'owner1.layl')], limit=1)
owner_vals = {
    'name': 'Chamil AMINE',
    'login': 'owner1.layl',
    'email': 'owner1@synthetic.layl.local',
    'password': os.environ['DEMO_PASS'],
    'active': True,
    'company_id': co_layl.id,
    'company_ids': [Command.set([co_layl.id])],
    'group_ids': [Command.set([grp_owner.id, grp_candle_ui.id])],
}
if owner1:
    owner1.with_user(admin).write(owner_vals)
else:
    owner1 = Users.with_user(admin).create(owner_vals)

settings = env['alter3d.security.settings'].get_settings()
settings.with_user(admin).write({
    'bootstrap_admin_login': os.environ['BOOT_LOGIN'],
    'primary_security_admin_user_id': owner1.id,
})

# Activate Layl Make-to-Stock candle workflow strictly inside isolated layl_dev
owner1_env = api.Environment(env.cr, owner1.id, {'allowed_company_ids': [co_layl.id]})
if not co_layl.alter3d_candles_enabled:
    owner1_env['res.company'].browse(co_layl.id).action_alter3d_enable_candles()

# Archive the 3D print fixture inside layl_dev so Layl is the sole active company
if co_3d and co_3d.with_context(active_test=False).exists():
    for usr in Users.sudo().with_context(active_test=False).search([('company_ids', 'in', [co_3d.id])]):
        upd = {'company_ids': [Command.unlink(co_3d.id)]}
        if usr.company_id.id == co_3d.id:
            upd['company_id'] = co_layl.id
            upd['company_ids'] = [Command.link(co_layl.id), Command.unlink(co_3d.id)]
        elif co_layl.id not in usr.company_ids.ids:
            upd['company_ids'] = [Command.link(co_layl.id), Command.unlink(co_3d.id)]
        usr.write(upd)
    co_3d.with_context(active_test=False).sudo().write({'active': False})

env.cr.commit()
print('LAYL_STANDALONE_ERP_SEEDED')
'@

$tmpSeedFile = Join-Path $workspaceRoot "runtime\config\.tmp_layl_seed.py"
$tmpSeedMount = $tmpSeedFile.Replace('\', '/')
$prev = $ErrorActionPreference
$ErrorActionPreference = "Continue"
try {
    [System.IO.File]::WriteAllBytes($tmpSeedFile, [System.Text.UTF8Encoding]::new($false).GetBytes($laylSeedPy.TrimStart([char]0xFEFF)))
    $seedOut = & docker run --rm --network alter3d_odoo_net `
        -v "layl_odoo_filestore:/var/lib/odoo" `
        -v "${addonsMount}:/mnt/extra-addons:ro" `
        -v "${ocaMount}:/mnt/oca-addons:ro" `
        -v "${laylConfMount}:/etc/odoo/odoo.conf:ro" `
        -v "${tmpSeedMount}:/tmp/layl_seed.py:ro" `
        -e "BOOT_LOGIN=$($envMap['ODOO_SYNTHETIC_ADMIN_LOGIN'])" `
        -e "BOOT_PASS=$($envMap['ODOO_SYNTHETIC_ADMIN_PASSWORD'])" `
        -e "DEMO_PASS=$demoPass" `
        odoo:19.0 sh -c "odoo shell -c /etc/odoo/odoo.conf -d $DatabaseName --no-http < /tmp/layl_seed.py" 2>&1 | ForEach-Object { $_.ToString() }
    $seedExit = $LASTEXITCODE
} finally {
    if (Test-Path $tmpSeedFile) { Remove-Item $tmpSeedFile -Force }
    $ErrorActionPreference = $prev
}
if ($seedExit -ne 0 -or ($seedOut -join "`n") -notmatch "LAYL_STANDALONE_ERP_SEEDED") {
    $safeErr = Protect-LogText -Text ($seedOut -join "`n") -EnvMap $envMap
    throw "Failed to seed standalone Layl ERP database '$DatabaseName' (exit=$seedExit):`n$safeErr"
}

Write-Host "[PASS] Standalone Layl ERP database '$DatabaseName' is ready (strictly isolated from $($envMap['ODOO_DEV_DB']))." -ForegroundColor Green
Write-Host ""
Write-Host "Start the isolated Layl preview container on loopback only with:" -ForegroundColor Cyan
Write-Host "  docker run -d --name layl-odoo-dev --network alter3d_odoo_net -p 127.0.0.1:${HttpPort}:8069 -p 127.0.0.1:${GeventPort}:8072 -v layl_odoo_filestore:/var/lib/odoo -v ${addonsMount}:/mnt/extra-addons:ro -v ${ocaMount}:/mnt/oca-addons:ro -v ${laylConfMount}:/etc/odoo/odoo.conf:ro odoo:19.0 odoo -c /etc/odoo/odoo.conf" -ForegroundColor Cyan
Write-Host "Then open: http://127.0.0.1:$HttpPort/web/login (user: owner1.layl)" -ForegroundColor Cyan

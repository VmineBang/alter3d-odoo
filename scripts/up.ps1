#Requires -Version 5.1
<#
.SYNOPSIS
    Boots or updates the isolated ALTER3D Odoo 19.0 + PostgreSQL 16 development stack (Phases 0-24) on 127.0.0.1:28069.
.DESCRIPTION
    Verifies target ports are free (or owned only by alter3d-odoo), renders gitignored
    runtime/config/*.conf from templates + .env, starts postgres:16, installs/upgrades
    all OCA LGPL-3 web modules + native + all 26 Phases 0-24 alter3d_* modules on alter3d_dev,
    refreshes complete French (fr_FR) translations from addons/alter3d_*/i18n/fr.po,
    auto-wires gitignored secrets/yalidine.env and secrets/bambu_cloud.env via read-only mounts,
    seeds pure Alter 3D Print (02-cobalt-matte) brand identity & logo, Chamil AMINE (60%) &
    Cherouat Chahine (40%) shareholding, single-company principals (Layl archived & ON HOLD;
    use scripts/init-layl-erp.ps1 for standalone Layl ERP), warehouses/zones, multi-color
    PLA/PETG spools, Watchtower-ready Bambu P1S/A1 printers & live telemetry, 5-family molds,
    PM schedules & repairs, Yalidine shipments, two-way WhatsApp inbox/outbox & PRO-07 alerts,
    Client Physical Pieces (Bon de Reception), Product Multi-Media gallery, Alter 3D Print
    Operational/Financial BI KPIs, 2-Brain Darja AI briefings/proposals, Wave 4 Storefront,
    COD Funnel, Parallel-FX Rates (248 DZD/EUR, 232 DZD/USD), Ad Campaign ROAS, 4 Connected
    Social Media Accounts & Subscriber Counters, Worldwide Export Dossier, System Health checks,
    and CoreUI Golden-Ratio Home Dashboards (without storing passwords in source or logs),
    starts odoo-dev, and waits for HTTP 200.
#>

[CmdletBinding()]
param()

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
    param([string]$Text, [hashtable]$EnvMap, [string[]]$ExtraSecrets = @())
    $clean = $Text
    foreach ($secretKey in @("POSTGRES_PASSWORD", "ODOO_ADMIN_PASSWD", "ODOO_SYNTHETIC_ADMIN_PASSWORD", "ODOO_SYNTHETIC_DEMO_PASSWORD", "EVOLUTION_API_KEY", "EVOLUTION_WEBHOOK_SECRET")) {
        if ($EnvMap.ContainsKey($secretKey) -and $EnvMap[$secretKey].Length -ge 4) {
            $clean = $clean.Replace($EnvMap[$secretKey], "[REDACTED_$secretKey]")
        }
    }
    foreach ($sVal in $ExtraSecrets) {
        if (-not [string]::IsNullOrWhiteSpace($sVal) -and $sVal.Length -ge 6) {
            $clean = $clean.Replace($sVal, "[REDACTED_SECRET]")
        }
    }
    return $clean
}

function Render-ConfigTemplate {
    param([string]$TemplatePath, [string]$OutPath, [hashtable]$EnvMap)
    $raw = [System.IO.File]::ReadAllText($TemplatePath)
    $rendered = $raw.
        Replace("__ODOO_ADMIN_PASSWD__", $EnvMap["ODOO_ADMIN_PASSWD"]).
        Replace("__POSTGRES_USER__", $EnvMap["POSTGRES_USER"]).
        Replace("__POSTGRES_PASSWORD__", $EnvMap["POSTGRES_PASSWORD"]).
        Replace("__ODOO_DEV_DB__", $EnvMap["ODOO_DEV_DB"]).
        Replace("__ODOO_TEST_DB__", $EnvMap["ODOO_TEST_DB"]).
        Replace("`r`n", "`n")
    [System.IO.File]::WriteAllText($OutPath, $rendered, [System.Text.UTF8Encoding]::new($false))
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
$demoPass = if ($envMap.ContainsKey("ODOO_SYNTHETIC_DEMO_PASSWORD") -and -not [string]::IsNullOrWhiteSpace($envMap["ODOO_SYNTHETIC_DEMO_PASSWORD"])) {
    $envMap["ODOO_SYNTHETIC_DEMO_PASSWORD"]
} else {
    $envMap["ODOO_SYNTHETIC_ADMIN_PASSWORD"]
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

$waSecretsPath = Join-Path $workspaceRoot "secrets\whatsapp.env"
$waEnvMap = if (Test-Path $waSecretsPath) { Read-DotEnv -Path $waSecretsPath } else { @{} }
$waLine1Phone = if ($waEnvMap.ContainsKey("WA_LINE1_PHONE") -and -not [string]::IsNullOrWhiteSpace($waEnvMap["WA_LINE1_PHONE"])) { $waEnvMap["WA_LINE1_PHONE"] } else { "0770043133" }
$waLine2Phone = if ($waEnvMap.ContainsKey("WA_LINE2_PHONE") -and -not [string]::IsNullOrWhiteSpace($waEnvMap["WA_LINE2_PHONE"])) { $waEnvMap["WA_LINE2_PHONE"] } else { "0540026976" }

$extraSecretsToRedact = New-Object System.Collections.Generic.List[string]
$yalSecretsPath = Join-Path $workspaceRoot "secrets\yalidine.env"
$yalCourSecretsPath = Join-Path $workspaceRoot "secrets\yalidine_couriers.env"
$bambuSecretsPath = Join-Path $workspaceRoot "secrets\bambu_cloud.env"
foreach ($secPath in @($yalSecretsPath, $yalCourSecretsPath, $bambuSecretsPath)) {
    if (Test-Path $secPath) {
        $secMap = Read-DotEnv -Path $secPath
        foreach ($kv in $secMap.GetEnumerator()) {
            if ($kv.Key -match '(TOKEN|KEY|SECRET|PASSWORD|API_ID)' -and $kv.Value.Length -ge 6 -and -not $kv.Value.StartsWith("PASTE_") -and -not $kv.Value.StartsWith("AUTO_") -and -not $kv.Value.StartsWith("CHANGE_ME")) {
                $extraSecretsToRedact.Add($kv.Value)
            }
        }
    }
}

foreach ($sub in @("runtime\config", "runtime\logs", "runtime\backups")) {
    $dir = Join-Path $workspaceRoot $sub
    if (-not (Test-Path $dir)) {
        New-Item -ItemType Directory -Path $dir -Force | Out-Null
    }
}

# Check ports are free unless already owned by alter3d-odoo containers
$runningOwnPorts = @()
$psRes = Invoke-DockerCommand -DockerArgs @("compose", "-f", $composeFile, "ps", "--format", "json") -AllowNonZero
$stackRunning = ($psRes.ExitCode -eq 0 -and -not [string]::IsNullOrWhiteSpace($psRes.Output))
if ($stackRunning) {
    $runningOwnPorts = @(28069, 28072, 25432, 28080)
}
$targetPorts = @(28069, 28072, 28169, 28172, 25432, 28080)
$listeners = Get-NetTCPConnection -State Listen -ErrorAction SilentlyContinue | Where-Object { $targetPorts -contains $_.LocalPort }
foreach ($l in $listeners) {
    if ($runningOwnPorts -notcontains $l.LocalPort) {
        throw "Port $($l.LocalPort) on $($l.LocalAddress) is already occupied by PID $($l.OwningProcess)."
    }
}
Write-Host "[PASS] Target loopback ports checked (28069, 28072, 28169, 28172, 25432, 28080)." -ForegroundColor Green

# Render runtime config templates
$devConfPath = Join-Path $workspaceRoot "runtime\config\odoo.dev.conf"
$testConfPath = Join-Path $workspaceRoot "runtime\config\odoo.test.conf"
Render-ConfigTemplate -TemplatePath (Join-Path $workspaceRoot "config\odoo.dev.conf.template") -OutPath $devConfPath -EnvMap $envMap
Render-ConfigTemplate -TemplatePath (Join-Path $workspaceRoot "config\odoo.test.conf.template") -OutPath $testConfPath -EnvMap $envMap
Write-Host "[PASS] Rendered gitignored runtime/config/odoo.dev.conf and odoo.test.conf." -ForegroundColor Green

# Start Postgres 16 first and wait until healthy
Write-Host "Starting PostgreSQL 16 (alter3d-odoo)..." -ForegroundColor Cyan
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
    throw "PostgreSQL 16 failed health check in alter3d-odoo."
}
Write-Host "[PASS] PostgreSQL 16 is healthy." -ForegroundColor Green

# Stop odoo-dev cleanly before installing/upgrading modules on alter3d_dev
[void](Invoke-DockerCommand -DockerArgs @("compose", "-f", $composeFile, "stop", "odoo-dev") -AllowNonZero)

$devDb = $envMap["ODOO_DEV_DB"]
$targetModules = @(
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
$targetModulesCsv = $targetModules -join ","

$dbCheck = Invoke-DockerCommand -DockerArgs @(
    "compose", "-f", $composeFile, "exec", "-T", "postgres",
    "psql", "-U", $envMap["POSTGRES_USER"], "-d", $envMap["POSTGRES_DB"], "-tAc",
    "SELECT 1 FROM pg_database WHERE datname = '$devDb';"
)
$needsInit = ($dbCheck.Output.Trim() -ne "1")

if ($needsInit) {
    Write-Host "Initializing $devDb with base,web,$targetModulesCsv..." -ForegroundColor Cyan
    [void](Invoke-DockerCommand -DockerArgs @(
        "compose", "-f", $composeFile, "exec", "-T", "postgres",
        "psql", "-U", $envMap["POSTGRES_USER"], "-d", $envMap["POSTGRES_DB"], "-c",
        "CREATE DATABASE $devDb OWNER $($envMap['POSTGRES_USER']);"
    ) -AllowNonZero)

    $initRes = Invoke-DockerCommand -DockerArgs @(
        "compose", "-f", $composeFile, "run", "--rm", "--no-deps", "odoo-dev",
        "odoo", "-c", "/etc/odoo/odoo.conf", "-d", $devDb,
        "-i", "base,web,$targetModulesCsv", "--without-demo=True", "--stop-after-init"
    )
    $sanitizedInit = Protect-LogText -Text $initRes.Output -EnvMap $envMap
    [System.IO.File]::WriteAllText((Join-Path $workspaceRoot "runtime\logs\dev-init.log"), $sanitizedInit, [System.Text.UTF8Encoding]::new($false))
    Write-Host "[PASS] Initialized $devDb (sanitized log saved to runtime/logs/dev-init.log)." -ForegroundColor Green
} else {
    $modSql = "SELECT name FROM ir_module_module WHERE name IN ('" + ($targetModules -join "','") + "') AND state = 'installed';"
    $installedRes = Invoke-DockerCommand -DockerArgs @(
        "compose", "-f", $composeFile, "exec", "-T", "postgres",
        "psql", "-U", $envMap["POSTGRES_USER"], "-d", $devDb, "-tAc", $modSql
    ) -AllowNonZero
    $installedSet = @()
    if ($installedRes.ExitCode -eq 0 -and -not [string]::IsNullOrWhiteSpace($installedRes.Output)) {
        $installedSet = @($installedRes.Output -split "`r?`n" | ForEach-Object { $_.Trim() } | Where-Object { $_ })
    }
    $toInstall = @($targetModules | Where-Object { $installedSet -notcontains $_ })
    $odooArgs = @("compose", "-f", $composeFile, "run", "--rm", "--no-deps", "odoo-dev", "odoo", "-c", "/etc/odoo/odoo.conf", "-d", $devDb)
    if ($toInstall.Count -gt 0) {
        Write-Host "Installing new Phases 2-13 modules on $devDb ($($toInstall -join ','))..." -ForegroundColor Cyan
        $odooArgs += @("-i", ($toInstall -join ","))
    }
    $upgradeCandidates = @($targetModules | Where-Object { $toInstall -notcontains $_ })
    if ($upgradeCandidates.Count -gt 0) {
        Write-Host "Upgrading existing modules on $devDb ($($upgradeCandidates -join ','))..." -ForegroundColor Cyan
        $odooArgs += @("-u", ($upgradeCandidates -join ","))
    }
    $odooArgs += @("--without-demo=True", "--stop-after-init")
    $updRes = Invoke-DockerCommand -DockerArgs $odooArgs
    $sanitizedUpd = Protect-LogText -Text $updRes.Output -EnvMap $envMap
    [System.IO.File]::WriteAllText((Join-Path $workspaceRoot "runtime\logs\dev-upgrade.log"), $sanitizedUpd, [System.Text.UTF8Encoding]::new($false))
    Write-Host "[PASS] Synced Phases 0-13 modules on $devDb (log saved to runtime/logs/dev-upgrade.log)." -ForegroundColor Green
}

# Idempotent synthetic seed for Phases 1-13 demo principals, workshop, Bambu, molds, maintenance, candles, shipping & WhatsApp
Write-Host "Configuring synthetic bootstrap admin and Phases 1-13 demo fixtures on $devDb..." -ForegroundColor Cyan
$pyShellScript = @'
import base64
import os
from datetime import timedelta
from odoo import Command, api, fields

# FR-I18N-01 & FR-EN-FULL-SWITCH-01: Activate French (fr_FR) idempotently alongside English (en_US) and refresh all alter3d_* fr.po translations
fr_lang = env['res.lang'].with_context(active_test=False).search([('code', '=', 'fr_FR')], limit=1)
if fr_lang and not fr_lang.active:
    fr_lang.active = True
    env['ir.module.module'].search([('state', '=', 'installed')])._update_translations(['fr_FR'], False)
if fr_lang:
    env['ir.module.module'].search([('name', 'like', 'alter3d_%'), ('state', '=', 'installed')])._update_translations(['fr_FR'], True)

def _read_mounted_secret_env(file_path):
    data = {}
    if not os.path.isfile(file_path):
        return data
    with open(file_path, 'r', encoding='utf-8') as fh:
        for raw_ln in fh:
            ln = raw_ln.strip()
            if not ln or ln.startswith('#') or '=' not in ln:
                continue
            k, val = ln.split('=', 1)
            k = k.strip()
            val = val.strip().strip('"').strip("'")
            if not val or val.startswith('PASTE_') or val.startswith('AUTO_') or val.startswith('CHANGE_ME'):
                continue
            data[k] = val
    return data

if os.path.isfile('/run/alter3d_secrets/seed.env'):
    with open('/run/alter3d_secrets/seed.env', 'r', encoding='utf-8') as _seed_fh:
        for _seed_ln in _seed_fh:
            _s = _seed_ln.strip()
            if _s and not _s.startswith('#') and '=' in _s:
                _sk, _sv = _s.split('=', 1)
                os.environ[_sk.strip()] = _sv.strip()

# Ensure wkhtmltopdf inside odoo-dev always resolves static brand SVGs and Montserrat TTFs via internal loopback
env['ir.config_parameter'].sudo().set_param('report.url', 'http://127.0.0.1:8069')

admin = env.ref('base.user_admin')
admin.write({
    'name': 'Alter 3D Print Bootstrap Admin (Synthetic)',
    'login': os.environ['BOOT_LOGIN'],
    'password': os.environ['BOOT_PASS'],
    'email': 'bootstrap.admin@synthetic.alter3d.local',
})

settings = env['alter3d.security.settings'].get_settings()
settings.with_user(admin).write({'bootstrap_admin_login': os.environ['BOOT_LOGIN']})

co_a = env.ref('alter3d_core.company_alter_3d_print_synthetic')
co_b = env.ref('alter3d_core.company_alter_candle_synthetic', raise_if_not_found=False)
co_b_rec = co_b.with_context(active_test=False) if co_b and co_b.with_context(active_test=False).exists() else False
dz_country = env.ref('base.dz', raise_if_not_found=False)

# Configure Alter 3D Print (02-cobalt-matte) as the active primary company on alter3d_dev
co_a_vals = {
    'name': 'Alter 3D Print',
    'website': 'https://alter3dprint.com',
    'report_header': 'A different way to make it.',
    'phone': '07 70 04 31 33',
    'email': 'contact@alter3dprint.com',
    'alter3d_fiscal_mode': 'standard_private',
}
if dz_country and co_a.country_id != dz_country:
    co_a_vals['country_id'] = dz_country.id
brand_logo_path = '/mnt/extra-addons/alter3d_core/static/brand/company_logo.png'
if os.path.isfile(brand_logo_path):
    with open(brand_logo_path, 'rb') as logo_f:
        co_a_vals['logo'] = base64.b64encode(logo_f.read()).decode('ascii')
for brand_field, brand_default in (
    ('alter3d_brand_slogan', 'A different way to make it.'),
    ('alter3d_brand_slogan_fr', 'Vous l\u2019imaginez. On le fabrique.'),
    ('alter3d_brand_tagline_fr', 'Impression 3D \u00b7 Pi\u00e8ces m\u00e9caniques sur mesure'),
    ('alter3d_contact_phone_1', '07 70 04 31 33'),
    ('alter3d_contact_email_1', 'contact@alter3dprint.com'),
    ('alter3d_contact_phone_2', '05 40 02 69 76'),
    ('alter3d_contact_email_2', 'atelier@alter3dprint.com'),
    ('alter3d_cofounder_1_name', 'Chamil AMINE'),
    ('alter3d_cofounder_2_name', 'Cherouat Chahine'),
):
    if brand_field in co_a._fields:
        co_a_vals[brand_field] = brand_default
co_a.sudo().write(co_a_vals)

if hasattr(co_a, '_alter3d_chart_ref') and not co_a._alter3d_chart_ref('l10n_dz_411'):
    env['account.chart.template'].try_loading('dz', company=co_a, install_demo=False)
if hasattr(co_a, '_alter3d_apply_scf_fixups'):
    co_a._alter3d_apply_scf_fixups()
if hasattr(co_a, '_alter3d_ensure_custody_journals'):
    co_a._alter3d_ensure_custody_journals()

# Clean up any previously seeded co_b (Layl) candle batches/products/BOMs before archiving co_b
if co_b_rec:
    if 'alter3d.candle.batch' in env:
        open_b_batches = env['alter3d.candle.batch'].sudo().search([
            ('company_id', '=', co_b_rec.id),
            ('state', 'in', ('draft', 'confirmed')),
        ])
        if open_b_batches:
            prev_o1 = env['res.users'].with_context(active_test=False).search([('login', '=', 'owner1.synthetic')], limit=1)
            if prev_o1:
                if co_b_rec.id not in prev_o1.company_ids.ids:
                    prev_o1.sudo().write({'company_ids': [Command.link(co_b_rec.id)]})
                prev_o1_b_env = api.Environment(env.cr, prev_o1.id, {'allowed_company_ids': [co_b_rec.id]})
                for b_rec in open_b_batches:
                    prev_o1_b_env['alter3d.candle.batch'].browse(b_rec.id).action_cancel()
    for model_name in ('product.template', 'mrp.bom', 'alter3d.mold.tooling'):
        if model_name in env and 'active' in env[model_name]._fields:
            stale_b_recs = env[model_name].sudo().search([('company_id', '=', co_b_rec.id), ('active', '=', True)])
            if stale_b_recs:
                stale_b_recs.write({'active': False})
    if getattr(co_b_rec, 'alter3d_candles_enabled', False):
        still_open_b = env['alter3d.candle.batch'].sudo().search_count([
            ('company_id', '=', co_b_rec.id),
            ('state', 'in', ('draft', 'confirmed', 'curing')),
        ]) if 'alter3d.candle.batch' in env else 0
        if not still_open_b:
            prev_o1 = env['res.users'].with_context(active_test=False).search([('login', '=', 'owner1.synthetic')], limit=1)
            if prev_o1:
                if co_b_rec.id not in prev_o1.company_ids.ids:
                    prev_o1.sudo().write({'company_ids': [Command.link(co_b_rec.id)]})
                prev_o1_b_env = api.Environment(env.cr, prev_o1.id, {'allowed_company_ids': [co_b_rec.id]})
                prev_o1_b_env['res.company'].browse(co_b_rec.id).action_alter3d_disable_candles()

admin.write({
    'company_id': co_a.id,
    'company_ids': [Command.set([co_a.id])],
})

Users = env['res.users']
demo_pass = os.environ['DEMO_PASS']
principals = [
    {
        'login': 'owner1.synthetic',
        'name': 'Chamil AMINE',
        'email': 'owner1@synthetic.alter3d.local',
        'company_id': co_a.id,
        'company_ids': [co_a.id],
        'group_ids': [env.ref('alter3d_security.group_alter3d_owner').id],
    },
    {
        'login': 'owner2.synthetic',
        'name': 'Cherouat Chahine',
        'email': 'owner2@synthetic.alter3d.local',
        'company_id': co_a.id,
        'company_ids': [co_a.id],
        'group_ids': [env.ref('alter3d_security.group_alter3d_owner').id],
    },
    {
        'login': 'sales.synthetic',
        'name': 'Sales Staff (Synthetic)',
        'email': 'sales@synthetic.alter3d.local',
        'company_id': co_a.id,
        'company_ids': [co_a.id],
        'group_ids': [env.ref('alter3d_security.group_alter3d_sales').id],
    },
    {
        'login': 'finance.synthetic',
        'name': 'Finance Staff (Synthetic)',
        'email': 'finance@synthetic.alter3d.local',
        'company_id': co_a.id,
        'company_ids': [co_a.id],
        'group_ids': [env.ref('alter3d_security.group_alter3d_finance').id],
    },
    {
        'login': 'operator.synthetic',
        'name': 'Printer Operator (Synthetic)',
        'email': 'operator@synthetic.alter3d.local',
        'company_id': co_a.id,
        'company_ids': [co_a.id],
        'group_ids': [env.ref('alter3d_security.group_alter3d_printer_operator').id],
    },
    {
        'login': 'warehouse.synthetic',
        'name': 'Warehouse Staff (Synthetic)',
        'email': 'warehouse@synthetic.alter3d.local',
        'company_id': co_a.id,
        'company_ids': [co_a.id],
        'group_ids': [env.ref('alter3d_security.group_alter3d_warehouse').id],
    },
    {
        'login': 'technician.synthetic',
        'name': 'Technician Staff (Synthetic)',
        'email': 'technician@synthetic.alter3d.local',
        'company_id': co_a.id,
        'company_ids': [co_a.id],
        'group_ids': [env.ref('alter3d_security.group_alter3d_technician').id],
    },
]

created_users = {}
for spec in principals:
    existing = Users.with_context(active_test=False).search([('login', '=', spec['login'])], limit=1)
    vals = {
        'name': spec['name'],
        'login': spec['login'],
        'email': spec['email'],
        'password': demo_pass,
        'active': True,
        'company_id': spec['company_id'],
        'company_ids': [Command.set(spec['company_ids'])],
        'group_ids': [Command.set(spec['group_ids'])],
    }
    if existing:
        existing.with_user(admin).write(vals)
        created_users[spec['login']] = existing
    else:
        created_users[spec['login']] = Users.with_user(admin).create(vals)

# Option A: Apply full Layl Night & Wax brand guidelines to co_b AND keep Layl strictly hidden (active=False) until further notice
if co_b_rec:
    for usr in Users.sudo().with_context(active_test=False).search([('company_ids', 'in', [co_b_rec.id])]):
        upd_u = {'company_ids': [Command.unlink(co_b_rec.id)]}
        if usr.company_id.id == co_b_rec.id:
            upd_u['company_id'] = co_a.id
            upd_u['company_ids'] = [Command.link(co_a.id), Command.unlink(co_b_rec.id)]
        elif co_a.id not in usr.company_ids.ids:
            upd_u['company_ids'] = [Command.link(co_a.id), Command.unlink(co_b_rec.id)]
        usr.write(upd_u)
    layl_vals = {
        'name': 'Layl',
        'website': 'layl.dz',
        'report_header': 'Night and wax.',
        'email': 'contact@layl.dz',
        'alter3d_fiscal_mode': 'standard_private',
        'active': False,
    }
    if dz_country and co_b_rec.country_id != dz_country:
        layl_vals['country_id'] = dz_country.id
    layl_logo_path = '/mnt/extra-addons/alter3d_candles/static/brand/layl-horizontal.png'
    if os.path.isfile(layl_logo_path):
        with open(layl_logo_path, 'rb') as layl_f:
            layl_vals['logo'] = base64.b64encode(layl_f.read()).decode('ascii')
    for l_field, l_val in (
        ('alter3d_brand_slogan', 'Night and wax.'),
        ('alter3d_brand_tagline_fr', 'Bougies artisanales \u00b7 Cire naturelle'),
        ('layl_brand_slogan', 'Night and wax.'),
        ('layl_brand_arabic_name', '\u0644\u064a\u0644'),
        ('layl_primary_night_hex', '#221E1B'),
        ('layl_wax_surface_hex', '#F6F0E6'),
        ('layl_silver_accent_hex', '#C8C2B8'),
        ('layl_brand_ready', True),
    ):
        if l_field in co_b_rec._fields:
            layl_vals[l_field] = l_val
    co_b_rec.sudo().write(layl_vals)
    candle_ui_grp = env.ref('alter3d_candles.group_alter3d_candle_ui_enabled', raise_if_not_found=False)
    if candle_ui_grp and candle_ui_grp.sudo().user_ids:
        candle_ui_grp.sudo().write({'user_ids': [Command.clear()]})

env['stock.warehouse']._bootstrap_company_warehouses_and_zones()
wh_a = env['stock.warehouse'].search([('company_id', '=', co_a.id)], order='is_alter3d_main_warehouse desc, id asc', limit=1)

owner1 = created_users['owner1.synthetic']
owner2 = created_users['owner2.synthetic']
operator_user = created_users['operator.synthetic']
if settings.primary_security_admin_user_id != owner1:
    settings.with_user(admin).write({'primary_security_admin_user_id': owner1.id})

owner1_env = api.Environment(env.cr, owner1.id, {'allowed_company_ids': [co_a.id]})
owner2_env = api.Environment(env.cr, owner2.id, {'allowed_company_ids': [co_a.id]})

# Seed / update 60% / 40% shareholding on Alter 3D Print (Chamil AMINE 60% / Cherouat Chahine 40%)
existing_shares = env['alter3d.company.shareholding'].sudo().search([('company_id', '=', co_a.id)])
if not existing_shares or set(existing_shares.mapped('founder_name')) != {'Chamil AMINE', 'Cherouat Chahine'}:
    ev = owner1_env['alter3d.ownership.event'].with_company(co_a.id).create({
        'company_id': co_a.id,
        'reason': 'Alter 3D Print founder equity structure (Chamil AMINE 60% / Cherouat Chahine 40%)',
        'line_ids': [
            Command.create({
                'founder_name': 'Chamil AMINE',
                'partner_user_id': owner1.id,
                'target_share_pct': 60.0,
                'is_designated_approver': True,
            }),
            Command.create({
                'founder_name': 'Cherouat Chahine',
                'partner_user_id': owner2.id,
                'target_share_pct': 40.0,
                'is_designated_approver': False,
            }),
        ],
    })
    ev.action_approve()

# Seed 1 Partner Operation sample
if not env['alter3d.partner.operation'].search_count([('company_id', '=', co_a.id)]):
    op = owner2_env['alter3d.partner.operation'].with_company(co_a.id).create({
        'company_id': co_a.id,
        'partner_user_id': owner2.id,
        'partner_label': 'Cherouat Chahine',
        'operation_type': 'partner_loan',
        'amount': 120000.0,
        'notes': 'Synthetic initial partner loan sample (leaves 60/40 equity unchanged)',
    })
    op.action_approve()

# Seed Phase 2 Customer, Products, File Asset, Spools & Phase 4-7 Quote / Job / Fleet / Queue samples
cust = env['res.partner'].with_company(co_a.id).search([
    ('company_id', '=', co_a.id),
    ('alter3d_partner_role', '=', 'customer'),
], limit=1)
if not cust:
    cust = owner1_env['res.partner'].with_company(co_a.id).create({
        'name': 'Atelier Industriel Alger (Synthetic)',
        'company_id': co_a.id,
        'alter3d_partner_role': 'customer',
        'customer_rank': 1,
        'alter3d_first_source': 'whatsapp',
        'alter3d_is_trusted_b2b': True,
        'alter3d_credit_limit_dzd': 150000.0,
    })

uom_gram = env.ref('uom.product_uom_gram')
pla_prod = env['product.product'].with_company(co_a.id).search([
    ('company_id', '=', co_a.id),
    ('alter3d_catalog_type', '=', 'filament'),
], limit=1)
if not pla_prod:
    pla_prod = owner1_env['product.product'].with_company(co_a.id).create({
        'name': 'Bambu PLA Basic Black 1kg (Synthetic)',
        'type': 'consu',
        'is_storable': True,
        'tracking': 'lot',
        'uom_id': uom_gram.id,
        'company_id': co_a.id,
        'alter3d_catalog_type': 'filament',
        'alter3d_material_type': 'pla',
        'standard_price': 3.5,
        'list_price': 5.5,
        'taxes_id': [Command.clear()],
    })
    pla_prod.action_generate_alter3d_barcode()
elif co_a.alter3d_fiscal_mode != 'official_reel' and pla_prod.taxes_id:
    pla_prod.product_tmpl_id.sudo().write({'taxes_id': [Command.clear()]})

svc_prod = env['product.product'].with_company(co_a.id).search([
    ('company_id', '=', co_a.id),
    ('type', '=', 'service'),
], limit=1)
if not svc_prod:
    svc_prod = owner1_env['product.product'].with_company(co_a.id).create({
        'name': 'Custom 3D Print Part (Synthetic)',
        'type': 'service',
        'company_id': co_a.id,
        'alter3d_catalog_type': 'print_service',
        'alter3d_min_sale_price_dzd': 500.0,
        'list_price': 2500.0,
        'taxes_id': [Command.clear()],
    })
elif co_a.alter3d_fiscal_mode != 'official_reel' and svc_prod.taxes_id:
    svc_prod.product_tmpl_id.sudo().write({'taxes_id': [Command.clear()]})

if co_a.alter3d_fiscal_mode != 'official_reel':
    for existing_so in env['sale.order'].sudo().search([('company_id', '=', co_a.id)]):
        taxed_lines = existing_so.order_line.filtered(lambda l: l.tax_ids)
        if taxed_lines:
            was_locked = bool(getattr(existing_so, 'locked', False))
            if was_locked:
                existing_so.action_unlock()
            taxed_lines.write({'tax_ids': [Command.clear()]})
            if existing_so.state == 'sale' and hasattr(existing_so, '_alter3d_snapshot'):
                existing_so._alter3d_snapshot('approved')
            if was_locked:
                existing_so.action_lock()

if not env['alter3d.file.asset'].search_count([('company_id', '=', co_a.id)]):
    asset = owner1_env['alter3d.file.asset'].with_company(co_a.id).create({
        'name': 'industrial_bracket_v1.3mf',
        'company_id': co_a.id,
        'res_model': 'product.product',
        'res_id': svc_prod.id,
        'asset_kind': 'cad_3mf',
        'file_format': '3mf',
        'estimated_grams': 95.0,
        'estimated_hours': 2.2,
        'nozzle_hint': '0.4',
        'draft_filename': 'industrial_bracket_v1.3mf',
        'draft_file_data': base64.b64encode(b'SYNTHETIC_BAMBU_3MF_DEMO').decode('ascii'),
    })
    asset.action_approve()

spool = env['alter3d.filament.spool'].search([('company_id', '=', co_a.id)], order='id asc', limit=1)
if not spool:
    lot = owner1_env['stock.lot'].with_company(co_a.id).create({
        'product_id': pla_prod.id,
        'company_id': co_a.id,
        'alter3d_supplier_lot_ref': 'SYN-LOT-PLA-01',
    })
    sreq = owner1_env['alter3d.stock.request'].with_company(co_a.id).create({
        'company_id': co_a.id,
        'warehouse_id': wh_a.id,
        'location_id': wh_a.lot_stock_id.id,
        'request_type': 'adjustment',
        'reason': 'Synthetic initial PLA spool stock count',
        'line_ids': [Command.create({
            'product_id': pla_prod.id,
            'lot_id': lot.id,
            'counted_qty': 1000.0,
        })],
    })
    sreq.action_submit()
    sreq.action_approve_and_post()

    spool = owner1_env['alter3d.filament.spool'].with_company(co_a.id).create({
        'company_id': co_a.id,
        'product_id': pla_prod.id,
        'lot_id': lot.id,
        'warehouse_id': wh_a.id,
        'material_type': 'PLA',
        'color_name': 'Noir',
        'color_hex': '#1f1c24',
        'finish': 'matte',
        'initial_net_grams': 1000.0,
        'tare_weight_grams': 220.0,
        'spool_purchase_cost_dzd': 3500.0,
        'unit_cost_per_g': 3.5,
    })
    spool.action_activate()
else:
    spool_upd = {}
    if spool.color_name in (False, '', 'Black', 'Matte Black'):
        spool_upd['color_name'] = 'Noir'
    if spool.color_hex in (False, '', '#222222', '#292929'):
        spool_upd['color_hex'] = '#1f1c24'
    if 'finish' in spool._fields and not spool.finish:
        spool_upd['finish'] = 'matte'
    if spool_upd:
        spool.sudo().write(spool_upd)

# Seed 2 extra demo PLA/PETG active spools for Watchtower multi-color AMS slots
spool_red = env['alter3d.filament.spool'].search([
    ('company_id', '=', co_a.id),
    ('color_name', '=', 'Cornell Red'),
], limit=1)
if not spool_red:
    lot_red = owner1_env['stock.lot'].with_company(co_a.id).create({
        'product_id': pla_prod.id,
        'company_id': co_a.id,
        'alter3d_supplier_lot_ref': 'SYN-LOT-PLA-RED-02',
    })
    sreq_red = owner1_env['alter3d.stock.request'].with_company(co_a.id).create({
        'company_id': co_a.id,
        'warehouse_id': wh_a.id,
        'location_id': wh_a.lot_stock_id.id,
        'request_type': 'adjustment',
        'reason': 'Synthetic Cornell Red PLA spool stock count',
        'line_ids': [Command.create({
            'product_id': pla_prod.id,
            'lot_id': lot_red.id,
            'counted_qty': 1000.0,
        })],
    })
    sreq_red.action_submit()
    sreq_red.action_approve_and_post()
    spool_red = owner1_env['alter3d.filament.spool'].with_company(co_a.id).create({
        'company_id': co_a.id,
        'product_id': pla_prod.id,
        'lot_id': lot_red.id,
        'warehouse_id': wh_a.id,
        'material_type': 'PLA',
        'color_name': 'Cornell Red',
        'color_hex': '#AE040F',
        'finish': 'brillant',
        'initial_net_grams': 1000.0,
        'tare_weight_grams': 220.0,
        'spool_purchase_cost_dzd': 3600.0,
        'unit_cost_per_g': 3.6,
    })
    spool_red.action_activate()
elif 'finish' in spool_red._fields and not spool_red.finish:
    spool_red.sudo().write({'finish': 'brillant'})

petg_prod = env['product.product'].with_company(co_a.id).search([
    ('company_id', '=', co_a.id),
    ('alter3d_catalog_type', '=', 'filament'),
    ('alter3d_material_type', '=', 'petg'),
], limit=1)
if not petg_prod:
    petg_prod = owner1_env['product.product'].with_company(co_a.id).create({
        'name': 'Bambu PETG HF Silver Grey 1kg (Synthetic)',
        'type': 'consu',
        'is_storable': True,
        'tracking': 'lot',
        'uom_id': uom_gram.id,
        'company_id': co_a.id,
        'alter3d_catalog_type': 'filament',
        'alter3d_material_type': 'petg',
        'standard_price': 4.2,
        'list_price': 6.5,
        'taxes_id': [Command.clear()],
    })
    petg_prod.action_generate_alter3d_barcode()

spool_petg = env['alter3d.filament.spool'].search([
    ('company_id', '=', co_a.id),
    ('material_type', '=', 'PETG'),
], order='id asc', limit=1)
if not spool_petg:
    lot_petg = owner1_env['stock.lot'].with_company(co_a.id).create({
        'product_id': petg_prod.id,
        'company_id': co_a.id,
        'alter3d_supplier_lot_ref': 'SYN-LOT-PETG-01',
    })
    sreq_petg = owner1_env['alter3d.stock.request'].with_company(co_a.id).create({
        'company_id': co_a.id,
        'warehouse_id': wh_a.id,
        'location_id': wh_a.lot_stock_id.id,
        'request_type': 'adjustment',
        'reason': 'Synthetic Bleu PETG Brillant spool stock count',
        'line_ids': [Command.create({
            'product_id': petg_prod.id,
            'lot_id': lot_petg.id,
            'counted_qty': 1000.0,
        })],
    })
    sreq_petg.action_submit()
    sreq_petg.action_approve_and_post()
    spool_petg = owner1_env['alter3d.filament.spool'].with_company(co_a.id).create({
        'company_id': co_a.id,
        'product_id': petg_prod.id,
        'lot_id': lot_petg.id,
        'warehouse_id': wh_a.id,
        'material_type': 'PETG',
        'color_name': 'Bleu',
        'color_hex': '#2563eb',
        'finish': 'brillant',
        'initial_net_grams': 1000.0,
        'tare_weight_grams': 230.0,
        'spool_purchase_cost_dzd': 4200.0,
        'unit_cost_per_g': 4.2,
    })
    spool_petg.action_activate()
else:
    petg_upd = {}
    if spool_petg.color_name in (False, '', 'Silver Grey'):
        petg_upd['color_name'] = 'Bleu'
        petg_upd['color_hex'] = '#2563eb'
    if 'finish' in spool_petg._fields and not spool_petg.finish:
        petg_upd['finish'] = 'brillant'
    if petg_upd:
        spool_petg.sudo().write(petg_upd)

# Ensure all 5 canonical Matte & Brillant chart filament spools exist on Alter 3D Print:
# (PLA · Noir · Matte, PLA · Noir · Brillant, PETG · Bleu · Brillant, PLA · Blanc · Matte, TPU · Gris · Matte)
tpu_prod = env['product.product'].with_company(co_a.id).search([
    ('company_id', '=', co_a.id),
    ('alter3d_catalog_type', '=', 'filament'),
    ('name', 'ilike', 'TPU'),
], limit=1)
if not tpu_prod:
    tpu_prod = owner1_env['product.product'].with_company(co_a.id).create({
        'name': 'Bambu TPU 95A Gris 1kg (Synthetic)',
        'type': 'consu',
        'is_storable': True,
        'tracking': 'lot',
        'uom_id': uom_gram.id,
        'company_id': co_a.id,
        'alter3d_catalog_type': 'filament',
        'alter3d_material_type': 'tpu',
        'standard_price': 4.8,
        'list_price': 7.2,
        'taxes_id': [Command.clear()],
    })
    tpu_prod.action_generate_alter3d_barcode()

chart_spool_specs = [
    ('PLA', 'Noir', '#1f1c24', 'matte', pla_prod, 'SYN-LOT-PLA-NOIR-MAT', 3.5),
    ('PLA', 'Noir', '#1f1c24', 'brillant', pla_prod, 'SYN-LOT-PLA-NOIR-BRI', 3.6),
    ('PETG', 'Bleu', '#2563eb', 'brillant', petg_prod, 'SYN-LOT-PETG-BLEU-BRI', 4.2),
    ('PLA', 'Blanc', '#f4f4f5', 'matte', pla_prod, 'SYN-LOT-PLA-BLANC-MAT', 3.5),
    ('TPU', 'Gris', '#71717a', 'matte', tpu_prod, 'SYN-LOT-TPU-GRIS-MAT', 4.8),
]
seeded_chart_spools = {}
for c_mat, c_col, c_hex, c_fin, c_prod, c_lot_ref, c_cost_g in chart_spool_specs:
    sp_match = env['alter3d.filament.spool'].search([
        ('company_id', '=', co_a.id),
        ('material_type', '=', c_mat),
        ('color_name', '=', c_col),
        ('finish', '=', c_fin),
    ], limit=1)
    if not sp_match:
        c_lot = owner1_env['stock.lot'].with_company(co_a.id).create({
            'product_id': c_prod.id,
            'company_id': co_a.id,
            'alter3d_supplier_lot_ref': c_lot_ref,
        })
        c_req = owner1_env['alter3d.stock.request'].with_company(co_a.id).create({
            'company_id': co_a.id,
            'warehouse_id': wh_a.id,
            'location_id': wh_a.lot_stock_id.id,
            'request_type': 'adjustment',
            'reason': f'Synthetic {c_mat} {c_col} {c_fin} spool count',
            'line_ids': [Command.create({
                'product_id': c_prod.id,
                'lot_id': c_lot.id,
                'counted_qty': 1000.0,
            })],
        })
        c_req.action_submit()
        c_req.action_approve_and_post()
        sp_match = owner1_env['alter3d.filament.spool'].with_company(co_a.id).create({
            'company_id': co_a.id,
            'product_id': c_prod.id,
            'lot_id': c_lot.id,
            'warehouse_id': wh_a.id,
            'material_type': c_mat,
            'color_name': c_col,
            'color_hex': c_hex,
            'finish': c_fin,
            'initial_net_grams': 1000.0,
            'tare_weight_grams': 220.0,
            'spool_purchase_cost_dzd': round(c_cost_g * 1000.0, 2),
            'unit_cost_per_g': c_cost_g,
        })
        sp_match.action_activate()
    elif sp_match.color_hex != c_hex:
        sp_match.sudo().write({'color_hex': c_hex})
    seeded_chart_spools[(c_mat, c_col, c_fin)] = sp_match

p1s = env['alter3d.printer'].search([('company_id', '=', co_a.id), ('printer_model', '=', 'bambu_p1s_ams')], limit=1)
if not p1s:
    p1s = owner1_env['alter3d.printer'].with_company(co_a.id).create({
        'name': '3DP1S 01 \u2014 Bambu P1S + AMS',
        'company_id': co_a.id,
        'ownership_type': 'owned_fleet',
        'printer_model': 'bambu_p1s_ams',
        'ams_slot_count': '4',
        'installed_nozzle_mm': '0.4',
        'firmware_version': '01.10.00.00',
        'ams_firmware_version': '01.00.06.83',
        'maintenance_threshold_hours': 250.0,
    })
    p1s.ams_slot_ids[0].write({'spool_id': spool.id})
    p1s.action_record_simulated_telemetry()

a1 = env['alter3d.printer'].search([('company_id', '=', co_a.id), ('printer_model', '=', 'bambu_a1_ams_lite')], limit=1)
if not a1:
    a1 = owner1_env['alter3d.printer'].with_company(co_a.id).create({
        'name': 'A1 \u2014 Bambu A1 + AMS Lite',
        'company_id': co_a.id,
        'ownership_type': 'owned_fleet',
        'printer_model': 'bambu_a1_ams_lite',
        'ams_slot_count': '4',
        'installed_nozzle_mm': '0.4',
        'firmware_version': '01.09.00.00',
        'ams_firmware_version': '00.00.08.15',
        'maintenance_threshold_hours': 250.0,
    })
    a1.action_record_simulated_telemetry()

# Load extra active spools cleanly into p1s.ams_slot_ids[1] and a1.ams_slot_ids[0] for Watchtower AMS dots
AmsSlot = env['alter3d.printer.ams.slot'].sudo()
if spool_red and spool_red.state == 'active' and spool_red.remaining_grams > 0 and len(p1s.ams_slot_ids) > 1:
    if not p1s.ams_slot_ids[1].spool_id and not AmsSlot.search([('spool_id', '=', spool_red.id)], limit=1):
        p1s.ams_slot_ids[1].sudo().write({'spool_id': spool_red.id})
if spool_petg and spool_petg.state == 'active' and spool_petg.remaining_grams > 0 and len(a1.ams_slot_ids) > 0:
    if not a1.ams_slot_ids[0].spool_id and not AmsSlot.search([('spool_id', '=', spool_petg.id)], limit=1):
        a1.ams_slot_ids[0].sudo().write({'spool_id': spool_petg.id})

if not env['alter3d.print.job'].search_count([('company_id', '=', co_a.id)]):
    asset = env['alter3d.file.asset'].search([('company_id', '=', co_a.id)], limit=1)
    so = owner1_env['sale.order'].with_company(co_a.id).create({
        'partner_id': cust.id,
        'company_id': co_a.id,
        'alter3d_order_channel': 'whatsapp',
        'order_line': [Command.create({
            'product_id': svc_prod.id,
            'product_uom_qty': 2.0,
            'alter3d_pe_is_print_line': True,
            'alter3d_pe_design_asset_id': asset.id if asset else False,
            'alter3d_pe_filament_grams': 95.0,
            'alter3d_pe_purge_grams': 10.0,
            'alter3d_pe_print_hours': 2.2,
            'alter3d_pe_setup_fee_dzd': 200.0,
            'price_unit': 3200.0,
            'tax_ids': [Command.clear()],
        })],
    })
    so.action_confirm()
    jobs = so.action_create_print_jobs()
    if jobs:
        j0 = jobs[0]
        j0.action_approve_design()
        j0.action_assign_operator(operator_user.id)
        j0.action_auto_allocate_spool()
        j0.action_queue()
        owner1_env['alter3d.printer.queue.slot'].with_company(co_a.id).create({
            'company_id': co_a.id,
            'printer_id': p1s.id,
            'job_id': j0.id,
            'ams_slot_id': p1s.ams_slot_ids[0].id,
            'operator_id': operator_user.id,
            'scheduled_start': fields.Datetime.now() + timedelta(minutes=30),
            'scheduled_end': fields.Datetime.now() + timedelta(hours=3),
        })

# Seed canonical Production Analytics print jobs covering Matte, Brillant, and Unassigned buckets
from odoo.addons.alter3d_security.models.alter3d_security_settings import _WORKFLOW_TOKEN as _SEED_WF_TOKEN
chart_job_specs = [
    ('CHART-PLA-NOIR-MAT-01', 'PLA', 'Noir', ('PLA', 'Noir', 'matte'), 'Carter Turbine Noir Mat', 85.0, 1.8),
    ('CHART-PLA-NOIR-BRI-01', 'PLA', 'Noir', ('PLA', 'Noir', 'brillant'), 'Support Capteur Noir Brillant', 60.0, 1.4),
    ('CHART-PETG-BLEU-BRI-01', 'PETG', 'Bleu', ('PETG', 'Bleu', 'brillant'), 'Bride Hydraulique PETG Bleu Brillant', 110.0, 2.5),
    ('CHART-PLA-BLANC-MAT-01', 'PLA', 'Blanc', ('PLA', 'Blanc', 'matte'), 'Boitier Electronique Blanc Mat', 75.0, 1.6),
    ('CHART-TPU-GRIS-MAT-01', 'TPU', 'Gris', ('TPU', 'Gris', 'matte'), 'Joint Anti-Vibration TPU Gris Mat', 45.0, 1.2),
    ('CHART-UNASSIGNED-01', 'PLA', False, None, 'Gabarit Prototype Sans Bobine (Unassigned)', 40.0, 1.0),
]
for j_ref, j_mat, j_col, sp_key, part_lbl, p_grams, p_hrs in chart_job_specs:
    existing_cj = env['alter3d.print.job'].search([
        ('company_id', '=', co_a.id),
        ('order_ref_code', '=', j_ref),
    ], limit=1)
    if not existing_cj:
        cj = owner1_env['alter3d.print.job'].with_company(co_a.id).create({
            'company_id': co_a.id,
            'job_type': 'internal',
            'order_ref_code': j_ref,
            'required_material': j_mat,
            'required_color': j_col or False,
            'part_ids': [Command.create({
                'name': part_lbl,
                'material_type': j_mat,
                'color_name': j_col or False,
                'estimated_grams': p_grams,
                'estimated_purge_grams': 5.0,
                'estimated_hours': p_hrs,
            })],
        })
        cj.action_approve_design()
        cj.action_assign_operator(operator_user.id)
        if sp_key and sp_key in seeded_chart_spools:
            cj._write_guarded({'allocated_spool_id': seeded_chart_spools[sp_key].id}, _token=_SEED_WF_TOKEN)
        cj.action_queue()

# ------------------------------------------------------------------
# Wave 2 (Phases 8-13) Synthetic Fixtures on alter3d_dev
# ------------------------------------------------------------------
# Add shipping.synthetic principal if missing
ship_spec = {
    'login': 'shipping.synthetic',
    'name': 'Shipping Dispatch Staff (Synthetic)',
    'email': 'shipping@synthetic.alter3d.local',
    'company_id': co_a.id,
    'company_ids': [Command.set([co_a.id])],
    'group_ids': [Command.set([env.ref('alter3d_security.group_alter3d_shipping').id])],
    'password': demo_pass,
    'active': True,
}
existing_ship = Users.with_context(active_test=False).search([('login', '=', 'shipping.synthetic')], limit=1)
if existing_ship:
    existing_ship.with_user(admin).write(ship_spec)
else:
    Users.with_user(admin).create(ship_spec)

owner1.partner_id.sudo().write({'phone': '0550100001'})
owner2.partner_id.sudo().write({'phone': '0550100002'})
if not cust.phone:
    cust.sudo().write({'phone': '0551234567', 'street': '18 Rue Didouche Mourad, Alger'})

# Phase 8: Bambu Capabilities, Safe Simulated Telemetry Sync & Watchtower Live State
for prn in (p1s, a1):
    if hasattr(prn, 'action_seed_bambu_capabilities'):
        prn.with_user(owner1).with_company(co_a.id).action_seed_bambu_capabilities()
    if hasattr(prn, 'action_sync_bambu_telemetry_now') and not prn.bambu_telemetry_sync_ids:
        prn.with_user(owner1).with_company(co_a.id).action_sync_bambu_telemetry_now()

p1s_watchtower = {
    'name': '3DP1S 01 \u2014 Bambu P1S + AMS',
    'operational_state': 'printing',
    'last_telemetry_at': fields.Datetime.now(),
    'last_nozzle_temp_c': 215.0,
    'last_bed_temp_c': 60.0,
    'last_progress_pct': 91.0,
}
for wt_k, wt_v in {
    'target_nozzle_temp_c': 215.0,
    'target_bed_temp_c': 60.0,
    'current_layer': 325,
    'total_layers': 357,
    'remaining_minutes': 62,
    'active_job_filename': 'Carter_Turbine_Bracket.gcode.3mf',
    'serial_number_display': '01P00A451700039',
}.items():
    if wt_k in p1s._fields:
        p1s_watchtower[wt_k] = wt_v
p1s.sudo().write(p1s_watchtower)

a1_watchtower = {
    'name': 'A1 \u2014 Bambu A1 + AMS Lite',
    'operational_state': 'idle',
    'last_telemetry_at': fields.Datetime.now(),
    'last_nozzle_temp_c': 28.0,
    'last_bed_temp_c': 25.0,
    'last_progress_pct': 100.0,
}
for wt_k, wt_v in {
    'target_nozzle_temp_c': 0.0,
    'target_bed_temp_c': 0.0,
    'current_layer': 180,
    'total_layers': 180,
    'remaining_minutes': 0,
    'active_job_filename': 'Support_Capteur_M5.gcode.3mf',
    'serial_number_display': '03919C450200846',
}.items():
    if wt_k in a1._fields:
        a1_watchtower[wt_k] = wt_v
a1.sudo().write(a1_watchtower)

# Phase 9: 5-Family Mold Masters & Jobs (Thermoformed PETG, Platinum Silicone, Lave-Main Composite, Rigid PC)
if not env['alter3d.mold.master'].search_count([('company_id', '=', co_a.id)]):
    master_specs = [
        ('Chocolate Cylinder Multi-Cavity Buck', 'thermoformed_plastic', 'sla_resin', 3.0, 8, True, 'CACQE-SYN-MOLD-01', 'alter3d_catalog'),
        ('Moulure Murale Floral Buck', 'platinum_silicone', 'sla_resin', 2.5, 4, False, False, 'alter3d_catalog'),
        ('Vasque Lave-Main Contemporaine Buck', 'composite_mother_mold', 'cnc_mdf_wax', 3.5, 6, False, False, 'client_exclusive'),
        ('Pillar Candle Fluted Buck', 'rigid_clamshell_pc', 'cnc_aluminum', 2.5, 4, False, False, 'alter3d_catalog'),
    ]
    for m_name, m_fam, m_meth, draft_deg, vents, food_ok, cert, ip_own in master_specs:
        m_vals = {
            'name': f'{m_name} (Synthetic)',
            'company_id': co_a.id,
            'mold_family': m_fam,
            'master_method': m_meth,
            'draft_angle_deg': draft_deg,
            'vent_holes_count': vents,
            'is_food_contact': food_ok,
            'food_grade_cert_ref': cert or False,
            'ip_ownership': ip_own,
            'exclusive_partner_id': cust.id if ip_own == 'client_exclusive' else False,
        }
        master = owner1_env['alter3d.mold.master'].with_company(co_a.id).create(m_vals)
        master.action_mark_ready()
        owner1_env['alter3d.mold.job'].with_company(co_a.id).create({
            'company_id': co_a.id,
            'mold_family': m_fam,
            'is_commercial': bool(ip_own == 'client_exclusive'),
            'internal_purpose': False if ip_own == 'client_exclusive' else 'Catalog Showcase Run',
            'partner_id': cust.id if ip_own == 'client_exclusive' else False,
            'master_id': master.id,
            'is_food_contact': food_ok,
            'ip_ownership': ip_own,
            'selling_price_dzd': 38000.0 if ip_own == 'client_exclusive' else 12000.0,
        })

# Phase 10: Equipment PM Schedules & Separate Customer Printer Repair Ticket
for prn in (p1s, a1):
    eq = getattr(prn, 'equipment_id', False)
    if eq and hasattr(eq, 'action_alter3d_apply_default_pm_rules') and not eq.alter3d_pm_rule_ids:
        eq.with_user(owner1).with_company(co_a.id).action_alter3d_apply_default_pm_rules()

if not env['alter3d.repair.ticket'].search_count([('company_id', '=', co_a.id)]):
    tech_user = created_users['technician.synthetic']
    owner1_env['alter3d.repair.ticket'].with_company(co_a.id).create({
        'company_id': co_a.id,
        'partner_id': cust.id,
        'customer_device': 'Creality K1 Max (Client Owned)',
        'serial_no': 'SYN-CUST-K1-0091',
        'intake_notes': 'Extruder clog and hotend thermistor error reported by customer',
        'technician_id': tech_user.id,
        'diagnostic_fee_dzd': 1500.0,
        'labor_hours': 1.5,
        'labor_price_per_hour_dzd': 2000.0,
    })

# Phase 11 (Layl / Alter Candle) is strictly ON HOLD on alter3d_dev.
# Use scripts/init-layl-erp.ps1 to provision an isolated standalone layl_dev database when ready.

# Phase 12: Yalidine (58 Wilayas) + ZR Express + Ecom Delivery & Stop-Desk/Home Shipments
yal_acc = env['alter3d.courier.account'].search([('company_id', '=', co_a.id), ('courier_code', '=', 'yalidine')], limit=1)
if not yal_acc:
    yal_acc = owner1_env['alter3d.courier.account'].with_company(co_a.id).create({
        'name': 'Yalidine Express Alg\u00e9rie (Dry-Run)',
        'company_id': co_a.id,
        'courier_code': 'yalidine',
        'is_default': True,
    })
    yal_acc.action_seed_58_wilaya_tariffs()
    owner1_env['alter3d.courier.account'].with_company(co_a.id).create({
        'name': 'ZR Express (Dry-Run)',
        'company_id': co_a.id,
        'courier_code': 'zr_express',
    })
    owner1_env['alter3d.courier.account'].with_company(co_a.id).create({
        'name': 'Ecom Delivery (Dry-Run)',
        'company_id': co_a.id,
        'courier_code': 'ecom_delivery',
    })

if not env['alter3d.shipment'].search_count([('company_id', '=', co_a.id)]):
    w16 = env.ref('alter3d_shipping.dz_wilaya_16')
    w31 = env.ref('alter3d_shipping.dz_wilaya_31')
    c_oran = env.ref('alter3d_shipping.dz_commune_31_oran')
    so_first = env['sale.order'].search([('company_id', '=', co_a.id)], order='id asc', limit=1)
    shp_home = owner1_env['alter3d.shipment'].with_company(co_a.id).create({
        'company_id': co_a.id,
        'courier_account_id': yal_acc.id,
        'sale_order_id': so_first.id if so_first else False,
        'partner_id': cust.id,
        'recipient_name': cust.name,
        'recipient_phone': '0551234567',
        'delivery_type': 'home',
        'wilaya_id': w16.id,
        'street_address': '18 Rue Didouche Mourad, Alger',
        'order_product_amount_dzd': 6400.0,
        'is_cod': True,
    })
    shp_home.action_book_shipment()

    shp_sd = owner1_env['alter3d.shipment'].with_company(co_a.id).create({
        'company_id': co_a.id,
        'courier_account_id': yal_acc.id,
        'partner_id': cust.id,
        'recipient_name': 'Client Bureau Oran (Synthetic)',
        'recipient_phone': '0559876543',
        'delivery_type': 'stop_desk',
        'wilaya_id': w31.id,
        'commune_id': c_oran.id,
        'order_product_amount_dzd': 3800.0,
        'is_cod': True,
    })
    shp_sd.action_book_shipment()

# Phase 13: 2-Line Evolution API Dry-Run Sessions, Direct Devis PDF Dispatch, R-21 Order Updates, Vocaux & PRO-07 Escalation
wa_line1_phone = os.environ.get('WA_LINE1_PHONE', '0770043133').strip() or '0770043133'
wa_line2_phone = os.environ.get('WA_LINE2_PHONE', '0540026976').strip() or '0540026976'
wa_sess = env['alter3d.whatsapp.session']._get_or_create_company_session(co_a)
wa_sess_vals = {
    'name': 'Line 1 \u2014 Chamil AMINE (07 70 04 31 33)',
    'instance_name': 'alter_line_1',
    'sender_phone': wa_line1_phone,
    'is_default': True,
}
if 'line_slot' in wa_sess._fields:
    wa_sess_vals['line_slot'] = 'line_1_owner'
wa_sess.sudo().write(wa_sess_vals)

wa_sess_2 = env['alter3d.whatsapp.session'].sudo().search([
    ('company_id', '=', co_a.id),
    ('instance_name', '=', 'alter_line_2'),
], limit=1)
wa_sess_2_vals = {
    'name': 'Line 2 \u2014 Cherouat Chahine (05 40 02 69 76)',
    'company_id': co_a.id,
    'instance_name': 'alter_line_2',
    'sender_phone': wa_line2_phone,
    'transport_mode': 'simulation',
    'is_default': False,
}
if 'line_slot' in env['alter3d.whatsapp.session']._fields:
    wa_sess_2_vals['line_slot'] = 'line_2_partner'
if wa_sess_2:
    wa_sess_2.write(wa_sess_2_vals)
else:
    wa_sess_2 = env['alter3d.whatsapp.session'].sudo().create(wa_sess_2_vals)

if cust.alter3d_wa_transactional_consent != 'granted':
    owner1_env['res.partner'].browse(cust.id).action_wa_grant_order_updates()

if not env['alter3d.whatsapp.message'].search_count([('company_id', '=', co_a.id), ('template_family', '=', 'devis_sent')]):
    so_devis_seed = env['sale.order'].search([('company_id', '=', co_a.id)], order='id asc', limit=1)
    if so_devis_seed and hasattr(so_devis_seed, 'action_send_wa_devis'):
        owner1_env['sale.order'].browse(so_devis_seed.id).action_send_wa_devis(session_id=wa_sess.id)

if not env['alter3d.whatsapp.message'].search_count([('company_id', '=', co_a.id), ('template_family', '=', 'shipping_tracking')]):
    shp_any = env['alter3d.shipment'].search([('company_id', '=', co_a.id), ('state', '=', 'booked')], limit=1)
    if shp_any:
        owner1_env['alter3d.shipment'].browse(shp_any.id).action_send_wa_bordereau_tracking()
    owner1_env['alter3d.whatsapp.message'].dispatch_transactional_event(
        company=co_a,
        template_family='order_ready',
        partner=cust,
        context_vars={'customer_name': cust.name, 'order_number': 'S00001', 'product': 'Support Industriel 3D'},
        idempotency_key='DEV-SEED-VOCAUX-01',
        voice_spec={
            'filename': 'confirmation_commande_darja.ogg',
            'mime_type': 'audio/ogg; codecs=opus',
            'duration_sec': 7.5,
            'tts_engine': 'ar_dz_tts',
            'transcript': '\u0627\u0644\u0633\u0644\u0627\u0645 \u0639\u0644\u064a\u0643\u0645\u060c \u0627\u0644\u0637\u0644\u0628 \u062a\u0627\u0639\u0643 \u0631\u0627\u0647\u0648 \u0648\u0627\u062c\u062f \u0644\u0644\u0634\u062d\u0646 \u0645\u0639 \u064a\u0627\u0644\u064a\u062f\u064a\u0646',
            'human_approved': True,
        },
    )
else:
    voc_msg = env['alter3d.whatsapp.message'].sudo().search([
        ('company_id', '=', co_a.id),
        ('idempotency_key', '=', 'DEV-SEED-VOCAUX-01'),
    ], limit=1)
    if voc_msg and '?' in (voc_msg.voice_transcript_text or ''):
        env.cr.execute(
            "UPDATE alter3d_whatsapp_message SET voice_transcript_text = %s WHERE id = %s",
            ('\u0627\u0644\u0633\u0644\u0627\u0645 \u0639\u0644\u064a\u0643\u0645\u060c \u0627\u0644\u0637\u0644\u0628 \u062a\u0627\u0639\u0643 \u0631\u0627\u0647\u0648 \u0648\u0627\u062c\u062f \u0644\u0644\u0634\u062d\u0646 \u0645\u0639 \u064a\u0627\u0644\u064a\u062f\u064a\u0646', voc_msg.id),
        )

# Seed 1 realistic inbound customer WhatsApp reply so live two-way inbox shows immediately
wa_msg_sudo = env['alter3d.whatsapp.message'].sudo()
if not wa_msg_sudo.search_count([('company_id', '=', co_a.id), ('direction', '=', 'inbound')]):
    if hasattr(wa_msg_sudo, '_create_inbound_message_internal'):
        wa_msg_sudo._create_inbound_message_internal({
            'company_id': co_a.id,
            'session_id': wa_sess.id,
            'partner_id': cust.id,
            'direction': 'inbound',
            'message_category': 'transactional',
            'template_family': 'inbound_reply',
            'recipient_phone': cust.sudo().alter3d_wa_phone_normalized or '0551234567',
            'language': 'fr',
            'rendered_body': 'Salam Alter 3D Print ! Merci pour la vocale. Est-ce que le carter turbine est pr\u00eat pour exp\u00e9dition Yalidine demain matin ?',
            'idempotency_key': 'DEV-SEED-INBOUND-01',
            'provider_message_id': 'EVO-SIM-INBOUND-01',
            'inbound_link_state': 'linked',
            'state': 'received',
        })

mjob_comm = env['alter3d.mold.job'].search([('company_id', '=', co_a.id), ('is_commercial', '=', True)], limit=1)
if mjob_comm and not env['alter3d.owner.alert'].search_count([('company_id', '=', co_a.id)]):
    owner1_env['alter3d.mold.job'].browse(mjob_comm.id).action_escalate_pro07_deposit_hold()

# ------------------------------------------------------------------
# Wave 3 (Phases 14-19A) Synthetic Fixtures on alter3d_dev
# ------------------------------------------------------------------
# Phase 14: Client Physical Piece Custody (INTAKE-01) & Product Multi-Media Gallery (PRODUCT-MEDIA-01)
existing_piece = env['alter3d.client.piece'].search([('company_id', '=', co_a.id)], order='id asc', limit=1)
clean_piece_name = 'Carter Turbine Aluminium (Pi\u00e8ce Mod\u00e8le Client)'
clean_piece_desc = 'Pi\u00e8ce m\u00e9canique originale confi\u00e9e pour num\u00e9risation 3D et reproduction'
if not existing_piece:
    so_seed = env['sale.order'].search([('company_id', '=', co_a.id)], order='id asc', limit=1)
    pj_seed = env['alter3d.print.job'].search([('company_id', '=', co_a.id)], order='id asc', limit=1)
    piece_rec = owner1_env['alter3d.client.piece'].with_company(co_a.id).create({
        'company_id': co_a.id,
        'partner_id': cust.id,
        'piece_name': clean_piece_name,
        'piece_description': clean_piece_desc,
        'intake_purpose': 'scan_3d',
        'quantity': 1,
        'declared_value_dzd': 25000.0,
        'is_fragile_disclaimer_accepted': True,
        'intake_condition_notes': 'Micro-rayures d usage sur la bride externe, pas de fissure',
        'expected_return_date': fields.Date.context_today(owner1_env['alter3d.client.piece']) + timedelta(days=5),
        'sale_order_id': so_seed.id if so_seed else False,
        'print_job_id': pj_seed.id if pj_seed else False,
    })
    piece_rec.action_mark_received()
elif existing_piece.piece_name != clean_piece_name or existing_piece.piece_description != clean_piece_desc:
    owner1_env['alter3d.client.piece'].browse(existing_piece.id).write({
        'piece_name': clean_piece_name,
        'piece_description': clean_piece_desc,
    })

tiny_png_b64 = (
    'iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAYAAAAfFcSJAAAADUlEQVR42mNk+M9QDwADhgGAWjR9awAAAABJRU5ErkJggg=='
)
if not env['alter3d.product.media'].search_count([('company_id', '=', co_a.id)]):
    owner1_env['alter3d.product.media'].with_company(co_a.id).create([
        {
            'name': 'Bambu PLA Basic Black \u2014 Main Studio Cover',
            'sequence': 10,
            'product_tmpl_id': pla_prod.product_tmpl_id.id,
            'media_type': 'image',
            'is_cover': True,
            'image_1920': tiny_png_b64,
            'alt_text': 'Bobine Bambu PLA Noir Mat 1kg ALTER3D',
        },
        {
            'name': 'Bambu PLA Basic Black \u2014 Print Sample Gallery',
            'sequence': 20,
            'product_tmpl_id': pla_prod.product_tmpl_id.id,
            'media_type': 'image',
            'is_cover': False,
            'image_1920': tiny_png_b64,
            'alt_text': 'Exemple pi\u00e8ce imprim\u00e9e en PLA Noir Mat',
        },
        {
            'name': 'Bambu PLA Basic Black \u2014 Workshop Reel Preview',
            'sequence': 30,
            'product_tmpl_id': pla_prod.product_tmpl_id.id,
            'media_type': 'video',
            'is_cover': False,
            'video_url': 'https://synthetic.alter3d.local/videos/pla-matte-demo.mp4',
            'alt_text': 'Vid\u00e9o d\u00e9monstration impression Bambu P1S',
        },
    ])
    if not pla_prod.product_tmpl_id.alter3d_web_publish_ready:
        owner1_env['product.template'].browse(pla_prod.product_tmpl_id.id).action_toggle_web_publish_ready()

# Phase 15: Single-Company Alter 3D Print Operational & Financial KPI Snapshots + Objectives
for scope_key in ('operational', 'financial'):
    existing_snap = env['alter3d.kpi.snapshot'].sudo().search([
        ('company_id', '=', co_a.id),
        ('dashboard_scope', '=', scope_key),
    ], limit=1)
    if existing_snap:
        owner1_env['alter3d.kpi.snapshot'].browse(existing_snap.id).action_refresh_snapshot()
    else:
        owner1_env['alter3d.kpi.snapshot'].action_generate_snapshot(
            dashboard_scope=scope_key,
            company_id=co_a.id,
        )

if not env['alter3d.company.objective'].sudo().search_count([('company_id', '=', co_a.id)]):
    obj = owner1_env['alter3d.company.objective'].with_company(co_a.id).create({
        'name': 'Objectif Annuel Alter 3D Print (Synthetic)',
        'company_id': co_a.id,
        'target_print_hours': 1200.0,
        'target_completed_jobs': 250,
        'target_max_failure_rate_pct': 5.0,
        'target_revenue_dzd': 4500000.0,
        'target_profit_dzd': 1800000.0,
    })
    obj.action_activate()

# Phase 16: 2-Brain Darja AI Co-Pilot Simulation Provider, Thread, Draft Proposal & Owner Morning Briefing
ai_prov = env['alter3d.ai.provider'].sudo().search([('company_id', '=', co_a.id)], limit=1)
if not ai_prov:
    ai_prov = owner1_env['alter3d.ai.provider'].with_company(co_a.id).create({
        'name': 'ALTER3D Darja Local Simulator ($0)',
        'company_id': co_a.id,
        'provider_kind': 'simulation_local',
        'transport_mode': 'simulation',
        'is_default': True,
    })

if not env['alter3d.ai.voice.engine'].sudo().search_count([('company_id', '=', co_a.id)]):
    owner1_env['alter3d.ai.voice.engine'].with_company(co_a.id).create({
        'name': 'Darja Voice Engine (Simulation .ogg/opus)',
        'company_id': co_a.id,
        'adapter_kind': 'prerecorded_clip',
        'transport_mode': 'simulation',
        'is_default': True,
    })

if not env['alter3d.ai.thread'].sudo().search_count([('company_id', '=', co_a.id), ('user_id', '=', owner1.id)]):
    th = owner1_env['alter3d.ai.thread'].with_company(co_a.id).create({
        'title': 'Point Matinal Atelier & Commandes (Darja Co-Pilot)',
        'company_id': co_a.id,
        'provider_id': ai_prov.id,
        'script_preference': 'auto',
    })
    th.action_ask_copilot('Salam, a3tini r\u00e9sum\u00e9 atelier print jobs w spools lyoum')
else:
    bad_ai_msgs = env['alter3d.ai.message'].sudo().search([
        ('company_id', '=', co_a.id),
        ('prompt_text', 'ilike', 'r?sum?'),
    ])
    if bad_ai_msgs:
        env.cr.execute(
            "UPDATE alter3d_ai_message SET prompt_text = %s WHERE id = ANY(%s)",
            ('Salam, a3tini r\u00e9sum\u00e9 atelier print jobs w spools lyoum', bad_ai_msgs.ids),
        )

if not env['alter3d.ai.proposal'].sudo().search_count([('company_id', '=', co_a.id)]):
    import json as _json
    owner1_env['alter3d.ai.proposal'].with_company(co_a.id).create({
        'company_id': co_a.id,
        'proposal_type': 'draft_quotation',
        'summary': 'Devis brouillon propos\u00e9 par Darja Co-Pilot (2x Pi\u00e8ce 3D)',
        'rationale': 'Demande client WhatsApp d\u00e9tect\u00e9e \u2014 en attente de validation humaine',
        'payload_json': _json.dumps({
            'partner_id': cust.id,
            'order_channel': 'whatsapp',
            'is_cod': True,
            'lines': [{'product_id': svc_prod.id, 'qty': 2.0, 'price_unit': 2500.0}],
        }),
        'idempotency_key': 'DEV-SEED-AI-PROPOSAL-01',
    })
else:
    seed_prop = env['alter3d.ai.proposal'].sudo().search([
        ('company_id', '=', co_a.id),
        ('idempotency_key', '=', 'DEV-SEED-AI-PROPOSAL-01'),
    ], limit=1)
    if seed_prop and ('?' in (seed_prop.summary or '') or '?' in (seed_prop.rationale or '')):
        seed_prop.write({
            'summary': 'Devis brouillon propos\u00e9 par Darja Co-Pilot (2x Pi\u00e8ce 3D)',
            'rationale': 'Demande client WhatsApp d\u00e9tect\u00e9e \u2014 en attente de validation humaine',
        })

if not env['alter3d.ai.briefing'].sudo().search_count([('company_id', '=', co_a.id)]):
    br = owner1_env['alter3d.ai.briefing'].with_company(co_a.id).create({
        'company_id': co_a.id,
        'briefing_type': 'morning',
        'language': 'darja_fr',
    })
    br.action_generate_briefing()

# Phase 14b: Ensure Hardware Printer Calibration (Xprinter Thermal + Brother/Epson A4/A6) exists on Alter 3D Print
if 'alter3d.printer.calibration' in env:
    env['alter3d.printer.calibration']._get_or_create_company_calibration(co_a)

# ------------------------------------------------------------------
# Auto-Wire Gitignored Local Secrets (Yalidine & Bambu Cloud - Zero Printing)
# ------------------------------------------------------------------
yal_secrets = _read_mounted_secret_env('/run/alter3d_secrets/yalidine_couriers.env')
yal_secrets.update(_read_mounted_secret_env('/run/alter3d_secrets/yalidine.env'))
yal_api_id = yal_secrets.get('YALIDINE_API_ID', '')
yal_api_tok = yal_secrets.get('YALIDINE_API_TOKEN', '')
if yal_acc and yal_api_id and yal_api_tok:
    owner1_env['alter3d.courier.account'].browse(yal_acc.id).write({
        'api_id_secret': yal_api_id,
        'api_token_secret': yal_api_tok,
    })

bambu_secrets = _read_mounted_secret_env('/run/alter3d_secrets/bambu_cloud.env')
if bambu_secrets:
    import hashlib as _hashlib
    dev1_serial = bambu_secrets.get('BAMBU_DEVICE_1_SERIAL', '')
    dev2_serial = bambu_secrets.get('BAMBU_DEVICE_2_SERIAL', '')
    if p1s and dev1_serial:
        p1s.sudo().write({
            'bambu_device_serial': dev1_serial,
            'bambu_connection_mode': 'bambu_cloud_handy',
        })
    if a1 and dev2_serial:
        a1.sudo().write({
            'bambu_device_serial': dev2_serial,
            'bambu_connection_mode': 'bambu_cloud_handy',
        })
    bambu_cloud_tok = bambu_secrets.get('BAMBU_CLOUD_ACCESS_TOKEN', '')
    if bambu_cloud_tok and len(bambu_cloud_tok) >= 8 and 'alter3d.bambu.credential' in env:
        tok_sha = _hashlib.sha256(bambu_cloud_tok.encode('utf-8')).hexdigest()
        for prn_target in (p1s, a1):
            if not prn_target:
                continue
            existing_cred = env['alter3d.bambu.credential'].sudo().search([
                ('company_id', '=', co_a.id),
                ('printer_id', '=', prn_target.id),
                ('credential_kind', '=', 'cloud_monitor_token'),
            ], limit=1)
            if not existing_cred:
                owner1_env['alter3d.bambu.credential'].with_company(co_a.id).create({
                    'name': f'Bambu Cloud Monitor ({prn_target.name})',
                    'company_id': co_a.id,
                    'printer_id': prn_target.id,
                    'credential_kind': 'cloud_monitor_token',
                    'secret_input': bambu_cloud_tok,
                })
            elif existing_cred.secret_sha256 != tok_sha:
                owner1_env['alter3d.bambu.credential'].browse(existing_cred.id).write({
                    'secret_input': bambu_cloud_tok,
                })

# ------------------------------------------------------------------
# Wave 4 (Phases 20-24) Synthetic Fixtures on Alter 3D Print (alter3d_dev)
# ------------------------------------------------------------------
# Phase 20: Dual-Brand Storefront (Alter 3D Print 02-cobalt-matte active)
sf_main = False
if 'alter3d.storefront' in env:
    sf_main = env['alter3d.storefront'].sudo().search([
        ('company_id', '=', co_a.id),
        ('code', 'in', ['alter-3d-print-dz', 'alter-studio-dz']),
    ], limit=1)
    if not sf_main:
        sf_vals = {
            'name': 'Alter 3D Print Alg\u00e9rie \u2014 Boutique Officielle',
            'code': 'alter-3d-print-dz',
            'company_id': co_a.id,
            'brand_profile': 'alter_studio',
            'brand_theme_code': '02-cobalt-matte',
            'primary_color_hex': '#166FFF',
            'secondary_color_hex': '#111318',
            'domain_name': 'alter3dprint.com',
            'is_default': True,
        }
        if yal_acc and 'default_courier_account_id' in env['alter3d.storefront']._fields:
            sf_vals['default_courier_account_id'] = yal_acc.id
        sf_vals = {k: v for k, v in sf_vals.items() if k in env['alter3d.storefront']._fields}
        sf_main = owner1_env['alter3d.storefront'].with_company(co_a.id).create(sf_vals)
    else:
        sf_upd = {
            'name': 'Alter 3D Print Alg\u00e9rie \u2014 Boutique Officielle',
            'code': 'alter-3d-print-dz',
            'brand_theme_code': '02-cobalt-matte',
            'domain_name': 'alter3dprint.com',
        }
        sf_upd = {k: v for k, v in sf_upd.items() if k in env['alter3d.storefront']._fields}
        owner1_env['alter3d.storefront'].browse(sf_main.id).with_company(co_a.id).write(sf_upd)

# Phase 21: 1-Page Algerian COD Funnel
if 'alter3d.cod.funnel' in env:
    existing_funnel = env['alter3d.cod.funnel'].sudo().search([
        ('company_id', '=', co_a.id),
        ('slug', '=', 'support-industriel-3d-cod'),
    ], limit=1)
    if not existing_funnel:
        funnel_vals = {
            'name': 'Support Industriel 3D \u2014 Offre 58 Wilayas COD',
            'slug': 'support-industriel-3d-cod',
            'company_id': co_a.id,
            'storefront_id': sf_main.id if sf_main else False,
            'headline_fr': 'Pi\u00e8ce M\u00e9canique 3D Haute R\u00e9sistance \u2014 Livraison 58 Wilayas',
            'headline_ar_darja': '\u0642\u0637\u0639\u0629 3D \u0645\u062a\u064a\u0646\u0629 \u062d\u0633\u0628 \u0627\u0644\u0637\u0644\u0628 \u2014 \u0627\u0644\u062a\u0648\u0635\u064a\u0644 58 \u0648\u0644\u0627\u064a\u0629 \u0648\u0627\u0644\u062f\u0641\u0639 \u0639\u0646\u062f \u0627\u0644\u0627\u0633\u062a\u0644\u0627\u0645',
            'hero_product_id': svc_prod.id,
            'is_published': True,
            'views_count': 420,
        }
        funnel_vals = {k: v for k, v in funnel_vals.items() if k in env['alter3d.cod.funnel']._fields}
        owner1_env['alter3d.cod.funnel'].with_company(co_a.id).create(funnel_vals)

# Phase 22: Parallel-Market FX Rates (248.00 DZD/EUR, 232.00 DZD/USD) & Ad Campaign ROAS
if 'alter3d.parallel.fx.rate' in env:
    fx_eur = env['alter3d.parallel.fx.rate'].sudo().search([
        ('company_id', '=', co_a.id),
        ('currency_code', '=', 'EUR'),
    ], order='rate_date desc, id desc', limit=1)
    if not fx_eur:
        fx_eur = owner1_env['alter3d.parallel.fx.rate'].with_company(co_a.id).create({
            'company_id': co_a.id,
            'currency_code': 'EUR',
            'parallel_rate_dzd': 248.0,
            'rate_source': 'parallel_square',
            'notes': 'Taux march\u00e9 parall\u00e8le carte pub EUR (ADS-FX-01)',
        })
    fx_usd = env['alter3d.parallel.fx.rate'].sudo().search([
        ('company_id', '=', co_a.id),
        ('currency_code', '=', 'USD'),
    ], order='rate_date desc, id desc', limit=1)
    if not fx_usd:
        owner1_env['alter3d.parallel.fx.rate'].with_company(co_a.id).create({
            'company_id': co_a.id,
            'currency_code': 'USD',
            'parallel_rate_dzd': 232.0,
            'rate_source': 'parallel_square',
            'notes': 'Taux march\u00e9 parall\u00e8le carte pub USD (ADS-FX-01)',
        })

    if 'alter3d.ad.campaign' in env and not env['alter3d.ad.campaign'].sudo().search_count([('company_id', '=', co_a.id)]):
        so_seed_ads = env['sale.order'].search([('company_id', '=', co_a.id), ('state', '=', 'sale')], order='id asc', limit=1)
        owner1_env['alter3d.ad.campaign'].with_company(co_a.id).create({
            'name': 'Meta Ads \u2014 Pi\u00e8ces 3D & Moules Sur Mesure (Alg\u00e9rie)',
            'company_id': co_a.id,
            'platform': 'meta_ads',
            'foreign_currency': 'EUR',
            'fx_rate_id': fx_eur.id,
            'parallel_rate_dzd': 248.0,
            'spend_foreign': 15.0,
            'sale_order_ids': [Command.set([so_seed_ads.id])] if so_seed_ads else [],
        })

# Phase 23: Connected Social Media Accounts (Meta FB/IG/Messenger, Telegram, TikTok; YouTube removed)
if 'alter3d.social.account' in env:
    env.cr.execute(
        "UPDATE alter3d_social_account SET active = FALSE WHERE platform = 'youtube' AND active IS TRUE"
    )
    stale_yt = env['alter3d.social.account'].sudo().with_context(active_test=False).search([
        ('company_id', '=', co_a.id),
        ('platform', '=', 'youtube'),
    ])
    if stale_yt:
        stale_yt.write({'active': False})

    social_specs = [
        (10, 'facebook', 'Facebook Alter 3D Print Alg\u00e9rie', 'Alter 3D Print Alg\u00e9rie', 'https://facebook.com/alter3dprint', 9650, 480, 64, 88500, 4.2, 2, {'meta_app_id': 'META-APP-ALTER3D', 'meta_page_or_ig_id': 'FB-PAGE-ALTER3DPRINT-DZ', 'access_token_secret': 'SIM_META_FB_TOKEN_SYNTHETIC_01'}),
        (20, 'instagram', 'Instagram @alter3dprint', '@alter3dprint', 'https://instagram.com/alter3dprint', 14800, 1240, 86, 194000, 6.4, 3, {'meta_app_id': 'META-APP-ALTER3D', 'meta_page_or_ig_id': 'IG-BIZ-ALTER3DPRINT-DZ', 'access_token_secret': 'SIM_META_IG_TOKEN_SYNTHETIC_02'}),
        (30, 'messenger', 'Messenger Alter 3D Print', '@alter3dprint', 'https://m.me/alter3dprint', 5420, 390, 42, 64200, 7.1, 4, {'meta_app_id': 'META-APP-ALTER3D', 'meta_page_or_ig_id': 'MSG-PAGE-ALTER3DPRINT-DZ'}),
        (40, 'telegram', 'Telegram @alter3dprint_bot', '@alter3dprint_bot', 'https://t.me/alter3dprint', 3280, 510, 58, 49800, 8.2, 1, {'telegram_bot_username': '@alter3dprint_bot', 'telegram_chat_id': '@alter3dprint'}),
        (50, 'tiktok', 'TikTok @alter3dprint', '@alter3dprint', 'https://tiktok.com/@alter3dprint', 28400, 3650, 112, 620000, 8.9, 5, {}),
    ]
    for seq_n, plat, acc_name, hdl, p_url, subs, growth, posts_n, views_n, eng_pct, unread_n, extra_cfg in social_specs:
        existing_soc = env['alter3d.social.account'].sudo().search([
            ('company_id', '=', co_a.id),
            ('platform', '=', plat),
        ], limit=1)
        if not existing_soc:
            soc_vals = {
                'sequence': seq_n,
                'name': acc_name,
                'company_id': co_a.id,
                'platform': plat,
                'handle': hdl,
                'profile_url': p_url,
                'subscribers_count': subs,
                'subscribers_growth_30d': growth,
                'posts_count': posts_n,
                'total_views_30d': views_n,
                'engagement_rate_pct': eng_pct,
                'messages_unread_count': unread_n,
                'transport_mode': 'simulation',
            }
            for ek, ev in extra_cfg.items():
                if ek in env['alter3d.social.account']._fields:
                    soc_vals[ek] = ev
            soc_rec = owner1_env['alter3d.social.account'].with_company(co_a.id).create(soc_vals)
            if hasattr(soc_rec, 'action_check_connection'):
                soc_rec.action_check_connection()
            soc_rec.action_sync_metrics()
        else:
            upd_cfg = {k: v for k, v in extra_cfg.items() if k in existing_soc._fields and not getattr(existing_soc.sudo(), k, False)}
            if upd_cfg:
                owner1_env['alter3d.social.account'].browse(existing_soc.id).with_company(co_a.id).write(upd_cfg)
            if hasattr(existing_soc, 'action_check_connection'):
                owner1_env['alter3d.social.account'].browse(existing_soc.id).with_company(co_a.id).action_check_connection()
    ig_seed = env['alter3d.social.account'].sudo().search([
        ('company_id', '=', co_a.id),
        ('platform', '=', 'instagram'),
    ], limit=1)
    if ig_seed and 'alter3d.social.post' in env and not env['alter3d.social.post'].sudo().search_count([('company_id', '=', co_a.id)]):
        post_seed = owner1_env['alter3d.social.post'].with_company(co_a.id).create({
            'name': 'Reel Atelier Bambu P1S \u2014 Pi\u00e8ces Techniques Sur Mesure',
            'company_id': co_a.id,
            'account_id': ig_seed.id,
            'content_format': 'reel_short',
            'product_tmpl_id': pla_prod.product_tmpl_id.id,
            'caption_body': 'Impression 3D industrielle haute pr\u00e9cision chez Alter 3D Print \u2014 Livraison 58 wilayas.',
            'publish_mode': 'manual_approve_now',
        })
        post_seed.action_load_product_media()
        post_seed.action_approve_and_publish_now()
    if ig_seed and 'alter3d.social.comment' in env and not env['alter3d.social.comment'].sudo().search_count([('company_id', '=', co_a.id)]):
        cmt_seed = owner1_env['alter3d.social.comment'].with_company(co_a.id).create({
            'company_id': co_a.id,
            'account_id': ig_seed.id,
            'author_handle': '@atelier_mecanique_dz',
            'comment_text': 'Bonjour, pouvez-vous scanner et reproduire un engrenage industriel sur mesure en PETG ?',
            'classification': 'custom_or_sensitive',
        })
        cmt_seed.action_triage_comment()

# Phase 24: Worldwide Export & Customs Compliance Dossier
if 'alter3d.export.dossier' in env and not env['alter3d.export.dossier'].sudo().search_count([('company_id', '=', co_a.id)]):
    fr_country = env.ref('base.fr', raise_if_not_found=False)
    eur_curr = env.ref('base.EUR', raise_if_not_found=False) or co_a.currency_id
    so_exp_seed = env['sale.order'].search([('company_id', '=', co_a.id)], order='id asc', limit=1)
    if fr_country:
        exp_dos = owner1_env['alter3d.export.dossier'].with_company(co_a.id).create({
            'company_id': co_a.id,
            'partner_id': cust.id,
            'destination_country_id': fr_country.id,
            'destination_city_port': 'Marseille / Paris CDG',
            'incoterm': 'FOB',
            'export_currency_id': eur_curr.id,
            'declared_export_amount': 1450.0,
            'sale_order_id': so_exp_seed.id if so_exp_seed else False,
            'hs_code': '3926.90',
            'net_weight_kg': 4.5,
            'gross_weight_kg': 5.2,
            'packages_count': 2,
            'bank_domiciliation_ref': 'DOM-BNA-ALG-2026-001',
            'customs_transitaire_name': 'Transit El Djazair International',
            'certificate_of_origin_ready': True,
            'commercial_invoice_ready': True,
            'packing_list_ready': True,
            'cacqe_or_msds_ready': True,
        })
        exp_dos.action_verify_docs()

# Phase 19A/19B: Bootstrap & Upgrade Personal Adjustable Home Dashboards to CoreUI Cobalt Golden-Ratio Defaults
import json as _dash_json
for login_key in (admin.login, 'owner1.synthetic', 'owner2.synthetic', 'sales.synthetic', 'finance.synthetic', 'operator.synthetic', 'warehouse.synthetic', 'technician.synthetic', 'shipping.synthetic'):
    u_rec = Users.search([('login', '=', login_key)], limit=1)
    if u_rec:
        u_env = api.Environment(env.cr, u_rec.id, {'allowed_company_ids': [co_a.id]})
        dash = u_env['alter3d.user.dashboard'].with_company(co_a.id).action_get_or_bootstrap_my_dashboard()
        prof = u_env['alter3d.role.workspace.profile'].resolve_profile_for_user(u_rec)
        cur_keys = set(dash.sudo().widget_ids.mapped('widget_key'))
        prof_keys = {
            (w.get('key') if isinstance(w, dict) else w)
            for w in _dash_json.loads(prof.default_widgets_json or '[]')
        } if prof else set()
        has_golden = any(w.width_mode in ('quarter', 'golden_major', 'golden_minor') for w in dash.sudo().widget_ids)
        if dash.theme_preview in ('option_1_linear_atelier', 'option_2_mercury_executive', 'option_4_swiss_telemetry', 'vision_cornell_dark') or bool(prof_keys - cur_keys) or not has_golden:
            if prof:
                dash.sudo().write({'role_profile_id': prof.id})
                dash.action_update_preferences(theme_preview=prof.recommended_theme)
            dash.action_reset_default_widgets()

# Phase 17: Run Initial System Health & Security Integrity Scan
owner1_env['alter3d.system.health.check'].run_quick_company_health_check(co_a)

# RC19 Nit C / RC20 Nit 3: Dedicated empty synthetic company & mobile.empty.synthetic user using single-source seed_rc_visual_gate_db helper
import sys as _empty_sys
if '/mnt/scripts' not in _empty_sys.path:
    _empty_sys.path.insert(0, '/mnt/scripts')
from seed_rc_visual_gate_db import (
    EMPTY_MOBILE_COMPANY_NAME as _EMPTY_CO_NAME,
    EMPTY_MOBILE_LOGIN as _EMPTY_MOB_LOGIN,
    derive_empty_mobile_password as _derive_empty_pw,
)
_empty_co = env['res.company'].with_context(active_test=False).search([('name', '=', _EMPTY_CO_NAME)], limit=1)
if not _empty_co:
    _eco_vals = {'name': _EMPTY_CO_NAME}
    if dz_country:
        _eco_vals['country_id'] = dz_country.id
    _empty_co = env['res.company'].create(_eco_vals)
elif not _empty_co.active:
    _empty_co.write({'active': True})
_empty_pw = _derive_empty_pw(os.environ['BOOT_PASS'])
_empty_gids = [
    g.id for g in (
        env.ref('base.group_user'),
        env.ref('alter3d_security.group_alter3d_manager'),
        env.ref('sales_team.group_sale_salesman_all_leads', raise_if_not_found=False),
        env.ref('account.group_account_invoice', raise_if_not_found=False),
    ) if g
]
_empty_u = Users.with_context(active_test=False).search([('login', '=', _EMPTY_MOB_LOGIN)], limit=1)
_empty_vals = {
    'name': 'Empty Company Mobile',
    'login': _EMPTY_MOB_LOGIN,
    'password': _empty_pw,
    'email': 'mobile.empty@synthetic.alter3d.local',
    'active': True,
    'lang': 'fr_FR',
    'company_id': _empty_co.id,
    'company_ids': [Command.set([_empty_co.id])],
    'group_ids': [Command.link(g) for g in _empty_gids],
}
if _empty_u:
    _empty_u.write(_empty_vals)
else:
    _empty_vals['group_ids'] = [Command.set(_empty_gids)]
    Users.create(_empty_vals)

env.cr.commit()
print('PHASES_0_19_SYNTHETIC_DEV_SEEDED')
'@

$tmpSeedFile = Join-Path $workspaceRoot "runtime\config\.tmp_dev_seed.py"
$tmpSeedEnvFile = Join-Path $workspaceRoot "runtime\.seed_env.tmp"
$tmpSeedMount = $tmpSeedFile.Replace('\', '/')
$tmpSeedEnvMount = $tmpSeedEnvFile.Replace('\', '/')
$scriptsDirMount = (Join-Path $workspaceRoot "scripts").Replace('\', '/')
$prev = $ErrorActionPreference
$ErrorActionPreference = "Continue"
try {
    [System.IO.File]::WriteAllBytes($tmpSeedFile, [System.Text.UTF8Encoding]::new($false).GetBytes($pyShellScript.TrimStart([char]0xFEFF)))
    $seedEnvLines = @(
        "BOOT_LOGIN=$($envMap['ODOO_SYNTHETIC_ADMIN_LOGIN'])",
        "BOOT_PASS=$($envMap['ODOO_SYNTHETIC_ADMIN_PASSWORD'])",
        "DEMO_PASS=$demoPass",
        "WA_LINE1_PHONE=$waLine1Phone",
        "WA_LINE2_PHONE=$waLine2Phone"
    )
    $emptyMobOverride = if ($env:ALTER3D_EMPTY_MOBILE_PASSWORD) {
        $env:ALTER3D_EMPTY_MOBILE_PASSWORD
    } elseif ($envMap.ContainsKey('ALTER3D_EMPTY_MOBILE_PASSWORD') -and $envMap['ALTER3D_EMPTY_MOBILE_PASSWORD']) {
        $envMap['ALTER3D_EMPTY_MOBILE_PASSWORD']
    } else {
        $null
    }
    if ($emptyMobOverride) {
        $seedEnvLines += "ALTER3D_EMPTY_MOBILE_PASSWORD=$emptyMobOverride"
    }
    $seedEnvContent = $seedEnvLines -join "`n"
    [System.IO.File]::WriteAllBytes($tmpSeedEnvFile, [System.Text.UTF8Encoding]::new($false).GetBytes("$seedEnvContent`n"))
    $dockerSeedArgs = @(
        "compose", "-f", $composeFile, "run", "--rm", "--no-deps", "-T",
        "-v", "${tmpSeedMount}:/tmp/alter3d_dev_seed.py:ro",
        "-v", "${tmpSeedEnvMount}:/run/alter3d_secrets/seed.env:ro",
        "-v", "${scriptsDirMount}:/mnt/scripts:ro"
    )
    foreach ($secSpec in @(
        @{ Path = $yalSecretsPath; Target = "/run/alter3d_secrets/yalidine.env" },
        @{ Path = $yalCourSecretsPath; Target = "/run/alter3d_secrets/yalidine_couriers.env" },
        @{ Path = $bambuSecretsPath; Target = "/run/alter3d_secrets/bambu_cloud.env" }
    )) {
        if (Test-Path $secSpec.Path) {
            $secMount = $secSpec.Path.Replace('\', '/')
            $dockerSeedArgs += @("-v", "${secMount}:$($secSpec.Target):ro")
        }
    }
    $dockerSeedArgs += @(
        "odoo-dev", "sh", "-c", "odoo shell -c /etc/odoo/odoo.conf -d $devDb --no-http < /tmp/alter3d_dev_seed.py"
    )
    $shellOut = & docker @dockerSeedArgs 2>&1 | ForEach-Object { $_.ToString() }
    $shellExit = $LASTEXITCODE
} finally {
    if (Test-Path $tmpSeedFile) { Remove-Item $tmpSeedFile -Force }
    if (Test-Path $tmpSeedEnvFile) { Remove-Item $tmpSeedEnvFile -Force }
    $ErrorActionPreference = $prev
}
if ($shellExit -ne 0 -or ($shellOut -join "`n") -notmatch "PHASES_0_19_SYNTHETIC_DEV_SEEDED") {
    $safeErr = Protect-LogText -Text ($shellOut -join "`n") -EnvMap $envMap -ExtraSecrets $extraSecretsToRedact.ToArray()
    throw "Failed to seed synthetic Phases 1-24 dev fixtures (exit=$shellExit):`n$safeErr"
}
Write-Host "[PASS] Synthetic bootstrap admin and Phases 1-24 demo fixtures seeded on $devDb." -ForegroundColor Green

# Start odoo-dev daemon
Write-Host "Starting odoo-dev on http://127.0.0.1:28069 ..." -ForegroundColor Cyan
[void](Invoke-DockerCommand -DockerArgs @("compose", "-f", $composeFile, "up", "-d", "--force-recreate", "odoo-dev"))

# Wait for HTTP 200 on http://127.0.0.1:28069/web/login
$loginUrl = "http://127.0.0.1:$($envMap['ODOO_DEV_HTTP_PORT'])/web/login"
$ready = $false
for ($i = 0; $i -lt 45; $i++) {
    try {
        $resp = Invoke-WebRequest -Uri $loginUrl -UseBasicParsing -TimeoutSec 5
        if ($resp.StatusCode -eq 200) {
            $ready = $true
            break
        }
    } catch {
        Start-Sleep -Seconds 2
    }
}
if (-not $ready) {
    throw "Odoo dev server did not return HTTP 200 at $loginUrl within timeout."
}

$logRes = Invoke-DockerCommand -DockerArgs @("compose", "-f", $composeFile, "logs", "--no-color", "--tail=200", "odoo-dev")
$sanitizedStart = Protect-LogText -Text $logRes.Output -EnvMap $envMap -ExtraSecrets $extraSecretsToRedact.ToArray()
[System.IO.File]::WriteAllText((Join-Path $workspaceRoot "runtime\logs\dev-startup.log"), $sanitizedStart, [System.Text.UTF8Encoding]::new($false))

Write-Host "[PASS] Odoo 19.0 Phases 0-24 dev runtime is live at $loginUrl (HTTP 200)." -ForegroundColor Green

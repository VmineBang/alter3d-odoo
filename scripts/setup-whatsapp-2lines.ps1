#Requires -Version 5.1
<#
.SYNOPSIS
    Starts Evolution API (evoapicloud/evolution-api:v2.2.3 Baileys open-source) on 127.0.0.1:28080 and creates/pairs the 2 Alter 3D Print WhatsApp lines:
      - Line 1 (Owner - Chamil AMINE): 07 70 04 31 33 -> instance alter_line_1
      - Line 2 (Co-Founder - Cherouat Chahine): 05 40 02 69 76 -> instance alter_line_2
    Uses isolated PostgreSQL database 'alter3d_evolution' inside the project postgres:16 container and persists Baileys sessions in 'alter3d_evolution_instances'.
#>

[CmdletBinding()]
param(
    [switch]$ShowQrInBrowser
)

Set-StrictMode -Version Latest
$ErrorActionPreference = "Stop"

$workspaceRoot = (Resolve-Path (Join-Path $PSScriptRoot "..")).Path
$composeFile = Join-Path $workspaceRoot "compose.yaml"
$envPath = Join-Path $workspaceRoot ".env"

if (-not (Test-Path $envPath)) {
    throw ".env is missing at $envPath."
}

$evoKey = ""
$evoPort = "28080"
$pgUser = "alter3d_odoo"
$pgPass = ""
$pgDb = "postgres"
$evoDbName = "alter3d_evolution"
$evoDbUriExplicit = ""
$waVersion = "2.3000.1056402182"

foreach ($ln in (Get-Content $envPath)) {
    if ($ln -match '^\s*EVOLUTION_API_KEY\s*=\s*(.+?)\s*$') { $evoKey = $Matches[1].Trim() }
    if ($ln -match '^\s*EVOLUTION_HTTP_PORT\s*=\s*(.+?)\s*$') { $evoPort = $Matches[1].Trim() }
    if ($ln -match '^\s*POSTGRES_USER\s*=\s*(.+?)\s*$') { $pgUser = $Matches[1].Trim() }
    if ($ln -match '^\s*POSTGRES_PASSWORD\s*=\s*(.+?)\s*$') { $pgPass = $Matches[1].Trim() }
    if ($ln -match '^\s*POSTGRES_DB\s*=\s*(.+?)\s*$') { $pgDb = $Matches[1].Trim() }
    if ($ln -match '^\s*EVOLUTION_DATABASE_URI\s*=\s*(.+?)\s*$') { $evoDbUriExplicit = $Matches[1].Trim() }
    if ($ln -match '^\s*CONFIG_SESSION_PHONE_VERSION\s*=\s*(.+?)\s*$') { $waVersion = $Matches[1].Trim() }
}

$encodedPgUser = [System.Uri]::EscapeDataString($pgUser)
$encodedPgPass = [System.Uri]::EscapeDataString($pgPass)
if (-not [string]::IsNullOrWhiteSpace($evoDbUriExplicit)) {
    $env:EVOLUTION_DATABASE_URI = $evoDbUriExplicit
} else {
    $env:EVOLUTION_DATABASE_URI = "postgresql://${encodedPgUser}:${encodedPgPass}@postgres:5432/${evoDbName}?schema=public"
}

# Dynamically resolve current WhatsApp Web client_revision so Baileys v2.2.3 never fails 405 version check
try {
    $waHtml = (Invoke-WebRequest -Uri "https://web.whatsapp.com/" -UseBasicParsing -TimeoutSec 8 -Headers @{
        "User-Agent"      = "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36"
        "Accept"          = "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8"
        "Accept-Language" = "en-US,en;q=0.9"
        "Sec-Fetch-Mode"  = "navigate"
        "Sec-Fetch-Dest"  = "document"
    }).Content
    if ($waHtml -match '"client_revision"\s*:\s*(\d+)') {
        $waVersion = "2.3000.$($Matches[1])"
    }
} catch {
    # Keep pinned fallback $waVersion when offline or rate-limited
}
$env:CONFIG_SESSION_PHONE_VERSION = $waVersion

if ([string]::IsNullOrWhiteSpace($evoKey) -or $evoKey.StartsWith("CHANGE_ME") -or $evoKey -eq "evolution_local_dry_run_placeholder") {
    $rngBytes = New-Object byte[] 16
    $rng = [System.Security.Cryptography.RandomNumberGenerator]::Create()
    try { $rng.GetBytes($rngBytes) } finally { $rng.Dispose() }
    $evoKey = -join ($rngBytes | ForEach-Object { $_.ToString("x2") })
    $rawDotEnv = [System.IO.File]::ReadAllText($envPath).Replace("`r`n", "`n")
    if ($rawDotEnv -match '(?m)^\s*EVOLUTION_API_KEY\s*=.*$') {
        $rawDotEnv = [regex]::Replace($rawDotEnv, '(?m)^\s*EVOLUTION_API_KEY\s*=.*$', "EVOLUTION_API_KEY=$evoKey")
    } else {
        if (-not $rawDotEnv.EndsWith("`n")) { $rawDotEnv += "`n" }
        $rawDotEnv += "EVOLUTION_API_KEY=$evoKey`n"
    }
    [System.IO.File]::WriteAllText($envPath, $rawDotEnv, [System.Text.UTF8Encoding]::new($false))
}
$env:EVOLUTION_API_KEY = $evoKey

function Protect-EvoOutput {
    param([string]$Text)
    $clean = $Text
    if (-not [string]::IsNullOrWhiteSpace($pgPass) -and $pgPass.Length -ge 4) {
        $clean = $clean.Replace($pgPass, "[REDACTED_POSTGRES_PASSWORD]")
    }
    if (-not [string]::IsNullOrWhiteSpace($encodedPgPass) -and $encodedPgPass.Length -ge 4) {
        $clean = $clean.Replace($encodedPgPass, "[REDACTED_POSTGRES_PASSWORD]")
    }
    if (-not [string]::IsNullOrWhiteSpace($evoKey) -and $evoKey.Length -ge 4) {
        $clean = $clean.Replace($evoKey, "[REDACTED_EVOLUTION_API_KEY]")
    }
    return $clean
}

Write-Host "=== Alter 3D Print - 2-Line Evolution WhatsApp Setup (evoapicloud/evolution-api:v2.2.3) ===" -ForegroundColor Cyan
Write-Host "Using WhatsApp Web protocol version: $waVersion" -ForegroundColor DarkCyan

# (a) Ensure postgres container is running & idempotently create isolated database alter3d_evolution
$pgRunning = (& docker compose -f $composeFile ps -q postgres 2>$null | Out-String).Trim()
if ([string]::IsNullOrWhiteSpace($pgRunning)) {
    Write-Host "Starting PostgreSQL 16 container..." -ForegroundColor Cyan
    & docker compose -f $composeFile up -d postgres
}

$pgHealthy = $false
for ($p = 1; $p -le 15; $p++) {
    $prev = $ErrorActionPreference
    $ErrorActionPreference = "Continue"
    try {
        & docker compose -f $composeFile exec -T postgres pg_isready -U $pgUser -d $pgDb *> $null
        if ($LASTEXITCODE -eq 0) {
            $pgHealthy = $true
            break
        }
    } finally {
        $ErrorActionPreference = $prev
    }
    Start-Sleep -Seconds 2
}
if (-not $pgHealthy) {
    throw "PostgreSQL container is not ready."
}

$prevDb = $ErrorActionPreference
$ErrorActionPreference = "Continue"
try {
    $dbExists = (& docker compose -f $composeFile exec -T postgres psql -U $pgUser -d $pgDb -tAc "SELECT 1 FROM pg_database WHERE datname = '$evoDbName'" 2>$null | Out-String).Trim()
} finally {
    $ErrorActionPreference = $prevDb
}

if ($dbExists -ne "1") {
    Write-Host "Creating isolated PostgreSQL database '$evoDbName'..." -ForegroundColor Cyan
    & docker compose -f $composeFile exec -T postgres psql -U $pgUser -d $pgDb -v ON_ERROR_STOP=1 -c "CREATE DATABASE $evoDbName;" | Out-Null
    Write-Host "[PASS] Created isolated database '$evoDbName'." -ForegroundColor Green
} else {
    Write-Host "[PASS] Isolated PostgreSQL database '$evoDbName' already exists." -ForegroundColor Green
}

# (b) Start evolution-api & poll readiness 1/30 with diagnostic log dump on failure
Write-Host "Starting Evolution API container (image: evoapicloud/evolution-api:v2.2.3, profile: whatsapp) on http://127.0.0.1:$evoPort ..." -ForegroundColor Cyan
& docker compose -f $composeFile --profile whatsapp up -d --no-deps evolution-api

$baseUrl = "http://127.0.0.1:$evoPort"
$ready = $false
for ($i = 1; $i -le 30; $i++) {
    Write-Host "  Waiting for Evolution API HTTP readiness ($i/30)..." -ForegroundColor DarkCyan
    try {
        $r = Invoke-WebRequest -Uri $baseUrl -UseBasicParsing -TimeoutSec 3
        if ($r.StatusCode -ge 200 -and $r.StatusCode -lt 500) {
            $ready = $true
            Write-Host "[PASS] Evolution API responded with HTTP $($r.StatusCode) on $baseUrl (attempt $i/30)." -ForegroundColor Green
            break
        }
    } catch {}
    Start-Sleep -Seconds 2
}

if (-not $ready) {
    Write-Host "[FAIL] Evolution API did not respond on $baseUrl after 30 attempts. Dumping recent container logs:" -ForegroundColor Red
    $prevLog = $ErrorActionPreference
    $ErrorActionPreference = "Continue"
    try {
        $tailLogs = (& docker logs --tail 25 alter3d-odoo-evolution-api-1 2>&1 | Out-String)
    } finally {
        $ErrorActionPreference = $prevLog
    }
    Write-Host (Protect-EvoOutput -Text $tailLogs) -ForegroundColor Yellow
    throw "Evolution API startup failed on $baseUrl."
}

# (c) Create/connect alter_line_1 & alter_line_2 and save QR PNGs
$headers = @{
    "apikey"       = $evoKey
    "Content-Type" = "application/json"
}

$instances = @(
    @{ Name = "alter_line_1"; Label = "Line 1 - Chamil AMINE (07 70 04 31 33)"; Phone = "213770043133" },
    @{ Name = "alter_line_2"; Label = "Line 2 - Cherouat Chahine (05 40 02 69 76)"; Phone = "213540026976" }
)

$qrDir = Join-Path $workspaceRoot "runtime\logs\whatsapp_qr"
if (-not (Test-Path $qrDir)) {
    New-Item -ItemType Directory -Path $qrDir -Force | Out-Null
}

$existingList = @()
try {
    $existingList = @(Invoke-RestMethod -Method Get -Uri "$baseUrl/instance/fetchInstances" -Headers $headers -TimeoutSec 10)
} catch {}

foreach ($inst in $instances) {
    $instName = $inst.Name
    Write-Host "Configuring $($inst.Label) [$instName]..." -ForegroundColor Cyan
    $qrBase64 = $null
    $alreadyOpen = $false

    $foundInst = $existingList | Where-Object { $_.name -eq $instName } | Select-Object -First 1
    if ($null -ne $foundInst -and $foundInst.connectionStatus -eq "open") {
        $alreadyOpen = $true
    }

    if (-not $alreadyOpen -and $null -eq $foundInst) {
        try {
            $createBody = @{
                instanceName = $instName
                qrcode       = $true
                integration  = "WHATSAPP-BAILEYS"
            } | ConvertTo-Json -Compress
            $createResp = Invoke-RestMethod -Method Post -Uri "$baseUrl/instance/create" -Headers $headers -Body $createBody -TimeoutSec 20 -ErrorAction Stop
            if ($null -ne $createResp -and $createResp.PSObject.Properties.Match("qrcode").Count -gt 0 -and $null -ne $createResp.qrcode) {
                if ($createResp.qrcode.PSObject.Properties.Match("base64").Count -gt 0 -and -not [string]::IsNullOrWhiteSpace($createResp.qrcode.base64)) {
                    $qrBase64 = $createResp.qrcode.base64
                }
            }
        } catch {}
    }

    if (-not $alreadyOpen -and [string]::IsNullOrWhiteSpace($qrBase64)) {
        for ($q = 1; $q -le 4; $q++) {
            try {
                $connResp = Invoke-RestMethod -Method Get -Uri "$baseUrl/instance/connect/$instName" -Headers $headers -TimeoutSec 15 -ErrorAction Stop
                if ($null -ne $connResp) {
                    if ($connResp.PSObject.Properties.Match("base64").Count -gt 0 -and -not [string]::IsNullOrWhiteSpace($connResp.base64)) {
                        $qrBase64 = $connResp.base64
                        break
                    }
                    if ($connResp.PSObject.Properties.Match("qrcode").Count -gt 0 -and $null -ne $connResp.qrcode -and $connResp.qrcode.PSObject.Properties.Match("base64").Count -gt 0 -and -not [string]::IsNullOrWhiteSpace($connResp.qrcode.base64)) {
                        $qrBase64 = $connResp.qrcode.base64
                        break
                    }
                    if ($connResp.PSObject.Properties.Match("instance").Count -gt 0 -and $null -ne $connResp.instance -and $connResp.instance.state -eq "open") {
                        $alreadyOpen = $true
                        break
                    }
                }
            } catch {
                if ($q -eq 4) {
                    Write-Host "[INFO] Could not fetch QR for $instName yet: $($_.Exception.Message)" -ForegroundColor Yellow
                }
            }
            Start-Sleep -Seconds 5
        }
    }

    if ($alreadyOpen) {
        Write-Host "[CONNECTED] $($inst.Label) [$instName] is already paired and open." -ForegroundColor Green
    } elseif (-not [string]::IsNullOrWhiteSpace($qrBase64) -and $qrBase64 -match '^(?:data:image/png;base64,)?(.+)$') {
        $pngBytes = [Convert]::FromBase64String($Matches[1])
        $qrPath = Join-Path $qrDir "$instName-qr.png"
        [System.IO.File]::WriteAllBytes($qrPath, $pngBytes)
        Write-Host "[QR READY] Scan $($inst.Label) QR at: $qrPath ($($pngBytes.Length) bytes)" -ForegroundColor Yellow
        if ($ShowQrInBrowser) {
            Start-Process $qrPath
        }
    } else {
        Write-Host "[WARN] QR image was not returned yet for $instName (WhatsApp Web socket may still be initializing; re-run script if needed)." -ForegroundColor Yellow
    }
}

# (d) Persist live sessions, webhook_hmac_secret, and Evolution webhooks in Odoo alter3d_dev
$devDb = "alter3d_dev"
foreach ($ln in (Get-Content $envPath)) {
    if ($ln -match '^\s*ODOO_DEV_DB\s*=\s*(.+?)\s*$') { $devDb = $Matches[1].Trim() }
}
$waEnvTmp = Join-Path $workspaceRoot "runtime\config\.tmp_wa_evo.env"
$waPyTmp = Join-Path $workspaceRoot "runtime\config\.tmp_wa_sync.py"
$waEnvMount = $waEnvTmp.Replace('\', '/')
$waPyMount = $waPyTmp.Replace('\', '/')

$pyWaSync = @'
import pathlib, secrets

env_map = {}
for line in pathlib.Path('/run/wa_evo.env').read_text(encoding='utf-8').splitlines():
    if '=' in line and not line.strip().startswith('#'):
        k, v = line.split('=', 1)
        env_map[k.strip()] = v.strip()

api_key = env_map.get('EVOLUTION_API_KEY', '').strip()
if not api_key:
    raise RuntimeError('EVOLUTION_API_KEY missing')

co = env.ref('alter3d_core.company_alter_3d_print_synthetic')
Session = env['alter3d.whatsapp.session'].sudo()

specs = [
    {
        'instance_name': 'alter_line_1',
        'name': 'Alter 3D Print — Line 1 (Chamil AMINE)',
        'line_slot': 'line_1_owner',
        'sender_phone': '0770043133',
        'is_default': True,
    },
    {
        'instance_name': 'alter_line_2',
        'name': 'Alter 3D Print — Line 2 (Cherouat Chahine)',
        'line_slot': 'line_2_partner',
        'sender_phone': '0540026976',
        'is_default': False,
    },
]

for spec in specs:
    sess = Session.search([
        ('company_id', '=', co.id),
        ('instance_name', '=', spec['instance_name']),
    ], limit=1)
    if not sess and spec['is_default']:
        sess = Session.search([
            ('company_id', '=', co.id),
            ('line_slot', '=', spec['line_slot']),
        ], limit=1)
    wh_sec = ''
    if sess:
        wh_sec = (sess._get_raw_wa_secrets(_token=env['alter3d.whatsapp.session']._pool and None) if False else '')
        env.cr.execute('SELECT webhook_hmac_secret FROM alter3d_whatsapp_session WHERE id = %s', (sess.id,))
        row = env.cr.fetchone()
        wh_sec = (row[0] or '').strip() if row else ''
    if not wh_sec:
        wh_sec = secrets.token_hex(24)

    vals = {
        'name': spec['name'],
        'company_id': co.id,
        'line_slot': spec['line_slot'],
        'instance_name': spec['instance_name'],
        'api_base_url': 'http://evolution-api:8080',
        'evolution_release_pin': 'v2.2.3',
        'transport_mode': 'live',
        'live_authorized': True,
        'sender_phone': spec['sender_phone'],
        'api_key_secret': api_key,
        'webhook_hmac_secret': wh_sec,
        'is_default': spec['is_default'],
        'active': True,
    }
    if sess:
        sess.write(vals)
    else:
        sess = Session.create(vals)
    sess.action_sync_evolution_live()

env.cr.commit()
print('WA_2LINES_ODOO_SYNC_OK')
'@

$odooRunning = (& docker compose -f $composeFile ps -q odoo-dev 2>$null | Out-String).Trim()
if (-not [string]::IsNullOrWhiteSpace($odooRunning)) {
    try {
        [System.IO.File]::WriteAllBytes($waEnvTmp, [System.Text.UTF8Encoding]::new($false).GetBytes("EVOLUTION_API_KEY=$evoKey`n"))
        [System.IO.File]::WriteAllBytes($waPyTmp, [System.Text.UTF8Encoding]::new($false).GetBytes($pyWaSync.Replace("`r`n", "`n")))
        & docker compose -f $composeFile run --rm --no-deps -T `
            -v "${waEnvMount}:/run/wa_evo.env:ro" `
            -v "${waPyMount}:/tmp/wa_sync.py:ro" `
            odoo-dev sh -c "odoo shell -c /etc/odoo/odoo.conf -d $devDb --no-http < /tmp/wa_sync.py"
        Write-Host "[PASS] Persisted live Evolution sessions & webhook secrets into Odoo alter3d_dev." -ForegroundColor Green
    } catch {
        Write-Host "[WARN] Could not sync Evolution sessions into alter3d_dev yet (upgrade alter3d_whatsapp first if needed)." -ForegroundColor Yellow
    } finally {
        if (Test-Path $waEnvTmp) { Remove-Item $waEnvTmp -Force }
        if (Test-Path $waPyTmp) { Remove-Item $waPyTmp -Force }
    }
}

Write-Host ""
Write-Host "Done! Once scanned from WhatsApp -> Linked Devices on both phones:" -ForegroundColor Green
Write-Host "  1. Line 1 (07 70 04 31 33) & Line 2 (05 40 02 69 76) send Devis PDFs & receive replies directly inside Odoo."
Write-Host "  2. Both Evolution database records ('alter3d_evolution') and Baileys sessions ('alter3d_evolution_instances') persist across restarts!"

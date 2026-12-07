#Requires -Version 5.1
<#
.SYNOPSIS
    Fetches a Bambu Lab Cloud token (Cloud Mode ON — LAN-only mode stays OFF) for 3DP1S 01 & A1,
    saves it strictly to gitignored secrets/bambu_cloud.env, and links alter3d.bambu.credential on alter3d_dev.
#>

[CmdletBinding()]
param(
    [string]$Email = ""
)

Set-StrictMode -Version Latest
$ErrorActionPreference = "Stop"

$workspaceRoot = (Resolve-Path (Join-Path $PSScriptRoot "..")).Path
$secretsDir = Join-Path $workspaceRoot "secrets"
$composeFile = Join-Path $workspaceRoot "compose.yaml"
$envFile = Join-Path $workspaceRoot ".env"
if (-not (Test-Path $secretsDir)) {
    New-Item -ItemType Directory -Path $secretsDir -Force | Out-Null
}

Write-Host "=== Alter 3D Print — Bambu Lab Cloud Token Connector (Cloud Mode ON, LAN-Only OFF) ===" -ForegroundColor Cyan
Write-Host "Target Printers: 3DP1S 01 (P1S + AMS) & A1 (A1 + AMS Lite)" -ForegroundColor Gray
Write-Host ""

if ([string]::IsNullOrWhiteSpace($Email)) {
    $Email = (Read-Host "Enter your Bambu Lab account email").Trim()
}
if ([string]::IsNullOrWhiteSpace($Email)) {
    throw "Bambu Lab email is required."
}

$secPass = Read-Host "Enter your Bambu Lab password (input hidden, never saved to disk)" -AsSecureString
$bstr = [Runtime.InteropServices.Marshal]::SecureStringToBSTR($secPass)
try {
    $plainPass = [Runtime.InteropServices.Marshal]::PtrToStringAuto($bstr)
} finally {
    [Runtime.InteropServices.Marshal]::ZeroFreeBSTR($bstr)
}

$loginUri = "https://api.bambulab.com/v1/user-service/user/login"
$headers = @{
    "Content-Type" = "application/json"
    "User-Agent"   = "bambu_network_agent/01.09.05.01"
}
$loginBody = @{
    account  = $Email
    password = $plainPass
    apiError = @{ code = "" }
} | ConvertTo-Json -Compress
$plainPass = $null

Write-Host "Requesting Bambu Cloud authentication..." -ForegroundColor Cyan
$resp = Invoke-RestMethod -Method Post -Uri $loginUri -Headers $headers -Body $loginBody

$accessToken = ""
if ($null -ne $resp.accessToken -and -not [string]::IsNullOrWhiteSpace($resp.accessToken)) {
    $accessToken = $resp.accessToken
} elseif ($resp.loginType -eq "verifyCode" -or [string]::IsNullOrWhiteSpace($accessToken)) {
    Write-Host "Bambu Lab sent a 6-digit verification code to $Email." -ForegroundColor Yellow
    $code = (Read-Host "Enter the 6-digit email verification code").Trim()
    $codeBody = @{
        account = $Email
        code    = $code
    } | ConvertTo-Json -Compress
    $resp2 = Invoke-RestMethod -Method Post -Uri $loginUri -Headers $headers -Body $codeBody
    if ($null -eq $resp2.accessToken -or [string]::IsNullOrWhiteSpace($resp2.accessToken)) {
        throw "Bambu Cloud did not return an accessToken. Response loginType: $($resp2.loginType)"
    }
    $accessToken = $resp2.accessToken
}

$bindUri = "https://api.bambulab.com/v1/iot-service/api/user/bind"
$authHeaders = @{
    "Authorization" = "Bearer $accessToken"
    "User-Agent"    = "bambu_network_agent/01.09.05.01"
}
$bindResp = Invoke-RestMethod -Method Get -Uri $bindUri -Headers $authHeaders
$devices = @()
if ($null -ne $bindResp.devices) {
    $devices = @($bindResp.devices)
}

$bambuEnvPath = Join-Path $secretsDir "bambu_cloud.env"
$devicesJsonPath = Join-Path $secretsDir ".tmp_bambu_devices.json"
$envLines = @(
    "# Gitignored Bambu Lab Cloud Credentials (LAN-Only Mode OFF — Bambu Studio & Handy remain 100% active)",
    "BAMBU_CLOUD_ACCOUNT=$Email",
    "BAMBU_CLOUD_ACCESS_TOKEN=$accessToken"
)
for ($idx = 0; $idx -lt $devices.Count; $idx++) {
    $d = $devices[$idx]
    $n = $idx + 1
    $envLines += "BAMBU_DEVICE_${n}_NAME=$($d.name)"
    $envLines += "BAMBU_DEVICE_${n}_SERIAL=$($d.dev_id)"
    $envLines += "BAMBU_DEVICE_${n}_MODEL=$($d.dev_product_name)"
}
[System.IO.File]::WriteAllText($bambuEnvPath, (($envLines -join "`n") + "`n"), [System.Text.UTF8Encoding]::new($false))
$accessToken = $null
Write-Host "[PASS] Saved Bambu Cloud token strictly to gitignored secrets/bambu_cloud.env ($($devices.Count) cloud printer(s) detected)." -ForegroundColor Green

# Sync cloud credential into Odoo alter3d_dev by mounting gitignored secrets/bambu_cloud.env (zero CLI process leak)
if (Test-Path $envFile) {
    $devDb = "alter3d_dev"
    foreach ($ln in (Get-Content $envFile)) {
        if ($ln -match '^\s*ODOO_DEV_DB\s*=\s*(.+?)\s*$') { $devDb = $Matches[1].Trim() }
    }
    $pySync = @'
import json, pathlib
env_map = {}
for line in pathlib.Path('/run/bambu_cloud.env').read_text(encoding='utf-8').splitlines():
    if '=' in line and not line.strip().startswith('#'):
        k, v = line.split('=', 1)
        env_map[k.strip()] = v.strip()
token = env_map['BAMBU_CLOUD_ACCESS_TOKEN']
devices = json.loads(pathlib.Path('/run/bambu_devices.json').read_text(encoding='utf-8'))

co = env.ref('alter3d_core.company_alter_3d_print_synthetic')
Cred = env['alter3d.bambu.credential'].sudo()
Prn = env['alter3d.printer'].sudo()
Adapter = env['alter3d.bambu.adapter']
printers = Prn.search([('company_id', '=', co.id), ('ownership_type', '=', 'owned_fleet')], order='id asc')
for prn in printers:
    dev = Adapter._match_bambu_cloud_device(prn, devices) or {}
    serial = str(dev.get('dev_id') or prn.bambu_device_serial or prn.serial_number_display or f'CLOUD-{prn.id}').strip()
    dev_name = str(dev.get('name') or '').strip()
    prn_vals = {}
    if dev_name:
        prn_vals['name'] = dev_name
    if 'bambu_device_serial' in Prn._fields:
        prn_vals['bambu_device_serial'] = serial
    if 'serial_number_display' in Prn._fields:
        prn_vals['serial_number_display'] = serial
    if 'bambu_connection_mode' in Prn._fields:
        prn_vals['bambu_connection_mode'] = 'bambu_cloud_handy'
    if 'bambu_live_io_enabled' in Prn._fields:
        prn_vals['bambu_live_io_enabled'] = True
    if 'access_mode' in Prn._fields:
        prn_vals['access_mode'] = 'bambu_studio_monitor'
    if prn_vals:
        prn.write(prn_vals)

    cred = Cred.search([
        ('company_id', '=', co.id),
        ('printer_id', '=', prn.id),
        ('credential_kind', '=', 'cloud_monitor_token'),
    ], limit=1)
    if cred:
        cred.write({'secret_input': token})
    else:
        Cred.create({
            'name': f'{prn.name} — Bambu Cloud Token',
            'company_id': co.id,
            'printer_id': prn.id,
            'credential_kind': 'cloud_monitor_token',
            'secret_input': token,
        })
env.cr.commit()
print('BAMBU_CLOUD_LINKED_OK')
'@
    $devJson = ConvertTo-Json -InputObject @($devices) -Compress
    $tmpPy = Join-Path $workspaceRoot "runtime\config\.tmp_bambu_sync.py"
    $tmpMount = $tmpPy.Replace('\', '/')
    $envMount = $bambuEnvPath.Replace('\', '/')
    $devMount = $devicesJsonPath.Replace('\', '/')
    try {
        [System.IO.File]::WriteAllBytes($devicesJsonPath, [System.Text.UTF8Encoding]::new($false).GetBytes($devJson))
        [System.IO.File]::WriteAllBytes($tmpPy, [System.Text.UTF8Encoding]::new($false).GetBytes($pySync))
        & docker compose -f $composeFile run --rm --no-deps -T `
            -v "${tmpMount}:/tmp/bambu_sync.py:ro" `
            -v "${envMount}:/run/bambu_cloud.env:ro" `
            -v "${devMount}:/run/bambu_devices.json:ro" `
            odoo-dev sh -c "odoo shell -c /etc/odoo/odoo.conf -d $devDb --no-http < /tmp/bambu_sync.py"
    } finally {
        if (Test-Path $tmpPy) { Remove-Item $tmpPy -Force }
        if (Test-Path $devicesJsonPath) { Remove-Item $devicesJsonPath -Force }
    }
    Write-Host "[PASS] Linked Bambu Cloud token to Alter 3D Print printers in Odoo (bambu_cloud_handy — LAN-only stays OFF)." -ForegroundColor Green
}

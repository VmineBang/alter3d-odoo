#Requires -Version 5.1
<#
.SYNOPSIS
    Guides & wires Alter 3D Print social accounts (Instagram, Facebook Page, Messenger, Telegram Bot, TikTok)
    from gitignored secrets/social_accounts.env (:ro mount) into alter3d.social.account in Odoo.
.DESCRIPTION
    Never commits secrets and never prints secret token values to stdout.
    Creates a safe template at secrets/social_accounts.env if missing, optionally prompts interactively
    with masked input (-AsSecureString), and syncs non-placeholder credentials into alter3d_dev.
#>

[CmdletBinding()]
param(
    [switch]$InitTemplateOnly,
    [switch]$NonInteractive,
    [switch]$AuthorizeLive,
    [switch]$SkipOdooSync
)

Set-StrictMode -Version Latest
$ErrorActionPreference = "Stop"

$workspaceRoot = (Resolve-Path (Join-Path $PSScriptRoot "..")).Path
$secretsDir = Join-Path $workspaceRoot "secrets"
$socialEnvPath = Join-Path $secretsDir "social_accounts.env"
$composeFile = Join-Path $workspaceRoot "compose.yaml"
$dotEnvPath = Join-Path $workspaceRoot ".env"

if (-not (Test-Path $secretsDir)) {
    New-Item -ItemType Directory -Path $secretsDir -Force | Out-Null
}

function Write-SetupGuide {
    Write-Host "=== Alter 3D Print — Social Media Accounts Connector (RC-4 Safe) ===" -ForegroundColor Cyan
    Write-Host "Supported Channels: Instagram Business + Facebook Page + Messenger (Meta Graph), Telegram Bot, TikTok" -ForegroundColor Gray
    Write-Host ""
    Write-Host "Quick Setup Guide:" -ForegroundColor Yellow
    Write-Host "  1. Meta (FB + IG + Messenger): developers.facebook.com -> App -> Graph API Explorer / System User"
    Write-Host "     Scopes: pages_show_list, pages_read_engagement, instagram_basic, instagram_manage_comments, instagram_content_publish, pages_messaging"
    Write-Host "  2. Telegram Bot: open @BotFather -> /newbot -> copy Bot Token + @bot_username + Channel/Chat ID"
    Write-Host "  3. TikTok Business: developers.tiktok.com -> OAuth Access Token (user.info.basic, video.list, video.publish)"
    Write-Host ""
}

function Test-IsPlaceholder {
    param([string]$Value)
    if ([string]::IsNullOrWhiteSpace($Value)) {
        return $true
    }
    $trimmed = $Value.Trim()
    return ($trimmed.StartsWith("CHANGE_ME") -or $trimmed.StartsWith("PASTE_"))
}

function Read-SecretMasked {
    param([string]$PromptText)
    $sec = Read-Host $PromptText -AsSecureString
    $bstr = [Runtime.InteropServices.Marshal]::SecureStringToBSTR($sec)
    try {
        return ([Runtime.InteropServices.Marshal]::PtrToStringAuto($bstr) | ForEach-Object { $_.Trim() })
    } finally {
        [Runtime.InteropServices.Marshal]::ZeroFreeBSTR($bstr)
    }
}

$defaultTemplateLines = @(
    "# Gitignored Alter 3D Print Social Credentials (NEVER commit this file)",
    "# Replace CHANGE_ME_* values and re-run scripts/connect-social-accounts.ps1",
    "",
    "# --- Meta Graph API (Facebook Page, Instagram Business, Messenger) ---",
    "META_APP_ID=CHANGE_ME_META_APP_ID",
    "META_WEBHOOK_VERIFY_SECRET=CHANGE_ME_META_WEBHOOK_SECRET",
    "",
    "FACEBOOK_PAGE_ID=CHANGE_ME_FB_PAGE_ID",
    "FACEBOOK_HANDLE=Alter 3D Print Algérie",
    "FACEBOOK_ACCESS_TOKEN=CHANGE_ME_FB_PAGE_ACCESS_TOKEN",
    "",
    "INSTAGRAM_IG_ID=CHANGE_ME_IG_BUSINESS_ID",
    "INSTAGRAM_HANDLE=@alter3dprint",
    "INSTAGRAM_ACCESS_TOKEN=CHANGE_ME_IG_ACCESS_TOKEN",
    "",
    "MESSENGER_PAGE_ID=CHANGE_ME_MESSENGER_PAGE_ID",
    "MESSENGER_HANDLE=@alter3dprint",
    "MESSENGER_ACCESS_TOKEN=CHANGE_ME_MESSENGER_ACCESS_TOKEN",
    "",
    "# --- Telegram Bot (@BotFather) ---",
    "TELEGRAM_BOT_USERNAME=@alter3dprint_bot",
    "TELEGRAM_CHAT_ID=@alter3dprint",
    "TELEGRAM_BOT_TOKEN=CHANGE_ME_TELEGRAM_BOT_TOKEN",
    "",
    "# --- TikTok Business ---",
    "TIKTOK_HANDLE=@alter3dprint",
    "TIKTOK_PROFILE_URL=https://tiktok.com/@alter3dprint",
    "TIKTOK_ACCESS_TOKEN=CHANGE_ME_TIKTOK_ACCESS_TOKEN",
    "TIKTOK_WEBHOOK_SECRET=CHANGE_ME_TIKTOK_WEBHOOK_SECRET"
)

Write-SetupGuide

if (-not (Test-Path $socialEnvPath)) {
    [System.IO.File]::WriteAllText(
        $socialEnvPath,
        (($defaultTemplateLines -join "`n") + "`n"),
        [System.Text.UTF8Encoding]::new($false)
    )
    Write-Host "[CREATED] Template written to gitignored secrets/social_accounts.env." -ForegroundColor Yellow
    if ($InitTemplateOnly) {
        Write-Host "Edit secrets/social_accounts.env and run scripts/connect-social-accounts.ps1 again." -ForegroundColor Cyan
        exit 0
    }
} elseif ($InitTemplateOnly) {
    Write-Host "[INFO] secrets/social_accounts.env already exists (template left untouched)." -ForegroundColor Green
    exit 0
}

# Parse existing secrets/social_accounts.env into ordered key-value map
$envKv = [ordered]@{}
foreach ($line in (Get-Content $socialEnvPath)) {
    if ($line -match '^\s*(#|$)') { continue }
    if ($line -match '^\s*([A-Za-z_][A-Za-z0-9_]*)\s*=\s*(.*)\s*$') {
        $envKv[$Matches[1]] = $Matches[2].Trim()
    }
}

if (-not $NonInteractive) {
    $ans = (Read-Host "Update credentials interactively now? [y/N] (press Enter to sync existing secrets/social_accounts.env)").Trim().ToLowerInvariant()
    if ($ans -eq "y" -or $ans -eq "yes") {
        $metaApp = (Read-Host "Meta App ID (Enter to keep current)").Trim()
        if ($metaApp) { $envKv["META_APP_ID"] = $metaApp }

        $fbPage = (Read-Host "Facebook Page ID (Enter to keep current)").Trim()
        if ($fbPage) { $envKv["FACEBOOK_PAGE_ID"] = $fbPage }
        $fbTok = Read-SecretMasked "Facebook Page Access Token (hidden, Enter to keep current)"
        if ($fbTok) { $envKv["FACEBOOK_ACCESS_TOKEN"] = $fbTok }

        $igId = (Read-Host "Instagram Business ID (Enter to keep current)").Trim()
        if ($igId) { $envKv["INSTAGRAM_IG_ID"] = $igId }
        $igTok = Read-SecretMasked "Instagram Graph Access Token (hidden, Enter to keep current)"
        if ($igTok) { $envKv["INSTAGRAM_ACCESS_TOKEN"] = $igTok }

        $msgId = (Read-Host "Messenger Page ID (Enter to keep current)").Trim()
        if ($msgId) { $envKv["MESSENGER_PAGE_ID"] = $msgId }
        $msgTok = Read-SecretMasked "Messenger Access Token (hidden, Enter to keep current)"
        if ($msgTok) { $envKv["MESSENGER_ACCESS_TOKEN"] = $msgTok }

        $tgBot = (Read-Host "Telegram Bot Username e.g. @alter3dprint_bot (Enter to keep current)").Trim()
        if ($tgBot) { $envKv["TELEGRAM_BOT_USERNAME"] = $tgBot }
        $tgChat = (Read-Host "Telegram Chat/Channel ID e.g. @alter3dprint (Enter to keep current)").Trim()
        if ($tgChat) { $envKv["TELEGRAM_CHAT_ID"] = $tgChat }
        $tgTok = Read-SecretMasked "Telegram Bot Token (hidden, Enter to keep current)"
        if ($tgTok) { $envKv["TELEGRAM_BOT_TOKEN"] = $tgTok }

        $ttHandle = (Read-Host "TikTok Handle e.g. @alter3dprint (Enter to keep current)").Trim()
        if ($ttHandle) { $envKv["TIKTOK_HANDLE"] = $ttHandle }
        $ttTok = Read-SecretMasked "TikTok OAuth Access Token (hidden, Enter to keep current)"
        if ($ttTok) { $envKv["TIKTOK_ACCESS_TOKEN"] = $ttTok }

        $outLines = @("# Gitignored Alter 3D Print Social Credentials (NEVER commit this file)")
        foreach ($k in $envKv.Keys) {
            $outLines += "$k=$($envKv[$k])"
        }
        [System.IO.File]::WriteAllText(
            $socialEnvPath,
            (($outLines -join "`n") + "`n"),
            [System.Text.UTF8Encoding]::new($false)
        )
        Write-Host "[SAVED] Updated gitignored secrets/social_accounts.env (secret values redacted)." -ForegroundColor Green
    }
}

# Report local readiness without leaking secret values
$configuredCount = 0
foreach ($secretKey in @("FACEBOOK_ACCESS_TOKEN", "INSTAGRAM_ACCESS_TOKEN", "MESSENGER_ACCESS_TOKEN", "TELEGRAM_BOT_TOKEN", "TIKTOK_ACCESS_TOKEN")) {
    $val = if ($envKv.Contains($secretKey)) { $envKv[$secretKey] } else { "" }
    if (Test-IsPlaceholder $val) {
        Write-Host "  [PENDING] $secretKey -> placeholder / not yet set" -ForegroundColor Yellow
    } else {
        $configuredCount++
        Write-Host "  [READY]   $secretKey -> [CONFIGURED]" -ForegroundColor Green
    }
}

if ($SkipOdooSync) {
    Write-Host "[SKIPPED] Odoo sync bypassed (-SkipOdooSync)." -ForegroundColor Cyan
    exit 0
}

if (-not (Test-Path $dotEnvPath)) {
    Write-Host "[WARN] .env missing; skipping Odoo container sync. Secrets remain safely in secrets/social_accounts.env." -ForegroundColor Yellow
    exit 0
}

$devDb = "alter3d_dev"
foreach ($ln in (Get-Content $dotEnvPath)) {
    if ($ln -match '^\s*ODOO_DEV_DB\s*=\s*(.+?)\s*$') { $devDb = $Matches[1].Trim() }
}

$pySocialSync = @'
import os, pathlib

def is_placeholder(val):
    v = (val or '').strip()
    return (not v) or v.startswith('CHANGE_ME') or v.startswith('PASTE_')

env_map = {}
for line in pathlib.Path('/run/social_accounts.env').read_text(encoding='utf-8').splitlines():
    if '=' in line and not line.strip().startswith('#'):
        k, v = line.split('=', 1)
        env_map[k.strip()] = v.strip()

authorize_live = os.environ.get('ALTER3D_SOCIAL_AUTHORIZE_LIVE', '0') == '1'
co = env.ref('alter3d_core.company_alter_3d_print_synthetic')
Account = env['alter3d.social.account'].sudo()

def upsert_account(platform, defaults, candidate_vals):
    acc = Account.search([('company_id', '=', co.id), ('platform', '=', platform)], limit=1)
    clean_vals = {k: v for k, v in candidate_vals.items() if not is_placeholder(v)}
    if not clean_vals:
        print(f'SOCIAL_SKIP {platform} (placeholder_only)')
        return
    if not acc:
        base_vals = dict(defaults)
        base_vals.update(clean_vals)
        base_vals['company_id'] = co.id
        base_vals['platform'] = platform
        acc = Account.create(base_vals)
    else:
        acc.write(clean_vals)
    if authorize_live:
        creds = acc._get_raw_credentials(_token=None) if False else None
        has_tok = acc.has_live_credentials
        if has_tok:
            acc.write({'live_authorized': True, 'transport_mode': 'live'})
    acc.action_check_connection()
    print(f'SOCIAL_WIRED {platform} handle={acc.handle} state={acc.connection_state} mode={acc.transport_mode}')

meta_app = env_map.get('META_APP_ID', '')
meta_wh = env_map.get('META_WEBHOOK_VERIFY_SECRET', '')

upsert_account(
    'facebook',
    {'name': 'Facebook Alter 3D Print Algérie', 'handle': 'Alter 3D Print Algérie', 'profile_url': 'https://facebook.com/alter3dprint', 'sequence': 10},
    {
        'handle': env_map.get('FACEBOOK_HANDLE', ''),
        'meta_app_id': meta_app,
        'meta_page_or_ig_id': env_map.get('FACEBOOK_PAGE_ID', ''),
        'access_token_secret': env_map.get('FACEBOOK_ACCESS_TOKEN', ''),
        'webhook_verify_secret': meta_wh,
    },
)

upsert_account(
    'instagram',
    {'name': 'Instagram @alter3dprint', 'handle': '@alter3dprint', 'profile_url': 'https://instagram.com/alter3dprint', 'sequence': 20},
    {
        'handle': env_map.get('INSTAGRAM_HANDLE', ''),
        'meta_app_id': meta_app,
        'meta_page_or_ig_id': env_map.get('INSTAGRAM_IG_ID', ''),
        'access_token_secret': env_map.get('INSTAGRAM_ACCESS_TOKEN', ''),
        'webhook_verify_secret': meta_wh,
    },
)

upsert_account(
    'messenger',
    {'name': 'Messenger Alter 3D Print', 'handle': '@alter3dprint', 'profile_url': 'https://m.me/alter3dprint', 'sequence': 30},
    {
        'handle': env_map.get('MESSENGER_HANDLE', ''),
        'meta_app_id': meta_app,
        'meta_page_or_ig_id': env_map.get('MESSENGER_PAGE_ID', ''),
        'access_token_secret': env_map.get('MESSENGER_ACCESS_TOKEN', ''),
        'webhook_verify_secret': meta_wh,
    },
)

upsert_account(
    'telegram',
    {'name': 'Telegram @alter3dprint_bot', 'handle': '@alter3dprint_bot', 'profile_url': 'https://t.me/alter3dprint', 'sequence': 40},
    {
        'handle': env_map.get('TELEGRAM_BOT_USERNAME', ''),
        'telegram_bot_username': env_map.get('TELEGRAM_BOT_USERNAME', ''),
        'telegram_chat_id': env_map.get('TELEGRAM_CHAT_ID', ''),
        'telegram_bot_token_secret': env_map.get('TELEGRAM_BOT_TOKEN', ''),
    },
)

upsert_account(
    'tiktok',
    {'name': 'TikTok @alter3dprint', 'handle': '@alter3dprint', 'profile_url': 'https://tiktok.com/@alter3dprint', 'sequence': 50},
    {
        'handle': env_map.get('TIKTOK_HANDLE', ''),
        'profile_url': env_map.get('TIKTOK_PROFILE_URL', ''),
        'access_token_secret': env_map.get('TIKTOK_ACCESS_TOKEN', ''),
        'webhook_verify_secret': env_map.get('TIKTOK_WEBHOOK_SECRET', ''),
    },
)

env.cr.commit()
print('SOCIAL_ACCOUNTS_SYNC_OK')
'@

$tmpPy = Join-Path $workspaceRoot "runtime\config\.tmp_social_sync.py"
$tmpDir = Split-Path $tmpPy -Parent
if (-not (Test-Path $tmpDir)) {
    New-Item -ItemType Directory -Path $tmpDir -Force | Out-Null
}
$tmpMount = $tmpPy.Replace('\', '/')
$socialMount = $socialEnvPath.Replace('\', '/')
$authLiveFlag = if ($AuthorizeLive) { "1" } else { "0" }

try {
    [System.IO.File]::WriteAllBytes($tmpPy, [System.Text.UTF8Encoding]::new($false).GetBytes($pySocialSync.Replace("`r`n", "`n")))
    & docker compose -f $composeFile run --rm --no-deps -T `
        -e "ALTER3D_SOCIAL_AUTHORIZE_LIVE=$authLiveFlag" `
        -v "${tmpMount}:/tmp/social_sync.py:ro" `
        -v "${socialMount}:/run/social_accounts.env:ro" `
        odoo-dev sh -c "odoo shell -c /etc/odoo/odoo.conf -d $devDb --no-http < /tmp/social_sync.py"
    Write-Host "[PASS] Wired secrets/social_accounts.env (:ro) into alter3d.social.account ($configuredCount channel token(s) configured)." -ForegroundColor Green
} finally {
    if (Test-Path $tmpPy) { Remove-Item $tmpPy -Force }
}

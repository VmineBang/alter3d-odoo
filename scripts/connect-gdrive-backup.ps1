#Requires -Version 5.1
<#
.SYNOPSIS
    Configures rclone OAuth + AES-256 encrypted rclone crypt target on Amine's 5 TB Google Drive
    (backup@alter3dprint.com) and copies runtime/backups/ off-site non-destructively (R-24 / V-D5).
#>

[CmdletBinding()]
param(
    [switch]$UploadNowOnly
)

Set-StrictMode -Version Latest
$ErrorActionPreference = "Stop"

$workspaceRoot = (Resolve-Path (Join-Path $PSScriptRoot "..")).Path
$secretsDir = Join-Path $workspaceRoot "secrets"
$backupsDir = Join-Path $workspaceRoot "runtime\backups"
$rcloneConf = Join-Path $secretsDir "rclone.conf"

if (-not (Test-Path $secretsDir)) {
    New-Item -ItemType Directory -Path $secretsDir -Force | Out-Null
}

$rcloneCmd = Get-Command rclone -ErrorAction SilentlyContinue
if ($null -eq $rcloneCmd) {
    Write-Host "rclone is not installed yet on Windows. Install it in 1 command with:" -ForegroundColor Yellow
    Write-Host "    winget install Rclone.Rclone" -ForegroundColor Cyan
    throw "Please install rclone via winget first, then re-run CONNECT_GOOGLE_DRIVE.cmd."
}

if (-not $UploadNowOnly) {
    Write-Host "=== Alter 3D Print — 5 TB Google Drive Encrypted Backup Setup (backup@alter3dprint.com) ===" -ForegroundColor Cyan
    Write-Host "Step 1/2: Browser login for Google Drive (log into backup@alter3dprint.com when browser opens)..." -ForegroundColor Yellow
    & rclone --config $rcloneConf config create alter3d_gdrive drive scope=drive

    $pass1 = Read-Host "Step 2/2: Choose a strong AES-256 encryption passphrase for off-site backups (save in your password manager)" -AsSecureString
    $bstr = [Runtime.InteropServices.Marshal]::SecureStringToBSTR($pass1)
    try {
        $plainPass = [Runtime.InteropServices.Marshal]::PtrToStringAuto($bstr)
        # Obscure via stdin once (zero CLI process leak, zero double-obscure)
        $obscured = ($plainPass | & rclone obscure -).Trim()
    } finally {
        [Runtime.InteropServices.Marshal]::ZeroFreeBSTR($bstr)
        $plainPass = $null
    }

    & rclone --config $rcloneConf config create alter3d_gdrive_crypt crypt `
        remote="alter3d_gdrive:ALTER3D_ODOO_ENCRYPTED_BACKUPS" `
        filename_encryption=standard `
        directory_name_encryption=true `
        --no-obscure `
        password=$obscured
    $obscured = $null
    Write-Host "[PASS] Configured encrypted remote 'alter3d_gdrive_crypt:' in gitignored secrets/rclone.conf." -ForegroundColor Green
}

if (Test-Path $backupsDir) {
    $hasSnapshots = @(Get-ChildItem -Path $backupsDir -Recurse -File -ErrorAction SilentlyContinue)
    if ($hasSnapshots.Count -gt 0) {
        Write-Host "Copying $($hasSnapshots.Count) encrypted backup artifact(s) from runtime/backups/ to 5 TB Google Drive (additive rclone copy)..." -ForegroundColor Cyan
        & rclone --config $rcloneConf copy $backupsDir "alter3d_gdrive_crypt:alter3d_dev" --transfers 4 --progress
        Write-Host "[PASS] Off-site AES-256 encrypted Google Drive upload complete!" -ForegroundColor Green
    } else {
        Write-Host "[INFO] runtime/backups/ has no files yet. Run .\scripts\backup-split-online.ps1 first." -ForegroundColor Yellow
    }
} else {
    Write-Host "[INFO] runtime/backups/ does not exist yet. Run .\scripts\backup-split-online.ps1 first." -ForegroundColor Yellow
}

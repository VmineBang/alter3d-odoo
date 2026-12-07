#Requires -Version 5.1
<#
.SYNOPSIS
    One-Click Encrypted Google Drive Backup Setup for ALTER3D Studio (R-24 Offsite).
.DESCRIPTION
    1. Generates and stores a local 256-bit AES-GCM encryption key inside gitignored
       secrets/gdrive_backup.key with Windows ACL locked to the current user.
    2. Guides OAuth setup for rclone remote `alter3d_gdrive:AlterStudioBackups`
       using least-privilege `drive.file` scope (rclone can ONLY access encrypted
       backup files it uploads, never reading personal Google Drive files).
    3. Runs a round-trip verification probe (`backup-split-online.ps1 -VerifyConnection`)
       that encrypts a synthetic probe with AES-256-GCM, uploads `.enc` + `.enc.sha256`
       to Google Drive, downloads them back, verifies SHA-256, and decrypts cleanly.
#>

[CmdletBinding()]
param(
    [string]$RemoteName = "alter3d_gdrive",
    [string]$RemoteFolder = "AlterStudioBackups",
    [string]$KeyPath = "",
    [string]$KeyArchiveDir = "",
    [string]$RcloneConfigPath = "",
    [switch]$KeyOnly,
    [switch]$RotateKey,
    [switch]$ConfirmEscrow,
    [switch]$SkipVerify
)

Set-StrictMode -Version Latest
$ErrorActionPreference = "Stop"

$workspaceRoot = (Resolve-Path (Join-Path $PSScriptRoot "..")).Path
$secretsDir = Join-Path $workspaceRoot "secrets"
if (-not (Test-Path $secretsDir)) {
    New-Item -ItemType Directory -Path $secretsDir -Force | Out-Null
}

$resolvedKeyPath = if ([string]::IsNullOrWhiteSpace($KeyPath)) {
    Join-Path $secretsDir "gdrive_backup.key"
} else {
    $KeyPath
}
$resolvedKeyDir = Split-Path -Parent $resolvedKeyPath
if (-not (Test-Path $resolvedKeyDir)) {
    New-Item -ItemType Directory -Path $resolvedKeyDir -Force | Out-Null
}

$resolvedRcloneCfg = if ([string]::IsNullOrWhiteSpace($RcloneConfigPath)) {
    Join-Path $secretsDir "rclone.conf"
} else {
    $RcloneConfigPath
}

function Resolve-RcloneBinary {
    $cmd = Get-Command rclone -ErrorAction SilentlyContinue
    if ($null -ne $cmd -and (Test-Path $cmd.Source)) {
        return $cmd.Source
    }
    $wingetRoot = Join-Path $env:LOCALAPPDATA "Microsoft\WinGet\Packages"
    if (Test-Path $wingetRoot) {
        $found = Get-ChildItem -Path $wingetRoot -Filter "rclone.exe" -Recurse -ErrorAction SilentlyContinue |
            Sort-Object FullName -Descending |
            Select-Object -First 1
        if ($null -ne $found) {
            return $found.FullName
        }
    }
    throw "rclone.exe not found. Install it via: winget install Rclone.Rclone"
}

function Lock-SecretFileAcl {
    param([string]$TargetPath)
    if (-not (Test-Path $TargetPath)) { return }
    $currentUser = [System.Security.Principal.WindowsIdentity]::GetCurrent().Name
    if ([string]::IsNullOrWhiteSpace($currentUser)) {
        throw "Unable to determine current Windows identity for ACL lock on $TargetPath."
    }
    $prev = $ErrorActionPreference
    $ErrorActionPreference = "Continue"
    try {
        $icaclsOut = & icacls $TargetPath /inheritance:r /grant:r "${currentUser}:(F)" 2>&1
        $icaclsCode = $LASTEXITCODE
    } finally {
        $ErrorActionPreference = $prev
    }
    if ($icaclsCode -ne 0) {
        throw "icacls failed locking ACL on $TargetPath (exit=$icaclsCode): $($icaclsOut -join ' ')"
    }
}

function Get-KeyFingerprintHex {
    param([string]$FilePath)
    $rawText = ([System.IO.File]::ReadAllText($FilePath)).Trim()
    if ($rawText -match '^[0-9a-fA-F]{64}$') {
        $keyBytes = New-Object byte[] 32
        for ($i = 0; $i -lt 32; $i++) {
            $keyBytes[$i] = [Convert]::ToByte($rawText.Substring($i * 2, 2), 16)
        }
    } else {
        $rawBytes = [System.IO.File]::ReadAllBytes($FilePath)
        if ($rawBytes.Length -ne 32) {
            throw "Cannot archive existing key at ${FilePath}: invalid key format (expected 64 hex chars or 32 raw bytes)."
        }
        $keyBytes = $rawBytes
    }
    $sha = [System.Security.Cryptography.SHA256]::Create()
    try {
        $digest = $sha.ComputeHash($keyBytes)
    } finally {
        $sha.Dispose()
        [Array]::Clear($keyBytes, 0, $keyBytes.Length)
    }
    return -join ($digest[0..7] | ForEach-Object { $_.ToString("x2") })
}

Write-Host "=== ALTER3D Encrypted Google Drive Backup Setup ===" -ForegroundColor Cyan

if ($RotateKey -and -not $ConfirmEscrow) {
    throw "-RotateKey requires -ConfirmEscrow to confirm the previous key is backed up offline before rotation."
}

$resolvedArchiveDir = if ([string]::IsNullOrWhiteSpace($KeyArchiveDir)) {
    Join-Path $secretsDir "key_archive"
} else {
    $KeyArchiveDir
}

# 1. Generate or verify 256-bit AES-GCM key in secrets/gdrive_backup.key
if ((-not (Test-Path $resolvedKeyPath)) -or $RotateKey) {
    if ($RotateKey -and (Test-Path $resolvedKeyPath)) {
        $oldFpHex = Get-KeyFingerprintHex -FilePath $resolvedKeyPath
        if (-not (Test-Path $resolvedArchiveDir)) {
            New-Item -ItemType Directory -Path $resolvedArchiveDir -Force | Out-Null
        }
        $archiveStamp = (Get-Date).ToUniversalTime().ToString("yyyyMMddTHHmmssZ")
        $archiveKeyPath = Join-Path $resolvedArchiveDir "gdrive_backup_${oldFpHex}_${archiveStamp}.key"
        Copy-Item -Path $resolvedKeyPath -Destination $archiveKeyPath -Force
        Lock-SecretFileAcl -TargetPath $archiveKeyPath
        Write-Host "[1/3] Archived previous key ($oldFpHex) to: $archiveKeyPath" -ForegroundColor Yellow
    }
    $rngBytes = New-Object byte[] 32
    $rng = [System.Security.Cryptography.RandomNumberGenerator]::Create()
    try {
        $rng.GetBytes($rngBytes)
    } finally {
        $rng.Dispose()
    }
    $hexKey = -join ($rngBytes | ForEach-Object { $_.ToString("x2") })
    [Array]::Clear($rngBytes, 0, $rngBytes.Length)
    [System.IO.File]::WriteAllText($resolvedKeyPath, "$hexKey`n", [System.Text.UTF8Encoding]::new($false))
    Lock-SecretFileAcl -TargetPath $resolvedKeyPath
    Write-Host "[1/3] Generated 256-bit AES-GCM key at: $resolvedKeyPath" -ForegroundColor Green
    Write-Host "      IMPORTANT: Copy secrets\gdrive_backup.key into your offline password manager!" -ForegroundColor Yellow
} else {
    $existingHex = (Get-Content -Path $resolvedKeyPath -Raw).Trim()
    if ($existingHex -notmatch '^[0-9a-fA-F]{64}$') {
        throw "Existing key file at $resolvedKeyPath is not a valid 64-hex-character (256-bit) key. Re-run with -RotateKey if replacing."
    }
    Lock-SecretFileAcl -TargetPath $resolvedKeyPath
    Write-Host "[1/3] Verified existing 256-bit AES-GCM key at: $resolvedKeyPath" -ForegroundColor Green
}

if ($KeyOnly) {
    Write-Host "KeyOnly mode complete. Client-side AES-256-GCM key is ready." -ForegroundColor Green
    exit 0
}

# 2. Verify rclone and configure Google Drive OAuth remote (scope=drive.file)
$rcloneExe = Resolve-RcloneBinary
Write-Host "[2/3] Using rclone binary: $rcloneExe" -ForegroundColor Cyan

$prev = $ErrorActionPreference
$ErrorActionPreference = "Continue"
try {
    $remotesOut = & $rcloneExe listremotes --config $resolvedRcloneCfg 2>&1 | ForEach-Object { $_.ToString().Trim() }
} finally {
    $ErrorActionPreference = $prev
}
$hasRemote = ($remotesOut -contains "${RemoteName}:")

if (-not $hasRemote) {
    Write-Host "Opening browser for Google Drive OAuth (`drive.file` scope - rclone only sees backup files it creates)..." -ForegroundColor Yellow
    & $rcloneExe config create $RemoteName drive scope drive.file --config $resolvedRcloneCfg
    if ($LASTEXITCODE -ne 0) {
        throw "rclone OAuth configuration failed with exit code $LASTEXITCODE."
    }
    Lock-SecretFileAcl -TargetPath $resolvedRcloneCfg
} else {
    Lock-SecretFileAcl -TargetPath $resolvedRcloneCfg
    Write-Host "      Remote '${RemoteName}:' is already configured in $resolvedRcloneCfg." -ForegroundColor Green
}

$remoteTarget = "${RemoteName}:${RemoteFolder}"
& $rcloneExe mkdir $remoteTarget --config $resolvedRcloneCfg
if ($LASTEXITCODE -ne 0) {
    throw "Failed creating/verifying folder $remoteTarget on Google Drive."
}

# 3. Run round-trip AES-256-GCM encrypt -> upload -> download -> SHA-256 -> decrypt probe
if (-not $SkipVerify) {
    Write-Host "[3/3] Running round-trip AES-256-GCM encryption + Google Drive checksum probe..." -ForegroundColor Cyan
    $backupScript = Join-Path $PSScriptRoot "backup-split-online.ps1"
    & powershell.exe -NoProfile -ExecutionPolicy Bypass -File $backupScript `
        -VerifyConnection `
        -RemoteTarget $remoteTarget `
        -KeyPath $resolvedKeyPath `
        -RcloneConfigPath $resolvedRcloneCfg
    if ($LASTEXITCODE -ne 0) {
        throw "Round-trip encrypted Google Drive verification probe failed."
    }
}

Write-Host "=== Google Drive Encrypted Offsite Backup Ready ($remoteTarget) ===" -ForegroundColor Green
exit 0

#Requires -Version 5.1
<#
.SYNOPSIS
    R-24 & P17-02 Zero-Downtime Split Backup Runner + AES-256-GCM Encrypted Google Drive Offsite Sync.
.DESCRIPTION
    Executes an online MVCC compressed pg_dump (-Fc -Z 6) of alter3d_dev into
    runtime/backups/ WITHOUT stopping odoo-dev, while continuously probing
    http://127.0.0.1:28069/web/login before, during, and after the dump to prove
    100% uninterrupted HTTP 200 availability.
    Optionally archives the heavy .3mf/video/timelapse filestore tier when
    -IncludeNightlyMedia is specified (R-24 2:00 AM tier).
    When secrets/gdrive_backup.key and the rclone remote exist, encrypts archives
    client-side with authenticated AES-256-GCM (.enc + .enc.sha256) BEFORE upload
    so Google Drive never receives unencrypted database or media bytes, verifies
    the remote SHA-256 checksum, and records offsite_status='uploaded_verified',
    offsite_encrypted=True, and offsite_sha256 in alter3d.backup.run.
    Supports -VerifyConnection to run a standalone round-trip probe (encrypt ->
    upload -> download -> SHA-256 check -> AES-256-GCM decrypt -> plaintext SHA-256).
    Production runs (-ServiceName odoo-prod, or -RequireOffsite) exit non-zero with
    "Result : FAIL" unless every artifact is uploaded and verified off-site, with the
    key, rclone config and key archive outside every directory mounted into Odoo. The
    local copy is still written first. -SkipOffsite is the explicit local-only choice.
    -FetchOffsite downloads one backup run from the off-site remote and decrypts it into
    an operator-only -OutputDir for a restore.
#>

[CmdletBinding()]
param(
    [switch]$IncludeNightlyMedia,
    [switch]$VerifyConnection,
    [switch]$SkipOffsite,
    [switch]$RequireOffsite,
    [switch]$FetchOffsite,
    [string]$Stamp = "",
    [string]$MediaStamp = "",
    [string]$OutputDir = "",
    [string]$RemoteTarget = "alter3d_gdrive:AlterStudioBackups",
    [string]$KeyPath = "",
    [string]$KeyArchiveDir = "",
    [string]$RcloneConfigPath = "",
    [string]$EnvFilePath = "",
    [string]$BackupNote = "",
    [string]$TargetDb = "",
    [string]$CompanyXmlId = "",
    [string]$CompanyName = "",
    [string]$OwnerLogin = "",
    [string]$ComposeFilePath = "",
    [string]$ServiceName = "odoo-dev",
    [string]$FilestoreVolume = "alter3d_odoo_filestore_dev"
)

Set-StrictMode -Version Latest
$ErrorActionPreference = "Stop"

$workspaceRoot = (Resolve-Path (Join-Path $PSScriptRoot "..")).Path
$composeFile = if ([string]::IsNullOrWhiteSpace($ComposeFilePath)) {
    Join-Path $workspaceRoot "compose.yaml"
} else {
    $ComposeFilePath
}
$secretsDir = Join-Path $workspaceRoot "secrets"

$resolvedKeyPath = if ([string]::IsNullOrWhiteSpace($KeyPath)) {
    Join-Path $secretsDir "gdrive_backup.key"
} else {
    $KeyPath
}
$resolvedRcloneCfg = if ([string]::IsNullOrWhiteSpace($RcloneConfigPath)) {
    Join-Path $secretsDir "rclone.conf"
} else {
    $RcloneConfigPath
}

if ($SkipOffsite -and $RequireOffsite) {
    throw "-SkipOffsite and -RequireOffsite contradict each other."
}
$offsiteRequired = (-not $SkipOffsite) -and ($RequireOffsite -or $ServiceName -eq "odoo-prod")
$onWindows = ($PSVersionTable.PSEdition -eq "Desktop") -or ([bool](Get-Variable -Name IsWindows -ValueOnly -ErrorAction SilentlyContinue))

function Get-RealPath {
    param([string]$Path)
    if (-not $onWindows) {
        $resolved = & realpath -m -- $Path
        if ($LASTEXITCODE -ne 0) { throw "realpath failed for $Path" }
        return "$resolved"
    }
    return [System.IO.Path]::GetFullPath($Path)
}

function Test-PathInside {
    param([string]$Child, [string]$Parent)
    $comparison = if ($onWindows) { [System.StringComparison]::OrdinalIgnoreCase } else { [System.StringComparison]::Ordinal }
    $base = $Parent.TrimEnd('/', '\')
    return $Child.Equals($base, $comparison) -or
        $Child.StartsWith($base + [System.IO.Path]::DirectorySeparatorChar, $comparison)
}

function Resolve-RcloneBinary {
    $cmd = Get-Command rclone -ErrorAction SilentlyContinue
    if ($null -ne $cmd -and (Test-Path $cmd.Source)) {
        return $cmd.Source
    }
    if (-not [string]::IsNullOrWhiteSpace($env:LOCALAPPDATA)) {
        $wingetRoot = [System.IO.Path]::Combine($env:LOCALAPPDATA, "Microsoft", "WinGet", "Packages")
        if (Test-Path $wingetRoot) {
            $found = Get-ChildItem -Path $wingetRoot -Filter "rclone.exe" -Recurse -ErrorAction SilentlyContinue |
                Sort-Object FullName -Descending |
                Select-Object -First 1
            if ($null -ne $found) {
                return $found.FullName
            }
        }
    }
    return $null
}

function Resolve-PythonWithCrypto {
    foreach ($candidate in @("python", "python3", "py")) {
        $cmd = Get-Command $candidate -ErrorAction SilentlyContinue
        if ($null -eq $cmd) { continue }
        $prev = $ErrorActionPreference
        $ErrorActionPreference = "Continue"
        try {
            $probe = & $cmd.Source -c "from cryptography.hazmat.primitives.ciphers.aead import AESGCM; print('OK')" 2>$null
            if ($LASTEXITCODE -eq 0 -and ($probe -join "") -match "OK") {
                return $cmd.Source
            }
        } finally {
            $ErrorActionPreference = $prev
        }
    }
    throw "Python with 'cryptography' (AESGCM) is required on host for client-side AES-256-GCM backup encryption."
}

$aesGcmHelperPy = @'
import hashlib
import os
import struct
import sys
from cryptography.exceptions import InvalidTag
from cryptography.hazmat.primitives.ciphers.aead import AESGCM

MAGIC_V1 = b"ALT3DGCM1"
MAGIC_V2 = b"ALT3DGCM2"
CHUNK_SIZE = 4 * 1024 * 1024  # 4 MiB streaming authenticated chunks
MAX_CHUNK_SIZE = 64 * 1024 * 1024


def _load_key(key_file):
    with open(key_file, "rb") as fh:
        raw = fh.read().strip()
    if len(raw) == 64:
        try:
            return bytes.fromhex(raw.decode("ascii"))
        except ValueError:
            pass
    if len(raw) == 32:
        return raw
    raise SystemExit("Invalid AES-256 key length in key file (expected 64 hex chars or 32 raw bytes).")


def _key_fingerprint(key):
    return hashlib.sha256(key).digest()[:8]


def _iter_archive_keys(archive_dir):
    if not archive_dir or not os.path.isdir(archive_dir):
        return
    for name in sorted(os.listdir(archive_dir)):
        if not name.endswith(".key"):
            continue
        path = os.path.join(archive_dir, name)
        if not os.path.isfile(path):
            continue
        try:
            yield _load_key(path)
        except SystemExit:
            continue


def encrypt_file(key_file, src_path, dst_enc_path, aad_name):
    key = _load_key(key_file)
    key_fp = _key_fingerprint(key)
    aesgcm = AESGCM(key)
    nonce_prefix = os.urandom(8)
    header = MAGIC_V2 + key_fp + nonce_prefix + struct.pack(">I", CHUNK_SIZE)
    aad_base = aad_name.encode("utf-8")
    hasher = hashlib.sha256()

    src_size = os.path.getsize(src_path)
    written = 0
    idx = 0
    with open(src_path, "rb") as fin, open(dst_enc_path, "wb") as fout:
        fout.write(header)
        hasher.update(header)
        while True:
            chunk = fin.read(CHUNK_SIZE)
            if not chunk and idx > 0:
                break
            written += len(chunk)
            is_final = 1 if (written >= src_size or len(chunk) < CHUNK_SIZE) else 0
            nonce = nonce_prefix + struct.pack(">I", idx)
            aad = header + struct.pack(">IB", idx, is_final) + b"|" + aad_base
            ct = aesgcm.encrypt(nonce, chunk, aad)
            frame_hdr = struct.pack(">IB", len(ct), is_final)
            fout.write(frame_hdr)
            fout.write(ct)
            hasher.update(frame_hdr)
            hasher.update(ct)
            idx += 1
            if is_final:
                break

    enc_sha = hasher.hexdigest()
    enc_leaf = os.path.basename(dst_enc_path)
    with open(dst_enc_path + ".sha256", "w", encoding="utf-8", newline="\n") as fsha:
        fsha.write(f"{enc_sha}  {enc_leaf}\n")
    print(enc_sha)


def _select_v2_key(primary_key, expected_fp, key_archive_dir):
    primary_fp = _key_fingerprint(primary_key)
    if primary_fp == expected_fp:
        return primary_key
    for cand in _iter_archive_keys(key_archive_dir):
        if _key_fingerprint(cand) == expected_fp:
            return cand
    raise SystemExit(
        f"Key fingerprint mismatch: archive requires {expected_fp.hex()}, active key is {primary_fp.hex()}"
    )


def decrypt_file(key_file, src_enc_path, dst_plain_path, aad_name, key_archive_dir=""):
    primary_key = _load_key(key_file)
    aad_base = aad_name.encode("utf-8")
    plain_hasher = hashlib.sha256()

    with open(src_enc_path, "rb") as fin, open(dst_plain_path, "wb") as fout:
        magic = fin.read(9)
        if magic == MAGIC_V2:
            rest = fin.read(20)
            if len(rest) != 20:
                raise SystemExit("Invalid ALT3DGCM2 encrypted backup header.")
            header = magic + rest
            expected_fp = header[9:17]
            nonce_prefix = header[17:25]
            chunk_size = struct.unpack(">I", header[25:29])[0]
            active_key = _select_v2_key(primary_key, expected_fp, key_archive_dir)
        elif magic == MAGIC_V1:
            rest = fin.read(12)
            if len(rest) != 12:
                raise SystemExit("Invalid ALT3DGCM1 encrypted backup header.")
            header = magic + rest
            nonce_prefix = header[9:17]
            chunk_size = struct.unpack(">I", header[17:21])[0]
            active_key = primary_key
        else:
            raise SystemExit("Invalid encrypted backup header (expected ALT3DGCM2 or ALT3DGCM1).")

        if chunk_size <= 0 or chunk_size > MAX_CHUNK_SIZE:
            raise SystemExit("Invalid encrypted backup chunk_size in header.")

        aesgcm = AESGCM(active_key)
        idx = 0
        saw_final = False
        while True:
            frame_hdr = fin.read(5)
            if not frame_hdr:
                break
            if len(frame_hdr) != 5 or saw_final:
                raise SystemExit("Corrupted or trailing bytes in encrypted backup stream.")
            ct_len, is_final = struct.unpack(">IB", frame_hdr)
            if ct_len < 16 or ct_len > (chunk_size + 1024):
                raise SystemExit("Invalid encrypted chunk frame length.")
            ct = fin.read(ct_len)
            if len(ct) != ct_len:
                raise SystemExit("Truncated encrypted chunk payload.")
            nonce = nonce_prefix + struct.pack(">I", idx)
            aad = header + struct.pack(">IB", idx, is_final) + b"|" + aad_base
            try:
                pt = aesgcm.decrypt(nonce, ct, aad)
            except InvalidTag:
                if magic == MAGIC_V1 and idx == 0 and key_archive_dir:
                    pt = None
                    for cand in _iter_archive_keys(key_archive_dir):
                        try:
                            cand_gcm = AESGCM(cand)
                            pt = cand_gcm.decrypt(nonce, ct, aad)
                            aesgcm = cand_gcm
                            break
                        except InvalidTag:
                            continue
                    if pt is None:
                        raise SystemExit("Key fingerprint mismatch: ALT3DGCM1 decryption failed.")
                else:
                    raise
            fout.write(pt)
            plain_hasher.update(pt)
            idx += 1
            if is_final == 1:
                saw_final = True
        if not saw_final:
            raise SystemExit("Truncated encrypted stream: missing authenticated final frame.")

    print(plain_hasher.hexdigest())


if __name__ == "__main__":
    mode = os.environ.get("ALT3D_GCM_MODE") or (sys.argv[1] if len(sys.argv) > 1 else "")
    key_file = os.environ.get("ALT3D_GCM_KEY_FILE") or (sys.argv[2] if len(sys.argv) > 2 else "")
    src_path = os.environ.get("ALT3D_GCM_INPUT_FILE") or (sys.argv[3] if len(sys.argv) > 3 else "")
    dst_path = os.environ.get("ALT3D_GCM_OUTPUT_FILE") or (sys.argv[4] if len(sys.argv) > 4 else "")
    aad_name = os.environ.get("ALT3D_GCM_AAD_NAME") or (sys.argv[5] if len(sys.argv) > 5 else "")
    key_archive_dir = os.environ.get("ALT3D_GCM_KEY_ARCHIVE_DIR") or (sys.argv[6] if len(sys.argv) > 6 else "")
    if mode == "encrypt":
        encrypt_file(key_file, src_path, dst_path, aad_name)
    elif mode == "decrypt":
        decrypt_file(key_file, src_path, dst_path, aad_name, key_archive_dir=key_archive_dir)
    else:
        raise SystemExit(f"Unknown mode: {mode}")
'@

function Invoke-AesGcmCrypto {
    param(
        [ValidateSet("encrypt", "decrypt")][string]$Mode,
        [string]$KeyFile,
        [string]$InputFile,
        [string]$OutputFile,
        [string]$AadName,
        [string]$ArchiveDir = ""
    )
    $pyExe = Resolve-PythonWithCrypto
    $helperPath = Join-Path ([System.IO.Path]::GetTempPath()) ("alter3d_aesgcm_" + [Guid]::NewGuid().ToString("N") + ".py")
    $envVars = @{
        ALT3D_GCM_MODE            = $Mode
        ALT3D_GCM_KEY_FILE        = $KeyFile
        ALT3D_GCM_INPUT_FILE      = $InputFile
        ALT3D_GCM_OUTPUT_FILE     = $OutputFile
        ALT3D_GCM_AAD_NAME        = $AadName
        ALT3D_GCM_KEY_ARCHIVE_DIR = $ArchiveDir
    }
    $savedEnv = @{}
    try {
        [System.IO.File]::WriteAllText($helperPath, $aesGcmHelperPy, [System.Text.UTF8Encoding]::new($false))
        foreach ($k in $envVars.Keys) {
            $savedEnv[$k] = [Environment]::GetEnvironmentVariable($k, "Process")
            [Environment]::SetEnvironmentVariable($k, $envVars[$k], "Process")
        }
        $prev = $ErrorActionPreference
        $ErrorActionPreference = "Continue"
        try {
            $out = & $pyExe $helperPath 2>&1 | ForEach-Object { $_.ToString().Trim() }
            $code = $LASTEXITCODE
        } finally {
            $ErrorActionPreference = $prev
        }
        if ($code -ne 0) {
            throw "AES-256-GCM $Mode failed (exit=$code): $($out -join ' ')"
        }
        $digest = ($out | Where-Object { $_ -match '^[0-9a-f]{64}$' } | Select-Object -Last 1)
        if ([string]::IsNullOrWhiteSpace($digest)) {
            throw "AES-256-GCM $Mode did not return a valid 64-hex SHA-256 digest."
        }
        return $digest
    } finally {
        foreach ($k in $envVars.Keys) {
            [Environment]::SetEnvironmentVariable($k, $savedEnv[$k], "Process")
        }
        if (Test-Path $helperPath) { Remove-Item $helperPath -Force -ErrorAction SilentlyContinue }
    }
}

function Get-RcloneArgsWithConfig {
    param([string[]]$BaseArgs)
    if (Test-Path $resolvedRcloneCfg) {
        return $BaseArgs + @("--config", $resolvedRcloneCfg)
    }
    return $BaseArgs
}

function Test-OffsiteConfigured {
    if ($SkipOffsite) { return $false }
    if (-not (Test-Path $resolvedKeyPath)) { return $false }
    $rcloneExe = Resolve-RcloneBinary
    if ($null -eq $rcloneExe) { return $false }
    if ($RemoteTarget -match '^([A-Za-z0-9_-]+):') {
        $remotePrefix = "$($Matches[1]):"
        $prev = $ErrorActionPreference
        $ErrorActionPreference = "Continue"
        try {
            $rArgs = Get-RcloneArgsWithConfig -BaseArgs @("listremotes")
            $remotes = & $rcloneExe @rArgs 2>$null | ForEach-Object { $_.ToString().Trim() }
            return ($remotes -contains $remotePrefix)
        } finally {
            $ErrorActionPreference = $prev
        }
    }
    # Local/filesystem rclone path target (used in offline round-trip verification tests)
    return (Test-Path $RemoteTarget)
}

# Why a required off-site copy cannot be made ("" when it can). Odoo must never be able to
# read the key, the rclone token or old keys, so none may sit inside a directory it mounts.
function Get-OffsiteProblem {
    param([string[]]$MountedDirs)
    if (-not (Test-Path -LiteralPath $resolvedKeyPath -PathType Leaf)) {
        return "encryption key not found at $resolvedKeyPath (pass -KeyPath)"
    }
    if ($RemoteTarget -notmatch '^[A-Za-z0-9_-]{2,}:') {
        return "off-site target '$RemoteTarget' is not an rclone remote (name:path)"
    }
    if (-not (Test-Path -LiteralPath $resolvedRcloneCfg -PathType Leaf)) {
        return "rclone config not found at $resolvedRcloneCfg (pass -RcloneConfigPath)"
    }
    $secretPaths = @($resolvedKeyPath, $resolvedRcloneCfg)
    if (-not [string]::IsNullOrWhiteSpace($KeyArchiveDir)) { $secretPaths += $KeyArchiveDir }
    foreach ($secretPath in $secretPaths) {
        $real = Get-RealPath $secretPath
        foreach ($mounted in $MountedDirs) {
            if (Test-PathInside -Child $real -Parent (Get-RealPath $mounted)) {
                return "$secretPath is inside $mounted, which is mounted into the Odoo container; move it to an operator-only folder"
            }
        }
    }
    if (-not $onWindows) {
        foreach ($secretFile in @($resolvedKeyPath, $resolvedRcloneCfg)) {
            $mode = "$(& stat -L -c '%a' -- $secretFile)"
            if ($mode -notmatch '00$') {
                return "$secretFile is readable by other accounts (mode $mode); run chmod 600"
            }
        }
    }
    if ($null -eq (Resolve-RcloneBinary)) {
        return "rclone is not installed"
    }
    if (-not (Test-OffsiteConfigured)) {
        return "rclone remote of '$RemoteTarget' is not configured in $resolvedRcloneCfg"
    }
    return ""
}

function Sync-EncryptedArtifactOffsite {
    param(
        [string]$PlainFile,
        [string]$SubFolder
    )
    $rcloneExe = Resolve-RcloneBinary
    if ($null -eq $rcloneExe) {
        throw "rclone binary is required for offsite backup upload."
    }
    $plainLeaf = Split-Path -Leaf $PlainFile
    $encFile = "$PlainFile.enc"
    $encLeaf = "$plainLeaf.enc"
    $encShaFile = "$encFile.sha256"
    $encShaLeaf = "$encLeaf.sha256"

    $encHash = Invoke-AesGcmCrypto -Mode "encrypt" -KeyFile $resolvedKeyPath -InputFile $PlainFile -OutputFile $encFile -AadName $plainLeaf

    $destBase = "$($RemoteTarget.TrimEnd('/','\'))/$SubFolder"
    $verifyDir = Join-Path ([System.IO.Path]::GetTempPath()) ("alter3d_offsite_chk_" + [Guid]::NewGuid().ToString("N"))
    New-Item -ItemType Directory -Path $verifyDir -Force | Out-Null
    try {
        foreach ($pair in @(
            @{ Src = $encFile; Dst = "$destBase/$encLeaf" },
            @{ Src = $encShaFile; Dst = "$destBase/$encShaLeaf" }
        )) {
            $upArgs = Get-RcloneArgsWithConfig -BaseArgs @("copyto", $pair.Src, $pair.Dst)
            & $rcloneExe @upArgs
            if ($LASTEXITCODE -ne 0) {
                throw "rclone copyto failed uploading $($pair.Dst)."
            }
        }

        # Verify remote encrypted blob & sidecar checksum via rclone check (download-verified for remotes without SHA-256 metadata)
        $localStageDir = Join-Path $verifyDir "stage"
        New-Item -ItemType Directory -Path $localStageDir -Force | Out-Null
        Copy-Item -Path $encFile -Destination (Join-Path $localStageDir $encLeaf) -Force
        Copy-Item -Path $encShaFile -Destination (Join-Path $localStageDir $encShaLeaf) -Force
        $chkArgs = Get-RcloneArgsWithConfig -BaseArgs @("check", $localStageDir, $destBase, "--download", "--one-way")
        & $rcloneExe @chkArgs
        if ($LASTEXITCODE -ne 0) {
            throw "Remote encrypted backup integrity verification failed on $destBase/$encLeaf."
        }
        return $encHash
    } finally {
        if (Test-Path $verifyDir) { Remove-Item $verifyDir -Recurse -Force -ErrorAction SilentlyContinue }
    }
}

# Standalone -VerifyConnection mode: round-trip encrypt -> rclone upload -> download -> SHA-256 -> decrypt -> plaintext SHA-256
if ($VerifyConnection) {
    $rcloneExe = Resolve-RcloneBinary
    if ($null -eq $rcloneExe) {
        throw "rclone.exe not found. Install Rclone first."
    }
    if (-not (Test-Path $resolvedKeyPath)) {
        throw "Encryption key missing at $resolvedKeyPath. Run CONNECT_GOOGLE_DRIVE_BACKUP.cmd first."
    }
    $probeStamp = (Get-Date).ToUniversalTime().ToString("yyyyMMddTHHmmssZ")
    $probeRoot = Join-Path ([System.IO.Path]::GetTempPath()) ("alter3d_gdrive_probe_" + [Guid]::NewGuid().ToString("N"))
    New-Item -ItemType Directory -Path $probeRoot -Force | Out-Null
    $probeLeaf = "alter3d_probe_$probeStamp.bin"
    $probePlain = Join-Path $probeRoot $probeLeaf
    $probeEnc = "$probePlain.enc"
    $probeEncSha = "$probeEnc.sha256"
    $dlEnc = Join-Path $probeRoot "downloaded_$probeLeaf.enc"
    $dlEncSha = "$dlEnc.sha256"
    $decPlain = Join-Path $probeRoot "decrypted_$probeLeaf"
    $remoteProbeBase = "$($RemoteTarget.TrimEnd('/','\'))/_probes"
    $remoteEnc = "$remoteProbeBase/$probeLeaf.enc"
    $remoteEncSha = "$remoteProbeBase/$probeLeaf.enc.sha256"

    try {
        $randBytes = New-Object byte[] 65536
        $rng = [System.Security.Cryptography.RandomNumberGenerator]::Create()
        try { $rng.GetBytes($randBytes) } finally { $rng.Dispose() }
        [System.IO.File]::WriteAllBytes($probePlain, $randBytes)
        $origPlainHash = (Get-FileHash -Path $probePlain -Algorithm SHA256).Hash.ToLowerInvariant()

        $encHash = Invoke-AesGcmCrypto -Mode "encrypt" -KeyFile $resolvedKeyPath -InputFile $probePlain -OutputFile $probeEnc -AadName $probeLeaf

        $up1 = Get-RcloneArgsWithConfig -BaseArgs @("copyto", $probeEnc, $remoteEnc)
        & $rcloneExe @up1
        if ($LASTEXITCODE -ne 0) { throw "Failed uploading encrypted probe to $remoteEnc" }

        $up2 = Get-RcloneArgsWithConfig -BaseArgs @("copyto", $probeEncSha, $remoteEncSha)
        & $rcloneExe @up2
        if ($LASTEXITCODE -ne 0) { throw "Failed uploading probe .sha256 to $remoteEncSha" }

        $dl1 = Get-RcloneArgsWithConfig -BaseArgs @("copyto", $remoteEnc, $dlEnc)
        & $rcloneExe @dl1
        if ($LASTEXITCODE -ne 0) { throw "Failed downloading encrypted probe from $remoteEnc" }

        $dl2 = Get-RcloneArgsWithConfig -BaseArgs @("copyto", $remoteEncSha, $dlEncSha)
        & $rcloneExe @dl2
        if ($LASTEXITCODE -ne 0) { throw "Failed downloading probe .sha256 from $remoteEncSha" }

        $dlEncHash = (Get-FileHash -Path $dlEnc -Algorithm SHA256).Hash.ToLowerInvariant()
        $recordedSidecarHash = ((Get-Content -Path $dlEncSha -Raw).Trim() -split '\s+')[0].ToLowerInvariant()
        if ($dlEncHash -ne $encHash -or $dlEncHash -ne $recordedSidecarHash) {
            throw "Downloaded .enc SHA-256 mismatch ($dlEncHash vs $encHash)."
        }

        $decPlainHash = Invoke-AesGcmCrypto -Mode "decrypt" -KeyFile $resolvedKeyPath -InputFile $dlEnc -OutputFile $decPlain -AadName $probeLeaf -ArchiveDir $KeyArchiveDir
        if ($decPlainHash -ne $origPlainHash) {
            throw "Decrypted probe SHA-256 mismatch ($decPlainHash vs $origPlainHash)."
        }

        Write-Host "GDRIVE_VERIFY_CONNECTION=PASS target=$RemoteTarget plain_sha256=$origPlainHash enc_sha256=$encHash" -ForegroundColor Green
        exit 0
    } finally {
        $prev = $ErrorActionPreference
        $ErrorActionPreference = "Continue"
        try {
            $del1 = Get-RcloneArgsWithConfig -BaseArgs @("deletefile", $remoteEnc)
            & $rcloneExe @del1 2>$null | Out-Null
            $del2 = Get-RcloneArgsWithConfig -BaseArgs @("deletefile", $remoteEncSha)
            & $rcloneExe @del2 2>$null | Out-Null
        } finally {
            $ErrorActionPreference = $prev
        }
        if (Test-Path $probeRoot) { Remove-Item $probeRoot -Recurse -Force -ErrorAction SilentlyContinue }
    }
}

# Restore side of the off-site copy: download one run, check it, decrypt it for a restore.
if ($FetchOffsite) {
    if ($Stamp -notmatch '^\d{8}T\d{6}Z$') { throw "-FetchOffsite needs -Stamp yyyyMMddTHHmmssZ (see rclone lsf <remote>/hourly_db)." }
    if ([string]::IsNullOrWhiteSpace($OutputDir)) { throw "-FetchOffsite needs -OutputDir." }
    if (-not (Test-Path -LiteralPath $resolvedKeyPath -PathType Leaf)) { throw "Encryption key not found at $resolvedKeyPath." }
    $rcloneExe = Resolve-RcloneBinary
    if ($null -eq $rcloneExe) { throw "rclone is not installed." }
    $fetchDb = if ([string]::IsNullOrWhiteSpace($TargetDb)) { "alter3d_prod" } else { $TargetDb.Trim() }
    if ($fetchDb -notmatch '^[A-Za-z0-9_]+$') { throw "Invalid TargetDb '$fetchDb'." }
    $mediaStampResolved = if ([string]::IsNullOrWhiteSpace($MediaStamp)) { $Stamp } else { $MediaStamp }
    if ($mediaStampResolved -notmatch '^\d{8}T\d{6}Z$') { throw "Invalid -MediaStamp." }
    if (-not (Test-Path -LiteralPath $OutputDir)) { New-Item -ItemType Directory -Path $OutputDir -Force | Out-Null }
    $OutputDir = (Resolve-Path -LiteralPath $OutputDir).Path
    if (Test-PathInside -Child (Get-RealPath $OutputDir) -Parent (Get-RealPath $workspaceRoot)) {
        throw "-OutputDir must be outside the project folder, which holds the directories Odoo mounts."
    }
    if (-not $onWindows) {
        & chmod 700 $OutputDir
        if ($LASTEXITCODE -ne 0) { throw "Cannot restrict $OutputDir to its owner." }
    }
    $artifacts = @(
        @{ Folder = "hourly_db"; Leaf = "${fetchDb}_online_$Stamp.dump"; Label = "db" },
        @{ Folder = "nightly_media"; Leaf = "${fetchDb}_media_2am_$mediaStampResolved.tar.gz"; Label = "media" }
    )
    $report = @()
    foreach ($artifact in $artifacts) {
        $leaf = $artifact.Leaf
        $remoteEnc = "$($RemoteTarget.TrimEnd('/','\'))/$($artifact.Folder)/$leaf.enc"
        $localEnc = Join-Path $OutputDir "$leaf.enc"
        foreach ($pair in @(@{ Src = $remoteEnc; Dst = $localEnc }, @{ Src = "$remoteEnc.sha256"; Dst = "$localEnc.sha256" })) {
            $dlArgs = Get-RcloneArgsWithConfig -BaseArgs @("copyto", $pair.Src, $pair.Dst)
            & $rcloneExe @dlArgs
            if ($LASTEXITCODE -ne 0) { throw "Download failed: $($pair.Src)" }
        }
        $recorded = ((Get-Content -LiteralPath "$localEnc.sha256" -Raw).Trim() -split '\s+')[0].ToLowerInvariant()
        $actual = (Get-FileHash -LiteralPath $localEnc -Algorithm SHA256).Hash.ToLowerInvariant()
        if ($recorded -ne $actual) { throw "Downloaded $leaf.enc does not match its .sha256 ($actual vs $recorded)." }
        $partial = Join-Path $OutputDir "$leaf.partial"
        $plain = Join-Path $OutputDir $leaf
        try {
            $plainHash = Invoke-AesGcmCrypto -Mode "decrypt" -KeyFile $resolvedKeyPath -InputFile $localEnc -OutputFile $partial -AadName $leaf -ArchiveDir $KeyArchiveDir
            Move-Item -LiteralPath $partial -Destination $plain -Force
        } finally {
            if (Test-Path -LiteralPath $partial) { Remove-Item -LiteralPath $partial -Force }
        }
        [System.IO.File]::WriteAllText("$plain.sha256", "$plainHash  $leaf`n", [System.Text.UTF8Encoding]::new($false))
        Remove-Item -LiteralPath $localEnc, "$localEnc.sha256" -Force
        $report += "$($artifact.Label)=$leaf sha256=$plainHash"
    }
    Write-Host "FETCH_OFFSITE_OK output=$OutputDir $($report -join ' ')" -ForegroundColor Green
    exit 0
}

$envPath = if ([string]::IsNullOrWhiteSpace($EnvFilePath)) {
    Join-Path $workspaceRoot ".env"
} else {
    $EnvFilePath
}
if (-not (Test-Path $envPath)) {
    throw ".env is missing at $envPath."
}

$envMap = @{}
foreach ($line in (Get-Content -LiteralPath $envPath -Encoding UTF8)) {
    if ($line -match '^\s*(#|$)') { continue }
    if ($line -match '^\s*([A-Za-z_][A-Za-z0-9_]*)\s*=\s*(.*)\s*$') {
        $name = $Matches[1]
        $envMap[$name] = $Matches[2].Trim() -replace "^'(.*)'$", '$1'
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
        "ODOO_SYNTHETIC_ADMIN_PASSWORD",
        "ODOO_SYNTHETIC_DEMO_PASSWORD",
        "EVOLUTION_API_KEY",
        "EVOLUTION_WEBHOOK_SECRET"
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

$backupsDir = [System.IO.Path]::Combine($workspaceRoot, "runtime", "backups")
$logsDir = [System.IO.Path]::Combine($workspaceRoot, "runtime", "logs")
foreach ($dir in @($backupsDir, $logsDir)) {
    if (-not (Test-Path $dir)) { New-Item -ItemType Directory -Path $dir -Force | Out-Null }
}

$devDb = if (-not [string]::IsNullOrWhiteSpace($TargetDb)) {
    $TargetDb.Trim()
} elseif ($ServiceName -eq "odoo-prod") {
    if ($envMap.ContainsKey("ODOO_PROD_DB") -and -not [string]::IsNullOrWhiteSpace($envMap["ODOO_PROD_DB"])) {
        $envMap["ODOO_PROD_DB"].Trim()
    } else {
        "alter3d_prod"
    }
} elseif ($envMap.ContainsKey("ODOO_DEV_DB") -and -not [string]::IsNullOrWhiteSpace($envMap["ODOO_DEV_DB"])) {
    $envMap["ODOO_DEV_DB"].Trim()
} else {
    "alter3d_dev"
}
if ($devDb -notmatch '^[A-Za-z0-9_]+$') {
    throw "Invalid TargetDb '$devDb': only ASCII letters, digits, and underscores are allowed."
}
$pgUser = $envMap["POSTGRES_USER"]
$httpPort = if ($ServiceName -eq "odoo-prod" -and $envMap.ContainsKey("ODOO_PROD_HTTP_PORT") -and -not [string]::IsNullOrWhiteSpace($envMap["ODOO_PROD_HTTP_PORT"])) {
    $envMap["ODOO_PROD_HTTP_PORT"].Trim()
} elseif ($envMap.ContainsKey("ODOO_DEV_HTTP_PORT") -and -not [string]::IsNullOrWhiteSpace($envMap["ODOO_DEV_HTTP_PORT"])) {
    $envMap["ODOO_DEV_HTTP_PORT"].Trim()
} elseif ($envMap.ContainsKey("ODOO_PROD_HTTP_PORT") -and -not [string]::IsNullOrWhiteSpace($envMap["ODOO_PROD_HTTP_PORT"])) {
    $envMap["ODOO_PROD_HTTP_PORT"].Trim()
} else {
    "28069"
}
$loginUrl = "http://127.0.0.1:$httpPort/web/login"
$stamp = (Get-Date).ToUniversalTime().ToString("yyyyMMddTHHmmssZ")
$composePrefix = @("compose", "--env-file", $envPath, "-f", $composeFile)
$summaryPath = [System.IO.Path]::Combine($logsDir, "backup-split-online.log")
$localArtifacts = New-Object System.Collections.Generic.List[string]

# Any failure from here on replaces the previous summary, so an old PASS cannot linger.
$runStarted = $true
[System.IO.File]::WriteAllText($summaryPath, "ALTER3D R-24 backup $stamp ($devDb)`nResult                  : IN PROGRESS`n", [System.Text.UTF8Encoding]::new($false))
trap {
    if (Get-Variable -Name runStarted -ValueOnly -ErrorAction SilentlyContinue) {
        $reason = Protect-LogText "$($_.Exception.Message)"
        $kept = if ($localArtifacts.Count -gt 0) { $localArtifacts -join ', ' } else { "none" }
        $failure = "ALTER3D R-24 backup $stamp ($devDb)`nOff-site required       : $offsiteRequired`nLocal copies kept       : $kept`nReason                  : $reason`nResult                  : FAIL`n"
        [System.IO.File]::WriteAllText($summaryPath, $failure, [System.Text.UTF8Encoding]::new($false))
        Write-Host $failure -ForegroundColor Red
        exit 1
    }
    break
}

Write-Host "=== ALTER3D R-24 Zero-Downtime Split Backup ($devDb) ===" -ForegroundColor Cyan
if (-not $onWindows) {
    # Plaintext dumps and the filestore archive hold all business data: operator access only.
    & chmod 700 $backupsDir
    if ($LASTEXITCODE -ne 0) { throw "Cannot restrict $backupsDir to its owner (run: chmod 700 runtime/backups)." }
}
$offsiteProblem = ""
if ($offsiteRequired) {
    $composeJson = (Invoke-DockerCommand -DockerArgs ($composePrefix + @("config", "--format", "json"))).Output
    $odooService = ($composeJson.Substring($composeJson.IndexOf('{')) | ConvertFrom-Json).services.$ServiceName
    $mountedDirs = @($odooService.volumes | Where-Object { $_.type -eq "bind" } | ForEach-Object {
        if (Test-Path -LiteralPath $_.source -PathType Container) { $_.source }
    })
    $mountedDirs += $secretsDir
    $offsiteProblem = Get-OffsiteProblem -MountedDirs $mountedDirs
    if ($offsiteProblem) {
        Write-Host "Off-site copy cannot be made: $offsiteProblem. Writing the local copy, then failing." -ForegroundColor Red
    }
}

# 1. Verify Odoo service container is running and capture container ID before backup
$odooDevIdBefore = (Invoke-DockerCommand -DockerArgs ($composePrefix + @("ps", "-q", $ServiceName))).Output.Trim()
if ([string]::IsNullOrWhiteSpace($odooDevIdBefore)) {
    throw "$ServiceName container is not running. Start stack first."
}
$pgContainerId = (Invoke-DockerCommand -DockerArgs ($composePrefix + @("ps", "-q", "postgres"))).Output.Trim()
if ([string]::IsNullOrWhiteSpace($pgContainerId)) {
    throw "postgres container is not running."
}

function Test-LoginHttp200 {
    param([string]$Uri)
    try {
        $r = Invoke-WebRequest -Uri $Uri -UseBasicParsing -TimeoutSec 5
        return [int]$r.StatusCode
    } catch {
        return 0
    }
}

$probesTotal = 0
$probes200 = 0

# Pre-backup HTTP 200 verification
$preStatus = Test-LoginHttp200 -Uri $loginUrl
$probesTotal++
if ($preStatus -eq 200) { $probes200++ } else {
    throw "Pre-backup probe failed at $loginUrl (HTTP $preStatus)."
}

# Start continuous background HTTP poller running concurrently with pg_dump
$probeStopFile = [System.IO.Path]::Combine($logsDir, ".probe_stop_$stamp")
if (Test-Path $probeStopFile) { Remove-Item $probeStopFile -Force }

$pollerJob = Start-Job -ScriptBlock {
    param($TargetUri, $StopMarker)
    $total = 0
    $ok = 0
    while (-not (Test-Path $StopMarker)) {
        try {
            $resp = Invoke-WebRequest -Uri $TargetUri -UseBasicParsing -TimeoutSec 5
            $total++
            if ([int]$resp.StatusCode -eq 200) { $ok++ }
        } catch {
            $total++
        }
        Start-Sleep -Milliseconds 150
    }
    return @{ Total = $total; Ok = $ok }
} -ArgumentList $loginUrl, $probeStopFile

$dumpLeaf = "${devDb}_online_$stamp.dump"
$dumpFile = [System.IO.Path]::Combine($backupsDir, $dumpLeaf)
$mediaLeaf = "${devDb}_media_2am_$stamp.tar.gz"
$mediaFile = [System.IO.Path]::Combine($backupsDir, $mediaLeaf)
$mediaBytes = 0
$mediaHash = ""

$swDump = [System.Diagnostics.Stopwatch]::StartNew()
try {
    # Mid-start synchronous probe to guarantee >= 3 samples even on sub-second dumps
    $midStatus1 = Test-LoginHttp200 -Uri $loginUrl
    $probesTotal++
    if ($midStatus1 -eq 200) { $probes200++ }

    $prev = $ErrorActionPreference
    $ErrorActionPreference = "Continue"
    try {
        & docker exec $pgContainerId pg_dump -U $pgUser -Fc -Z 6 -f "/tmp/$dumpLeaf" $devDb
        if ($LASTEXITCODE -ne 0) { throw "pg_dump failed with exit code $LASTEXITCODE" }

        $midStatus2 = Test-LoginHttp200 -Uri $loginUrl
        $probesTotal++
        if ($midStatus2 -eq 200) { $probes200++ }

        & docker cp "${pgContainerId}:/tmp/$dumpLeaf" $dumpFile
        if ($LASTEXITCODE -ne 0) { throw "docker cp dump failed with exit code $LASTEXITCODE" }
        & docker exec $pgContainerId rm -f "/tmp/$dumpLeaf"
    } finally {
        $ErrorActionPreference = $prev
    }

    if ($IncludeNightlyMedia) {
        Write-Host "Archiving nightly heavy media/filestore volume (read-only online mount)..." -ForegroundColor Cyan
        $backupBindDir = $backupsDir.Replace('\', '/')
        [void](Invoke-DockerCommand -DockerArgs @(
            "run", "--rm",
            "-v", "${FilestoreVolume}:/source_fs:ro",
            "-v", "${backupBindDir}:/backups",
            "postgres:16@sha256:3950ad7c3148ca2175ef1b6c36c9efbf78957ae8fbe8b3a5d7c35af50500382f", "tar", "-czf", "/backups/$mediaLeaf", "-C", "/source_fs", "."
        ))
        $mediaBytes = (Get-Item -LiteralPath $mediaFile).Length
        if ($mediaBytes -le 0) {
            throw "Nightly media archive is empty ($mediaBytes bytes)."
        }
        $mediaHash = (Get-FileHash -LiteralPath $mediaFile -Algorithm SHA256).Hash.ToLowerInvariant()
        [System.IO.File]::WriteAllText("$mediaFile.sha256", "$mediaHash  $mediaLeaf`n", [System.Text.UTF8Encoding]::new($false))
    }
} finally {
    [System.IO.File]::WriteAllText($probeStopFile, "stop", [System.Text.UTF8Encoding]::new($false))
    $jobRes = Receive-Job -Job $pollerJob -Wait -AutoRemoveJob
    if (Test-Path $probeStopFile) { Remove-Item $probeStopFile -Force }
    if ($null -ne $jobRes) {
        $probesTotal += [int]$jobRes.Total
        $probes200 += [int]$jobRes.Ok
    }
}
$swDump.Stop()

# Post-backup HTTP 200 & container continuity verification
$postStatus = Test-LoginHttp200 -Uri $loginUrl
$probesTotal++
if ($postStatus -eq 200) { $probes200++ }

$odooDevIdAfter = (Invoke-DockerCommand -DockerArgs ($composePrefix + @("ps", "-q", $ServiceName))).Output.Trim()
if ($odooDevIdBefore -ne $odooDevIdAfter) {
    throw "$ServiceName container changed during backup! Zero-downtime invariant violated."
}
if ($probes200 -ne $probesTotal -or $probesTotal -lt 3) {
    throw "Continuous HTTP 200 check failed: $probes200 / $probesTotal returned 200 OK."
}

if (-not (Test-Path $dumpFile)) {
    throw "Online dump file missing at $dumpFile."
}
$dumpBytes = (Get-Item $dumpFile).Length
if ($dumpBytes -le 0) {
    throw "Online dump file is empty ($dumpBytes bytes)."
}
$dumpHash = (Get-FileHash -Path $dumpFile -Algorithm SHA256).Hash.ToLowerInvariant()
[System.IO.File]::WriteAllText("$dumpFile.sha256", "$dumpHash  $dumpLeaf`n", [System.Text.UTF8Encoding]::new($false))

# Optional Client-Side AES-256-GCM Encrypted Google Drive Offsite Upload + Verification
$offsiteStatus = "local_only"
$offsiteEncryptedFlag = "0"
$dumpEncHash = ""
$mediaOffsiteStatus = "local_only"
$mediaOffsiteEncryptedFlag = "0"
$mediaEncHash = ""

$localArtifacts.Add("runtime/backups/$dumpLeaf")
if ($IncludeNightlyMedia -and $mediaBytes -gt 0) { $localArtifacts.Add("runtime/backups/$mediaLeaf") }
if ($offsiteRequired -and $offsiteProblem) {
    throw "Required off-site copy not made: $offsiteProblem."
}
if ($offsiteRequired -and $IncludeNightlyMedia -and $mediaBytes -le 0) {
    throw "Required off-site media copy not made: the filestore archive is empty."
}

if (Test-OffsiteConfigured) {
    Write-Host "Encrypting (AES-256-GCM) & syncing online DB backup to $RemoteTarget/hourly_db ..." -ForegroundColor Cyan
    $dumpEncHash = Sync-EncryptedArtifactOffsite -PlainFile $dumpFile -SubFolder "hourly_db"
    $offsiteStatus = "uploaded_verified"
    $offsiteEncryptedFlag = "1"

    if ($IncludeNightlyMedia -and $mediaBytes -gt 0) {
        Write-Host "Encrypting (AES-256-GCM) & syncing nightly media archive to $RemoteTarget/nightly_media ..." -ForegroundColor Cyan
        $mediaEncHash = Sync-EncryptedArtifactOffsite -PlainFile $mediaFile -SubFolder "nightly_media"
        $mediaOffsiteStatus = "uploaded_verified"
        $mediaOffsiteEncryptedFlag = "1"
    }
}

if ($offsiteRequired -and ($offsiteStatus -ne "uploaded_verified" -or ($IncludeNightlyMedia -and $mediaOffsiteStatus -ne "uploaded_verified"))) {
    throw "Required off-site copy not verified (db=$offsiteStatus media=$mediaOffsiteStatus)."
}

$durationSec = [math]::Round($swDump.Elapsed.TotalSeconds, 2)
$dbBackupNote = if ([string]::IsNullOrWhiteSpace($BackupNote)) {
    "Automated scripts/backup-split-online.ps1 zero-downtime MVCC pg_dump ($offsiteStatus)"
} else {
    $BackupNote
}
$mediaBackupNote = if ([string]::IsNullOrWhiteSpace($BackupNote)) {
    "Automated R-24 nightly filestore/media split archive ($mediaOffsiteStatus)"
} else {
    $BackupNote
}
$includeNightlyFlag = if ($IncludeNightlyMedia) { "1" } else { "0" }

$resolvedCompanyXmlId = if (-not [string]::IsNullOrWhiteSpace($CompanyXmlId)) {
    $CompanyXmlId
} elseif ($envMap.ContainsKey("ODOO_BACKUP_COMPANY_XMLID")) {
    $envMap["ODOO_BACKUP_COMPANY_XMLID"]
} else {
    ""
}
$resolvedCompanyName = if (-not [string]::IsNullOrWhiteSpace($CompanyName)) {
    $CompanyName
} elseif ($envMap.ContainsKey("ODOO_BACKUP_COMPANY_NAME")) {
    $envMap["ODOO_BACKUP_COMPANY_NAME"]
} else {
    ""
}
$resolvedOwnerLogin = if (-not [string]::IsNullOrWhiteSpace($OwnerLogin)) {
    $OwnerLogin
} elseif ($envMap.ContainsKey("ODOO_BACKUP_OWNER_LOGIN")) {
    $envMap["ODOO_BACKUP_OWNER_LOGIN"]
} else {
    ""
}

# Record verified alter3d.backup.run ledger entry in target DB (static Python helper; all dynamic inputs passed via env vars)
$recordScript = @'
import os

if 'alter3d.backup.run' in env:
    dump_leaf = os.environ['ALT3D_BKP_DUMP_LEAF']
    dump_bytes = int(os.environ['ALT3D_BKP_DUMP_BYTES'])
    dump_hash = os.environ['ALT3D_BKP_DUMP_SHA256']
    duration_sec = float(os.environ['ALT3D_BKP_DURATION_SEC'])
    probes_total = int(os.environ['ALT3D_BKP_PROBES_TOTAL'])
    probes_200 = int(os.environ['ALT3D_BKP_PROBES_200'])
    offsite_status = os.environ['ALT3D_BKP_OFFSITE_STATUS']
    offsite_encrypted = os.environ.get('ALT3D_BKP_OFFSITE_ENCRYPTED') == '1'
    dump_enc_hash = os.environ.get('ALT3D_BKP_DUMP_ENC_SHA256', '')
    db_note = os.environ['ALT3D_BKP_DB_NOTE']
    include_media = os.environ.get('ALT3D_BKP_INCLUDE_MEDIA') == '1'
    media_leaf = os.environ.get('ALT3D_BKP_MEDIA_LEAF', '')
    media_bytes = int(os.environ.get('ALT3D_BKP_MEDIA_BYTES') or '0')
    media_hash = os.environ.get('ALT3D_BKP_MEDIA_SHA256', '')
    media_offsite_status = os.environ.get('ALT3D_BKP_MEDIA_OFFSITE_STATUS', 'local_only')
    media_offsite_encrypted = os.environ.get('ALT3D_BKP_MEDIA_OFFSITE_ENCRYPTED') == '1'
    media_enc_hash = os.environ.get('ALT3D_BKP_MEDIA_ENC_SHA256', '')
    media_note = os.environ.get('ALT3D_BKP_MEDIA_NOTE', '')
    company_xmlid = os.environ.get('ALT3D_BKP_COMPANY_XMLID', '').strip()
    company_name = os.environ.get('ALT3D_BKP_COMPANY_NAME', '').strip()
    owner_login = os.environ.get('ALT3D_BKP_OWNER_LOGIN', '').strip()

    co_a = None
    if company_xmlid:
        co_a = env.ref(company_xmlid, raise_if_not_found=False)
    if not co_a and company_name:
        co_a = env['res.company'].search([('name', '=', company_name)], limit=1)
    if not co_a:
        co_a = (
            env.ref('alter3d_core.company_alter_3d_print_synthetic', raise_if_not_found=False)
            or env['res.company'].search([], order='id asc', limit=1)
        )

    owner = None
    if owner_login:
        owner = env['res.users'].search([('login', '=', owner_login), ('active', '=', True)], limit=1)
    if not owner:
        owner = env['res.users'].search([('login', '=', 'owner1.synthetic'), ('active', '=', True)], limit=1)
    if not owner:
        grp_owner = env.ref('alter3d_security.group_alter3d_owner', raise_if_not_found=False)
        if grp_owner and co_a:
            owner = env['res.users'].search([
                ('group_ids', 'in', [grp_owner.id]),
                ('company_ids', 'in', [co_a.id]),
                ('active', '=', True),
                ('share', '=', False),
            ], order='id asc', limit=1)
    run_env = env(user=owner.id, su=False) if owner else env
    bkp = run_env['alter3d.backup.run'].with_company(co_a.id).create({
        'company_id': co_a.id,
        'backup_tier': 'online_db_pgdump',
    })
    bkp.action_record_verified_backup(
        artifact_filename=dump_leaf,
        artifact_size_bytes=dump_bytes,
        sha256_checksum=dump_hash,
        duration_sec=duration_sec,
        http_probes_total=probes_total,
        http_probes_200=probes_200,
        offsite_status=offsite_status,
        offsite_encrypted=offsite_encrypted,
        offsite_sha256=dump_enc_hash,
        notes=db_note,
    )
    if include_media and media_bytes > 0:
        wa_media_cnt = (
            env['alter3d.whatsapp.message'].sudo().search_count([
                ('company_id', '=', co_a.id),
                ('document_attachment_id', '!=', False),
            ])
            if 'alter3d.whatsapp.message' in env and co_a
            else 0
        )
        enriched_media_note = f"{media_note} [wa_private_media={wa_media_cnt}]" if media_note else f"wa_private_media={wa_media_cnt}"
        mbkp = run_env['alter3d.backup.run'].with_company(co_a.id).create({
            'company_id': co_a.id,
            'backup_tier': 'nightly_media_2am',
        })
        mbkp.action_record_verified_backup(
            artifact_filename=media_leaf,
            artifact_size_bytes=media_bytes,
            sha256_checksum=media_hash,
            duration_sec=duration_sec,
            http_probes_total=probes_total,
            http_probes_200=probes_200,
            offsite_status=media_offsite_status,
            offsite_encrypted=media_offsite_encrypted,
            offsite_sha256=media_enc_hash,
            notes=enriched_media_note,
        )
    if 'alter3d.system.health.check' in env:
        run_env['alter3d.system.health.check'].run_quick_company_health_check(co_a)
    env.cr.commit()
    print(f'BACKUP_LEDGER_RECORDED ref={bkp.name} offsite={offsite_status}')
else:
    print('BACKUP_LEDGER_SKIPPED_MODULE_NOT_INSTALLED')
'@

$tmpLedgerFile = [System.IO.Path]::Combine($logsDir, ".tmp_backup_ledger_$stamp.py")
$tmpLedgerMount = $tmpLedgerFile.Replace('\', '/')
$prev = $ErrorActionPreference
$ErrorActionPreference = "Continue"
try {
    [System.IO.File]::WriteAllBytes($tmpLedgerFile, [System.Text.UTF8Encoding]::new($false).GetBytes($recordScript.TrimStart([char]0xFEFF)))
    $ledgerOut = & docker compose --env-file $envPath -f $composeFile run --rm --no-deps -T `
        -e "ALT3D_BKP_DB=$devDb" `
        -e "ALT3D_BKP_COMPANY_XMLID=$resolvedCompanyXmlId" `
        -e "ALT3D_BKP_COMPANY_NAME=$resolvedCompanyName" `
        -e "ALT3D_BKP_OWNER_LOGIN=$resolvedOwnerLogin" `
        -e "ALT3D_BKP_DUMP_LEAF=$dumpLeaf" `
        -e "ALT3D_BKP_DUMP_BYTES=$dumpBytes" `
        -e "ALT3D_BKP_DUMP_SHA256=$dumpHash" `
        -e "ALT3D_BKP_DURATION_SEC=$durationSec" `
        -e "ALT3D_BKP_PROBES_TOTAL=$probesTotal" `
        -e "ALT3D_BKP_PROBES_200=$probes200" `
        -e "ALT3D_BKP_OFFSITE_STATUS=$offsiteStatus" `
        -e "ALT3D_BKP_OFFSITE_ENCRYPTED=$offsiteEncryptedFlag" `
        -e "ALT3D_BKP_DUMP_ENC_SHA256=$dumpEncHash" `
        -e "ALT3D_BKP_DB_NOTE=$dbBackupNote" `
        -e "ALT3D_BKP_INCLUDE_MEDIA=$includeNightlyFlag" `
        -e "ALT3D_BKP_MEDIA_LEAF=$mediaLeaf" `
        -e "ALT3D_BKP_MEDIA_BYTES=$mediaBytes" `
        -e "ALT3D_BKP_MEDIA_SHA256=$mediaHash" `
        -e "ALT3D_BKP_MEDIA_OFFSITE_STATUS=$mediaOffsiteStatus" `
        -e "ALT3D_BKP_MEDIA_OFFSITE_ENCRYPTED=$mediaOffsiteEncryptedFlag" `
        -e "ALT3D_BKP_MEDIA_ENC_SHA256=$mediaEncHash" `
        -e "ALT3D_BKP_MEDIA_NOTE=$mediaBackupNote" `
        -v "${tmpLedgerMount}:/tmp/alter3d_backup_ledger.py:ro" `
        $ServiceName sh -c 'exec odoo shell -c /etc/odoo/odoo.conf -d "$ALT3D_BKP_DB" --no-http < /tmp/alter3d_backup_ledger.py' 2>&1 | ForEach-Object { $_.ToString() }
    $ledgerExit = $LASTEXITCODE
} finally {
    if (Test-Path $tmpLedgerFile) { Remove-Item $tmpLedgerFile -Force }
    $ErrorActionPreference = $prev
}
$ledgerClean = Protect-LogText ($ledgerOut -join "`n")
if ($ledgerExit -ne 0 -or $ledgerClean -notmatch 'BACKUP_LEDGER_(RECORDED|SKIPPED)') {
    throw "Failed recording backup run in $devDb (exit=$ledgerExit):`n$ledgerClean"
}

# Final post-ledger HTTP 200 verification
$finalStatus = Test-LoginHttp200 -Uri $loginUrl
if ($finalStatus -ne 200) {
    throw "Post-ledger HTTP check failed at $loginUrl (HTTP $finalStatus)."
}

$resultText = if ($SkipOffsite) { "PASS (local only: -SkipOffsite)" } else { "PASS" }
$summary = @"
ALTER3D R-24 Zero-Downtime Split Backup Proof
Timestamp (UTC)         : $stamp
Target Database         : $devDb
Off-site required       : $offsiteRequired
Online DB Dump          : runtime/backups/$dumpLeaf ($dumpBytes bytes)
Online DB SHA-256       : $dumpHash
Google Drive Offsite    : $offsiteStatus $(if ($dumpEncHash) { "(AES-256-GCM .enc sha256=$dumpEncHash)" } else { "(local_only)" })
Nightly Media Included  : $([bool]$IncludeNightlyMedia) $(if ($IncludeNightlyMedia) { "($mediaBytes bytes, sha256=$mediaHash)" } else { "(DB-only hourly tier)" })
Nightly Media Offsite   : $(if (-not $IncludeNightlyMedia) { "not_included" } elseif ($mediaEncHash) { "$mediaOffsiteStatus (AES-256-GCM .enc sha256=$mediaEncHash)" } else { $mediaOffsiteStatus })
HTTP Probes (/web/login): $probes200 / $probesTotal returned HTTP 200 OK (100% Zero-Downtime)
$ServiceName Restarted  : False (Container continuity verified)
Backup Duration         : ${durationSec}s
Result                  : $resultText
"@

[System.IO.File]::WriteAllText($summaryPath, $summary, [System.Text.UTF8Encoding]::new($false))
Write-Host $summary -ForegroundColor Green
exit 0

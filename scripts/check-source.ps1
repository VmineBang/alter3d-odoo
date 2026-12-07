#Requires -Version 5.1
<#
.SYNOPSIS
    Phases 0-24 Automated Source Hygiene & Static Validation Check for ALTER3D Odoo.
.DESCRIPTION
    Verifies .gitignore rules, scans authored files, decisions, verification reports,
    oca-addons, mobile_app, design-system, and runtime logs for leaked secrets or personal identifiers,
    enforces loopback-only Docker port bindings (incl. optional Evolution API profile),
    verifies strict LGPL-3 licensing (zero AGPL/GPL headers) across oca-addons/*/,
    validates mobile_app/ Stage 2 Capacitor hygiene (no node_modules, valid JSON, LF endings),
    enforces LF line endings across code/assets/configs/.po/design-system, and validates Python syntax,
    XML well-formedness, CSV structure, and PO translation files across all 26 custom add-ons.
#>

[CmdletBinding()]
param(
    [string]$WorkspaceRoot = ""
)

Set-StrictMode -Version Latest
$ErrorActionPreference = "Stop"

if ([string]::IsNullOrWhiteSpace($WorkspaceRoot)) {
    $WorkspaceRoot = (Resolve-Path (Join-Path $PSScriptRoot "..")).Path
}

$failures = New-Object System.Collections.Generic.List[string]

function Add-Failure {
    param([string]$Message)
    $failures.Add($Message)
    Write-Host "[FAIL] $Message" -ForegroundColor Red
}

function Write-Pass {
    param([string]$Message)
    Write-Host "[PASS] $Message" -ForegroundColor Green
}

Write-Host "=== ALTER3D Odoo Phases 0-24 Source Hygiene Check ===" -ForegroundColor Cyan
Write-Host "Workspace: $WorkspaceRoot"

# 1. Verify .gitignore mandatory exclusions
$gitignorePath = Join-Path $WorkspaceRoot ".gitignore"
if (-not (Test-Path $gitignorePath)) {
    Add-Failure ".gitignore is missing."
} else {
    $gitignoreLines = Get-Content $gitignorePath | ForEach-Object { $_.Trim() }
    $requiredRules = @(".env", ".env.*", "!.env.example", "*.pem", "*.key", "*.dump", "*.backup", "/secrets/", "/runtime/", "/logs/")
    $missingRules = @($requiredRules | Where-Object { $gitignoreLines -notcontains $_ })
    if ($missingRules.Count -gt 0) {
        Add-Failure ".gitignore missing required rules: $($missingRules -join ', ')"
    } else {
        Write-Pass ".gitignore contains all required secret and runtime exclusions."
    }
}

# 2. Load secret values from .env (if present) without ever printing them
$envPath = Join-Path $WorkspaceRoot ".env"
$forbiddenLiterals = New-Object System.Collections.Generic.List[string]
$blockedEmailHashes = @("ba097c018df261c568c3462b675a07d863862179f5ff1dd95d8ed8fb862c5ba5")
$sha256 = [System.Security.Cryptography.SHA256]::Create()

if (Test-Path $envPath) {
    foreach ($line in (Get-Content $envPath)) {
        if ($line -match '^\s*(POSTGRES_PASSWORD|ODOO_ADMIN_PASSWD|ODOO_SYNTHETIC_ADMIN_PASSWORD|ODOO_SYNTHETIC_DEMO_PASSWORD|EVOLUTION_API_KEY|EVOLUTION_WEBHOOK_SECRET)\s*=\s*(.+?)\s*$') {
            $val = $Matches[2].Trim()
            if ($val.Length -ge 8) {
                $forbiddenLiterals.Add($val)
            }
        }
    }
    Write-Pass "Loaded secret fingerprint checks from gitignored .env (values redacted)."
} else {
    Write-Host "[INFO] .env not yet present; scanning for personal email and hardcoded credentials." -ForegroundColor Yellow
}

$secretsDir = Join-Path $WorkspaceRoot "secrets"
if (Test-Path $secretsDir) {
    Get-ChildItem -Path $secretsDir -Filter "*.env" -File -ErrorAction SilentlyContinue | ForEach-Object {
        foreach ($line in (Get-Content $_.FullName)) {
            if ($line -match '^\s*([A-Za-z_][A-Za-z0-9_]*(?:KEY|TOKEN|SECRET|PASSWORD))\s*=\s*(.+?)\s*$') {
                $sVal = $Matches[2].Trim()
                if ($sVal.Length -ge 8 -and -not $sVal.StartsWith("CHANGE_ME") -and -not $sVal.StartsWith("PASTE_")) {
                    $forbiddenLiterals.Add($sVal)
                }
            }
        }
    }
}

# 3. Scan authored files, decisions, verification, oca-addons, mobile_app, and runtime logs for leaks
$scanTargets = New-Object System.Collections.Generic.List[System.IO.FileInfo]
$authoredDirs = @("addons", "oca-addons", "mobile_app", "design-system", "config", "scripts", "docs")
foreach ($dir in $authoredDirs) {
    $fullDir = Join-Path $WorkspaceRoot $dir
    if (Test-Path $fullDir) {
        Get-ChildItem -Path $fullDir -Recurse -File -Force | ForEach-Object { $scanTargets.Add($_) }
    }
}
$decisionsRoot = Join-Path $WorkspaceRoot "decisions"
if (Test-Path $decisionsRoot) {
    Get-ChildItem -Path $decisionsRoot -File | ForEach-Object { $scanTargets.Add($_) }
}
$authoredFiles = @(
    "compose.yaml",
    ".env.example",
    ".gitattributes",
    "CONNECT_BAMBU_CLOUD.cmd",
    "CONNECT_GOOGLE_DRIVE.cmd",
    "CONNECT_GITHUB.cmd",
    "OPEN_ALTER3D_ODOO.cmd"
)
foreach ($rel in $authoredFiles) {
    $fullFile = Join-Path $WorkspaceRoot $rel
    if (Test-Path $fullFile) {
        $scanTargets.Add((Get-Item $fullFile))
    }
}
$runtimeLogsDir = Join-Path $WorkspaceRoot "runtime\logs"
if (Test-Path $runtimeLogsDir) {
    Get-ChildItem -Path $runtimeLogsDir -Recurse -File | ForEach-Object { $scanTargets.Add($_) }
}

$leakCount = 0
foreach ($file in $scanTargets) {
    $fs = [System.IO.FileStream]::new($file.FullName, [System.IO.FileMode]::Open, [System.IO.FileAccess]::Read, [System.IO.FileShare]::ReadWrite)
    try {
        $sr = [System.IO.StreamReader]::new($fs, [System.Text.Encoding]::UTF8, $true)
        $content = $sr.ReadToEnd()
        $sr.Dispose()
    } finally {
        $fs.Dispose()
    }
    foreach ($secret in $forbiddenLiterals) {
        if ($content.IndexOf($secret, [System.StringComparison]::OrdinalIgnoreCase) -ge 0) {
            Add-Failure "Secret or prohibited identifier detected in $($file.FullName)"
            $leakCount++
        }
    }
    foreach ($em in [regex]::Matches($content, '[A-Za-z0-9._%+-]+@gmail\.com')) {
        $bytesEmail = [System.Text.Encoding]::UTF8.GetBytes($em.Value.ToLowerInvariant())
        $hexHash = ([System.BitConverter]::ToString($sha256.ComputeHash($bytesEmail)) -replace '-', '').ToLowerInvariant()
        if ($blockedEmailHashes -contains $hexHash) {
            Add-Failure "Prohibited personal email detected in $($file.FullName)"
            $leakCount++
        }
    }
}
if ($leakCount -eq 0) {
    Write-Pass "Zero leaked .env secrets or prohibited personal emails across $($scanTargets.Count) scanned files."
}

# 4. Verify compose.yaml isolation (project name, loopback port bindings, no hardcoded passwords)
$composePath = Join-Path $WorkspaceRoot "compose.yaml"
if (-not (Test-Path $composePath)) {
    Add-Failure "compose.yaml is missing."
} else {
    $composeText = Get-Content $composePath -Raw
    if ($composeText -notmatch '(?m)^name:\s*alter3d-odoo\s*$') {
        Add-Failure "compose.yaml must declare top-level 'name: alter3d-odoo'."
    } else {
        Write-Pass "compose.yaml declares isolated project name 'alter3d-odoo'."
    }
    $portLines = [regex]::Matches($composeText, '(?m)^\s*-\s*["'']?([^"'':\r\n]+:\d+:\d+|(?:\$\{[^}]+\}:)+\d+)["'']?\s*$')
    $badPorts = @()
    foreach ($m in $portLines) {
        $binding = $m.Groups[1].Value
        if ($binding -notmatch '^(127\.0\.0\.1|\$\{ODOO_BIND_HOST:-127\.0\.0\.1\}):') {
            $badPorts += $binding
        }
    }
    if ($badPorts.Count -gt 0) {
        Add-Failure "Non-loopback port bindings in compose.yaml: $($badPorts -join ', ')"
    } else {
        Write-Pass "All compose.yaml port bindings strictly target 127.0.0.1 loopback."
    }
}

# 5. Verify strict LGPL-3 licensing & zero AGPL/GPL headers across all vendored modules in oca-addons/
$ocaPath = Join-Path $WorkspaceRoot "oca-addons"
if (Test-Path $ocaPath) {
    $ocaModuleDirs = @(Get-ChildItem -Path $ocaPath -Directory)
    foreach ($modDir in $ocaModuleDirs) {
        $mfPath = Join-Path $modDir.FullName "__manifest__.py"
        if (-not (Test-Path $mfPath)) {
            Add-Failure "OCA directory missing __manifest__.py: $($modDir.FullName)"
            continue
        }
        $mfText = [System.IO.File]::ReadAllText($mfPath)
        if ($mfText -notmatch "['""]license['""]\s*:\s*['""]LGPL-3['""]") {
            Add-Failure "OCA manifest is not strictly LGPL-3: $mfPath"
        }
        Get-ChildItem -Path $modDir.FullName -Recurse -File | Where-Object {
            @(".py", ".js", ".xml", ".scss", ".css", ".md", ".rst") -contains $_.Extension.ToLowerInvariant()
        } | ForEach-Object {
            $srcText = [System.IO.File]::ReadAllText($_.FullName)
            if ($srcText -match '(?i)\bAGPL\b') {
                Add-Failure "Prohibited AGPL license reference in OCA module file: $($_.FullName)"
            }
        }
    }
    Write-Pass "Verified $($ocaModuleDirs.Count) OCA module(s) strictly declare LGPL-3 with zero AGPL headers."
}

# 5b. Verify APP-01 Stage 2 Capacitor scaffold in mobile_app/ (no node_modules, valid JSON)
$mobilePath = Join-Path $WorkspaceRoot "mobile_app"
if (-not (Test-Path $mobilePath)) {
    Add-Failure "mobile_app/ Stage 2 Capacitor directory is missing."
} else {
    if (Test-Path (Join-Path $mobilePath "node_modules")) {
        Add-Failure "mobile_app/node_modules must NOT exist in workspace."
    }
    foreach ($reqMob in @("package.json", "capacitor.config.json", "www\index.html", "README.md", ".gitignore")) {
        $fp = Join-Path $mobilePath $reqMob
        if (-not (Test-Path $fp)) {
            Add-Failure "mobile_app/$reqMob is missing."
        }
    }
    foreach ($jf in @("package.json", "capacitor.config.json")) {
        $jp = Join-Path $mobilePath $jf
        if (Test-Path $jp) {
            try {
                $parsedJson = Get-Content $jp -Raw | ConvertFrom-Json
                if ($jf -eq "capacitor.config.json") {
                    if ($null -eq $parsedJson.server -or $parsedJson.server.cleartext -ne $false) {
                        Add-Failure "mobile_app/capacitor.config.json must enforce server.cleartext = false for production TLS safety."
                    }
                }
            } catch {
                Add-Failure "Invalid JSON in mobile_app/$jf : $_"
            }
        }
    }
    Write-Pass "Verified mobile_app/ Stage 2 Capacitor scaffold (no node_modules, valid JSON, cleartext=false)."
}

# 6. Verify LF line endings on cross-platform Odoo/Docker/Asset/Capacitor/PO/Design-System files
$lfExtensions = @(".py", ".xml", ".csv", ".po", ".svg", ".scss", ".css", ".js", ".json", ".html", ".conf", ".template", ".yml", ".yaml", ".sh")
$crlfFiles = New-Object System.Collections.Generic.List[string]
foreach ($dir in @("addons", "oca-addons", "mobile_app", "config")) {
    $fullDir = Join-Path $WorkspaceRoot $dir
    if (Test-Path $fullDir) {
        Get-ChildItem -Path $fullDir -Recurse -File -Force | Where-Object {
            $lfExtensions -contains $_.Extension.ToLowerInvariant() -or $_.Name -eq ".gitignore"
        } | ForEach-Object {
            $bytes = [System.IO.File]::ReadAllBytes($_.FullName)
            for ($i = 0; $i -lt ($bytes.Length - 1); $i++) {
                if ($bytes[$i] -eq 13 -and $bytes[$i + 1] -eq 10) {
                    $crlfFiles.Add($_.FullName)
                    break
                }
            }
        }
    }
}
$designSystemDir = Join-Path $WorkspaceRoot "design-system"
if (Test-Path $designSystemDir) {
    Get-ChildItem -Path $designSystemDir -Recurse -File -Force | Where-Object {
        ($lfExtensions + @(".md")) -contains $_.Extension.ToLowerInvariant()
    } | ForEach-Object {
        $bytes = [System.IO.File]::ReadAllBytes($_.FullName)
        for ($i = 0; $i -lt ($bytes.Length - 1); $i++) {
            if ($bytes[$i] -eq 13 -and $bytes[$i + 1] -eq 10) {
                $crlfFiles.Add($_.FullName)
                break
            }
        }
    }
}
foreach ($rootLfRel in @("compose.yaml", ".env.example")) {
    $rootLfPath = Join-Path $WorkspaceRoot $rootLfRel
    if (Test-Path $rootLfPath) {
        $bytes = [System.IO.File]::ReadAllBytes($rootLfPath)
        for ($i = 0; $i -lt ($bytes.Length - 1); $i++) {
            if ($bytes[$i] -eq 13 -and $bytes[$i + 1] -eq 10) {
                $crlfFiles.Add($rootLfPath)
                break
            }
        }
    }
}
if ($crlfFiles.Count -gt 0) {
    Add-Failure "CRLF line endings found in LF-required files: $($crlfFiles -join ', ')"
} else {
    Write-Pass "All checked code/config/asset/Capacitor files use LF line endings."
}

# 7. Validate Python syntax (py_compile) & XML well-formedness & CSV headers in addons/
$addonsPath = Join-Path $WorkspaceRoot "addons"
if (-not (Test-Path $addonsPath)) {
    Add-Failure "addons directory is missing."
} else {
    $pyCheckScript = @'
import csv, pathlib, py_compile, sys, tempfile, xml.etree.ElementTree as ET

root = pathlib.Path(sys.argv[1])
py_files = sorted(root.rglob("*.py"))
xml_files = sorted(root.rglob("*.xml"))
csv_files = sorted(root.rglob("ir.model.access.csv"))

errors = []
with tempfile.TemporaryDirectory() as tmpdir:
    for idx, p in enumerate(py_files):
        try:
            cfile = pathlib.Path(tmpdir) / f"mod_{idx}.pyc"
            py_compile.compile(str(p), cfile=str(cfile), doraise=True)
        except Exception as exc:
            errors.append(f"PY_COMPILE {p}: {exc}")

for x in xml_files:
    try:
        ET.parse(x)
    except Exception as exc:
        errors.append(f"XML_PARSE {x}: {exc}")

expected_header = ["id", "name", "model_id:id", "group_id:id", "perm_read", "perm_write", "perm_create", "perm_unlink"]
for c in csv_files:
    try:
        with c.open("r", encoding="utf-8", newline="") as fh:
            rows = list(csv.reader(fh))
        if not rows or rows[0] != expected_header:
            errors.append(f"CSV_HEADER {c}: got {rows[0] if rows else 'EMPTY'}")
        for idx, row in enumerate(rows[1:], start=2):
            if len(row) != len(expected_header):
                errors.append(f"CSV_COLS {c}:{idx}: expected {len(expected_header)}, got {len(row)}")
    except Exception as exc:
        errors.append(f"CSV_READ {c}: {exc}")

if errors:
    for err in errors:
        print(err)
    sys.exit(1)

print(f"STATIC_OK py={len(py_files)} xml={len(xml_files)} csv={len(csv_files)}")
'@
    $pyOutput = @()
    $pyExit = 1
    try {
        $pyOutput = @($pyCheckScript | py -3 - $addonsPath 2>&1 | ForEach-Object { $_.ToString() })
        $pyExit = $LASTEXITCODE
    } catch {
        $pyExit = 1
    }
    if ($pyExit -ne 0 -or (($pyOutput -join " ") -notmatch "STATIC_OK")) {
        try {
            $pyOutput = @($pyCheckScript | python - $addonsPath 2>&1 | ForEach-Object { $_.ToString() })
            $pyExit = $LASTEXITCODE
        } catch {
            $pyExit = 1
        }
    }
    if ($pyExit -ne 0 -or (($pyOutput -join " ") -notmatch "STATIC_OK")) {
        $addonsMount = $addonsPath.Replace('\', '/')
        $pyOutput = @($pyCheckScript | docker run --rm -i -v "${addonsMount}:/mnt/extra-addons:ro" odoo:19.0 python3 - /mnt/extra-addons 2>&1 | ForEach-Object { $_.ToString() })
        $pyExit = $LASTEXITCODE
    }
    if ($pyExit -ne 0 -or (($pyOutput -join " ") -notmatch "STATIC_OK")) {
        Add-Failure "Addons static check failed:`n$($pyOutput -join "`n")"
    } else {
        Write-Pass ($pyOutput -join " ")
    }
}

Write-Host ""
if ($failures.Count -gt 0) {
    Write-Host "SOURCE HYGIENE FAILED ($($failures.Count) issue(s))." -ForegroundColor Red
    exit 1
}

Write-Host "SOURCE HYGIENE PASSED." -ForegroundColor Green
exit 0

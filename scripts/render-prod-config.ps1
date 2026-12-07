#Requires -Version 5.1
<#
.SYNOPSIS
    Renders config/odoo.prod.conf.template into runtime/config/odoo.prod.conf (SEC-06).
.DESCRIPTION
    Loads production database and admin credentials from .env (never committed),
    enforces least-privilege role separation (SEC-R10 M1: ODOO_DB_USER must never
    equal cluster superuser POSTGRES_USER or EVOLUTION_DB_USER), substitutes
    __ODOO_PROD_DB__, __ODOO_HTTP_INTERFACE__, __ODOO_DB_USER__,
    __ODOO_DB_PASSWORD__, and __ODOO_ADMIN_PASSWD__, verifies zero unresolved
    placeholders remain, writes LF UTF-8 without BOM, and locks Windows ACLs.
#>

[CmdletBinding()]
param(
    [string]$EnvFilePath = "",
    [string]$TemplatePath = "",
    [string]$OutPath = "",
    [string]$ProdDb = "",
    [ValidateSet("", "0.0.0.0", "127.0.0.1")][string]$HttpInterface = ""
)

Set-StrictMode -Version Latest
$ErrorActionPreference = "Stop"

$workspaceRoot = (Resolve-Path (Join-Path $PSScriptRoot "..")).Path
$resolvedEnvPath = if ([string]::IsNullOrWhiteSpace($EnvFilePath)) { [System.IO.Path]::Combine($workspaceRoot, ".env") } else { $EnvFilePath }
$resolvedTemplate = if ([string]::IsNullOrWhiteSpace($TemplatePath)) { [System.IO.Path]::Combine($workspaceRoot, "config", "odoo.prod.conf.template") } else { $TemplatePath }
$resolvedOut = if ([string]::IsNullOrWhiteSpace($OutPath)) { [System.IO.Path]::Combine($workspaceRoot, "runtime", "config", "odoo.prod.conf") } else { $OutPath }

if (-not (Test-Path $resolvedEnvPath)) {
    throw ".env is missing at $resolvedEnvPath."
}
if (-not (Test-Path $resolvedTemplate)) {
    throw "Production template is missing at $resolvedTemplate."
}

# Docker Compose passes these same .env values to postgres and Evolution. Accept only forms both
# read identically (KEY=value, or KEY='literal value') and stop on anything else, naming the
# variable and line but never the value. Compose interpolates $ in unquoted and double-quoted
# values, drops " # comments", and lets a shell variable override the file.
$envMap = @{}
$lineNumber = 0
foreach ($line in (Get-Content $resolvedEnvPath -Encoding UTF8)) {
    $lineNumber++
    if ($line -match '^\s*(#|$)') { continue }
    if ($line -notmatch '^([A-Za-z_][A-Za-z0-9_]*)=(.*)$') {
        throw "Unsupported .env syntax at line ${lineNumber}: use KEY=value or KEY='literal value' (no export, ':' or spaces around =)."
    }
    $name = $Matches[1]
    $raw = $Matches[2].TrimEnd()
    if ($envMap.ContainsKey($name)) {
        throw "Duplicate .env variable $name at line $lineNumber."
    }
    if ($raw.StartsWith("'")) {
        if ($raw.Length -lt 2 -or -not $raw.EndsWith("'") -or $raw.Substring(1, $raw.Length - 2) -match "['\\]") {
            throw "Unsupported quoted value for $name at line ${lineNumber}: close the quote, with no inner quote or backslash and nothing after it."
        }
        $value = $raw.Substring(1, $raw.Length - 2)
    } else {
        if ($raw -match '[\s$]' -or $raw.StartsWith('"')) {
            throw "Ambiguous value for $name at line ${lineNumber}: Docker Compose reads `$, spaces, comments and double quotes differently. Write $name='literal value'."
        }
        $value = $raw
    }
    $shellValue = [Environment]::GetEnvironmentVariable($name)
    if ($null -ne $shellValue -and $shellValue -cne $value) {
        throw "Shell variable $name would override .env in Docker Compose. Run 'unset $name' and retry."
    }
    $envMap[$name] = $value
}

foreach ($req in @("POSTGRES_USER", "ODOO_DB_USER", "ODOO_DB_PASSWORD", "ODOO_ADMIN_PASSWD")) {
    if (-not $envMap.ContainsKey($req) -or [string]::IsNullOrWhiteSpace($envMap[$req]) -or $envMap[$req].StartsWith("CHANGE_ME")) {
        throw "Missing or placeholder .env variable: $req"
    }
}
# Odoo's configuration parser strips surrounding whitespace, so PostgreSQL and Odoo would differ.
foreach ($written in @("ODOO_ADMIN_PASSWD", "ODOO_DB_USER", "ODOO_DB_PASSWORD", "ODOO_PROD_DB")) {
    if ($envMap.ContainsKey($written) -and $envMap[$written] -cne $envMap[$written].Trim()) {
        throw "Value of $written must not start or end with a space."
    }
}

$pgAdminUser = $envMap["POSTGRES_USER"].Trim()
$odooDbUser = $envMap["ODOO_DB_USER"].Trim()
if ($odooDbUser -notmatch '^[A-Za-z_][A-Za-z0-9_]*$') {
    throw "Invalid ODOO_DB_USER '$odooDbUser': only ASCII letters, digits, and underscores starting with a letter/underscore are allowed."
}
if ($odooDbUser.Equals($pgAdminUser, [System.StringComparison]::OrdinalIgnoreCase) -or $odooDbUser.Equals("postgres", [System.StringComparison]::OrdinalIgnoreCase)) {
    throw "SEC-R10 M1 Guard: ODOO_DB_USER ('$odooDbUser') must not equal cluster superuser POSTGRES_USER ('$pgAdminUser') or 'postgres'. Provision a dedicated NOSUPERUSER role (e.g. POSTGRES_USER=alter3d_pg_admin, ODOO_DB_USER=alter3d_odoo)."
}
if ($envMap.ContainsKey("EVOLUTION_DB_USER") -and -not [string]::IsNullOrWhiteSpace($envMap["EVOLUTION_DB_USER"])) {
    $evoDbUser = $envMap["EVOLUTION_DB_USER"].Trim()
    if ($odooDbUser.Equals($evoDbUser, [System.StringComparison]::OrdinalIgnoreCase)) {
        throw "SEC-R10 M1 Guard: ODOO_DB_USER ('$odooDbUser') must not equal EVOLUTION_DB_USER ('$evoDbUser')."
    }
    if ($evoDbUser.Equals($pgAdminUser, [System.StringComparison]::OrdinalIgnoreCase) -or $evoDbUser.Equals("postgres", [System.StringComparison]::OrdinalIgnoreCase)) {
        throw "SEC-R10 M1 Guard: EVOLUTION_DB_USER ('$evoDbUser') must not equal cluster superuser POSTGRES_USER ('$pgAdminUser') or 'postgres'."
    }
}
$resolvedProdDb = if (-not [string]::IsNullOrWhiteSpace($ProdDb)) {
    $ProdDb.Trim()
} elseif ($envMap.ContainsKey("ODOO_PROD_DB") -and -not [string]::IsNullOrWhiteSpace($envMap["ODOO_PROD_DB"])) {
    $envMap["ODOO_PROD_DB"].Trim()
} else {
    throw "Missing production DB name: pass -ProdDb or set ODOO_PROD_DB in .env."
}

if ($resolvedProdDb -notmatch '^[A-Za-z0-9_]+$') {
    throw "Invalid ODOO_PROD_DB '$resolvedProdDb': only ASCII letters, digits, and underscores are allowed for safe dbfilter regex."
}

if ($envMap.ContainsKey("EVOLUTION_DATABASE_URI") -and -not [string]::IsNullOrWhiteSpace($envMap["EVOLUTION_DATABASE_URI"])) {
    $evoUri = $envMap["EVOLUTION_DATABASE_URI"].Trim()
    try {
        $uriObj = [System.Uri]$evoUri
    } catch {
        throw "SEC-R11 NEW-N3 Guard: EVOLUTION_DATABASE_URI is not a valid URI."
    }
    if ($uriObj.Scheme -notin @("postgresql", "postgres") -or [string]::IsNullOrWhiteSpace($uriObj.Host)) {
        throw "SEC-R11 NEW-N3 Guard: EVOLUTION_DATABASE_URI must use postgresql:// or postgres:// with a valid host."
    }
    if ([string]::IsNullOrWhiteSpace($uriObj.UserInfo) -or -not $uriObj.UserInfo.Contains(":")) {
        throw "SEC-R11 NEW-N3 Guard: EVOLUTION_DATABASE_URI must embed user:password credentials matching EVOLUTION_DB_USER and EVOLUTION_DB_PASSWORD."
    }
    $userInfoParts = $uriObj.UserInfo.Split(":", 2)
    $uriUser = [System.Uri]::UnescapeDataString($userInfoParts[0])
    $uriPass = [System.Uri]::UnescapeDataString($userInfoParts[1])
    $uriDb = [System.Uri]::UnescapeDataString($uriObj.AbsolutePath.Trim("/"))
    if ([string]::IsNullOrWhiteSpace($uriUser) -or [string]::IsNullOrWhiteSpace($uriPass) -or [string]::IsNullOrWhiteSpace($uriDb)) {
        throw "SEC-R11 NEW-N3 Guard: EVOLUTION_DATABASE_URI must specify non-empty user, password, and database name."
    }
    if ($uriUser.Equals($pgAdminUser, [System.StringComparison]::OrdinalIgnoreCase) -or $uriUser.Equals("postgres", [System.StringComparison]::OrdinalIgnoreCase) -or $uriUser.Equals($odooDbUser, [System.StringComparison]::OrdinalIgnoreCase)) {
        throw "SEC-R10 M1 Guard: EVOLUTION_DATABASE_URI user ('$uriUser') must be a dedicated NOSUPERUSER role distinct from POSTGRES_USER ('$pgAdminUser') and ODOO_DB_USER ('$odooDbUser')."
    }
    if ($envMap.ContainsKey("EVOLUTION_DB_USER") -and -not [string]::IsNullOrWhiteSpace($envMap["EVOLUTION_DB_USER"])) {
        $expectedEvoUser = $envMap["EVOLUTION_DB_USER"].Trim()
        if (-not $uriUser.Equals($expectedEvoUser, [System.StringComparison]::Ordinal)) {
            throw "SEC-R11 NEW-N3 Guard: EVOLUTION_DATABASE_URI user ('$uriUser') does not match EVOLUTION_DB_USER ('$expectedEvoUser')."
        }
    }
    if ($envMap.ContainsKey("EVOLUTION_DB_PASSWORD") -and -not [string]::IsNullOrWhiteSpace($envMap["EVOLUTION_DB_PASSWORD"])) {
        $expectedEvoPass = $envMap["EVOLUTION_DB_PASSWORD"]
        if (-not $uriPass.Equals($expectedEvoPass, [System.StringComparison]::Ordinal)) {
            throw "SEC-R11 NEW-N3 Guard: EVOLUTION_DATABASE_URI password does not match EVOLUTION_DB_PASSWORD (check URL-encoding and keep both variables in sync)."
        }
    }
    $expectedEvoDb = if ($envMap.ContainsKey("EVOLUTION_PROD_DB") -and -not [string]::IsNullOrWhiteSpace($envMap["EVOLUTION_PROD_DB"])) {
        $envMap["EVOLUTION_PROD_DB"].Trim()
    } else {
        "alter3d_evolution"
    }
    if ($uriDb.Equals($resolvedProdDb, [System.StringComparison]::OrdinalIgnoreCase)) {
        throw "SEC-R11 NEW-N3 Guard: EVOLUTION_DATABASE_URI database ('$uriDb') must not equal ODOO_PROD_DB ('$resolvedProdDb')."
    }
    if (-not $uriDb.Equals($expectedEvoDb, [System.StringComparison]::Ordinal)) {
        throw "SEC-R11 NEW-N3 Guard: EVOLUTION_DATABASE_URI database ('$uriDb') does not match EVOLUTION_PROD_DB ('$expectedEvoDb')."
    }
}

$resolvedHttpInterface = if (-not [string]::IsNullOrWhiteSpace($HttpInterface)) {
    $HttpInterface
} elseif ($envMap.ContainsKey("ODOO_PROD_HTTP_INTERFACE") -and -not [string]::IsNullOrWhiteSpace($envMap["ODOO_PROD_HTTP_INTERFACE"])) {
    $envMap["ODOO_PROD_HTTP_INTERFACE"].Trim()
} else {
    "0.0.0.0"
}

if ($resolvedHttpInterface -notin @("0.0.0.0", "127.0.0.1")) {
    throw "Invalid ODOO_PROD_HTTP_INTERFACE '$resolvedHttpInterface': must be 0.0.0.0 (Docker bridge) or 127.0.0.1 (host loopback)."
}

$rawTemplate = [System.IO.File]::ReadAllText($resolvedTemplate)
$rendered = $rawTemplate.
    Replace("__ODOO_ADMIN_PASSWD__", $envMap["ODOO_ADMIN_PASSWD"]).
    Replace("__ODOO_DB_USER__", $odooDbUser).
    Replace("__ODOO_DB_PASSWORD__", $envMap["ODOO_DB_PASSWORD"]).
    Replace("__ODOO_PROD_DB__", $resolvedProdDb).
    Replace("__ODOO_HTTP_INTERFACE__", $resolvedHttpInterface).
    Replace("`r`n", "`n")

if ($rendered -match '__[A-Z0-9_]+__') {
    throw "Unresolved placeholder remains in rendered production config: $($Matches[0])"
}

$outDir = Split-Path -Parent $resolvedOut
if (-not [string]::IsNullOrWhiteSpace($outDir) -and -not (Test-Path $outDir)) {
    New-Item -ItemType Directory -Path $outDir -Force | Out-Null
}

[System.IO.File]::WriteAllText($resolvedOut, $rendered, [System.Text.UTF8Encoding]::new($false))

$isWinHost = ($PSVersionTable.PSEdition -eq "Desktop") -or ([bool](Get-Variable -Name IsWindows -ValueOnly -ErrorAction SilentlyContinue))
if ($isWinHost) {
    $currentUser = [System.Security.Principal.WindowsIdentity]::GetCurrent().Name
    if ([string]::IsNullOrWhiteSpace($currentUser)) {
        throw "Unable to determine Windows identity for ACL lock on $resolvedOut."
    }
    $prev = $ErrorActionPreference
    $ErrorActionPreference = "Continue"
    try {
        $icaclsOut = & icacls $resolvedOut /inheritance:r /grant:r "${currentUser}:(F)" 2>&1
        $icaclsCode = $LASTEXITCODE
    } finally {
        $ErrorActionPreference = $prev
    }
    if ($icaclsCode -ne 0) {
        throw "icacls failed locking ACL on $resolvedOut (exit=$icaclsCode): $($icaclsOut -join ' ')"
    }
}

Write-Host "[OK] Rendered production Odoo config to $resolvedOut (db=$resolvedProdDb, http_interface=$resolvedHttpInterface)" -ForegroundColor Green
exit 0

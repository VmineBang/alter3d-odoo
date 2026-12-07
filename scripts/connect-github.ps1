$ErrorActionPreference = 'Stop'

$repoRoot = Split-Path -Parent $PSScriptRoot
Set-Location $repoRoot

$machinePath = [System.Environment]::GetEnvironmentVariable('Path', 'Machine')
$userPath = [System.Environment]::GetEnvironmentVariable('Path', 'User')
$ghProgramFiles = Join-Path $env:ProgramFiles 'GitHub CLI'
$ghLocalApp = Join-Path $env:LOCALAPPDATA 'Programs\GitHub CLI'
$localGhBin = Join-Path $repoRoot 'runtime\tools\gh\bin'
$env:Path = @($ghProgramFiles, $ghLocalApp, $localGhBin, $machinePath, $userPath) -join ';'

function Invoke-ExternalQuiet {
    param(
        [string]$ExePath,
        [string[]]$Arguments
    )
    $prev = $ErrorActionPreference
    $ErrorActionPreference = 'Continue'
    try {
        & $ExePath @Arguments *> $null
        return [int]$LASTEXITCODE
    } finally {
        $ErrorActionPreference = $prev
    }
}

function Invoke-GitPushInteractive {
    param([string]$RepoSlugOrUrl)
    $originUrl = ''
    $prev = $ErrorActionPreference
    $ErrorActionPreference = 'Continue'
    try {
        $originUrl = (& git remote get-url origin 2>$null | Out-String).Trim()
    } finally {
        $ErrorActionPreference = $prev
    }

    if (-not $originUrl) {
        if ($RepoSlugOrUrl -notmatch '^https://') {
            $user = $RepoSlugOrUrl.Trim().Trim('/')
            $originUrl = "https://github.com/$user/alter3d-odoo.git"
        } else {
            $originUrl = $RepoSlugOrUrl.Trim()
        }
        Write-Host ("Adding remote origin -> $originUrl") -ForegroundColor Yellow
        $prevAdd = $ErrorActionPreference
        $ErrorActionPreference = 'Continue'
        try {
            & git remote add origin $originUrl 2>&1 | Out-Host
            [int]$addCode = $LASTEXITCODE
        } finally {
            $ErrorActionPreference = $prevAdd
        }
        if ($addCode -ne 0) {
            return [int]$addCode
        }
    } else {
        Write-Host ("Using existing remote origin -> $originUrl") -ForegroundColor Cyan
    }

    Write-Host 'Pushing main to GitHub via Git Credential Manager (if browser popup opens, click Authorize / Sign in)...' -ForegroundColor Green
    $prevPush = $ErrorActionPreference
    $ErrorActionPreference = 'Continue'
    try {
        & git push -u origin main 2>&1 | Out-Host
        [int]$pushCode = $LASTEXITCODE
    } finally {
        $ErrorActionPreference = $prevPush
    }
    return [int]$pushCode
}

Write-Host '=== ALTER3D Odoo -> Private GitHub Sync ===' -ForegroundColor Cyan

Write-Host '1/4 Running pre-push hygiene & secret scan...' -ForegroundColor Cyan
& powershell -NoProfile -ExecutionPolicy Bypass -File (Join-Path $PSScriptRoot 'check-source.ps1')
if ($LASTEXITCODE -ne 0) {
    Write-Host 'Hygiene check failed. Aborting push so no sensitive or malformed file leaves this PC.' -ForegroundColor Red
    exit $LASTEXITCODE
}

$prevGit = $ErrorActionPreference
$ErrorActionPreference = 'Continue'
$dirty = & git status --short
$configuredOrigin = (& git remote get-url origin 2>$null | Out-String).Trim()
$ErrorActionPreference = $prevGit

if ($dirty) {
    Write-Host 'WARNING: Uncommitted workspace changes exist:' -ForegroundColor Yellow
    $dirty | ForEach-Object { Write-Host ('  ' + $_) }
    Write-Host 'Only already-committed local Git history will be pushed.' -ForegroundColor Yellow
}

# Fast path: when 'origin' remote is already configured, push directly via Git Credential Manager
# BEFORE ever invoking 'gh auth status' or 'gh auth login --web' (avoids unnecessary device-code screen).
if ($configuredOrigin) {
    Write-Host ("2/4 Existing GitHub remote detected -> $configuredOrigin") -ForegroundColor Cyan
    Write-Host '3/4 Pushing main directly via Git Credential Manager (skipping GitHub CLI device code)...' -ForegroundColor Cyan
    $directPushExit = Invoke-GitPushInteractive -RepoSlugOrUrl $configuredOrigin
    if ($directPushExit -eq 0) {
        Write-Host '4/4 Sync complete! Your private repository is up to date.' -ForegroundColor Green
        exit 0
    }
    Write-Host ("Direct Git push returned exit code $directPushExit; falling back to GitHub CLI setup check...") -ForegroundColor Yellow
}

$ghCmd = Get-Command gh -ErrorAction SilentlyContinue
$ghExe = if ($ghCmd) { $ghCmd.Source } else { '' }

if ($ghExe) {
    Write-Host ('Using: ' + (& $ghExe --version | Select-Object -First 1))
    Write-Host '2/4 Checking GitHub CLI session (new PC / unconfigured origin setup)...' -ForegroundColor Cyan
    $authCode = Invoke-ExternalQuiet -ExePath $ghExe -Arguments @('auth', 'status')
    if ($authCode -ne 0) {
        Write-Host ''
        Write-Host '=========================================================================' -ForegroundColor Yellow
        Write-Host '  IMPORTANT - WHERE TO FIND YOUR GITHUB 8-CHARACTER CODE (XXXX-XXXX):' -ForegroundColor Yellow
        Write-Host '  GitHub prints the one-time code (e.g. ABCD-1234) RIGHT HERE IN THIS' -ForegroundColor Yellow
        Write-Host '  TERMINAL WINDOW on the line "! First copy your one-time code: XXXX-XXXX".' -ForegroundColor Yellow
        Write-Host '  GitHub NEVER sends this code via email, SMS, or phone authenticator app!' -ForegroundColor Yellow
        Write-Host '  1. Copy the XXXX-XXXX code printed right below in this terminal window.' -ForegroundColor Yellow
        Write-Host '  2. Press ENTER -> Chrome opens https://github.com/login/device.' -ForegroundColor Yellow
        Write-Host '  3. Paste that XXXX-XXXX code in Chrome and click Authorize.' -ForegroundColor Yellow
        Write-Host '  (Or press Ctrl+C to skip gh CLI and use 1-Click Chrome Git Push fallback.)' -ForegroundColor DarkYellow
        Write-Host '=========================================================================' -ForegroundColor Yellow
        Write-Host ''

        $prevAuth = $ErrorActionPreference
        $ErrorActionPreference = 'Continue'
        try {
            & $ghExe auth login --hostname github.com --git-protocol https --web
            $loginCode = $LASTEXITCODE
        } finally {
            $ErrorActionPreference = $prevAuth
        }

        if ($loginCode -ne 0) {
            Write-Host 'GitHub CLI device login did not complete. Switching to 1-Click Chrome Fallback (Git Credential Manager)...' -ForegroundColor Yellow
            $ghExe = ''
        }
    }
}

if ($ghExe) {
    $prevUser = $ErrorActionPreference
    $ErrorActionPreference = 'Continue'
    $ghUser = (& $ghExe api user -q '.login' 2>$null | Out-String).Trim()
    $ErrorActionPreference = $prevUser

    if (-not $ghUser) {
        Write-Host 'Could not fetch GitHub username via gh CLI; switching to Git Credential Manager fallback...' -ForegroundColor Yellow
        $ghExe = ''
    } else {
        Write-Host ("Authenticated as GitHub user: $ghUser") -ForegroundColor Green
        Write-Host '3/4 Ensuring private repository exists and pushing main...' -ForegroundColor Cyan
        $repoName = 'alter3d-odoo'
        $prevRemote = $ErrorActionPreference
        $ErrorActionPreference = 'Continue'
        $originUrl = (& git remote get-url origin 2>$null | Out-String).Trim()
        $ErrorActionPreference = $prevRemote

        $pushExit = 1
        if (-not $originUrl) {
            $viewCode = Invoke-ExternalQuiet -ExePath $ghExe -Arguments @('repo', 'view', "$ghUser/$repoName")
            $prevPush2 = $ErrorActionPreference
            $ErrorActionPreference = 'Continue'
            try {
                if ($viewCode -eq 0) {
                    $targetUrl = "https://github.com/$ghUser/$repoName.git"
                    Write-Host ("Linking existing private repo $targetUrl ...") -ForegroundColor Yellow
                    & git remote add origin $targetUrl
                    & git push -u origin main
                    $pushExit = $LASTEXITCODE
                } else {
                    Write-Host ("Creating private GitHub repo $ghUser/$repoName and pushing main...") -ForegroundColor Green
                    & $ghExe repo create $repoName --private --source . --remote origin --push --description 'ALTER3D ERP on Odoo 19.0 Community (isolated workspace)'
                    $pushExit = $LASTEXITCODE
                }
            } finally {
                $ErrorActionPreference = $prevPush2
            }
        } else {
            $pushExit = Invoke-GitPushInteractive -RepoSlugOrUrl $originUrl
        }

        if ($pushExit -eq 0) {
            Write-Host '4/4 Sync complete! Your private repository is up to date.' -ForegroundColor Green
            exit 0
        }
        Write-Host 'gh push returned non-zero; trying standard git push via Git Credential Manager...' -ForegroundColor Yellow
    }
}

Write-Host '=== 1-Click Chrome Fallback (Git Credential Manager) ===' -ForegroundColor Cyan
$prevOriginCheck = $ErrorActionPreference
$ErrorActionPreference = 'Continue'
$existingOrigin = (& git remote get-url origin 2>$null | Out-String).Trim()
$ErrorActionPreference = $prevOriginCheck

if (-not $existingOrigin) {
    Write-Host 'Opening GitHub "New Private Repository" page in your browser...' -ForegroundColor Yellow
    Start-Process 'https://github.com/new?name=alter3d-odoo&visibility=private'
    Write-Host '1. In Chrome, make sure "Private" is selected and click "Create repository".' -ForegroundColor Yellow
    $inputUser = Read-Host '2. Enter your GitHub username (or paste the https://github.com/.../alter3d-odoo.git URL)'
    if (-not $inputUser) {
        Write-Host 'No GitHub username/URL provided. Aborting.' -ForegroundColor Red
        exit 1
    }
    $fallbackExit = Invoke-GitPushInteractive -RepoSlugOrUrl $inputUser
} else {
    $fallbackExit = Invoke-GitPushInteractive -RepoSlugOrUrl $existingOrigin
}

if ($fallbackExit -ne 0) {
    Write-Host 'Git push failed. Check internet connection and Chrome GitHub authorization.' -ForegroundColor Red
    exit $fallbackExit
}

Write-Host '4/4 Sync complete! Your private repository is up to date.' -ForegroundColor Green
exit 0

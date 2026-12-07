@echo off
setlocal
cd /d "%~dp0"
echo Checking ALTER3D Odoo 19.0 local server on http://127.0.0.1:28069 ...
powershell -NoProfile -ExecutionPolicy Bypass -Command "$ok = $false; try { $r = Invoke-WebRequest -UseBasicParsing -TimeoutSec 3 'http://127.0.0.1:28069/web/login'; if ($r.StatusCode -eq 200) { $ok = $true } } catch {}; if (-not $ok) { Write-Host 'Starting alter3d-odoo Docker stack...' -ForegroundColor Yellow; & '%~dp0scripts\up.ps1'; if ($LASTEXITCODE -ne 0) { exit $LASTEXITCODE } } else { Write-Host 'Server is already running.' -ForegroundColor Green }"
if errorlevel 1 (
    echo Failed to start alter3d-odoo. Check Docker Desktop and runtime logs.
    pause
    exit /b 1
)
echo.
echo Opening http://127.0.0.1:28069/web/login in your default browser...
echo Note: Local dev credentials live in your private .env file (never committed to Git).
start "" "http://127.0.0.1:28069/web/login"

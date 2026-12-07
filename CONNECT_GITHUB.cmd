@echo off
setlocal
cd /d "%~dp0"
echo Launching ALTER3D Odoo private GitHub setup & sync...
powershell -NoProfile -ExecutionPolicy Bypass -File "%~dp0scripts\connect-github.ps1"
set "EXIT_CODE=%ERRORLEVEL%"
echo.
if not "%EXIT_CODE%"=="0" (
    echo Sync exited with error code %EXIT_CODE%.
) else (
    echo Done. You can safely close this window.
)
pause
exit /b %EXIT_CODE%

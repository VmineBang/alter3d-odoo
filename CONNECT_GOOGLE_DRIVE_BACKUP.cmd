@echo off
setlocal
powershell.exe -NoProfile -ExecutionPolicy Bypass -File "%~dp0scripts\connect-google-drive-backup.ps1" %*
set "EXIT_CODE=%ERRORLEVEL%"
if not "%EXIT_CODE%"=="0" (
    echo.
    echo [ERROR] Google Drive encrypted backup setup exited with code %EXIT_CODE%.
    pause
    exit /b %EXIT_CODE%
)
echo.
echo [OK] Google Drive AES-256-GCM encrypted backup is connected and verified.
pause
exit /b 0

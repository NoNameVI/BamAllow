@echo off
setlocal
powershell.exe -NoProfile -ExecutionPolicy Bypass -File "%~dp0start_remote.ps1" -Uninstall %*
if errorlevel 1 (
    echo.
    echo [!] Go cai dat dung voi ma loi %errorlevel%.
    pause
    exit /b %errorlevel%
)
echo.
pause
endlocal

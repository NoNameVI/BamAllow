@echo off
setlocal
powershell.exe -NoProfile -ExecutionPolicy Bypass -File "%~dp0start_remote.ps1" %*
if errorlevel 1 (
    echo.
    echo [!] Chuong trinh dung voi ma loi %errorlevel%.
    pause
)
endlocal

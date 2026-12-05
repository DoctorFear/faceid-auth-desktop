@echo off
chcp 65001 >nul
:: Tu dong yeu cau quyen Administrator (UAC) neu chua co
net session >nul 2>&1
if %errorLevel% neq 0 (
    echo [*] Dang yeu cau quyen Administrator de cai dat Credential Provider...
    powershell -NoProfile -Command "(New-Object -ComObject Shell.Application).ShellExecute('%~f0', '', '', 'runas', 1)"
    exit /b
)

reg delete "HKLM\SOFTWARE\FaceIDHybrid" /v FallbackPassword /f >nul 2>&1
powershell -NoProfile -ExecutionPolicy Bypass -File "%~dp0platforms\windows\credential_provider\install_win_credential_provider.ps1"
if %errorLevel% neq 0 (
    echo.
    echo [!] Co loi xay ra trong qua trinh cai dat. Nhan phim bat ky de dong...
    pause >nul
)

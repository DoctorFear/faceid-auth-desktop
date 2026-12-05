$ErrorActionPreference = "Stop"
$here = Split-Path -Parent $MyInvocation.MyCommand.Path
# Duong dan project goc: di len 3 cap (credential_provider -> windows -> platforms -> faceid-auth-desktop)
$projectRoot = Split-Path -Parent (Split-Path -Parent (Split-Path -Parent $here))

Write-Host "==========================================================" -ForegroundColor Cyan
Write-Host "  CAI DAT WINDOWS CREDENTIAL PROVIDER & AUTO-START DAEMON " -ForegroundColor Cyan
Write-Host "==========================================================" -ForegroundColor Cyan

# 1. Giu nguyen mat khau Windows that cua nguoi dung (KHONG ep dat ve 123456) & don dep gia tri cu neu co
$currentUser = $env:USERNAME
Write-Host "[1/5] Giu nguyen mat khau Windows cua '$currentUser' (lien ket trong Dashboard qua LSA Secret)..." -ForegroundColor Yellow
Remove-ItemProperty -Path "HKLM:\SOFTWARE\FaceIDHybrid" -Name "FallbackPassword" -ErrorAction SilentlyContinue

# 2. Copy SampleV2CredentialProvider.dll vao C:\Windows\System32 (ho tro doi ten file cu neu dang bi Windows giu)
$dllSrc = Join-Path $here "SampleV2CredentialProvider.dll"
$dllDst = "C:\Windows\System32\SampleV2CredentialProvider.dll"
$dllOld = "C:\Windows\System32\SampleV2CredentialProvider.dll.old"
Write-Host "[2/5] Dang copy SampleV2CredentialProvider.dll vao C:\Windows\System32..." -ForegroundColor Yellow
Remove-Item $dllOld -Force -ErrorAction SilentlyContinue
try {
    Copy-Item -Path $dllSrc -Destination $dllDst -Force
} catch {
    if (Test-Path $dllDst) {
        Move-Item -Path $dllDst -Destination $dllOld -Force
        Copy-Item -Path $dllSrc -Destination $dllDst -Force
    } else {
        throw
    }
}

# 3. Dang ky Registry cho Credential Provider
$regFile = Join-Path $here "register.reg"
Write-Host "[3/5] Dang dang ky Registry (register.reg) voi Windows LogonUI..." -ForegroundColor Yellow
reg import $regFile

# 4. Khoa quyen NTFS cho cac thu muc nhay cam (data\embeddings, config, models, core, BaymaxFaceID keys) & ky HMAC config
$embDir = Join-Path $projectRoot "data\embeddings"
if (Test-Path $embDir) {
    Write-Host "[4/5] Dang khoa quyen NTFS cho thu muc template: $embDir..." -ForegroundColor Yellow
    icacls $embDir /inheritance:r /grant:r "SYSTEM:(OI)(CI)F" "Administrators:(OI)(CI)F" "${currentUser}:(OI)(CI)F" | Out-Null
}
$cfgDir = Join-Path $projectRoot "config"
if (Test-Path $cfgDir) {
    Write-Host "    [+] Khoa quyen NTFS thu muc cau hinh (chan user khac): $cfgDir" -ForegroundColor Cyan
    icacls $cfgDir /inheritance:r /grant:r "SYSTEM:(OI)(CI)F" "Administrators:(OI)(CI)F" "${currentUser}:(OI)(CI)F" "Users:(OI)(CI)RX" | Out-Null
}
foreach ($roDirName in @("models", "core")) {
    $roDir = Join-Path $projectRoot $roDirName
    if (Test-Path $roDir) {
        Write-Host "    [+] Khoa quyen ghi NTFS (chi SYSTEM/Administrators duoc sua): $roDir" -ForegroundColor Cyan
        icacls $roDir /inheritance:r /grant:r "SYSTEM:(OI)(CI)F" "Administrators:(OI)(CI)F" "Users:(OI)(CI)RX" | Out-Null
    }
}
$keyDir = Join-Path $env:PROGRAMDATA "BaymaxFaceID"
if (Test-Path $keyDir) {
    Write-Host "    [+] Khoa quyen NTFS cho thu muc khoa HMAC/IPC: $keyDir" -ForegroundColor Cyan
    icacls $keyDir /inheritance:r /grant:r "SYSTEM:(OI)(CI)F" "Administrators:(OI)(CI)F" "${currentUser}:(OI)(CI)F" | Out-Null
}
$pyExe = Join-Path $projectRoot "venv\Scripts\python.exe"
if (Test-Path $pyExe) {
    $prevPref = $ErrorActionPreference
    $ErrorActionPreference = "Continue"
    & $pyExe -c "import sys; sys.path.insert(0, r'$projectRoot'); from core.security import sign_config_file; sign_config_file(r'$projectRoot\config\config.json'); sign_config_file(r'$projectRoot\config\policy.json')"
    $ErrorActionPreference = $prevPref
}

# 5. Dang ky Scheduled Task 0s delay (tu dong kiem tra Session 0 Camera de chon AtStartup hoac AtLogon an toan 100%)
$pyExe = Join-Path $projectRoot "venv\Scripts\python.exe"
$pywExe = Join-Path $projectRoot "venv\Scripts\pythonw.exe"
$daemonScript = Join-Path $projectRoot "daemon.py"
if (Test-Path $pywExe) {
    Write-Host "[5/5] Dang cau hinh Scheduled Task 'FaceID_Hybrid_Daemon' (0s delay, Priority Normal)..." -ForegroundColor Yellow
    $prevPref = $ErrorActionPreference
    $ErrorActionPreference = "Continue"
    & $pyExe (Join-Path $projectRoot "scripts\faceidctl") stop *> $null
    $ErrorActionPreference = $prevPref

    $action = New-ScheduledTaskAction -Execute $pywExe -Argument "`"$daemonScript`"" -WorkingDirectory $projectRoot
    $settings = New-ScheduledTaskSettingsSet -AllowStartIfOnBatteries -DontStopIfGoingOnBatteries -StartWhenAvailable -ExecutionTimeLimit ([TimeSpan]::Zero) -Priority 4

    # Thu che do AtStartup (SYSTEM - chay ngay khi bat may truoc ca man hinh Login) va test thu Camera trong Session 0
    $camTestFile = Join-Path $env:TEMP "baymax_s0_cam.txt"
    Remove-Item $camTestFile -Force -ErrorAction SilentlyContinue
    $testAction = New-ScheduledTaskAction -Execute $pyExe -Argument "-c `"import cv2; cap=cv2.VideoCapture(0, cv2.CAP_MSMF); ok = cap.isOpened() and cap.read()[0]; cap.release(); open(r'$camTestFile','w').write('OK' if ok else 'FAIL')`"" -WorkingDirectory $projectRoot
    $sysPrincipal = New-ScheduledTaskPrincipal -UserId "SYSTEM" -LogonType ServiceAccount -RunLevel Highest
    Register-ScheduledTask -TaskName "FaceID_S0_CamProbe" -Action $testAction -Principal $sysPrincipal -Settings $settings -Force | Out-Null
    Start-ScheduledTask -TaskName "FaceID_S0_CamProbe"
    $probeDeadline = (Get-Date).AddSeconds(6)
    while (-not (Test-Path $camTestFile) -and (Get-Date) -lt $probeDeadline) { Start-Sleep -Milliseconds 200 }
    Unregister-ScheduledTask -TaskName "FaceID_S0_CamProbe" -Confirm:$false -ErrorAction SilentlyContinue
    $s0CamOk = (Test-Path $camTestFile) -and ((Get-Content $camTestFile -Raw).Trim() -eq "OK")
    Remove-Item $camTestFile -Force -ErrorAction SilentlyContinue

    if ($s0CamOk) {
        Write-Host "    [+] Webcam hoat dong tot o Session 0 -> Bat AtStartup (san sang truoc ca man hinh Login!)" -ForegroundColor Green
        $trigBoot = New-ScheduledTaskTrigger -AtStartup
        $trigLogon = New-ScheduledTaskTrigger -AtLogon
        Register-ScheduledTask -TaskName "FaceID_Hybrid_Daemon" -Action $action -Trigger @($trigBoot, $trigLogon) -Settings $settings -Principal $sysPrincipal -Force | Out-Null
    } else {
        Write-Host "    [!] Driver Webcam yeu cau User Session -> Bat AtLogon tuc thi (0s delay ngay khi vao Desktop!)" -ForegroundColor Cyan
        $trigLogon = New-ScheduledTaskTrigger -AtLogon -User $currentUser
        $usrPrincipal = New-ScheduledTaskPrincipal -UserId $currentUser -LogonType Interactive -RunLevel Highest
        Register-ScheduledTask -TaskName "FaceID_Hybrid_Daemon" -Action $action -Trigger $trigLogon -Settings $settings -Principal $usrPrincipal -Force | Out-Null
    }

    Remove-ItemProperty -Path "HKCU:\Software\Microsoft\Windows\CurrentVersion\Run" -Name "FaceIDHybridDaemon" -ErrorAction SilentlyContinue
    Start-ScheduledTask -TaskName "FaceID_Hybrid_Daemon"
}

Write-Host "`n[+] HOAN TAT CAI DAT WINDOWS CREDENTIAL PROVIDER!" -ForegroundColor Green
Start-Sleep -Seconds 1

<#
.SYNOPSIS
    1-click Windows launcher for Antigravity 2.0 Telegram Remote Control.
.DESCRIPTION
    1. Reads .env for CDP_HOST / CDP_PORT / ANTIGRAVITY_EXE.
    2. Verifies localhost CDP connectivity or launches Antigravity 2.0 with --remote-debugging-port.
    3. Runs `uv run agy-remote run` (or `-Inspect` / `-Doctor`).
#>
param(
    [switch]$Inspect,
    [switch]$Doctor,
    [switch]$Uninstall,
    [switch]$Yes,
    [switch]$KeepEnv,
    [switch]$RestartClean
)

$ErrorActionPreference = 'Stop'
$ProjectRoot = Split-Path -Parent $MyInvocation.MyCommand.Path
Set-Location $ProjectRoot

function Read-DotEnv {
    param([string]$Path)
    $map = @{}
    if (-not (Test-Path $Path)) { return $map }
    foreach ($line in Get-Content -Path $Path -Encoding UTF8) {
        $trimmed = $line.Trim()
        if (-not $trimmed -or $trimmed.StartsWith('#')) { continue }
        $idx = $trimmed.IndexOf('=')
        if ($idx -le 0) { continue }
        $k = $trimmed.Substring(0, $idx).Trim()
        $v = $trimmed.Substring($idx + 1).Trim().Trim('"').Trim("'")
        $map[$k] = $v
    }
    return $map
}

function Test-CdpReady {
    param([string]$HostName, [int]$Port)
    try {
        $resp = Invoke-WebRequest -Uri "http://${HostName}:${Port}/json/list" -UseBasicParsing -TimeoutSec 2
        return ($resp.StatusCode -eq 200)
    } catch {
        return $false
    }
}

function Find-AntigravityExe {
    param(
        [string]$ConfiguredPath,
        [string]$RunningPath
    )
    if ($ConfiguredPath -and (Test-Path $ConfiguredPath)) {
        return $ConfiguredPath
    }
    if ($RunningPath -and (Test-Path $RunningPath)) {
        return $RunningPath
    }

    $candidates = @(
        "$env:LOCALAPPDATA\Programs\Antigravity\Antigravity.exe",
        "$env:LOCALAPPDATA\Programs\Google\Antigravity\Antigravity.exe",
        "$env:LOCALAPPDATA\Programs\Google Antigravity\Antigravity.exe",
        "$env:LOCALAPPDATA\Antigravity\Antigravity.exe",
        "$env:LOCALAPPDATA\Google\Antigravity\Antigravity.exe",
        "$env:ProgramFiles\Antigravity\Antigravity.exe",
        "$env:ProgramFiles\Google\Antigravity\Antigravity.exe",
        "${env:ProgramFiles(x86)}\Antigravity\Antigravity.exe",
        "${env:ProgramFiles(x86)}\Google\Antigravity\Antigravity.exe"
    )
    foreach ($p in $candidates) {
        if ($p -and (Test-Path $p)) { return $p }
    }

    # Check PATH for Antigravity.exe
    $cmd = Get-Command "Antigravity.exe" -ErrorAction SilentlyContinue | Select-Object -First 1
    if ($cmd -and $cmd.Source -and (Test-Path $cmd.Source)) {
        return $cmd.Source
    }

    # Check Windows Uninstall registry keys
    $regRoots = @(
        "HKCU:\Software\Microsoft\Windows\CurrentVersion\Uninstall\*",
        "HKLM:\Software\Microsoft\Windows\CurrentVersion\Uninstall\*",
        "HKLM:\Software\WOW6432Node\Microsoft\Windows\CurrentVersion\Uninstall\*"
    )
    foreach ($root in $regRoots) {
        $entries = Get-ItemProperty -Path $root -ErrorAction SilentlyContinue |
            Where-Object { $_.DisplayName -like "*Antigravity*" }
        foreach ($entry in $entries) {
            if ($entry.InstallLocation) {
                $exe = Join-Path $entry.InstallLocation "Antigravity.exe"
                if (Test-Path $exe) { return $exe }
            }
            if ($entry.DisplayIcon) {
                $iconPath = ($entry.DisplayIcon -split ',')[0].Trim('"')
                if ($iconPath -and $iconPath.ToLower().EndsWith('.exe') -and (Test-Path $iconPath)) {
                    return $iconPath
                }
            }
        }
    }

    # Fallback: resolve Start Menu and Desktop shortcuts mentioning Antigravity
    $shortcutDirs = @(
        "$env:APPDATA\Microsoft\Windows\Start Menu\Programs",
        "$env:ProgramData\Microsoft\Windows\Start Menu\Programs",
        "$env:USERPROFILE\Desktop",
        "$env:PUBLIC\Desktop"
    )
    $wsh = New-Object -ComObject WScript.Shell
    foreach ($dir in $shortcutDirs) {
        if (-not (Test-Path $dir)) { continue }
        $links = Get-ChildItem -Path $dir -Recurse -Filter "*Antigravity*.lnk" -ErrorAction SilentlyContinue
        foreach ($lnk in $links) {
            try {
                $target = $wsh.CreateShortcut($lnk.FullName).TargetPath
                if ($target -and (Test-Path $target) -and $target.ToLower().EndsWith('.exe')) {
                    return $target
                }
            } catch {}
        }
    }
    return $null
}

$envMap = Read-DotEnv -Path (Join-Path $ProjectRoot '.env')

function Ensure-UvAvailable {
    if (Get-Command 'uv' -ErrorAction SilentlyContinue) { return $true }
    foreach ($candidate in @("$env:USERPROFILE\.local\bin", "$env:USERPROFILE\.cargo\bin")) {
        if ($candidate -and (Test-Path (Join-Path $candidate 'uv.exe'))) {
            $env:Path = "$candidate;$env:Path"
            return $true
        }
    }
    Write-Host "[!] May chua co cong cu 'uv' (can de tu tai Python & chay bot)." -ForegroundColor Yellow
    $ans = Read-Host "Ban co muon tu dong cai 'uv' tu astral.sh ngay bay gio khong (y/N)?"
    if ($ans -ne 'y' -and $ans -ne 'Y') {
        Write-Host "Hay cai thu cong: powershell -ExecutionPolicy Bypass -c `"irm https://astral.sh/uv/install.ps1 | iex`"" -ForegroundColor Yellow
        return $false
    }
    powershell.exe -NoProfile -ExecutionPolicy Bypass -Command "irm https://astral.sh/uv/install.ps1 | iex"
    foreach ($candidate in @("$env:USERPROFILE\.local\bin", "$env:USERPROFILE\.cargo\bin")) {
        if ($candidate -and (Test-Path (Join-Path $candidate 'uv.exe'))) {
            $env:Path = "$candidate;$env:Path"
        }
    }
    return [bool](Get-Command 'uv' -ErrorAction SilentlyContinue)
}

if (-not (Ensure-UvAvailable)) {
    exit 1
}

if ($Uninstall) {
    if (-not $Yes) {
        $ans = Read-Host "Ban co chac chan muon go BamAllow (dung Bot/MCP, xoa plugin, .env, log va .venv) (y/N)?"
        if ($ans -ne 'y' -and $ans -ne 'Y') {
            Write-Host "[INFO] Da huy go cai dat." -ForegroundColor Yellow
            exit 0
        }
        if (-not $RestartClean) {
            $ansRestart = Read-Host "Ban co muon khoi dong lai Antigravity de xoa han BamAllow khoi giao dien khong (y/N)?"
            if ($ansRestart -eq 'y' -or $ansRestart -eq 'Y') {
                $RestartClean = $true
            }
        }
    }
    $venvPath = Join-Path $ProjectRoot '.venv'
    if (Test-Path $venvPath) {
        $uninstallFlags = @('--yes')
        if ($KeepEnv) { $uninstallFlags += '--keep-env' }
        if ($RestartClean) { $uninstallFlags += '--restart-clean' }
        & uv run --no-sync agy-remote uninstall @uninstallFlags
        if ($LASTEXITCODE -ne 0) { exit $LASTEXITCODE }
    } else {
        $pluginDir = Join-Path $env:USERPROFILE '.gemini\config\plugins\bamallow'
        if (Test-Path $pluginDir) { Remove-Item -LiteralPath $pluginDir -Recurse -Force -ErrorAction SilentlyContinue }
        $cleanupItems = @('.bamallow_bot.pid', '.bamallow_bot.log', '.bamallow_toggle.ps1', '.bamallow_toggle.log', '_remote_uploads', '_inspect_output')
        if (-not $KeepEnv) { $cleanupItems += '.env' }
        foreach ($item in $cleanupItems) {
            $p = Join-Path $ProjectRoot $item
            if (Test-Path $p) { Remove-Item -LiteralPath $p -Recurse -Force -ErrorAction SilentlyContinue }
        }
        if ($RestartClean) {
            $runningAgy = Get-Process -Name 'Antigravity' -ErrorAction SilentlyContinue
            if ($runningAgy) {
                $runningExe = $runningAgy | Where-Object { $_.Path } | Select-Object -First 1 -ExpandProperty Path
                $exeOverride = if ($envMap.ContainsKey('ANTIGRAVITY_EXE')) { $envMap['ANTIGRAVITY_EXE'] } else { '' }
                $exePath = Find-AntigravityExe -ConfiguredPath $exeOverride -RunningPath $runningExe
                if ($exePath) {
                    $safeExe = $exePath.Replace("'", "''")
                    $safePlugin = $pluginDir.Replace("'", "''")
                    $restartScript = Join-Path $env:TEMP 'bamallow_clean_restart.ps1'
                    @(
                        '$ErrorActionPreference = ''Continue'''
                        'Start-Sleep -Milliseconds 800'
                        '& taskkill.exe /F /IM Antigravity.exe 2>&1 | Out-Null'
                        'Get-Process -Name ''Antigravity'' -ErrorAction SilentlyContinue | Stop-Process -Force -ErrorAction SilentlyContinue'
                        'Start-Sleep -Seconds 2'
                        "if (Test-Path -LiteralPath '$safePlugin') { Remove-Item -LiteralPath '$safePlugin' -Recurse -Force -ErrorAction SilentlyContinue }"
                        "Start-Process -FilePath '$safeExe'"
                        'Remove-Item -LiteralPath $MyInvocation.MyCommand.Path -Force -ErrorAction SilentlyContinue'
                    ) | Set-Content -Path $restartScript -Encoding UTF8
                    Start-Process -FilePath 'powershell.exe' -ArgumentList '-NoProfile', '-ExecutionPolicy', 'Bypass', '-WindowStyle', 'Hidden', '-File', $restartScript -WindowStyle Hidden
                }
            }
        }
        Write-Host "[OK] Khong thay .venv, da don thu muc plugin va file runtime neu co." -ForegroundColor Green
    }
    if (Test-Path $venvPath) {
        Start-Sleep -Milliseconds 300
        try {
            Remove-Item -LiteralPath $venvPath -Recurse -Force -ErrorAction Stop
            Write-Host "[OK] Da xoa thu muc .venv" -ForegroundColor Green
        } catch {
            Write-Host "[WARN] Chua xoa duoc .venv (co the Antigravity hoac terminal dang giu file). Hay dong app roi xoa thu cong: $venvPath" -ForegroundColor Yellow
        }
    }
    exit 0
}

if (-not (Test-Path (Join-Path $ProjectRoot '.env')) -and -not $Inspect -and -not $Doctor) {
    Write-Host "[!] Chua tim thay file .env - bat dau thiet lap nhanh (1 cham)..." -ForegroundColor Yellow
    uv run agy-remote setup
    if ($LASTEXITCODE -ne 0) { exit $LASTEXITCODE }
    $envMap = Read-DotEnv -Path (Join-Path $ProjectRoot '.env')
}

$cdpHost = if ($envMap.ContainsKey('CDP_HOST') -and $envMap['CDP_HOST']) { $envMap['CDP_HOST'] } else { '127.0.0.1' }
$cdpPort = if ($envMap.ContainsKey('CDP_PORT') -and $envMap['CDP_PORT']) { [int]$envMap['CDP_PORT'] } else { 9222 }
$exeOverride = if ($envMap.ContainsKey('ANTIGRAVITY_EXE')) { $envMap['ANTIGRAVITY_EXE'] } else { '' }

if (Test-CdpReady -HostName $cdpHost -Port $cdpPort) {
    Write-Host "[OK] Antigravity CDP da san sang tai http://${cdpHost}:${cdpPort}" -ForegroundColor Green
} else {
    $running = Get-Process -Name "*Antigravity*" -ErrorAction SilentlyContinue
    $runningExePath = $null
    if ($running) {
        $runningExePath = $running | Where-Object { $_.Path } | Select-Object -First 1 -ExpandProperty Path
        Write-Host "[!] Antigravity dang chay nhung CHUA bat cong CDP ${cdpPort}." -ForegroundColor Yellow
        $ans = Read-Host "Ban co muon dong Antigravity hien tai va mo lai kem CDP localhost (y/N)?"
        if ($ans -ne 'y' -and $ans -ne 'Y') {
            Write-Host "Da huy. Hay dong Antigravity thu cong va chay lai script nay." -ForegroundColor Yellow
            exit 1
        }
        $running | Stop-Process -Force -ErrorAction SilentlyContinue
        Start-Sleep -Seconds 2
    }

    $exePath = Find-AntigravityExe -ConfiguredPath $exeOverride -RunningPath $runningExePath
    if (-not $exePath) {
        Write-Host "[ERROR] Khong tu tim thay Antigravity.exe. Hay dien duong dan vao ANTIGRAVITY_EXE trong file .env." -ForegroundColor Red
        exit 1
    }

    Write-Host "[*] Dang khoi chay Antigravity kem CDP localhost (${cdpHost}:${cdpPort})..." -ForegroundColor Cyan
    Start-Process -FilePath $exePath -ArgumentList "--remote-debugging-port=${cdpPort}", "--remote-debugging-address=${cdpHost}"

    $ready = $false
    for ($i = 0; $i -lt 20; $i++) {
        Start-Sleep -Seconds 1
        if (Test-CdpReady -HostName $cdpHost -Port $cdpPort) {
            $ready = $true
            break
        }
    }
    if (-not $ready) {
        Write-Host "[ERROR] Qua 20 giay nhung CDP chua phan hoi tai http://${cdpHost}:${cdpPort}." -ForegroundColor Red
        exit 1
    }
    Write-Host "[OK] Antigravity CDP da khoi dong thanh cong." -ForegroundColor Green
}

if ($Inspect) {
    Write-Host "[*] Dang soi DOM Antigravity 2.0..." -ForegroundColor Cyan
    uv run agy-remote inspect
    exit $LASTEXITCODE
}

if ($Doctor) {
    uv run agy-remote doctor
    exit $LASTEXITCODE
}

Write-Host "[*] Dang khoi dong Antigravity Telegram Remote Bot (chong Sleep dang bat; ban co the nhan Win+L khoa man hinh)..." -ForegroundColor Green
uv run agy-remote run
exit $LASTEXITCODE

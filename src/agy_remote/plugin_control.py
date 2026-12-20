from __future__ import annotations

import ctypes
import json
import os
import shutil
import socket
import subprocess
import sys
import urllib.error
import urllib.request
from pathlib import Path
from typing import Any

from agy_remote.config import Settings

PID_FILENAME = ".bamallow_bot.pid"
BOT_LOG_FILENAME = ".bamallow_bot.log"
TOGGLE_SCRIPT_FILENAME = ".bamallow_toggle.ps1"
TOGGLE_LOG_FILENAME = ".bamallow_toggle.log"


def classify_cdp_targets(
    targets: list[dict[str, Any]],
    *,
    target_filter: str = "Antigravity",
) -> tuple[str, str]:
    pages = [
        t
        for t in targets
        if isinstance(t, dict)
        and str(t.get("type", "")) == "page"
        and not str(t.get("url", "")).startswith("devtools://")
    ]
    if not pages:
        return "other", ""
    needle = target_filter.strip().lower()
    if needle:
        for t in pages:
            title = str(t.get("title", ""))
            url = str(t.get("url", ""))
            if needle in title.lower() or needle in url.lower():
                return "antigravity", title
    first_title = str(pages[0].get("title", ""))
    return "other", first_title


def _is_tcp_port_open(host: str, port: int, timeout: float = 0.3) -> bool:
    try:
        with socket.create_connection((host, port), timeout=timeout):
            return True
    except OSError:
        return False


def probe_cdp_status(
    host: str,
    port: int,
    *,
    target_filter: str = "Antigravity",
    timeout: float = 1.5,
) -> dict[str, Any]:
    if not _is_tcp_port_open(host, port, timeout=min(0.4, timeout)):
        return {
            "cdp_open": False,
            "cdp_owner": "none",
            "host": host,
            "port": port,
            "target_title": "",
        }
    url = f"http://{host}:{port}/json/list"
    try:
        with urllib.request.urlopen(url, timeout=timeout) as resp:
            if resp.status != 200:
                return {
                    "cdp_open": False,
                    "cdp_owner": "other",
                    "host": host,
                    "port": port,
                    "target_title": "",
                }
            raw = json.loads(resp.read().decode("utf-8", errors="replace"))
    except (urllib.error.URLError, TimeoutError, OSError, ValueError):
        return {
            "cdp_open": False,
            "cdp_owner": "other",
            "host": host,
            "port": port,
            "target_title": "",
        }
    if not isinstance(raw, list):
        return {
            "cdp_open": False,
            "cdp_owner": "other",
            "host": host,
            "port": port,
            "target_title": "",
        }
    owner, title = classify_cdp_targets(raw, target_filter=target_filter)
    return {
        "cdp_open": owner == "antigravity",
        "cdp_owner": owner,
        "host": host,
        "port": port,
        "target_title": title,
    }


def _is_pid_alive(pid: int) -> bool:
    if pid <= 0:
        return False
    if sys.platform == "win32":
        kernel32 = ctypes.windll.kernel32
        handle = kernel32.OpenProcess(0x1000, False, int(pid))
        if not handle:
            return False
        try:
            exit_code = ctypes.c_ulong()
            if kernel32.GetExitCodeProcess(handle, ctypes.byref(exit_code)):
                return exit_code.value == 259
            return False
        finally:
            kernel32.CloseHandle(handle)
    try:
        os.kill(pid, 0)
        return True
    except OSError:
        return False


def is_bot_running(pid_file: Path) -> tuple[bool, int | None]:
    if not pid_file.exists():
        return False, None
    try:
        pid = int(pid_file.read_text(encoding="utf-8").strip())
    except (OSError, ValueError):
        return False, None
    if _is_pid_alive(pid):
        return True, pid
    return False, None


def find_antigravity_exe(configured_path: str = "") -> str | None:
    if configured_path and Path(configured_path).is_file():
        return str(Path(configured_path))
    local_app = os.environ.get("LOCALAPPDATA", "")
    prog_files = os.environ.get("ProgramFiles", "")
    candidates = [
        Path(local_app) / "Programs" / "Antigravity" / "Antigravity.exe",
        Path(local_app) / "Programs" / "Google" / "Antigravity" / "Antigravity.exe",
        Path(local_app) / "Antigravity" / "Antigravity.exe",
        Path(prog_files) / "Antigravity" / "Antigravity.exe",
    ]
    for path in candidates:
        if path.is_file():
            return str(path)
    return None


def _load_settings(project_root: Path) -> Settings:
    env_file = project_root / ".env"
    return Settings(_env_file=env_file if env_file.exists() else None)


def get_plugin_status(project_root: Path) -> dict[str, Any]:
    settings = _load_settings(project_root)
    env_valid = True
    env_error = ""
    try:
        settings.validate_for_bot()
    except Exception as exc:
        env_valid = False
        env_error = str(exc)

    cdp = probe_cdp_status(
        settings.cdp_host,
        settings.cdp_port,
        target_filter=settings.cdp_target_filter,
    )
    bot_running, bot_pid = is_bot_running(project_root / PID_FILENAME)
    last_log = ""
    log_path = project_root / TOGGLE_LOG_FILENAME
    if log_path.is_file():
        try:
            log_lines = [ln.strip() for ln in log_path.read_text(encoding="utf-8", errors="replace").splitlines() if ln.strip()]
            if log_lines:
                last_log = log_lines[-1][:200]
        except OSError:
            pass
    return {
        "on": bool(cdp["cdp_open"]),
        "cdp_open": bool(cdp["cdp_open"]),
        "cdp_owner": str(cdp["cdp_owner"]),
        "host": settings.cdp_host,
        "port": settings.cdp_port,
        "target_title": str(cdp["target_title"]),
        "bot_running": bot_running,
        "bot_pid": bot_pid,
        "env_valid": env_valid,
        "env_error": env_error,
        "last_log": last_log,
    }


def _ps_quote(value: str) -> str:
    return "'" + value.replace("'", "''") + "'"


def build_toggle_script(
    project_root: Path,
    *,
    enable: bool,
    host: str,
    port: int,
    exe_path: str,
    pid_file: Path,
) -> str:
    venv_py = project_root / ".venv" / "Scripts" / "python.exe"
    py_str = str(venv_py)
    log_file = project_root / TOGGLE_LOG_FILENAME
    bot_log = project_root / BOT_LOG_FILENAME

    lines = [
        "$ErrorActionPreference = 'Continue'",
        f"$logFile = {_ps_quote(str(log_file))}",
        f"$botLog = {_ps_quote(str(bot_log))}",
        "function Write-Log([string]$m) { Add-Content -Path $logFile -Value ((Get-Date -Format 'HH:mm:ss') + ' ' + $m) -Encoding UTF8 -ErrorAction SilentlyContinue }",
        "Set-Content -Path $logFile -Value '' -Encoding UTF8 -ErrorAction SilentlyContinue",
        f"Write-Log 'START enable={str(enable).lower()} port={port}'",
        "Start-Sleep -Milliseconds 800",
        f"$pidFile = {_ps_quote(str(pid_file))}",
        "if (Test-Path $pidFile) {",
        "  $oldPid = (Get-Content -Path $pidFile -ErrorAction SilentlyContinue | Select-Object -First 1).Trim()",
        "  if ($oldPid -match '^\\d+$') { & taskkill.exe /F /T /PID ([int]$oldPid) 2>&1 | Out-Null }",
        "  Remove-Item -LiteralPath $pidFile -Force -ErrorAction SilentlyContinue",
        "  Write-Log 'STOP_BOT pid_tree'",
        "}",
        "Get-CimInstance Win32_Process -ErrorAction SilentlyContinue | Where-Object { $_.CommandLine -like '*agy_remote run*' } | ForEach-Object { & taskkill.exe /F /T /PID $_.ProcessId 2>&1 | Out-Null }",
        "Write-Log 'STOP_AGY'",
        "& taskkill.exe /F /IM Antigravity.exe 2>&1 | Out-Null",
        "Get-Process -Name 'Antigravity' -ErrorAction SilentlyContinue | Stop-Process -Force -ErrorAction SilentlyContinue",
        "Start-Sleep -Seconds 2",
    ]
    if enable:
        lines.extend(
            [
                f"Write-Log 'LAUNCH_AGY cdp={host}:{port}'",
                f"Start-Process -FilePath {_ps_quote(exe_path)} -ArgumentList '--remote-debugging-port={port}', '--remote-debugging-address={host}'",
                "$ready = $false",
                "for ($i = 0; $i -lt 25; $i++) {",
                "  Start-Sleep -Seconds 1",
                "  try {",
                f"    $r = Invoke-WebRequest -Uri 'http://{host}:{port}/json/list' -UseBasicParsing -TimeoutSec 2",
                "    if ($r.StatusCode -eq 200) { $ready = $true; break }",
                "  } catch {}",
                "}",
                "if ($ready) {",
                "  Write-Log 'CDP_READY'",
                f"  $bot = Start-Process -FilePath {_ps_quote(py_str)} -ArgumentList '-m', 'agy_remote', 'run' -WorkingDirectory {_ps_quote(str(project_root))} -WindowStyle Hidden -RedirectStandardError $botLog -PassThru",
                "  if ($bot) { Set-Content -Path $pidFile -Value $bot.Id -Encoding UTF8; Write-Log ('BOT_STARTED pid=' + $bot.Id) }",
                "} else {",
                "  Write-Log 'CDP_TIMEOUT'",
                "}",
            ]
        )
    else:
        lines.extend(
            [
                "Write-Log 'LAUNCH_AGY clean'",
                f"Start-Process -FilePath {_ps_quote(exe_path)}",
                "Write-Log 'DONE_OFF'",
            ]
        )
    return "\n".join(lines)


def windows_spawn_flag_candidates() -> list[int]:
    base_flags = getattr(subprocess, "CREATE_NEW_PROCESS_GROUP", 0x00000200) | getattr(
        subprocess, "CREATE_NO_WINDOW", 0x08000000
    )
    breakaway = getattr(subprocess, "CREATE_BREAKAWAY_FROM_JOB", 0x01000000)
    return [base_flags | breakaway, base_flags]


def _spawn_detached_ps1(script_path: Path) -> None:
    ps_exe = Path(os.environ.get("SystemRoot", r"C:\Windows")) / "System32" / "WindowsPowerShell" / "v1.0" / "powershell.exe"
    cmd = [
        str(ps_exe) if ps_exe.is_file() else "powershell.exe",
        "-NoProfile",
        "-ExecutionPolicy",
        "Bypass",
        "-WindowStyle",
        "Hidden",
        "-File",
        str(script_path),
    ]
    if sys.platform == "win32":
        for flags in windows_spawn_flag_candidates():
            try:
                subprocess.Popen(
                    cmd,
                    stdin=subprocess.DEVNULL,
                    stdout=subprocess.DEVNULL,
                    stderr=subprocess.DEVNULL,
                    creationflags=flags,
                    close_fds=True,
                )
                return
            except OSError:
                continue
    subprocess.Popen(
        cmd,
        stdin=subprocess.DEVNULL,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
        close_fds=True,
    )


def trigger_toggle(project_root: Path, *, enable: bool) -> dict[str, Any]:
    status = get_plugin_status(project_root)
    if enable and not status["env_valid"]:
        return {
            "ok": False,
            "error": f"Thieu cau hinh .env ({status['env_error']}). Hay chay 'uv run agy-remote setup' truoc.",
            "status": status,
        }
    if enable and status["cdp_owner"] == "other":
        return {
            "ok": False,
            "error": f"Cong {status['port']} dang bi app khac chiem ({status['target_title'] or 'khong ro'}). Doi CDP_PORT qua 'uv run agy-remote setup' hoac tat app kia.",
            "status": status,
        }
    settings = _load_settings(project_root)
    exe_path = find_antigravity_exe(settings.antigravity_exe)
    if not exe_path:
        return {
            "ok": False,
            "error": "Khong tim thay Antigravity.exe. Dien duong dan vao ANTIGRAVITY_EXE trong .env.",
            "status": status,
        }

    script = build_toggle_script(
        project_root,
        enable=enable,
        host=settings.cdp_host,
        port=settings.cdp_port,
        exe_path=exe_path,
        pid_file=project_root / PID_FILENAME,
    )
    script_path = project_root / TOGGLE_SCRIPT_FILENAME
    script_path.write_text(script, encoding="utf-8")
    _spawn_detached_ps1(script_path)
    action_text = "Dang khoi dong lai Antigravity kem cong CDP + Bot Telegram..." if enable else "Dang tat Bot va khoi dong lai Antigravity o che do thuong..."
    return {"ok": True, "message": action_text, "status": status}


def install_antigravity_plugin(
    project_root: Path,
    *,
    plugins_dir: Path | None = None,
) -> Path:
    src_dir = project_root / "plugin"
    target_root = plugins_dir or (Path.home() / ".gemini" / "config" / "plugins")
    dest = target_root / "bamallow"
    dest.mkdir(parents=True, exist_ok=True)

    for filename in ("plugin.json", "app.html"):
        src_file = src_dir / filename
        if not src_file.is_file():
            raise FileNotFoundError(f"Missing plugin asset: {src_file}")
        shutil.copy2(src_file, dest / filename)

    logo_src = src_dir / "assets" / "logo.svg"
    if logo_src.is_file():
        logo_dest = dest / "assets"
        logo_dest.mkdir(parents=True, exist_ok=True)
        shutil.copy2(logo_src, logo_dest / "logo.svg")

    py_exe = project_root / ".venv" / "Scripts" / "python.exe"
    mcp_config = {
        "mcpServers": {
            "control": {
                "command": str(py_exe),
                "args": [
                    "-m",
                    "agy_remote.mcp_app",
                    "--project-root",
                    str(project_root),
                    "--html-path",
                    "${PLUGIN_ROOT}/app.html",
                ],
            }
        }
    }
    (dest / "mcp_config.json").write_text(
        json.dumps(mcp_config, indent=2) + "\n",
        encoding="utf-8",
    )
    return dest

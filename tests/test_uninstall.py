from __future__ import annotations

import subprocess
from pathlib import Path


def test_uninstall_antigravity_plugin_removes_bamallow_and_safe_legacy_telegravity(tmp_path: Path) -> None:
    from agy_remote.plugin_control import install_antigravity_plugin, uninstall_antigravity_plugin

    repo = tmp_path / "repo"
    plugin_src = repo / "plugin"
    (plugin_src / "assets").mkdir(parents=True)
    (plugin_src / "plugin.json").write_text('{"name":"bamallow"}', encoding="utf-8")
    (plugin_src / "app.html").write_text("<html>ok</html>", encoding="utf-8")
    (plugin_src / "assets" / "logo.svg").write_text("<svg></svg>", encoding="utf-8")

    plugins_dir = tmp_path / "plugins"
    install_antigravity_plugin(repo, plugins_dir=plugins_dir)

    other = plugins_dir / "other-plugin"
    other.mkdir(parents=True)
    (other / "plugin.json").write_text('{"name":"other-plugin"}', encoding="utf-8")

    legacy_empty = plugins_dir / "telegravity"
    legacy_empty.mkdir(parents=True)

    removed = uninstall_antigravity_plugin(plugins_dir=plugins_dir, remove_legacy=True)

    assert not (plugins_dir / "bamallow").exists()
    assert not legacy_empty.exists()
    assert (other / "plugin.json").is_file()
    assert plugins_dir / "bamallow" in removed
    assert legacy_empty in removed

    legacy_manifest = plugins_dir / "telegravity"
    legacy_manifest.mkdir(parents=True)
    (legacy_manifest / "plugin.json").write_text('{"name":"telegravity"}', encoding="utf-8")
    removed_manifest = uninstall_antigravity_plugin(plugins_dir=plugins_dir, remove_legacy=True)
    assert not legacy_manifest.exists()
    assert legacy_manifest in removed_manifest

    legacy_foreign = plugins_dir / "telegravity"
    legacy_foreign.mkdir(parents=True)
    (legacy_foreign / "unrelated.txt").write_text("keep", encoding="utf-8")
    uninstall_antigravity_plugin(plugins_dir=plugins_dir, remove_legacy=True)
    assert (legacy_foreign / "unrelated.txt").is_file()


def test_clean_runtime_artifacts_deletes_env_logs_and_upload_dirs_by_default(tmp_path: Path) -> None:
    from agy_remote.plugin_control import clean_runtime_artifacts

    (tmp_path / "pyproject.toml").write_text("[project]\nname='x'\n", encoding="utf-8")
    (tmp_path / "src").mkdir()
    (tmp_path / "src" / "keep.py").write_text("x = 1\n", encoding="utf-8")

    (tmp_path / ".env").write_text("TELEGRAM_BOT_TOKEN=abc\nUPLOAD_DIR=custom_uploads\n", encoding="utf-8")
    for fname in (
        ".bamallow_bot.pid",
        ".bamallow_bot.log",
        ".bamallow_toggle.ps1",
        ".bamallow_toggle.log",
        ".telegravity_bot.pid",
        ".telegravity_bot.log",
        ".telegravity_toggle.ps1",
        ".telegravity_toggle.log",
    ):
        (tmp_path / fname).write_text("x", encoding="utf-8")

    (tmp_path / "custom_uploads").mkdir()
    (tmp_path / "custom_uploads" / "a.jpg").write_bytes(b"123")
    (tmp_path / "_remote_uploads").mkdir()
    (tmp_path / "_remote_uploads" / "b.jpg").write_bytes(b"456")
    (tmp_path / "_inspect_output").mkdir()
    (tmp_path / "_inspect_output" / "dom.json").write_text("{}", encoding="utf-8")

    removed = clean_runtime_artifacts(tmp_path, keep_env=False)

    assert not (tmp_path / ".env").exists()
    assert not (tmp_path / ".bamallow_bot.pid").exists()
    assert not (tmp_path / ".bamallow_bot.log").exists()
    assert not (tmp_path / ".bamallow_toggle.ps1").exists()
    assert not (tmp_path / ".telegravity_bot.pid").exists()
    assert not (tmp_path / "custom_uploads").exists()
    assert not (tmp_path / "_remote_uploads").exists()
    assert not (tmp_path / "_inspect_output").exists()
    assert (tmp_path / "pyproject.toml").is_file()
    assert (tmp_path / "src" / "keep.py").is_file()
    assert (tmp_path / ".env") in removed

    (tmp_path / ".env").write_text("TELEGRAM_BOT_TOKEN=keep\n", encoding="utf-8")
    (tmp_path / ".bamallow_bot.log").write_text("log", encoding="utf-8")
    clean_runtime_artifacts(tmp_path, keep_env=True)
    assert (tmp_path / ".env").is_file()
    assert not (tmp_path / ".bamallow_bot.log").exists()


def test_stop_bot_process_kills_pid_and_cleans_pid_file(tmp_path: Path, monkeypatch) -> None:
    import agy_remote.plugin_control as pc

    killed_cmds: list[list[str]] = []
    monkeypatch.setattr(pc, "_is_pid_alive", lambda pid: pid == 43210)
    monkeypatch.setattr(pc, "_list_matching_process_pids", lambda patterns: [])

    def fake_run(cmd, **kwargs):
        killed_cmds.append([str(c) for c in cmd])
        return subprocess.CompletedProcess(cmd, 0)

    monkeypatch.setattr(pc.subprocess, "run", fake_run)

    pid_file = tmp_path / ".bamallow_bot.pid"
    assert pc.stop_bot_process(tmp_path) is False

    pid_file.write_text("43210\n", encoding="utf-8")
    stopped = pc.stop_bot_process(tmp_path)

    assert stopped is True
    assert not pid_file.exists()
    assert any("43210" in cmd for cmd in killed_cmds)


def test_uninstall_bamallow_probes_before_deleting_env_and_spawns_temp_restart(tmp_path: Path, monkeypatch) -> None:
    import agy_remote.plugin_control as pc

    fake_exe = tmp_path / "Antigravity.exe"
    fake_exe.write_bytes(b"exe")
    (tmp_path / ".env").write_text(
        f"TELEGRAM_BOT_TOKEN=t\nALLOWED_USER_IDS=1\nCDP_PORT=9333\nANTIGRAVITY_EXE={fake_exe}\n",
        encoding="utf-8",
    )
    plugins_dir = tmp_path / "plugins"
    (plugins_dir / "bamallow").mkdir(parents=True)
    (plugins_dir / "bamallow" / "plugin.json").write_text('{"name":"bamallow"}', encoding="utf-8")

    probed_ports: list[int] = []
    spawned_scripts: list[tuple[Path, str]] = []

    def fake_probe(host: str, port: int, **kwargs):
        probed_ports.append(port)
        return {
            "cdp_open": True,
            "cdp_owner": "antigravity",
            "host": host,
            "port": port,
            "target_title": "Antigravity",
        }

    def fake_spawn(script_path: Path) -> None:
        spawned_scripts.append((script_path, script_path.read_text(encoding="utf-8")))

    monkeypatch.setattr(pc, "probe_cdp_status", fake_probe)
    monkeypatch.setattr(pc, "stop_bot_process", lambda root, include_mcp=False: True)
    monkeypatch.setattr(pc, "_spawn_detached_ps1", fake_spawn)

    res = pc.uninstall_bamallow(
        tmp_path,
        plugins_dir=plugins_dir,
        keep_env=False,
        restart_clean=True,
    )

    assert probed_ports == [9333]
    assert res["stopped_bot"] is True
    assert res["restarted_clean"] is True
    assert not (tmp_path / ".env").exists()
    assert not (plugins_dir / "bamallow").exists()
    assert len(spawned_scripts) == 1
    script_path, script_text = spawned_scripts[0]
    assert script_path.parent != tmp_path
    assert "Antigravity.exe" in script_text
    assert "--remote-debugging-port" not in script_text
    assert "MyInvocation.MyCommand.Path" in script_text


def test_uninstall_bamallow_restarts_clean_when_cdp_off_only_if_antigravity_running(
    tmp_path: Path,
    monkeypatch,
) -> None:
    import agy_remote.plugin_control as pc

    fake_exe = tmp_path / "Antigravity.exe"
    fake_exe.write_bytes(b"exe")
    (tmp_path / ".env").write_text(
        f"TELEGRAM_BOT_TOKEN=t\nALLOWED_USER_IDS=1\nANTIGRAVITY_EXE={fake_exe}\n",
        encoding="utf-8",
    )
    plugins_dir = tmp_path / "plugins"
    (plugins_dir / "bamallow").mkdir(parents=True)
    spawned: list[Path] = []

    monkeypatch.setattr(
        pc,
        "probe_cdp_status",
        lambda host, port, **kwargs: {
            "cdp_open": False,
            "cdp_owner": "none",
            "host": host,
            "port": port,
            "target_title": "",
        },
    )
    monkeypatch.setattr(pc, "stop_bot_process", lambda root, include_mcp=False: False)
    monkeypatch.setattr(pc, "_spawn_detached_ps1", lambda path: spawned.append(path))

    monkeypatch.setattr(pc, "_is_antigravity_running", lambda: False)
    res_closed = pc.uninstall_bamallow(tmp_path, plugins_dir=plugins_dir, restart_clean=True)
    assert res_closed["restarted_clean"] is False
    assert spawned == []

    monkeypatch.setattr(pc, "_is_antigravity_running", lambda: True)
    res_open = pc.uninstall_bamallow(tmp_path, plugins_dir=plugins_dir, restart_clean=True)
    assert res_open["restarted_clean"] is True
    assert len(spawned) == 1


def test_cli_uninstall_confirmation_and_yes_flag(tmp_path: Path, monkeypatch) -> None:
    import agy_remote.plugin_control as pc
    from agy_remote.__main__ import build_parser, run_setup_wizard, run_uninstall_command

    monkeypatch.setattr(pc, "stop_bot_process", lambda root, include_mcp=False: False)
    monkeypatch.setattr(
        pc,
        "probe_cdp_status",
        lambda host, port, **kwargs: {
            "cdp_open": False,
            "cdp_owner": "none",
            "host": host,
            "port": port,
            "target_title": "",
        },
    )

    plugin_src = tmp_path / "plugin"
    plugin_src.mkdir(parents=True)
    (plugin_src / "plugin.json").write_text('{"name":"bamallow"}', encoding="utf-8")
    (plugin_src / "app.html").write_text("<html>ok</html>", encoding="utf-8")

    plugins_dir = tmp_path / "plugins"
    answers = iter(["12345:token_xyz", "987654321", ""])
    assert run_setup_wizard(tmp_path, input_fn=lambda _: next(answers), plugins_dir=plugins_dir) == 0
    assert (tmp_path / ".env").is_file()
    assert (plugins_dir / "bamallow" / "mcp_config.json").is_file()

    assert run_uninstall_command(tmp_path, yes=False, input_fn=lambda _: "n", plugins_dir=plugins_dir) == 0
    assert (tmp_path / ".env").is_file()
    assert (plugins_dir / "bamallow").is_dir()

    assert run_uninstall_command(tmp_path, yes=False, input_fn=lambda _: "y", plugins_dir=plugins_dir) == 0
    assert not (tmp_path / ".env").exists()
    assert not (plugins_dir / "bamallow").exists()

    parsed = build_parser().parse_args(["uninstall", "--yes", "--keep-env", "--restart-clean"])
    assert parsed.command == "uninstall"
    assert parsed.yes is True
    assert parsed.keep_env is True
    assert parsed.restart_clean is True


def test_uninstall_wrapper_scripts_clean_venv_after_cli() -> None:
    root = Path(__file__).resolve().parents[1]
    ps1 = (root / "start_remote.ps1").read_text(encoding="utf-8")
    bat = (root / "uninstall.bat").read_text(encoding="utf-8")

    assert "[switch]$Uninstall" in ps1
    assert "$RestartClean = $true" in ps1
    uninstall_pos = ps1.index("uv run --no-sync agy-remote uninstall")
    uninstall_end = ps1.index("    exit 0", uninstall_pos)
    venv_pos = ps1.index(".venv", uninstall_pos, uninstall_end)
    assert uninstall_pos < venv_pos
    assert ps1.index("Find-AntigravityExe", uninstall_pos, uninstall_end) > uninstall_pos
    assert ps1.isascii()

    assert "-Uninstall" in bat
    assert bat.isascii()


def test_uninstall_bamallow_continues_cleaning_when_plugin_dir_locked(tmp_path: Path, monkeypatch) -> None:
    import shutil as real_shutil
    import agy_remote.plugin_control as pc

    fake_exe = tmp_path / "Antigravity.exe"
    fake_exe.write_bytes(b"exe")
    (tmp_path / ".env").write_text(
        f"TELEGRAM_BOT_TOKEN=t\nALLOWED_USER_IDS=1\nCDP_PORT=9222\nANTIGRAVITY_EXE={fake_exe}\n",
        encoding="utf-8",
    )
    (tmp_path / ".bamallow_bot.log").write_text("log", encoding="utf-8")
    (tmp_path / "_remote_uploads").mkdir()
    (tmp_path / "_remote_uploads" / "a.jpg").write_bytes(b"1")

    plugins_dir = tmp_path / "plugins"
    bamallow_dir = plugins_dir / "bamallow"
    bamallow_dir.mkdir(parents=True)
    (bamallow_dir / "plugin.json").write_text('{"name":"bamallow"}', encoding="utf-8")
    telegravity_dir = plugins_dir / "telegravity"
    telegravity_dir.mkdir(parents=True)

    orig_rmtree = real_shutil.rmtree

    def locked_rmtree(path, *args, **kwargs):
        target = Path(path)
        if target == bamallow_dir:
            for child in list(target.iterdir()):
                if child.is_dir():
                    orig_rmtree(child)
                else:
                    child.unlink()
            raise PermissionError(32, "locked by Antigravity", str(target))
        return orig_rmtree(path, *args, **kwargs)

    spawned_scripts: list[tuple[Path, str]] = []
    monkeypatch.setattr(pc.shutil, "rmtree", locked_rmtree)
    monkeypatch.setattr(pc.time, "sleep", lambda _: None)
    monkeypatch.setattr(pc, "stop_bot_process", lambda root, include_mcp=False: True)
    monkeypatch.setattr(
        pc,
        "probe_cdp_status",
        lambda host, port, **kwargs: {
            "cdp_open": True,
            "cdp_owner": "antigravity",
            "host": host,
            "port": port,
            "target_title": "Antigravity",
        },
    )
    monkeypatch.setattr(
        pc,
        "_spawn_detached_ps1",
        lambda script_path: spawned_scripts.append((script_path, script_path.read_text(encoding="utf-8"))),
    )

    res = pc.uninstall_bamallow(
        tmp_path,
        plugins_dir=plugins_dir,
        keep_env=False,
        restart_clean=True,
    )

    assert not (bamallow_dir / "plugin.json").exists()
    assert str(bamallow_dir) in res["locked_plugins"]
    assert not telegravity_dir.exists()
    assert not (tmp_path / ".env").exists()
    assert not (tmp_path / ".bamallow_bot.log").exists()
    assert not (tmp_path / "_remote_uploads").exists()
    assert res["restarted_clean"] is True
    assert len(spawned_scripts) == 1
    assert str(bamallow_dir) in spawned_scripts[0][1]

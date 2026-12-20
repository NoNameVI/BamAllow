from __future__ import annotations

import json
from pathlib import Path


def test_install_antigravity_plugin_copies_assets_and_writes_mcp_config(tmp_path: Path) -> None:
    from agy_remote.plugin_control import install_antigravity_plugin

    repo = tmp_path / "repo"
    plugin_src = repo / "plugin"
    (plugin_src / "assets").mkdir(parents=True)
    (plugin_src / "plugin.json").write_text('{"name":"bamallow"}', encoding="utf-8")
    (plugin_src / "app.html").write_text("<html>ok</html>", encoding="utf-8")
    (plugin_src / "assets" / "logo.svg").write_text("<svg></svg>", encoding="utf-8")

    plugins_dir = tmp_path / "plugins"
    dest = install_antigravity_plugin(repo, plugins_dir=plugins_dir)

    assert dest == plugins_dir / "bamallow"
    assert (dest / "plugin.json").read_text(encoding="utf-8") == '{"name":"bamallow"}'
    assert (dest / "app.html").read_text(encoding="utf-8") == "<html>ok</html>"
    assert (dest / "assets" / "logo.svg").read_text(encoding="utf-8") == "<svg></svg>"

    cfg = json.loads((dest / "mcp_config.json").read_text(encoding="utf-8"))
    srv = cfg["mcpServers"]["control"]
    assert srv["command"] == str(repo / ".venv" / "Scripts" / "python.exe")
    assert "--project-root" in srv["args"]
    assert str(repo) in srv["args"]
    assert "${PLUGIN_ROOT}/app.html" in srv["args"]


def test_setup_wizard_auto_installs_plugin_when_plugin_dir_exists(tmp_path: Path) -> None:
    from agy_remote.__main__ import run_setup_wizard

    repo = tmp_path / "repo"
    plugin_src = repo / "plugin"
    plugin_src.mkdir(parents=True)
    (plugin_src / "plugin.json").write_text('{"name":"bamallow"}', encoding="utf-8")
    (plugin_src / "app.html").write_text("<html>ok</html>", encoding="utf-8")

    plugins_dir = tmp_path / "plugins"
    answers = iter(["12345:token_xyz", "987654321", ""])
    code = run_setup_wizard(
        repo,
        input_fn=lambda _: next(answers),
        plugins_dir=plugins_dir,
    )

    assert code == 0
    assert (repo / ".env").is_file()
    assert (plugins_dir / "bamallow" / "mcp_config.json").is_file()


def test_start_remote_ps1_checks_uv_and_reloads_env_after_setup() -> None:
    root = Path(__file__).resolve().parents[1]
    ps1 = (root / "start_remote.ps1").read_text(encoding="utf-8")
    setup_pos = ps1.index("uv run agy-remote setup")
    reload_pos = ps1.index("Read-DotEnv", setup_pos)
    port_pos = ps1.index("$cdpPort =", reload_pos)
    assert "Ensure-UvAvailable" in ps1
    assert setup_pos < reload_pos < port_pos
    assert ps1.isascii()

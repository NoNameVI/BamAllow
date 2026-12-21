from __future__ import annotations

import socket
from pathlib import Path

from agy_remote.mcp_app import handle_rpc_request
from agy_remote.plugin_control import (
    build_toggle_script,
    classify_cdp_targets,
    probe_cdp_status,
    windows_spawn_flag_candidates,
)


def test_classify_cdp_targets_detects_antigravity_vs_other_app() -> None:
    assert classify_cdp_targets(
        [{"type": "page", "title": "Chat - Antigravity", "url": "https://127.0.0.1:54032/"}],
        target_filter="Antigravity",
    ) == ("antigravity", "Chat - Antigravity")
    assert classify_cdp_targets(
        [{"type": "page", "title": "Google", "url": "https://www.google.com/"}],
        target_filter="Antigravity",
    ) == ("other", "Google")


def test_probe_cdp_status_detects_non_cdp_tcp_listener_as_other() -> None:
    srv = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    srv.bind(("127.0.0.1", 0))
    srv.listen(1)
    port = srv.getsockname()[1]
    try:
        res = probe_cdp_status("127.0.0.1", port, timeout=0.3)
        assert res["cdp_open"] is False
        assert res["cdp_owner"] == "other"
    finally:
        srv.close()

    closed = probe_cdp_status("127.0.0.1", port, timeout=0.3)
    assert closed["cdp_open"] is False
    assert closed["cdp_owner"] == "none"


def test_windows_spawn_flags_never_combine_detached_and_no_window() -> None:
    detached = 0x00000008
    no_window = 0x08000000
    candidates = windows_spawn_flag_candidates()
    assert candidates
    for flags in candidates:
        assert not ((flags & detached) and (flags & no_window))
        assert flags & no_window


def test_build_toggle_script_on_and_off(tmp_path: Path) -> None:
    exe = r"C:\Users\asus\AppData\Local\Programs\Antigravity\Antigravity.exe"
    pid_file = tmp_path / ".bamallow_bot.pid"

    on_script = build_toggle_script(
        tmp_path,
        enable=True,
        host="127.0.0.1",
        port=9222,
        exe_path=exe,
        pid_file=pid_file,
    )
    assert "--remote-debugging-port=9222" in on_script
    assert "--remote-debugging-address=127.0.0.1" in on_script
    assert "taskkill.exe /F /IM Antigravity.exe" in on_script
    assert "taskkill.exe /F /T /PID" in on_script
    assert "agy_remote run" in on_script
    assert "agy-remote" in on_script
    assert ".bamallow_toggle.log" in on_script
    assert ".bamallow_bot.log" in on_script

    off_script = build_toggle_script(
        tmp_path,
        enable=False,
        host="127.0.0.1",
        port=9222,
        exe_path=exe,
        pid_file=pid_file,
    )
    assert "--remote-debugging-port" not in off_script
    assert "taskkill.exe /F /T /PID" in off_script
    assert "agy-remote" in off_script
    assert "Antigravity.exe" in off_script


def test_mcp_app_rpc_tools_and_bamallow_ui_resource(tmp_path: Path) -> None:
    html_file = tmp_path / "app.html"
    html_file.write_text("<!doctype html><html><body>ok</body></html>", encoding="utf-8")

    init_resp = handle_rpc_request(
        {"jsonrpc": "2.0", "id": 1, "method": "initialize", "params": {}},
        project_root=tmp_path,
        html_path=html_file,
    )
    assert init_resp is not None
    assert init_resp["result"]["serverInfo"]["name"] == "bamallow-control"

    tools_resp = handle_rpc_request(
        {"jsonrpc": "2.0", "id": 2, "method": "tools/list", "params": {}},
        project_root=tmp_path,
        html_path=html_file,
    )
    assert tools_resp is not None
    tools = {t["name"]: t for t in tools_resp["result"]["tools"]}
    assert "open_bamallow" in tools
    assert tools["open_bamallow"]["_meta"]["ui"]["resourceUri"] == "ui://bamallow/app.html"
    assert tools["app_toggle_remote"]["_meta"]["ui"]["visibility"] == ["app"]

    res_resp = handle_rpc_request(
        {
            "jsonrpc": "2.0",
            "id": 3,
            "method": "resources/read",
            "params": {"uri": "ui://bamallow/app.html"},
        },
        project_root=tmp_path,
        html_path=html_file,
    )
    assert res_resp is not None
    item = res_resp["result"]["contents"][0]
    assert item["mimeType"] == "text/html;profile=mcp-app"
    assert "<html>" in item["text"]


def test_mcp_app_returns_jsonrpc_error_on_unexpected_exception(tmp_path: Path, monkeypatch) -> None:
    import agy_remote.mcp_app as mcp_app

    html_file = tmp_path / "app.html"
    html_file.write_text("<html>ok</html>", encoding="utf-8")

    def boom(project_root: Path):
        raise RuntimeError("boom")

    monkeypatch.setattr(mcp_app, "get_plugin_status", boom)
    resp = handle_rpc_request(
        {
            "jsonrpc": "2.0",
            "id": 9,
            "method": "tools/call",
            "params": {"name": "app_get_status", "arguments": {}},
        },
        project_root=tmp_path,
        html_path=html_file,
    )
    assert resp is not None
    assert resp["id"] == 9
    assert resp["error"]["code"] == -32603
    assert "boom" in resp["error"]["message"]

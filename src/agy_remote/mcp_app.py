from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path
from typing import Any

from agy_remote.plugin_control import get_plugin_status, trigger_toggle

APP_URI = "ui://bamallow/app.html"
RESOURCE_MIME = "text/html;profile=mcp-app"

TOOLS: list[dict[str, Any]] = [
    {
        "name": "open_bamallow",
        "title": "BamAllow",
        "description": "Open the BamAllow ON/OFF control panel for Antigravity CDP and Telegram remote bot.",
        "inputSchema": {"type": "object", "properties": {}},
        "_meta": {
            "ui": {"resourceUri": APP_URI},
            "com.google.antigravity/ui": {
                "entrypoints": [
                    {"type": "aux_pane", "title": "BamAllow"},
                    {"type": "global", "title": "BamAllow"},
                ]
            },
        },
    },
    {
        "name": "app_get_status",
        "title": "Get BamAllow Status",
        "description": "App-only tool to inspect live CDP port and Telegram bot status.",
        "inputSchema": {"type": "object", "properties": {}},
        "_meta": {"ui": {"visibility": ["app"]}},
    },
    {
        "name": "app_toggle_remote",
        "title": "Toggle BamAllow ON/OFF",
        "description": "App-only tool to restart Antigravity with or without CDP port and Telegram bot.",
        "inputSchema": {
            "type": "object",
            "properties": {"enable": {"type": "boolean"}},
            "required": ["enable"],
        },
        "_meta": {"ui": {"visibility": ["app"]}},
    },
]


def _ok_result(req_id: Any, result: dict[str, Any]) -> dict[str, Any]:
    return {"jsonrpc": "2.0", "id": req_id, "result": result}


def _err_result(req_id: Any, code: int, message: str) -> dict[str, Any]:
    return {"jsonrpc": "2.0", "id": req_id, "error": {"code": code, "message": message}}


def handle_rpc_request(
    msg: dict[str, Any],
    *,
    project_root: Path,
    html_path: Path,
) -> dict[str, Any] | None:
    method = str(msg.get("method", ""))
    req_id = msg.get("id")
    params = msg.get("params") or {}

    if method == "notifications/initialized" or req_id is None:
        return None

    try:
        if method == "initialize":
            protocol = str(params.get("protocolVersion") or "2024-11-05")
            return _ok_result(
                req_id,
                {
                    "protocolVersion": protocol,
                    "capabilities": {"tools": {}, "resources": {}},
                    "serverInfo": {"name": "bamallow-control", "version": "1.0.0"},
                },
            )

        if method == "ping":
            return _ok_result(req_id, {})

        if method == "tools/list":
            return _ok_result(req_id, {"tools": TOOLS})

        if method == "resources/list":
            return _ok_result(
                req_id,
                {
                    "resources": [
                        {
                            "uri": APP_URI,
                            "name": "BamAllow Control UI",
                            "mimeType": RESOURCE_MIME,
                            "_meta": {"ui": {"prefersBorder": False}},
                        }
                    ]
                },
            )

        if method == "resources/read":
            uri = str(params.get("uri", ""))
            if uri != APP_URI:
                return _err_result(req_id, -32602, f"Unknown resource URI: {uri}")
            if not html_path.is_file():
                return _err_result(req_id, -32603, f"UI HTML not found: {html_path}")
            html_text = html_path.read_text(encoding="utf-8")
            return _ok_result(
                req_id,
                {
                    "contents": [
                        {
                            "uri": APP_URI,
                            "mimeType": RESOURCE_MIME,
                            "text": html_text,
                        }
                    ]
                },
            )

        if method == "tools/call":
            name = str(params.get("name", ""))
            args = params.get("arguments") or {}
            if name in {"open_bamallow", "app_get_status"}:
                status = get_plugin_status(project_root)
                summary = f"BamAllow: {'ON' if status['on'] else 'OFF'} (port {status['port']}, bot={'running' if status['bot_running'] else 'stopped'})"
                return _ok_result(
                    req_id,
                    {
                        "content": [{"type": "text", "text": summary}],
                        "structuredContent": status,
                    },
                )
            if name == "app_toggle_remote":
                enable = bool(args.get("enable"))
                res = trigger_toggle(project_root, enable=enable)
                text = res.get("message") or res.get("error") or ""
                return _ok_result(
                    req_id,
                    {
                        "content": [{"type": "text", "text": str(text)}],
                        "structuredContent": res,
                        "isError": not bool(res.get("ok")),
                    },
                )
            return _err_result(req_id, -32601, f"Unknown tool: {name}")

        return _err_result(req_id, -32601, f"Method not found: {method}")
    except Exception as exc:
        return _err_result(req_id, -32603, str(exc))


def main(argv: list[str] | None = None) -> None:
    parser = argparse.ArgumentParser(prog="agy-remote-mcp")
    parser.add_argument("--project-root", type=Path, required=True)
    parser.add_argument("--html-path", type=Path, required=True)
    args = parser.parse_args(argv)

    for raw_line in sys.stdin:
        line = raw_line.strip()
        if not line:
            continue
        try:
            msg = json.loads(line)
        except ValueError:
            continue
        if not isinstance(msg, dict):
            continue
        resp = handle_rpc_request(
            msg,
            project_root=args.project_root,
            html_path=args.html_path,
        )
        if resp is not None:
            sys.stdout.write(json.dumps(resp, ensure_ascii=False) + "\n")
            sys.stdout.flush()


if __name__ == "__main__":
    main()

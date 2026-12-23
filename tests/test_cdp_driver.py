from __future__ import annotations

from typing import Any

import pytest

from agy_remote.cdp import AsyncCDPClient, CDPError, CDPTarget
from agy_remote.config import SelectorConfig
from agy_remote.driver import AntigravityDriver, ModelItem


class FakeCDPTransport:
    def __init__(self, eval_responses: list[Any] | None = None) -> None:
        self.eval_responses = list(eval_responses or [])
        self.inserted_texts: list[str] = []
        self.enter_pressed = 0
        self.escape_pressed = 0
        self.clicks: list[tuple[float, float]] = []
        self.hovers: list[tuple[float, float]] = []

    async def ensure_connected(self) -> CDPTarget:
        return CDPTarget(id="1", title="Antigravity", url="https://127.0.0.1:54032/", type="page", ws_url="ws://1")

    async def eval_js(self, expression: str, *, await_promise: bool = True) -> Any:
        if self.eval_responses:
            return self.eval_responses.pop(0)
        return None

    async def screenshot_png(self, clip: dict[str, float] | None = None) -> bytes:
        return b"\x89PNG\r\n\x1a\nfake"

    async def insert_text(self, text: str) -> None:
        self.inserted_texts.append(text)

    async def press_enter(self) -> None:
        self.enter_pressed += 1

    async def press_escape(self) -> None:
        self.escape_pressed += 1

    async def click_at(self, x: float, y: float) -> None:
        self.clicks.append((x, y))

    async def hover_at(self, x: float, y: float) -> None:
        self.hovers.append((x, y))

    async def clear_focused_input(self) -> None:
        return None

    async def set_intercept_file_chooser(self, enabled: bool) -> None:
        return None

    async def wait_for_event(self, method: str, timeout: float = 5.0) -> dict[str, Any]:
        raise CDPError(f"Unexpected event wait: {method}")

    async def set_file_input_files(
        self,
        files: list[str],
        *,
        selector: str | None = None,
        backend_node_id: int | None = None,
    ) -> None:
        return None


def test_pick_target_skips_devtools_and_handles_empty() -> None:
    client = AsyncCDPClient(target_filter="Antigravity")
    targets = [
        CDPTarget("1", "DevTools", "devtools://devtools/bundled/inspector.html", "page", "ws://1"),
        CDPTarget("2", "Splash", "data:text/html,<html></html>", "page", "ws://2"),
        CDPTarget("3", "Worker", "app://worker", "service_worker", "ws://3"),
        CDPTarget("4", "Antigravity", "https://127.0.0.1:54032/", "page", "ws://4"),
    ]
    assert client.pick_target(targets).id == "4"
    with pytest.raises(CDPError, match="No debuggable"):
        client.pick_target([])


def test_pick_target_skips_mcp_app_views_and_prefers_chat_window() -> None:
    client = AsyncCDPClient(target_filter="Antigravity")
    splash = CDPTarget(
        "2",
        "data:text/html,Antigravity loading",
        "data:text/html;charset=utf-8,<html>Antigravity</html>",
        "page",
        "ws://2",
    )
    mcp_view = CDPTarget(
        "5",
        "BamAllow - Antigravity",
        "http://127.0.0.1:64943/view/mcp-app%2Fbamallow_control%2Fopen_bamallow",
        "page",
        "ws://5",
    )
    chat_main = CDPTarget("4", "BamAllow - Antigravity Chat", "http://127.0.0.1:64943/c/123", "page", "ws://4")
    chat_plain = CDPTarget("6", "Workspace", "http://127.0.0.1:64943/c/456", "page", "ws://6")

    assert client.pick_target([splash, mcp_view, chat_main]).id == "4"
    assert client.pick_target([splash, mcp_view, chat_plain]).id == "6"


async def test_list_targets_wraps_timeout_and_invalid_json_as_cdp_error(monkeypatch) -> None:
    import asyncio

    client = AsyncCDPClient(target_filter="Antigravity")

    class FakeResp:
        def __init__(self, exc: Exception) -> None:
            self.status = 200
            self.exc = exc

        async def __aenter__(self):
            return self

        async def __aexit__(self, *args):
            return False

        async def json(self):
            raise self.exc

    class TimeoutSession:
        def get(self, url: str):
            raise asyncio.TimeoutError("slow")

    class BadJsonSession:
        def get(self, url: str):
            return FakeResp(ValueError("not json"))

    async def fake_timeout_session():
        return TimeoutSession()

    monkeypatch.setattr(client, "_ensure_session", fake_timeout_session)
    with pytest.raises(CDPError, match="Cannot reach Antigravity CDP"):
        await client.list_targets()

    async def fake_bad_json_session():
        return BadJsonSession()

    monkeypatch.setattr(client, "_ensure_session", fake_bad_json_session)
    with pytest.raises(CDPError, match="invalid JSON"):
        await client.list_targets()


async def test_get_state_send_prompt_and_approval_flow() -> None:
    card = {
        "prompt_text": "Allow run echo hello command?\necho hello",
        "buttons": ["1. Yes, allow this time", "Skip"],
        "clip_rect": {"x": 450, "y": 510, "width": 780, "height": 290},
    }
    fake = FakeCDPTransport(
        eval_responses=[
            {
                "page_title": "Antigravity",
                "is_running": True,
                "status_text": "Running echo hello",
                "last_response": "Draft reply",
                "response_count": 2,
                "has_chat_input": True,
                "approval": card,
            },
            {"ok": True},
            {"x": 1190, "y": 840},
            {"approval": card, "needs_submit": True, "target_pos": {"x": 520, "y": 625}, "submit_pos": None},
            {
                "approval": card,
                "needs_submit": True,
                "target_pos": {"x": 520, "y": 625},
                "submit_pos": {"x": 1180, "y": 762},
            },
            {"page_title": "Antigravity", "is_running": True, "approval": None},
        ]
    )
    driver = AntigravityDriver(fake, SelectorConfig(chat_input=["div"], send_button=["button"]))

    state = await driver.get_state()
    assert state.approval is not None
    assert state.approval.buttons == ["1. Yes, allow this time", "Skip"]

    await driver.send_prompt("Hello")
    assert fake.inserted_texts == ["Hello"]
    assert fake.clicks[0] == (1190.0, 840.0)

    fingerprint = state.approval.fingerprint
    assert await driver.click_approval_button(fingerprint, "1. Yes, allow this time") == "clicked"
    assert fake.clicks[1:3] == [(520.0, 625.0), (1180.0, 762.0)]
    assert await driver.verify_approval_cleared(state.approval.fingerprint, attempts=2) is True


async def test_navigation_projects_and_conversations() -> None:
    fake = FakeCDPTransport(
        eval_responses=[
            {"state": "already_open"},
            "antigravity-telegram-remote",
            ["antigravity-telegram-remote", "TextBook"],
            {"state": "already_open"},
            {"found": True, "expanded": False, "x": 40, "y": 540},
            {"state": "already_open"},
            {"found": True, "expanded": True},
            [
                {
                    "cascade_id": "5c7a4d18-ee5e-4b46-8b83-8bcb6136b156",
                    "href": "/c/5c7a4d18-ee5e-4b46-8b83-8bcb6136b156",
                    "title": "Pre-Phase 2 Testing Checklist",
                    "subtitle": "3m",
                    "project": "antigravity-telegram-remote",
                    "is_selected": False,
                }
            ],
            {"state": "already_open"},
            {"found": True, "expanded": True},
            {"found": True, "cascade_id": "5c7a4d18-ee5e-4b46-8b83-8bcb6136b156", "already_selected": False, "x": 64, "y": 312},
            {"selected": True, "active_title": "Pre-Phase 2 Testing Checklist", "path": "/c/5c7a4d18-ee5e-4b46-8b83-8bcb6136b156"},
        ]
    )
    driver = AntigravityDriver(fake, SelectorConfig())

    projects = await driver.list_projects()
    assert projects[0].is_active is True and projects[1].is_active is False
    assert await driver.expand_project("TextBook") is True
    assert fake.clicks[0] == (40.0, 540.0)

    chats = await driver.list_conversations(project_name="antigravity-telegram-remote")
    ok, title = await driver.select_conversation(
        chats[0].cascade_id,
        project_name=chats[0].project,
        title=chats[0].title,
    )
    assert ok is True and title == "Pre-Phase 2 Testing Checklist"
    assert fake.clicks[1] == (64.0, 312.0)


async def test_models_extra_high_orchestrator_and_no_perm_escalation() -> None:
    import agy_remote.driver as driver_pkg
    from agy_remote.handlers.core import build_menu_keyboard
    from agy_remote.handlers.model import build_orchestrator_view

    assert not hasattr(driver_pkg, "PermissionItem")
    for attr in ("get_current_permission", "list_permissions", "select_permission"):
        assert not hasattr(AntigravityDriver, attr)

    menu_cbs = [btn.callback_data or "" for row in build_menu_keyboard().inline_keyboard for btn in row]
    assert not any(cb.startswith("prm:") for cb in menu_cbs)

    fake = FakeCDPTransport(
        eval_responses=[
            "Orchestrator Gemini 4 Neon High",
            {"open": False, "pos": {"x": 420, "y": 840}},
            [
                {"name": "Gemini 4 Neon", "has_effort": True},
                {"name": "Orchestrator", "has_effort": False, "is_orchestrator": True, "sub_label": "Gemini 4 Neon High"},
            ],
            {"open": False, "pos": {"x": 420, "y": 840}},
            {"x": 487, "y": 677},
            {"x": 759, "y": 705},
            {"x": 952, "y": 760},
            "Orchestrator Gemini 4 Carbon High",
        ]
    )
    driver = AntigravityDriver(fake, SelectorConfig())
    current, models = await driver.list_models()
    assert current == "Orchestrator Gemini 4 Neon High"
    assert isinstance(models[1], ModelItem) and models[1].is_orchestrator is True

    ok, updated = await driver.select_model("Gemini 4 Carbon", effort="High", orchestrator=True)
    assert ok is True and updated == "Orchestrator Gemini 4 Carbon High"

    class StubApp:
        def __init__(self) -> None:
            self.tokens: dict[str, Any] = {}

        def store_nav_token(self, payload: Any) -> str:
            tok = f"t{len(self.tokens)}"
            self.tokens[tok] = payload
            return tok

    _, o_kb = build_orchestrator_view(StubApp(), current, [("Gemini 4 Neon", "High", True)])
    assert "* Gemini 4 Neon (High) ›" in [b.text for row in o_kb.inline_keyboard for b in row]

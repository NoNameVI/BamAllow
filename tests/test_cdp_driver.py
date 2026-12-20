from __future__ import annotations

from typing import Any

import pytest

from agy_remote.cdp import AsyncCDPClient, CDPError, CDPTarget
from agy_remote.config import SelectorConfig
from agy_remote.driver import AntigravityDriver, ModelItem


class FakeCDPTransport:
    def __init__(
        self,
        eval_responses: list[Any] | None = None,
        event_responses: dict[str, dict[str, Any]] | None = None,
    ) -> None:
        self.eval_responses = list(eval_responses or [])
        self.event_responses = dict(event_responses or {})
        self.eval_calls: list[str] = []
        self.inserted_texts: list[str] = []
        self.enter_pressed = 0
        self.escape_pressed = 0
        self.cleared_inputs = 0
        self.clicks: list[tuple[float, float]] = []
        self.hovers: list[tuple[float, float]] = []
        self.intercept_states: list[bool] = []
        self.attached_calls: list[tuple[list[str], str | None, int | None]] = []
        self.screenshot_clips: list[dict[str, float] | None] = []

    async def ensure_connected(self) -> CDPTarget:
        return CDPTarget(id="1", title="Antigravity", url="https://127.0.0.1:54032/", type="page", ws_url="ws://1")

    async def eval_js(self, expression: str, *, await_promise: bool = True) -> Any:
        self.eval_calls.append(expression)
        if self.eval_responses:
            return self.eval_responses.pop(0)
        return None

    async def screenshot_png(self, clip: dict[str, float] | None = None) -> bytes:
        self.screenshot_clips.append(clip)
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
        self.cleared_inputs += 1

    async def set_intercept_file_chooser(self, enabled: bool) -> None:
        self.intercept_states.append(enabled)

    async def wait_for_event(self, method: str, timeout: float = 5.0) -> dict[str, Any]:
        if method in self.event_responses:
            return self.event_responses[method]
        raise CDPError(f"Unexpected event wait: {method}")

    async def set_file_input_files(
        self,
        files: list[str],
        *,
        selector: str | None = None,
        backend_node_id: int | None = None,
    ) -> None:
        self.attached_calls.append((files, selector, backend_node_id))


def test_pick_target_skips_devtools_and_data_splash() -> None:
    client = AsyncCDPClient(target_filter="Antigravity")
    targets = [
        CDPTarget("1", "DevTools", "devtools://devtools/bundled/inspector.html", "page", "ws://1"),
        CDPTarget("2", "Splash", "data:text/html,<html></html>", "page", "ws://2"),
        CDPTarget("3", "Worker", "app://worker", "service_worker", "ws://3"),
        CDPTarget("4", "Antigravity", "https://127.0.0.1:54032/", "page", "ws://4"),
    ]
    picked = client.pick_target(targets)
    assert picked.id == "4"


def test_pick_target_raises_when_no_pages() -> None:
    client = AsyncCDPClient()
    with pytest.raises(CDPError, match="No debuggable"):
        client.pick_target([])


async def test_get_state_parses_approval_question_and_fingerprint() -> None:
    fake = FakeCDPTransport(
        eval_responses=[
            {
                "page_title": "Antigravity",
                "is_running": True,
                "status_text": "Running echo hello",
                "last_response": "Draft reply",
                "response_count": 2,
                "has_chat_input": True,
                "approval": {
                    "prompt_text": "Allow run echo hello command?\necho hello",
                    "buttons": ["1. Yes, allow this time", "Skip"],
                    "clip_rect": {"x": 450, "y": 510, "width": 780, "height": 290},
                },
            }
        ]
    )
    driver = AntigravityDriver(fake, SelectorConfig())
    state = await driver.get_state()

    assert state.is_running is True
    assert state.response_count == 2
    assert state.approval is not None
    assert "Allow run echo hello command?" in state.approval.prompt_text
    assert state.approval.buttons == ["1. Yes, allow this time", "Skip"]
    assert len(state.approval.fingerprint) == 12


async def test_send_prompt_uses_insert_text_and_enter_fallback() -> None:
    fake = FakeCDPTransport(eval_responses=[{"ok": True}, None])
    driver = AntigravityDriver(fake, SelectorConfig(chat_input=["div"]))

    await driver.send_prompt("  Hello Antigravity  ")
    assert fake.inserted_texts == ["Hello Antigravity"]
    assert fake.enter_pressed == 1


async def test_send_prompt_clicks_send_button_when_available() -> None:
    fake = FakeCDPTransport(eval_responses=[{"ok": True}, {"x": 1190, "y": 840}])
    driver = AntigravityDriver(fake, SelectorConfig(chat_input=["div"], send_button=["button"]))

    await driver.send_prompt("Hello")
    assert fake.clicks == [(1190.0, 840.0)]
    assert fake.enter_pressed == 0


async def test_send_prompt_raises_when_input_missing() -> None:
    fake = FakeCDPTransport(eval_responses=[{"ok": False}])
    driver = AntigravityDriver(fake, SelectorConfig(chat_input=["div"]))

    with pytest.raises(CDPError, match="Không tìm thấy ô nhập chat"):
        await driver.send_prompt("Test prompt")


async def test_click_approval_option_then_submit_and_verify_cleared() -> None:
    fake = FakeCDPTransport(
        eval_responses=[
            {"option_pos": {"x": 520, "y": 625}, "submit_pos": {"x": 1180, "y": 762}},
            {"page_title": "Antigravity", "is_running": True, "approval": None},
            {"x": 1194, "y": 840},
        ]
    )
    driver = AntigravityDriver(fake, SelectorConfig())

    assert await driver.click_approval_button("1. Yes, allow this time") is True
    assert fake.clicks[:2] == [(520.0, 625.0), (1180.0, 762.0)]
    assert await driver.verify_approval_cleared("abc123", attempts=2) is True
    assert await driver.stop_generation() is True
    assert fake.clicks[-1] == (1194.0, 840.0)


async def test_list_projects_and_expand_skips_click_when_already_open() -> None:
    fake = FakeCDPTransport(
        eval_responses=[
            {"state": "already_open"},
            "antigravity-telegram-remote",
            ["antigravity-telegram-remote", "TextBook"],
            {"state": "already_open"},
            {"found": True, "expanded": True},
            {"state": "already_open"},
            {"found": True, "expanded": False, "x": 40, "y": 540},
        ]
    )
    driver = AntigravityDriver(fake, SelectorConfig())

    projects = await driver.list_projects()
    assert len(projects) == 2
    assert projects[0].name == "antigravity-telegram-remote"
    assert projects[0].is_active is True
    assert projects[1].is_active is False

    assert await driver.expand_project("antigravity-telegram-remote") is True
    assert fake.clicks == []

    assert await driver.expand_project("TextBook") is True
    assert fake.clicks == [(40.0, 540.0)]


async def test_list_and_select_conversation_verifies_cascade_id() -> None:
    fake = FakeCDPTransport(
        eval_responses=[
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
            {
                "found": True,
                "cascade_id": "5c7a4d18-ee5e-4b46-8b83-8bcb6136b156",
                "already_selected": False,
                "x": 64,
                "y": 312,
            },
            {
                "selected": True,
                "active_title": "Pre-Phase 2 Testing Checklist",
                "path": "/c/5c7a4d18-ee5e-4b46-8b83-8bcb6136b156",
            },
        ]
    )
    driver = AntigravityDriver(fake, SelectorConfig())

    chats = await driver.list_conversations(project_name="antigravity-telegram-remote")
    assert len(chats) == 1
    assert chats[0].cascade_id == "5c7a4d18-ee5e-4b46-8b83-8bcb6136b156"
    assert chats[0].project == "antigravity-telegram-remote"

    ok, title = await driver.select_conversation(
        chats[0].cascade_id,
        project_name=chats[0].project,
        title=chats[0].title,
    )
    assert ok is True
    assert title == "Pre-Phase 2 Testing Checklist"
    assert fake.clicks == [(64.0, 312.0)]


async def test_select_conversation_returns_false_when_verification_fails() -> None:
    fake = FakeCDPTransport(
        eval_responses=[
            {"state": "already_open"},
            {
                "found": True,
                "cascade_id": "target-uuid",
                "already_selected": False,
                "x": 50,
                "y": 600,
            },
            {"selected": False, "active_title": "Other", "path": "/c/old"},
            {"selected": False, "active_title": "Other", "path": "/c/old"},
            {"selected": False, "active_title": "Other", "path": "/c/old"},
            True,
            {"selected": False, "active_title": "Other", "path": "/c/old"},
            {"selected": False, "active_title": "Other", "path": "/c/old"},
            {"selected": False, "active_title": "Other", "path": "/c/old"},
            {"selected": False, "active_title": "Other", "path": "/c/old"},
        ]
    )
    driver = AntigravityDriver(fake, SelectorConfig())
    ok, title = await driver.select_conversation("target-uuid", title="Target Chat")
    assert ok is False
    assert title == ""


async def test_list_models_hover_efforts_and_select_extra_high() -> None:
    fake = FakeCDPTransport(
        eval_responses=[
            "Gemini 4 Neon High",
            {"open": False, "pos": {"x": 620, "y": 840}},
            [
                {"name": "Gemini 4 Neon", "has_effort": True},
                {"name": "Orchestrator", "has_effort": False},
            ],
            {"open": False, "pos": {"x": 620, "y": 840}},
            {"x": 650, "y": 600},
            [
                {"label": "Low", "checked": False},
                {"label": "Medium", "checked": False},
                {"label": "High", "checked": True},
                {"label": "Extra High", "checked": False},
            ],
            {"open": False, "pos": {"x": 620, "y": 840}},
            {"x": 650, "y": 600},
            {"x": 860, "y": 680},
            "Gemini 4 Neon Extra High",
        ]
    )
    driver = AntigravityDriver(fake, SelectorConfig())

    current, models = await driver.list_models()
    assert current == "Gemini 4 Neon High"
    assert [(m.name, m.has_effort) for m in models] == [
        ("Gemini 4 Neon", True),
        ("Orchestrator", False),
    ]

    efforts = await driver.list_model_efforts("Gemini 4 Neon")
    assert ("Extra High", False) in efforts
    assert ("High", True) in efforts
    assert (650.0, 600.0) in fake.hovers

    ok, updated = await driver.select_model("Gemini 4 Neon", effort="Extra High")
    assert ok is True
    assert updated == "Gemini 4 Neon Extra High"
    assert (860.0, 680.0) in fake.clicks


def test_permission_switching_apis_are_not_exposed() -> None:
    import agy_remote.driver as driver_pkg
    from agy_remote.handlers.core import build_menu_keyboard

    assert not hasattr(driver_pkg, "PermissionItem")
    for attr in ("get_current_permission", "list_permissions", "select_permission"):
        assert not hasattr(AntigravityDriver, attr)

    kb = build_menu_keyboard()
    callbacks = [btn.callback_data or "" for row in kb.inline_keyboard for btn in row]
    assert not any(cb.startswith("prm:") for cb in callbacks)


async def test_orchestrator_list_submodels_efforts_and_select() -> None:
    fake = FakeCDPTransport(
        eval_responses=[
            "Orchestrator Gemini 4 Neon High",
            {"open": False, "pos": {"x": 420, "y": 840}},
            [
                {"name": "Gemini 4 Neon", "has_effort": True},
                {
                    "name": "Orchestrator",
                    "has_effort": False,
                    "is_orchestrator": True,
                    "sub_label": "Gemini 4 Neon High",
                },
            ],
            {"open": False, "pos": {"x": 420, "y": 840}},
            {"x": 487, "y": 677},
            [
                {"name": "Gemini 4 Neon", "effort": "High", "checked": True},
                {"name": "Gemini 4 Carbon", "effort": "Medium", "checked": False},
                {"name": "Claude Opus 5.5", "effort": "Medium", "checked": False},
            ],
            {"open": False, "pos": {"x": 420, "y": 840}},
            {"x": 487, "y": 677},
            {"x": 759, "y": 705},
            [
                {"label": "Low", "checked": False},
                {"label": "Medium", "checked": False},
                {"label": "High", "checked": True},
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
    assert models[1].name == "Orchestrator"
    assert models[1].is_orchestrator is True
    assert models[1].sub_label == "Gemini 4 Neon High"

    submodels = await driver.list_orchestrator_models()
    assert submodels == [
        ("Gemini 4 Neon", "High", True),
        ("Gemini 4 Carbon", "Medium", False),
        ("Claude Opus 5.5", "Medium", False),
    ]
    assert (487.0, 677.0) in fake.hovers

    efforts = await driver.list_model_efforts("Gemini 4 Carbon", orchestrator=True)
    assert efforts == [("Low", False), ("Medium", False), ("High", True)]
    assert (759.0, 705.0) in fake.hovers

    ok, updated = await driver.select_model("Gemini 4 Carbon", effort="High", orchestrator=True)
    assert ok is True
    assert updated == "Orchestrator Gemini 4 Carbon High"
    assert (952.0, 760.0) in fake.clicks


async def test_select_regular_model_rejects_stale_orchestrator_label() -> None:
    fake = FakeCDPTransport(
        eval_responses=[
            {"open": False, "pos": {"x": 420, "y": 840}},
            {"x": 487, "y": 602},
            {"x": 725, "y": 683},
            "Orchestrator Gemini 4 Neon High",
        ]
    )
    driver = AntigravityDriver(fake, SelectorConfig())

    ok, updated = await driver.select_model("Gemini 4 Neon", effort="High")
    assert ok is False
    assert updated == "Orchestrator Gemini 4 Neon High"


def test_orchestrator_handler_views_and_effort_match() -> None:
    from agy_remote.handlers.model import (
        _match_orchestrator_submodel,
        build_efforts_view,
        build_models_view,
        build_orchestrator_view,
    )

    class StubApp:
        def __init__(self) -> None:
            self.tokens: dict[str, Any] = {}

        def store_nav_token(self, payload: Any) -> str:
            tok = f"t{len(self.tokens)}"
            self.tokens[tok] = payload
            return tok

    app = StubApp()
    models = [
        ModelItem(0, "Gemini 4 Neon", has_effort=True),
        ModelItem(1, "Orchestrator", has_effort=False, is_orchestrator=True, sub_label="Gemini 4 Neon High"),
    ]
    _, m_kb = build_models_view(app, "Orchestrator Gemini 4 Neon High", models)
    m_texts = [btn.text for row in m_kb.inline_keyboard for btn in row]
    assert "* Orchestrator (Gemini 4 Neon High) ›" in m_texts

    submodels = [
        ("Gemini 4 Neon", "High", True),
        ("Gemini 4 Carbon", "Medium", False),
    ]
    _, o_kb = build_orchestrator_view(app, "Orchestrator Gemini 4 Neon High", submodels)
    o_buttons = [btn for row in o_kb.inline_keyboard for btn in row]
    assert "* Gemini 4 Neon (High) ›" in [b.text for b in o_buttons]
    assert "mdl:opick:t1:0" in [b.callback_data for b in o_buttons]
    assert all(len((b.callback_data or "").encode("utf-8")) < 64 for b in o_buttons)

    e_text, e_kb = build_efforts_view(
        app,
        "Gemini 4 Carbon",
        [("Low", False), ("Medium", False), ("High", True)],
        current="Orchestrator Gemini 4 Neon High",
        orchestrator=True,
    )
    assert "Orchestrator" in e_text
    e_cbs = [btn.callback_data for row in e_kb.inline_keyboard for btn in row]
    assert "mdl:orch" in e_cbs
    assert app.tokens["t2"] == ("Gemini 4 Carbon", True, ["Low", "Medium", "High"])

    assert _match_orchestrator_submodel("Orchestrator Gemini 4 Neon High", submodels) == "Gemini 4 Neon"

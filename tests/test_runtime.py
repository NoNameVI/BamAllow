from __future__ import annotations

from pathlib import Path
from types import SimpleNamespace
from typing import Any

from agy_remote.bot import AllowlistMiddleware, RemoteBotApp
from agy_remote.calibrator import dump_live_dom, inspect_dom
from agy_remote.cdp import CDPTarget
from agy_remote.config import SelectorConfig, Settings
from agy_remote.driver import ApprovalPrompt
from agy_remote.handlers.approval import build_approval_keyboard, maybe_notify_approval
from agy_remote.power import AwakeGuard


class StubCDPForCalibrator:
    def __init__(self, eval_result: dict[str, Any]) -> None:
        self.eval_result = eval_result

    async def list_targets(self) -> list[CDPTarget]:
        return [CDPTarget("1", "Antigravity", "https://127.0.0.1:54032/", "page", "ws://1")]

    async def ensure_connected(self) -> CDPTarget:
        return CDPTarget("1", "Antigravity", "https://127.0.0.1:54032/", "page", "ws://1")

    async def eval_js(self, expression: str, *, await_promise: bool = True) -> Any:
        return self.eval_result

    async def screenshot_png(self, clip: dict[str, float] | None = None) -> bytes:
        return b"\x89PNG\r\n\x1a\nfake"


async def test_allowlist_middleware_blocks_unlisted_user() -> None:
    mw = AllowlistMiddleware({123456})
    called = False

    async def handler(event: Any, data: dict[str, Any]) -> str:
        nonlocal called
        called = True
        return "ok"

    blocked_event = SimpleNamespace(from_user=SimpleNamespace(id=999999))
    assert await mw(handler, blocked_event, {}) is None
    assert called is False

    allowed_event = SimpleNamespace(from_user=SimpleNamespace(id=123456))
    assert await mw(handler, allowed_event, {}) == "ok"
    assert called is True


async def test_approval_repeat_notification_resets_after_clear() -> None:
    sent: list[tuple[int, str]] = []

    class FakeBot:
        async def send_message(self, chat_id: int, text: str, reply_markup: Any = None) -> None:
            sent.append((chat_id, text))

    app = RemoteBotApp(
        Settings(_env_file=None, telegram_bot_token="123:abc", allowed_user_ids="111"),
        SelectorConfig(),
    )
    app.bot = FakeBot()
    prompt = ApprovalPrompt(
        fingerprint="fp1",
        prompt_text="Allow echo?",
        buttons=["1. Yes, allow this time", "Skip"],
    )

    await maybe_notify_approval(app, 111, prompt)
    await maybe_notify_approval(app, 111, prompt)
    assert len(sent) == 1

    await maybe_notify_approval(app, 111, None)
    await maybe_notify_approval(app, 111, prompt)
    assert len(sent) == 2

    kb = build_approval_keyboard(prompt)
    texts = [b.text for row in kb.inline_keyboard for b in row]
    assert texts == ["Chọn 1", "Skip", "Ảnh gốc"]


async def test_inspect_dom_and_dump_live_dom_write_outputs(tmp_path: Path) -> None:
    cdp = StubCDPForCalibrator(
        {
            "page_title": "Antigravity",
            "url": "https://127.0.0.1:54032/",
            "matches": {"chat_input": {"matched": True, "selector": "div", "count": 1}},
            "main_interactive": [{"tag": "button"}],
            "floating_overlays": [],
            "shadow_roots_found": 0,
            "iframes_found": 0,
        }
    )
    res = await inspect_dom(cdp, SelectorConfig(chat_input=["div"]), output_dir=tmp_path)
    assert res.report_path is not None and res.report_path.is_file()
    assert res.screenshot_path is not None and res.screenshot_path.is_file()

    dump = await dump_live_dom(cdp, name="../bad name!", output_dir=tmp_path)
    assert dump.name == ".._bad_name_"
    assert dump.json_path.parent == tmp_path
    assert dump.json_path.is_file()
    assert dump.png_path.is_file()
    assert dump.main_button_count == 1


def test_awake_guard_disabled_is_noop() -> None:
    with AwakeGuard(enabled=False) as guard:
        assert guard.start() is False


async def test_send_or_edit_ignores_not_modified_and_falls_back_on_other_bad_request() -> None:
    from aiogram.exceptions import TelegramBadRequest
    from aiogram.methods import EditMessageText
    from aiogram.types import InlineKeyboardMarkup

    from agy_remote.handlers.navigation import send_or_edit

    method = EditMessageText(chat_id=1, message_id=1, text="x")
    markup = InlineKeyboardMarkup(inline_keyboard=[])

    class NotModifiedMsg:
        def __init__(self) -> None:
            self.answers = 0

        async def edit_text(self, text: str, reply_markup: Any = None) -> None:
            raise TelegramBadRequest(method=method, message="Bad Request: message is not modified")

        async def answer(self, text: str, reply_markup: Any = None) -> None:
            self.answers += 1

    class OtherErrorMsg:
        def __init__(self) -> None:
            self.answers = 0

        async def edit_text(self, text: str, reply_markup: Any = None) -> None:
            raise TelegramBadRequest(method=method, message="Bad Request: message to edit not found")

        async def answer(self, text: str, reply_markup: Any = None) -> None:
            self.answers += 1

    same_msg = NotModifiedMsg()
    await send_or_edit(same_msg, "hi", markup, edit=True)
    assert same_msg.answers == 0

    other_msg = OtherErrorMsg()
    await send_or_edit(other_msg, "hi", markup, edit=True)
    assert other_msg.answers == 1

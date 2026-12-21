from __future__ import annotations

import asyncio
import os
import time
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest

from agy_remote.bot import RemoteBotApp
from agy_remote.cdp import CDPError, CDPTarget
from agy_remote.config import SelectorConfig, Settings


class FakeDraftCDP:
    def __init__(self, eval_responses: list[Any] | None = None) -> None:
        self.eval_responses = list(eval_responses or [])
        self.eval_expressions: list[str] = []
        self.attached_batches: list[tuple[list[str], str | None]] = []
        self.clicks: list[tuple[float, float]] = []
        self.hovers: list[tuple[float, float]] = []
        self.cleared_inputs = 0
        self.enter_pressed = 0
        self.inserted_texts: list[str] = []

    async def ensure_connected(self) -> CDPTarget:
        return CDPTarget(id="1", title="Antigravity", url="http://127.0.0.1:59878/", type="page", ws_url="ws://1")

    async def eval_js(self, expression: str, *, await_promise: bool = True) -> Any:
        self.eval_expressions.append(expression)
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
        return None

    async def click_at(self, x: float, y: float) -> None:
        self.clicks.append((x, y))

    async def hover_at(self, x: float, y: float) -> None:
        self.hovers.append((x, y))

    async def clear_focused_input(self) -> None:
        self.cleared_inputs += 1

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
        self.attached_batches.append((list(files), selector))


class FakeUploadBot:
    def __init__(self, remote_sizes: dict[str, int] | None = None) -> None:
        self.remote_sizes = dict(remote_sizes or {})
        self.sent_messages: list[tuple[int, str, Any]] = []
        self.downloads: list[tuple[str, Path]] = []

    async def get_file(self, file_id: str) -> Any:
        return SimpleNamespace(
            file_id=file_id,
            file_path=f"files/{file_id}.bin",
            file_size=self.remote_sizes.get(file_id, 128),
        )

    async def download_file(self, file_path: str, destination: Path) -> None:
        Path(destination).write_bytes(b"mock-media-bytes")
        self.downloads.append((file_path, Path(destination)))

    async def send_message(self, chat_id: int, text: str, reply_markup: Any = None, parse_mode: Any = None) -> Any:
        self.sent_messages.append((chat_id, text, reply_markup))
        return SimpleNamespace(
            chat=SimpleNamespace(id=chat_id),
            edit_text=self._noop,
            delete=self._noop,
        )

    async def _noop(self, *args: Any, **kwargs: Any) -> None:
        return None


def _make_fake_message(chat_id: int = 111, **kwargs: Any) -> tuple[Any, list[tuple[str, Any]]]:
    replies: list[tuple[str, Any]] = []

    async def answer(text: str, reply_markup: Any = None, parse_mode: Any = None) -> Any:
        replies.append((text, reply_markup))
        return SimpleNamespace(chat=SimpleNamespace(id=chat_id))

    msg = SimpleNamespace(
        chat=SimpleNamespace(id=chat_id),
        from_user=SimpleNamespace(id=chat_id),
        text=kwargs.get("text"),
        caption=kwargs.get("caption"),
        media_group_id=kwargs.get("media_group_id"),
        photo=kwargs.get("photo"),
        document=kwargs.get("document"),
        audio=kwargs.get("audio"),
        voice=kwargs.get("voice"),
        video=kwargs.get("video"),
        answer=answer,
    )
    return msg, replies


def test_settings_upload_limits_and_sanitization(tmp_path: Path) -> None:
    from agy_remote.handlers.draft import cleanup_expired_uploads, resolve_upload_path, sanitize_upload_name

    settings = Settings(_env_file=None, telegram_bot_token="123:abc", allowed_user_ids="111")
    assert settings.max_upload_mb == 20
    assert settings.upload_ttl_hours == 24
    with pytest.raises(ValueError):
        Settings(_env_file=None, max_upload_mb=0)

    assert sanitize_upload_name("../../.env") == ".env"
    assert sanitize_upload_name("a:b*c?.png") == "a_b_c_.png"
    assert sanitize_upload_name("   ") == "upload.bin"

    resolved = resolve_upload_path(tmp_path, "../../sub/report final.pdf", unique_prefix="ab12")
    assert resolved.resolve().is_relative_to(tmp_path.resolve())
    assert resolved.name == "ab12_report_final.pdf"

    old_file = tmp_path / "old.png"
    new_file = tmp_path / "new.png"
    old_file.write_bytes(b"old")
    new_file.write_bytes(b"new")
    now = time.time()
    os.utime(old_file, (now - 90000, now - 90000))
    os.utime(new_file, (now - 60, now - 60))

    removed = cleanup_expired_uploads(tmp_path, max_age_hours=24, now=now)
    assert removed == 1
    assert not old_file.exists()
    assert new_file.exists()


async def test_driver_get_draft_state_parses_real_dom_chip_variants() -> None:
    from agy_remote.driver.draft import get_draft_state

    cdp = FakeDraftCDP(
        eval_responses=[
            {
                "text": "check these files",
                "can_send": True,
                "attachments": [
                    {"index": 0, "name": "Screenshot 2026-09-29 223558.png", "kind": "image"},
                    {"index": 1, "name": "0:00 / 0:49", "kind": "audio"},
                    {"index": 2, "name": "Recording 2026-12-21 124002.mp4", "kind": "video"},
                    {"index": 3, "name": "tiny.pdf", "kind": "file"},
                ],
            }
        ]
    )
    draft = await get_draft_state(cdp, SelectorConfig(chat_input=["div"], send_button=["button[data-testid='send-button']"]))
    assert draft.text == "check these files"
    assert draft.can_send is True
    assert [(a.index, a.name, a.kind) for a in draft.attachments] == [
        (0, "Screenshot 2026-09-29 223558.png", "image"),
        (1, "0:00 / 0:49", "audio"),
        (2, "Recording 2026-12-21 124002.mp4", "video"),
        (3, "tiny.pdf", "file"),
    ]
    js_sent = cdp.eval_expressions[0]
    assert "input-attachment" in js_sent
    assert "Remove audio" in js_sent


async def test_driver_attach_files_verifies_chips_increased_and_fails_on_timeout(tmp_path: Path) -> None:
    from agy_remote.driver.draft import attach_files

    f1 = tmp_path / "pic.png"
    f2 = tmp_path / "doc.pdf"
    f1.write_bytes(b"png")
    f2.write_bytes(b"pdf")

    cdp = FakeDraftCDP(
        eval_responses=[
            {"attachments": []},
            {
                "attachments": [
                    {"index": 0, "name": "pic.png", "kind": "image"},
                    {"index": 1, "name": "doc.pdf", "kind": "file"},
                ]
            },
        ]
    )
    chips = await attach_files(cdp, SelectorConfig(), [f1, f2])
    assert len(chips) == 2
    assert cdp.attached_batches == [([str(f1.resolve()), str(f2.resolve())], "[data-testid='agent-input-box'] input[type='file']")]

    cdp_fail = FakeDraftCDP(
        eval_responses=[
            {"attachments": [{"index": 0, "name": "old.png", "kind": "image"}]},
            {"attachments": [{"index": 0, "name": "old.png", "kind": "image"}]},
            {"attachments": [{"index": 0, "name": "old.png", "kind": "image"}]},
            {"attachments": [{"index": 0, "name": "old.png", "kind": "image"}]},
            {"attachments": [{"index": 0, "name": "old.png", "kind": "image"}]},
        ]
    )
    with pytest.raises(CDPError):
        await attach_files(cdp_fail, SelectorConfig(), [f1], verify_attempts=3, poll_delay=0.01)


async def test_driver_remove_attachment_clear_draft_and_send_draft() -> None:
    from agy_remote.driver.draft import clear_draft, remove_attachment, send_draft

    cdp_rm = FakeDraftCDP(
        eval_responses=[
            {
                "attachments": [
                    {"index": 0, "name": "pic.png", "kind": "image"},
                    {"index": 1, "name": "0:00 / 0:49", "kind": "audio"},
                ]
            },
            {"x": 722, "y": 768},
            {"attachments": [{"index": 0, "name": "pic.png", "kind": "image"}]},
        ]
    )
    ok, remaining = await remove_attachment(cdp_rm, SelectorConfig(), 1, verify_attempts=2, poll_delay=0.01)
    assert ok is True
    assert len(remaining) == 1
    assert cdp_rm.clicks == [(722.0, 768.0)]

    cdp_clear = FakeDraftCDP(
        eval_responses=[
            {"x": 498, "y": 757},
            {"x": 722, "y": 768},
            None,
            {"ok": True},
            {"text": "", "can_send": False, "attachments": []},
        ]
    )
    cleared, state_after = await clear_draft(cdp_clear, SelectorConfig(chat_input=["div"], send_button=["button"]))
    assert cleared is True
    assert cdp_clear.cleared_inputs == 1
    assert state_after.attachments == []
    assert state_after.text == ""

    cdp_send = FakeDraftCDP(
        eval_responses=[
            {"x": 1194, "y": 832},
            {"text": "", "can_send": False, "attachments": []},
        ]
    )
    sent = await send_draft(cdp_send, SelectorConfig(send_button=["button[data-testid='send-button']"]))
    assert sent is True
    assert cdp_send.clicks == [(1194.0, 832.0)]


def test_extract_media_descriptor_covers_all_five_telegram_types() -> None:
    from agy_remote.handlers.draft import extract_media_descriptor

    m_photo, _ = _make_fake_message(photo=[SimpleNamespace(file_id="p_sm", file_size=10), SimpleNamespace(file_id="p_lg", file_size=500)])
    m_doc, _ = _make_fake_message(document=SimpleNamespace(file_id="doc1", file_name="spec.pdf", file_size=1200, mime_type="application/pdf"))
    m_audio, _ = _make_fake_message(audio=SimpleNamespace(file_id="aud1", file_name=None, file_size=2048, mime_type="audio/mpeg"))
    m_voice, _ = _make_fake_message(voice=SimpleNamespace(file_id="voc1", file_size=900, mime_type="audio/ogg"))
    m_video, _ = _make_fake_message(video=SimpleNamespace(file_id="vid1", file_name="clip.mp4", file_size=4096, mime_type="video/mp4"))

    assert extract_media_descriptor(m_photo) == ("p_lg", "photo_p_lg.jpg", 500, "image")
    assert extract_media_descriptor(m_doc) == ("doc1", "spec.pdf", 1200, "file")
    assert extract_media_descriptor(m_audio) == ("aud1", "audio_aud1.mp3", 2048, "audio")
    assert extract_media_descriptor(m_voice) == ("voc1", "voice_voc1.ogg", 900, "audio")
    assert extract_media_descriptor(m_video) == ("vid1", "clip.mp4", 4096, "video")


async def test_handler_single_media_oversize_and_no_caption_stages_with_send_button(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    from agy_remote.driver import AttachmentChip, DraftState
    from agy_remote.handlers import draft as draft_handler

    app = RemoteBotApp(
        Settings(_env_file=None, telegram_bot_token="123:abc", allowed_user_ids="111", upload_dir=tmp_path, max_upload_mb=1),
        SelectorConfig(),
    )
    fake_bot = FakeUploadBot(remote_sizes={"big1": 2 * 1024 * 1024})
    app.bot = fake_bot

    attached_calls: list[list[Path]] = []
    turn_calls: list[str] = []

    async def fake_attach(paths: list[Path]) -> list[AttachmentChip]:
        attached_calls.append(list(paths))
        return [AttachmentChip(index=0, name=paths[0].name, kind="audio")]

    async def fake_get_draft() -> DraftState:
        return DraftState(
            text="",
            attachments=[AttachmentChip(index=0, name="voice_v1.ogg", kind="audio")],
            can_send=True,
        )

    async def fake_execute_turn(a: Any, chat_id: int, prompt: str = "", **kwargs: Any) -> None:
        turn_calls.append(prompt)

    app.driver.attach_files = fake_attach
    app.driver.get_draft_state = fake_get_draft
    monkeypatch.setattr(draft_handler, "execute_turn", fake_execute_turn, raising=False)

    big_msg, big_replies = _make_fake_message(
        document=SimpleNamespace(file_id="big1", file_name="huge.zip", file_size=2 * 1024 * 1024, mime_type="application/zip")
    )
    await draft_handler.process_media_messages(app, [big_msg])
    assert attached_calls == []
    assert fake_bot.downloads == []
    assert "vượt" in big_replies[0][0].lower() or "quá" in big_replies[0][0].lower()

    voice_msg, voice_replies = _make_fake_message(
        voice=SimpleNamespace(file_id="v1", file_size=1024, mime_type="audio/ogg")
    )
    await draft_handler.process_media_messages(app, [voice_msg])
    assert len(attached_calls) == 1
    assert attached_calls[0][0].name.endswith(".ogg")
    assert turn_calls == []
    btn_callbacks = [b.callback_data for row in voice_replies[0][1].inline_keyboard for b in row]
    assert "drf:send" in btn_callbacks
    assert "drf:clear" in btn_callbacks


async def test_handler_media_group_debounces_and_sends_caption_once(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    from agy_remote.driver import AttachmentChip
    from agy_remote.handlers import draft as draft_handler

    app = RemoteBotApp(
        Settings(_env_file=None, telegram_bot_token="123:abc", allowed_user_ids="111", upload_dir=tmp_path),
        SelectorConfig(),
    )
    app.bot = FakeUploadBot()

    attached_batches: list[list[Path]] = []
    turn_calls: list[str] = []

    async def fake_attach(paths: list[Path]) -> list[AttachmentChip]:
        attached_batches.append(list(paths))
        return [AttachmentChip(index=i, name=p.name, kind="image") for i, p in enumerate(paths)]

    async def fake_execute_turn(a: Any, chat_id: int, prompt: str = "", **kwargs: Any) -> None:
        turn_calls.append(prompt)

    app.driver.attach_files = fake_attach
    monkeypatch.setattr(draft_handler, "execute_turn", fake_execute_turn, raising=False)

    m1, _ = _make_fake_message(
        media_group_id="grp-1",
        caption="Describe all 3 items",
        photo=[SimpleNamespace(file_id="p1", file_size=100)],
    )
    m2, _ = _make_fake_message(
        media_group_id="grp-1",
        video=SimpleNamespace(file_id="v2", file_name="demo.mp4", file_size=200, mime_type="video/mp4"),
    )
    m3, _ = _make_fake_message(
        media_group_id="grp-1",
        document=SimpleNamespace(file_id="d3", file_name="notes.pdf", file_size=300, mime_type="application/pdf"),
    )

    await draft_handler.enqueue_media_message(app, m1, debounce_sec=0.05)
    await draft_handler.enqueue_media_message(app, m2, debounce_sec=0.05)
    await draft_handler.enqueue_media_message(app, m3, debounce_sec=0.05)
    await asyncio.sleep(0.15)

    assert len(attached_batches) == 1
    assert len(attached_batches[0]) == 3
    assert turn_calls == ["Describe all 3 items"]


async def test_handler_caption_respects_turn_lock_and_callbacks_work(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    from agy_remote.driver import AttachmentChip, DraftState
    from agy_remote.handlers import draft as draft_handler

    app = RemoteBotApp(
        Settings(_env_file=None, telegram_bot_token="123:abc", allowed_user_ids="111", upload_dir=tmp_path),
        SelectorConfig(),
    )
    app.bot = FakeUploadBot()

    async def fake_attach(paths: list[Path]) -> list[AttachmentChip]:
        return [AttachmentChip(index=0, name=paths[0].name, kind="image")]

    app.driver.attach_files = fake_attach

    await app.turn_lock.acquire()
    try:
        busy_msg, busy_replies = _make_fake_message(
            caption="Analyze this",
            photo=[SimpleNamespace(file_id="p_busy", file_size=100)],
        )
        await draft_handler.process_media_messages(app, [busy_msg])
        assert "[WARN]" in busy_replies[-1][0]
    finally:
        app.turn_lock.release()

    state = DraftState(
        text="",
        attachments=[
            AttachmentChip(index=0, name="a.png", kind="image"),
            AttachmentChip(index=1, name="0:00 / 0:49", kind="audio"),
        ],
        can_send=True,
    )
    text, markup = draft_handler.build_draft_view(app, state)
    assert "a.png" in text
    assert "0:00 / 0:49" in text
    callbacks = [b.callback_data for row in markup.inline_keyboard for b in row]
    assert any(cb.startswith("drf:rm:") and cb.endswith(":0") for cb in callbacks)
    assert any(cb.startswith("drf:rm:") and cb.endswith(":1") for cb in callbacks)
    assert "drf:send" in callbacks
    assert "drf:clear" in callbacks

    turned: list[tuple[str, bool]] = []

    async def fake_execute_turn(a: Any, chat_id: int, prompt: str = "", *, from_draft: bool = False) -> None:
        turned.append((prompt, from_draft))

    monkeypatch.setattr(draft_handler, "execute_turn", fake_execute_turn, raising=False)

    edited: list[str] = []

    async def edit_text(new_text: str, reply_markup: Any = None) -> None:
        edited.append(new_text)

    async def q_answer(msg: str = "", show_alert: bool = False) -> None:
        return None

    async def fake_remove(idx: int) -> tuple[bool, list[AttachmentChip]]:
        return True, [AttachmentChip(index=0, name="a.png", kind="image")]

    async def fake_get_draft() -> DraftState:
        return DraftState(text="", attachments=[AttachmentChip(index=0, name="a.png", kind="image")], can_send=True)

    app.driver.remove_attachment = fake_remove
    app.driver.get_draft_state = fake_get_draft

    rm_cb = next(cb for cb in callbacks if cb.endswith(":1"))
    q_rm = SimpleNamespace(
        data=rm_cb,
        message=SimpleNamespace(chat=SimpleNamespace(id=111), edit_text=edit_text),
        answer=q_answer,
    )
    await draft_handler.handle_draft_callback(app, q_rm)
    assert edited and "a.png" in edited[-1]

    q_send = SimpleNamespace(
        data="drf:send",
        message=SimpleNamespace(chat=SimpleNamespace(id=111), edit_text=edit_text),
        answer=q_answer,
    )
    await draft_handler.handle_draft_callback(app, q_send)
    assert turned == [("", True)]

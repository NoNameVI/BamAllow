from __future__ import annotations

import asyncio
import contextlib
import html
import logging
import mimetypes
import re
import secrets
import time
from pathlib import Path
from typing import TYPE_CHECKING, Any

from aiogram import F
from aiogram.exceptions import TelegramBadRequest
from aiogram.filters import Command
from aiogram.types import CallbackQuery, InlineKeyboardMarkup, Message
from aiogram.utils.keyboard import InlineKeyboardBuilder

from agy_remote.cdp import CDPError
from agy_remote.driver import DraftState
from agy_remote.handlers.core import execute_turn
from agy_remote.handlers.navigation import send_or_edit

if TYPE_CHECKING:
    from agy_remote.bot import RemoteBotApp

logger = logging.getLogger(__name__)

_MIME_EXT_MAP = {
    "image/jpeg": ".jpg",
    "image/png": ".png",
    "image/webp": ".webp",
    "image/gif": ".gif",
    "application/pdf": ".pdf",
    "audio/mpeg": ".mp3",
    "audio/mp3": ".mp3",
    "audio/ogg": ".ogg",
    "audio/mp4": ".m4a",
    "audio/wav": ".wav",
    "audio/x-wav": ".wav",
    "video/mp4": ".mp4",
    "video/quicktime": ".mov",
    "video/webm": ".webm",
}

_KIND_ICONS = {
    "image": "IMG",
    "audio": "AUD",
    "video": "VID",
    "file": "FILE",
}


def sanitize_upload_name(name: str) -> str:
    leaf = name.replace("\\", "/").split("/")[-1].strip()
    cleaned = re.sub(r"[^A-Za-z0-9._-]+", "_", leaf).strip("_")
    if not cleaned or cleaned in {".", ".."}:
        return "upload.bin"
    return cleaned[:120]


def resolve_upload_path(upload_dir: Path, filename: str, *, unique_prefix: str = "") -> Path:
    base = upload_dir.resolve()
    base.mkdir(parents=True, exist_ok=True)
    safe = sanitize_upload_name(filename)
    final_name = f"{unique_prefix}_{safe}" if unique_prefix else safe
    target = (base / final_name).resolve()
    if not target.is_relative_to(base):
        raise ValueError(f"Unsafe upload path rejected: {filename!r}")
    return target


def cleanup_expired_uploads(
    upload_dir: Path,
    *,
    max_age_hours: int = 24,
    now: float | None = None,
) -> int:
    if not upload_dir.exists():
        return 0
    ref_now = time.time() if now is None else now
    cutoff = ref_now - max(1, max_age_hours) * 3600
    removed = 0
    for entry in upload_dir.iterdir():
        try:
            if entry.is_file() and entry.stat().st_mtime < cutoff:
                entry.unlink(missing_ok=True)
                removed += 1
        except OSError:
            continue
    return removed


def _guess_extension(mime_type: str | None, default_ext: str) -> str:
    if mime_type:
        low = mime_type.split(";", 1)[0].strip().lower()
        if low in _MIME_EXT_MAP:
            return _MIME_EXT_MAP[low]
        guessed = mimetypes.guess_extension(low)
        if guessed:
            return guessed
    return default_ext


def extract_media_descriptor(message: Message) -> tuple[str, str, int | None, str] | None:
    photo = getattr(message, "photo", None)
    if photo:
        best = photo[-1]
        fid = str(best.file_id)
        return fid, f"photo_{fid}.jpg", getattr(best, "file_size", None), "image"

    doc = getattr(message, "document", None)
    if doc is not None:
        fid = str(doc.file_id)
        ext = _guess_extension(getattr(doc, "mime_type", None), ".bin")
        fname = getattr(doc, "file_name", None) or f"file_{fid}{ext}"
        return fid, str(fname), getattr(doc, "file_size", None), "file"

    audio = getattr(message, "audio", None)
    if audio is not None:
        fid = str(audio.file_id)
        ext = _guess_extension(getattr(audio, "mime_type", None), ".mp3")
        fname = getattr(audio, "file_name", None) or f"audio_{fid}{ext}"
        return fid, str(fname), getattr(audio, "file_size", None), "audio"

    voice = getattr(message, "voice", None)
    if voice is not None:
        fid = str(voice.file_id)
        ext = _guess_extension(getattr(voice, "mime_type", None), ".ogg")
        return fid, f"voice_{fid}{ext}", getattr(voice, "file_size", None), "audio"

    video = getattr(message, "video", None)
    if video is not None:
        fid = str(video.file_id)
        ext = _guess_extension(getattr(video, "mime_type", None), ".mp4")
        fname = getattr(video, "file_name", None) or f"video_{fid}{ext}"
        return fid, str(fname), getattr(video, "file_size", None), "video"

    return None


def build_draft_view(app: RemoteBotApp, draft: DraftState) -> tuple[str, InlineKeyboardMarkup]:
    tok = app.store_nav_token([a.index for a in draft.attachments])
    kb = InlineKeyboardBuilder()
    row_sizes: list[int] = []
    lines = ["<b>[DRAFT] Khung soạn thảo Antigravity</b>"]

    if draft.attachments:
        lines.append(f"Đính kèm (<code>{len(draft.attachments)}</code>):")
        for chip in draft.attachments[:15]:
            tag = _KIND_ICONS.get(chip.kind, "FILE")
            lines.append(f"• [{tag}] <code>{html.escape(chip.name)}</code>")
            kb.button(
                text=f"❌ {chip.name}"[:44],
                callback_data=f"drf:rm:{tok}:{chip.index}",
            )
            row_sizes.append(1)
    else:
        lines.append("Đính kèm: <i>Không có</i>")

    if draft.text.strip():
        preview = html.escape(draft.text.strip()[:300])
        lines.append(f"Chữ nháp: <i>{preview}</i>")

    action_row = 0
    if draft.can_send or draft.attachments or draft.text.strip():
        kb.button(text="Gửi ngay", callback_data="drf:send")
        kb.button(text="Xóa tất cả", callback_data="drf:clear")
        action_row += 2
    if action_row:
        row_sizes.append(action_row)

    kb.button(text="Làm mới", callback_data="drf:list")
    kb.button(text="← Menu", callback_data="menu:open")
    row_sizes.append(2)
    kb.adjust(*row_sizes)
    return "\n".join(lines), kb.as_markup()


async def _download_media_batch(
    app: RemoteBotApp,
    messages: list[Message],
) -> tuple[list[Path], list[str]]:
    max_bytes = app.settings.max_upload_mb * 1024 * 1024
    upload_dir = app.settings.upload_dir
    cleanup_expired_uploads(upload_dir, max_age_hours=app.settings.upload_ttl_hours)

    saved: list[Path] = []
    errors: list[str] = []
    for msg in messages:
        desc = extract_media_descriptor(msg)
        if desc is None:
            continue
        file_id, fname, msg_size, _kind = desc
        if msg_size is not None and msg_size > max_bytes:
            errors.append(f"{fname}: vượt giới hạn {app.settings.max_upload_mb} MB.")
            continue
        try:
            tg_file = await app.bot.get_file(file_id)
            remote_size = getattr(tg_file, "file_size", None)
            if remote_size is not None and remote_size > max_bytes:
                errors.append(f"{fname}: vượt giới hạn {app.settings.max_upload_mb} MB.")
                continue
            remote_path = getattr(tg_file, "file_path", None)
            if not remote_path:
                errors.append(f"{fname}: Telegram không trả file_path.")
                continue
            dest = resolve_upload_path(upload_dir, fname, unique_prefix=secrets.token_hex(4))
            await app.bot.download_file(remote_path, destination=dest)
            saved.append(dest)
        except Exception as exc:
            errors.append(f"{fname}: {exc}")
    return saved, errors


async def process_media_messages(app: RemoteBotApp, messages: list[Message]) -> None:
    if not messages:
        return
    reply_target = messages[0]
    chat_id = reply_target.chat.id
    app.remember_chat(chat_id)
    caption = next(
        (m.caption.strip() for m in messages if getattr(m, "caption", None) and m.caption.strip()),
        "",
    )
    if caption and app.turn_lock.locked():
        await reply_target.answer(
            "[WARN] Agent đang xử lý lượt trước — dùng /stop hoặc chờ xong.",
        )
        return

    saved, errors = await _download_media_batch(app, messages)
    if not saved:
        detail = "\n".join(errors) if errors else "Không tải được tệp đính kèm."
        await reply_target.answer(f"[WARN] {html.escape(detail)}")
        return

    try:
        chips = await app.driver.attach_files(saved)
    except CDPError as exc:
        await reply_target.answer(
            f"[ERR] Không đính kèm được vào Antigravity: <code>{html.escape(str(exc))}</code>",
        )
        return

    if caption:
        if app.turn_lock.locked():
            await reply_target.answer(
                "[WARN] Agent đang xử lý lượt trước — tệp đã được đính kèm vào nháp (/draft).",
            )
            return
        async with app.turn_lock:
            app.active_turn = True
            try:
                await execute_turn(app, chat_id, caption)
            finally:
                app.active_turn = False
        return

    draft = await app.driver.get_draft_state()
    if not draft.attachments and chips:
        draft = DraftState(text=draft.text, attachments=chips, can_send=True)
    text, markup = build_draft_view(app, draft)
    if errors:
        text = f"[WARN] {html.escape('; '.join(errors))}\n\n{text}"
    await reply_target.answer(text, reply_markup=markup)


async def enqueue_media_message(
    app: RemoteBotApp,
    message: Message,
    *,
    debounce_sec: float = 0.8,
) -> None:
    group_id = getattr(message, "media_group_id", None)
    if not group_id:
        await process_media_messages(app, [message])
        return

    key = (message.chat.id, str(group_id))
    bucket = app._media_groups.get(key)
    if bucket is None:
        bucket = {"messages": [], "task": None}
        app._media_groups[key] = bucket
    bucket["messages"].append(message)

    prev_task = bucket.get("task")
    if prev_task is not None and not prev_task.done():
        prev_task.cancel()

    async def _flush() -> None:
        await asyncio.sleep(debounce_sec)
        popped = app._media_groups.pop(key, None)
        if popped and popped["messages"]:
            await process_media_messages(app, popped["messages"])

    bucket["task"] = asyncio.create_task(_flush())


async def handle_draft_callback(app: RemoteBotApp, query: CallbackQuery) -> None:
    data = query.data or ""
    if not query.message:
        await query.answer()
        return

    if data == "drf:list":
        await query.answer()
        try:
            draft = await app.driver.get_draft_state()
            text, markup = build_draft_view(app, draft)
        except CDPError as exc:
            text = f"[ERR] Lỗi CDP: <code>{html.escape(str(exc))}</code>"
            _, markup = build_draft_view(app, DraftState())
        await send_or_edit(query.message, text, markup, edit=True)
        return

    if data.startswith("drf:rm:"):
        parts = data.split(":")
        if len(parts) != 4:
            await query.answer("Thiếu tham số.", show_alert=True)
            return
        tok, raw_idx = parts[2], parts[3]
        indices = app.get_nav_token(tok)
        if not isinstance(indices, list) or not raw_idx.isdigit():
            await query.answer("Danh sách cũ, bấm Làm mới.", show_alert=True)
            return
        idx = int(raw_idx)
        try:
            ok, _ = await app.driver.remove_attachment(idx)
            await query.answer("Đã gỡ đính kèm." if ok else "Không gỡ được đính kèm.")
            draft = await app.driver.get_draft_state()
            text, markup = build_draft_view(app, draft)
            await send_or_edit(query.message, text, markup, edit=True)
        except CDPError as exc:
            await query.answer(f"Lỗi CDP: {str(exc)[:100]}", show_alert=True)
        return

    if data == "drf:clear":
        try:
            ok, draft = await app.driver.clear_draft()
            await query.answer("Đã xóa toàn bộ nháp." if ok else "Chưa xóa hết nháp.")
            text, markup = build_draft_view(app, draft)
            await send_or_edit(query.message, text, markup, edit=True)
        except CDPError as exc:
            await query.answer(f"Lỗi CDP: {str(exc)[:100]}", show_alert=True)
        return

    if data == "drf:send":
        if app.turn_lock.locked():
            await query.answer("Agent đang bận xử lý lượt trước.", show_alert=True)
            return
        await query.answer("Đang gửi nháp...")
        with contextlib.suppress(TelegramBadRequest):
            await query.message.edit_text("[OK] Đang gửi đính kèm và nội dung nháp...")
        async with app.turn_lock:
            app.active_turn = True
            try:
                await execute_turn(app, query.message.chat.id, "", from_draft=True)
            finally:
                app.active_turn = False


def register_draft_handlers(app: RemoteBotApp) -> None:
    async def cmd_draft(message: Message) -> None:
        app.remember_chat(message.chat.id)
        try:
            draft = await app.driver.get_draft_state()
            text, markup = build_draft_view(app, draft)
        except CDPError as exc:
            await message.answer(f"[ERR] Lỗi CDP: <code>{html.escape(str(exc))}</code>")
            return
        await message.answer(text, reply_markup=markup)

    async def cmd_clear(message: Message) -> None:
        app.remember_chat(message.chat.id)
        try:
            ok, draft = await app.driver.clear_draft()
        except CDPError as exc:
            await message.answer(f"[ERR] Lỗi CDP: <code>{html.escape(str(exc))}</code>")
            return
        text, markup = build_draft_view(app, draft)
        prefix = "[OK] Đã xóa sạch nháp và đính kèm.\n\n" if ok else "[WARN] Một phần nháp chưa xóa hết.\n\n"
        await message.answer(prefix + text, reply_markup=markup)

    async def on_media(message: Message) -> None:
        await enqueue_media_message(app, message)

    async def cb_draft(query: CallbackQuery) -> None:
        await handle_draft_callback(app, query)

    app.router.message(Command("draft"))(cmd_draft)
    app.router.message(Command("clear"))(cmd_clear)
    app.router.message(F.photo | F.document | F.audio | F.voice | F.video)(on_media)
    app.router.callback_query(F.data.startswith("drf:"))(cb_draft)

from __future__ import annotations

import contextlib
import html
import logging
import time
from typing import TYPE_CHECKING

from aiogram import F
from aiogram.exceptions import TelegramAPIError, TelegramBadRequest, TelegramRetryAfter
from aiogram.types import BufferedInputFile, CallbackQuery, InlineKeyboardMarkup
from aiogram.utils.keyboard import InlineKeyboardBuilder

from agy_remote.cdp import CDPError
from agy_remote.driver import ApprovalPrompt
from agy_remote.formatting import build_approval_message

if TYPE_CHECKING:
    from agy_remote.bot import RemoteBotApp

logger = logging.getLogger(__name__)


def build_approval_keyboard(approval: ApprovalPrompt) -> InlineKeyboardMarkup:
    kb = InlineKeyboardBuilder()
    skip_idx: int | None = None
    option_buttons: list[tuple[int, str]] = []

    for idx, label in enumerate(approval.buttons):
        clean = label.strip()
        if clean.lower() == "skip":
            skip_idx = idx
            continue
        option_buttons.append((idx, clean))

    all_numbered = bool(option_buttons) and all(
        lbl.split(".", 1)[0].isdigit() and "." in lbl for _, lbl in option_buttons
    )

    row_sizes: list[int] = []
    if all_numbered:
        for idx, lbl in option_buttons:
            num = lbl.split(".", 1)[0].strip()
            kb.button(text=f"Chọn {num}", callback_data=f"ap:{approval.fingerprint}:{idx}")
        count = len(option_buttons)
        while count > 0:
            take = min(3, count)
            row_sizes.append(take)
            count -= take
    else:
        for idx, lbl in option_buttons:
            kb.button(text=lbl[:28], callback_data=f"ap:{approval.fingerprint}:{idx}")
            row_sizes.append(1)

    if skip_idx is not None:
        kb.button(text="Skip", callback_data=f"ap:{approval.fingerprint}:{skip_idx}")
        kb.button(text="Ảnh gốc", callback_data=f"apimg:{approval.fingerprint}")
        row_sizes.append(2)
    else:
        kb.button(text="Ảnh gốc", callback_data=f"apimg:{approval.fingerprint}")
        row_sizes.append(1)

    kb.adjust(*row_sizes)
    return kb.as_markup()


async def maybe_notify_approval(
    app: RemoteBotApp,
    chat_id: int,
    approval: ApprovalPrompt | None,
) -> None:
    if approval is None:
        app.clear_active_approval()
        return
    if not app.remember_approval(approval):
        return
    if time.monotonic() < app.approval_retry_at:
        return
    text, truncated = build_approval_message(
        approval.prompt_text,
        approval.buttons,
        prompt_missing=approval.prompt_missing,
    )
    kb = build_approval_keyboard(approval)
    try:
        await app.bot.send_message(chat_id, text, reply_markup=kb)
    except Exception as exc:
        app.approval_failures += 1
        delay = min(30.0, 2.0 ** min(app.approval_failures, 5))
        if isinstance(exc, TelegramRetryAfter):
            delay = float(exc.retry_after)
        app.approval_retry_at = time.monotonic() + delay
        logger.warning("Approval notification failed, retrying in %.0fs: %s", delay, exc)
        return
    app.mark_approval_notified(approval.fingerprint)

    if truncated:
        full = "\n\n".join([approval.prompt_text, *approval.buttons])
        doc = BufferedInputFile(full.encode("utf-8", "replace"), filename="approval.txt")
        try:
            await app.bot.send_document(chat_id, document=doc, caption="Toàn văn yêu cầu duyệt")
        except Exception as exc:
            logger.warning("Could not send full approval text: %s", exc)


def register_approval_handlers(app: RemoteBotApp) -> None:
    async def cb_approve(query: CallbackQuery) -> None:
        parts = (query.data or "").split(":")
        if len(parts) != 3:
            await query.answer("Dữ liệu nút không hợp lệ.", show_alert=True)
            return
        async with app.approval_lock:
            await _approve(query, parts[1], parts[2])

    async def _approve(query: CallbackQuery, fingerprint: str, raw_idx: str) -> None:
        cached = app.get_approval_record(fingerprint)
        label: str | None = None
        if cached is not None:
            buttons, _ = cached
            try:
                label = buttons[int(raw_idx)]
            except (ValueError, IndexError):
                label = None

        if not label:
            await query.answer("Thẻ xác nhận đã hết hạn.", show_alert=True)
            return

        with contextlib.suppress(TelegramAPIError):
            await query.answer(f"Đang gửi: {label[:32]}")
        shown = html.escape(label[:300])
        try:
            result = await app.driver.click_approval_button(fingerprint, label)
        except CDPError as exc:
            if query.message:
                await query.message.answer(
                    f"[ERR] Lỗi CDP khi duyệt, chưa chắc đã bấm. Kiểm tra /shot: "
                    f"<code>{html.escape(str(exc))}</code>"
                )
            return

        if result == "stale":
            app.forget_approval(fingerprint)
            app.clear_active_approval()
            if query.message:
                with contextlib.suppress(TelegramBadRequest):
                    await query.message.edit_reply_markup(reply_markup=None)
                await query.message.answer(
                    "[WARN] Thẻ này đã cũ, màn hình không còn đúng yêu cầu đó. "
                    "<b>Chưa bấm gì cả.</b> Nếu còn yêu cầu khác, bot sẽ gửi thẻ mới."
                )
            return

        if result == "unconfirmed":
            if query.message:
                await query.message.answer(
                    f"[WARN] Đã chọn '{shown}' nhưng chưa bấm Submit được hoặc thẻ vừa thay đổi. Kiểm tra /shot."
                )
            return

        cleared = await app.driver.verify_approval_cleared(fingerprint)
        if cleared:
            app.forget_approval(fingerprint)
            app.clear_active_approval()
            if query.message:
                with contextlib.suppress(TelegramBadRequest):
                    await query.message.edit_text(
                        f"[OK] Đã chọn: <b>{shown}</b>",
                        reply_markup=None,
                    )
        elif query.message:
            await query.message.answer(
                f"[WARN] Đã bấm '{shown}' nhưng thẻ xác nhận vẫn còn. Thử bấm lại hoặc /shot."
            )

    async def cb_approval_photo(query: CallbackQuery) -> None:
        parts = (query.data or "").split(":")
        if len(parts) != 2 or not query.message:
            await query.answer("Nút không hợp lệ.", show_alert=True)
            return
        fingerprint = parts[1]
        try:
            live = (await app.driver.get_state()).approval
            if live is None or live.fingerprint != fingerprint:
                await query.answer("Thẻ này đã cũ, màn hình đang hiện nội dung khác.", show_alert=True)
                return
            await query.answer("Đang chụp ảnh gốc...")
            png = await app.driver.screenshot(clip=live.clip_rect)
            photo = BufferedInputFile(png, filename="confirm.png")
            await app.bot.send_photo(query.message.chat.id, photo=photo, caption="[CONFIRM] Ảnh gốc")
        except CDPError as exc:
            await query.message.answer(
                f"[ERR] Không chụp được ảnh: <code>{html.escape(str(exc))}</code>"
            )

    app.router.callback_query(F.data.startswith("ap:"))(cb_approve)
    app.router.callback_query(F.data.startswith("apimg:"))(cb_approval_photo)

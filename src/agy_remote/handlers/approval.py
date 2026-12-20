from __future__ import annotations

import contextlib
import html
import logging
from typing import TYPE_CHECKING

from aiogram import F
from aiogram.exceptions import TelegramBadRequest
from aiogram.types import BufferedInputFile, CallbackQuery, InlineKeyboardMarkup
from aiogram.utils.keyboard import InlineKeyboardBuilder

from agy_remote.cdp import CDPError
from agy_remote.driver import ApprovalPrompt
from agy_remote.formatting import format_approval_html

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
    text = format_approval_html(approval.prompt_text, approval.buttons)
    kb = build_approval_keyboard(approval)
    await app.bot.send_message(chat_id, text, reply_markup=kb)


def register_approval_handlers(app: RemoteBotApp) -> None:
    async def cb_approve(query: CallbackQuery) -> None:
        parts = (query.data or "").split(":")
        if len(parts) != 3:
            await query.answer("Dữ liệu nút không hợp lệ.", show_alert=True)
            return
        _, fingerprint, raw_idx = parts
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

        await query.answer(f"Đang gửi: {label[:32]}")
        try:
            clicked = await app.driver.click_approval_button(label)
        except CDPError as exc:
            if query.message:
                await query.message.answer(
                    f"[ERR] Lỗi CDP khi duyệt: <code>{html.escape(str(exc))}</code>"
                )
            return

        if not clicked:
            if query.message:
                await query.message.answer(
                    f"[WARN] Không còn thấy nút '{html.escape(label)}' trên màn hình — thử /shot."
                )
            return

        cleared = await app.driver.verify_approval_cleared(fingerprint)
        if cleared:
            app.clear_active_approval()
            if query.message:
                with contextlib.suppress(TelegramBadRequest):
                    await query.message.edit_text(
                        f"[OK] Đã chọn: <b>{html.escape(label)}</b>",
                        reply_markup=None,
                    )
        else:
            if query.message:
                await query.message.answer(
                    f"[WARN] Đã bấm '{html.escape(label)}' nhưng thẻ xác nhận vẫn còn — thử bấm lại hoặc /shot."
                )

    async def cb_approval_photo(query: CallbackQuery) -> None:
        parts = (query.data or "").split(":")
        if len(parts) != 2 or not query.message:
            await query.answer("Nút không hợp lệ.", show_alert=True)
            return
        fingerprint = parts[1]
        cached = app.get_approval_record(fingerprint)
        clip = cached[1] if cached is not None else None
        await query.answer("Đang chụp ảnh gốc...")
        try:
            png = await app.driver.screenshot(clip=clip)
            photo = BufferedInputFile(png, filename="confirm.png")
            await app.bot.send_photo(query.message.chat.id, photo=photo, caption="[CONFIRM] Ảnh gốc")
        except CDPError as exc:
            await query.message.answer(
                f"[ERR] Không chụp được ảnh: <code>{html.escape(str(exc))}</code>"
            )

    app.router.callback_query(F.data.startswith("ap:"))(cb_approve)
    app.router.callback_query(F.data.startswith("apimg:"))(cb_approval_photo)

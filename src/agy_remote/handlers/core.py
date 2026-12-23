from __future__ import annotations

import asyncio
import contextlib
import html
import logging
import time
from pathlib import Path
from typing import TYPE_CHECKING

from aiogram import F
from aiogram.enums import ParseMode
from aiogram.exceptions import TelegramAPIError, TelegramBadRequest
from aiogram.filters import Command
from aiogram.types import BufferedInputFile, CallbackQuery, InlineKeyboardMarkup, Message
from aiogram.utils.keyboard import InlineKeyboardBuilder

from agy_remote.calibrator import dump_live_dom, format_inspection_summary, inspect_dom
from agy_remote.cdp import CDPError
from agy_remote.driver import UIState
from agy_remote.formatting import format_status_html, split_telegram_message
from agy_remote.handlers.approval import maybe_notify_approval

if TYPE_CHECKING:
    from agy_remote.bot import RemoteBotApp

logger = logging.getLogger(__name__)


def build_status_keyboard(*, running: bool) -> InlineKeyboardMarkup:
    kb = InlineKeyboardBuilder()
    if running:
        kb.button(text="Dừng", callback_data="ctrl:stop")
    kb.button(text="Ảnh màn hình", callback_data="ctrl:shot")
    kb.button(text="Menu", callback_data="menu:open")
    kb.adjust(2)
    return kb.as_markup()


def build_menu_keyboard() -> InlineKeyboardMarkup:
    kb = InlineKeyboardBuilder()
    kb.button(text="Projects", callback_data="nav:projects")
    kb.button(text="Hội thoại", callback_data="nav:chats:all")
    kb.button(text="Model", callback_data="mdl:list")
    kb.button(text="Đính kèm", callback_data="drf:list")
    kb.button(text="Trạng thái", callback_data="menu:status")
    kb.button(text="Ảnh màn hình", callback_data="ctrl:shot")
    kb.button(text="Chat mới", callback_data="menu:new")
    kb.button(text="Dừng tác vụ", callback_data="ctrl:stop")
    kb.button(text="Inspect DOM", callback_data="menu:inspect")
    kb.button(text="Dump DOM", callback_data="menu:dump")
    kb.adjust(2)
    return kb.as_markup()


async def send_screenshot(app: RemoteBotApp, chat_id: int) -> None:
    try:
        png = await app.driver.screenshot()
        photo = BufferedInputFile(png, filename="antigravity.png")
        await app.bot.send_photo(chat_id, photo=photo, caption="Antigravity 2.0")
    except CDPError as exc:
        await app.bot.send_message(
            chat_id,
            f"[ERR] Không chụp được màn hình: <code>{html.escape(str(exc))}</code>",
        )


async def build_status_view(app: RemoteBotApp) -> tuple[str, InlineKeyboardMarkup]:
    state = await app.driver.get_state()
    run_label = "Đang chạy" if state.is_running else "Rảnh"
    input_label = "OK" if state.has_chat_input else "Chưa khớp (/inspect)"
    lines = [
        "<b>[STATUS] Antigravity 2.0</b>",
        f"Cửa sổ: <i>{html.escape(state.page_title or '(không rõ)')}</i>",
        f"Trạng thái: {run_label} | Ô nhập: {input_label} | Phản hồi: <code>{state.response_count}</code>",
    ]
    if state.status_text:
        lines.append(f"Hoạt động: {html.escape(state.status_text[:200])}")
    if state.approval:
        lines.append(f"[CONFIRM] Đang chờ duyệt: {html.escape(', '.join(state.approval.buttons)[:160])}")
    return "\n".join(lines), build_status_keyboard(running=state.is_running)


async def safe_edit_status(status_msg: Message, text: str, *, running: bool) -> None:
    with contextlib.suppress(TelegramAPIError):
        await status_msg.edit_text(text, reply_markup=build_status_keyboard(running=running))


async def deliver_final_response(
    app: RemoteBotApp,
    chat_id: int,
    latest: UIState,
    before: UIState,
) -> None:
    final_text = latest.last_response.strip()
    if not final_text or (
        final_text == before.last_response.strip()
        and latest.response_count <= before.response_count
    ):
        await app.bot.send_message(
            chat_id,
            "[WARN] Không đọc được phản hồi mới từ DOM — thử /shot hoặc /dump.",
        )
        return

    if len(final_text) > app.settings.max_inline_chars:
        preview = final_text[:1500].rstrip() + "\n\n... (xem đầy đủ trong response.md)"
        await app.bot.send_message(chat_id, html.escape(preview))
        doc = BufferedInputFile(final_text.encode("utf-8"), filename="response.md")
        await app.bot.send_document(chat_id, document=doc, caption="response.md")
        return

    for chunk in split_telegram_message(final_text):
        await app.bot.send_message(chat_id, html.escape(chunk), parse_mode=ParseMode.HTML)


async def execute_turn(
    app: RemoteBotApp,
    chat_id: int,
    prompt: str = "",
    *,
    from_draft: bool = False,
) -> None:
    try:
        before = await app.driver.get_state()
        if from_draft and not prompt.strip():
            ok = await app.driver.send_draft()
            if not ok:
                await app.bot.send_message(
                    chat_id,
                    "[WARN] Không thấy đính kèm hoặc nội dung nháp để gửi.",
                )
                return
        else:
            await app.driver.send_prompt(prompt)
    except Exception as exc:
        await app.bot.send_message(
            chat_id,
            f"[ERR] Không gửi được prompt: <code>{html.escape(str(exc))}</code>",
        )
        return

    started_at = time.monotonic()
    last_edit_at = 0.0
    last_rendered = format_status_html(
        elapsed_sec=0,
        status_text="Đã gửi prompt, đang chờ phản hồi...",
        page_title=before.page_title,
    )
    status_msg = await app.bot.send_message(
        chat_id,
        last_rendered,
        reply_markup=build_status_keyboard(running=True),
    )

    saw_activity = False
    idle_stable_ticks = 0
    prev_response = before.last_response
    latest_state = before

    while True:
        await asyncio.sleep(app.settings.status_poll_interval_sec)
        elapsed = time.monotonic() - started_at

        try:
            state = await app.driver.get_state()
            latest_state = state
        except CDPError as exc:
            logger.warning("Transient CDP poll error during turn: %s", exc)
            if elapsed > 30:
                await safe_edit_status(
                    status_msg,
                    f"[ERR] Mất kết nối CDP: <code>{html.escape(str(exc))}</code> — thử /status",
                    running=False,
                )
                return
            continue

        await maybe_notify_approval(app, chat_id, state.approval)

        response_changed = (
            state.response_count > before.response_count
            or (state.last_response and state.last_response != before.last_response)
        )
        if state.is_running or response_changed or state.approval is not None:
            saw_activity = True

        now = time.monotonic()
        if now - last_edit_at >= app.settings.status_edit_interval_sec:
            rendered = format_status_html(
                elapsed_sec=elapsed,
                status_text=state.status_text or ("Đang xử lý..." if state.is_running else "Đang hoàn tất..."),
                page_title=state.page_title,
                has_approval=state.approval is not None,
            )
            if rendered != last_rendered:
                await safe_edit_status(status_msg, rendered, running=True)
                last_rendered = rendered
                last_edit_at = now

        if state.is_running or state.approval is not None:
            idle_stable_ticks = 0
            prev_response = state.last_response
            continue

        if saw_activity:
            if state.last_response == prev_response:
                idle_stable_ticks += 1
            else:
                idle_stable_ticks = 0
                prev_response = state.last_response
            if idle_stable_ticks >= 2:
                break
        elif elapsed >= 12.0:
            break

    with contextlib.suppress(TelegramAPIError):
        await status_msg.delete()
    await deliver_final_response(app, chat_id, latest_state, before)


def register_core_handlers(app: RemoteBotApp) -> None:
    async def cmd_help(message: Message) -> None:
        app.remember_chat(message.chat.id)
        text = (
            "<b>[MENU] Antigravity Remote (Chặng 1–4)</b>\n"
            "Nhắn chữ hoặc gửi ảnh/file/audio/voice/video để gửi vào khung chat đang mở.\n\n"
            "/menu — Bảng điều khiển nhanh\n"
            "/projects — Xem & chọn Project\n"
            "/chats [all] — Xem & chuyển cuộc hội thoại\n"
            "/model — Đổi Model & Thinking Effort\n"
            "/effort — Đổi nhanh Thinking Effort\n"
            "/draft — Xem, gửi ngay hoặc gỡ đính kèm nháp\n"
            "/clear — Xóa sạch tệp đính kèm & chữ nháp\n"
            "/status — Trạng thái CDP & Agent\n"
            "/shot — Chụp ảnh màn hình\n"
            "/stop — Dừng tác vụ đang chạy\n"
            "/new — Tạo cuộc hội thoại mới\n"
            "/inspect — Kiểm tra khớp DOM\n"
            "/dump [tên] — Chụp DOM thật ra _inspect_output/"
        )
        await message.answer(text, reply_markup=build_menu_keyboard())

    async def cmd_status(message: Message) -> None:
        app.remember_chat(message.chat.id)
        try:
            text, markup = await build_status_view(app)
        except CDPError as exc:
            await message.answer(f"[ERR] Chưa kết nối được CDP: <code>{html.escape(str(exc))}</code>")
            return
        await message.answer(text, reply_markup=markup)

    async def cmd_shot(message: Message) -> None:
        app.remember_chat(message.chat.id)
        await send_screenshot(app, message.chat.id)

    async def cmd_stop(message: Message) -> None:
        app.remember_chat(message.chat.id)
        try:
            stopped = await app.driver.stop_generation()
        except CDPError as exc:
            await message.answer(f"[ERR] Lỗi CDP: <code>{html.escape(str(exc))}</code>")
            return
        if stopped:
            await message.answer("[OK] Đã bấm dừng tác vụ.")
        else:
            await message.answer("[WARN] Không thấy nút dừng đang hiển thị.")

    async def cmd_new(message: Message) -> None:
        app.remember_chat(message.chat.id)
        try:
            ok = await app.driver.start_new_chat()
        except CDPError as exc:
            await message.answer(f"[ERR] Lỗi CDP: <code>{html.escape(str(exc))}</code>")
            return
        if ok:
            await message.answer("[OK] Đã mở cuộc hội thoại mới.")
        else:
            await message.answer("[WARN] Không tìm thấy nút New conversation — chạy /inspect.")

    async def cmd_inspect(message: Message) -> None:
        app.remember_chat(message.chat.id)
        try:
            res = await inspect_dom(app.cdp, app.selectors)
            state = await app.driver.get_state()
        except CDPError as exc:
            await message.answer(f"[ERR] Không soi được DOM: <code>{html.escape(str(exc))}</code>")
            return
        summary = format_inspection_summary(res)
        approval_str = ", ".join(state.approval.buttons) if state.approval else "None"
        full = f"{summary}\nApproval: {approval_str}"
        await message.answer(f"<pre>{html.escape(full[:3900])}</pre>")

    async def cmd_dump(message: Message) -> None:
        app.remember_chat(message.chat.id)
        parts = (message.text or "").split(maxsplit=1)
        snap_name = parts[1].strip() if len(parts) > 1 and parts[1].strip() else "snapshot"
        try:
            res = await dump_live_dom(app.cdp, name=snap_name, output_dir=Path("_inspect_output"))
            state = await app.driver.get_state()
        except CDPError as exc:
            await message.answer(f"[ERR] Không dump được DOM: <code>{html.escape(str(exc))}</code>")
            return
        approval_str = ", ".join(state.approval.buttons) if state.approval else "None"
        await message.answer(
            f"[OK] Đã lưu <code>{html.escape(str(res.json_path))}</code> & <code>{html.escape(str(res.png_path))}</code>\n"
            f"Targets: <code>{res.target_count}</code> | Buttons: <code>{res.main_button_count}</code> | Overlays: <code>{res.overlay_count}</code>\n"
            f"Approval: <code>{html.escape(approval_str)}</code>"
        )

    async def on_prompt(message: Message) -> None:
        app.remember_chat(message.chat.id)
        prompt = (message.text or "").strip()
        if not prompt:
            return
        if app.turn_lock.locked():
            await message.answer("[WARN] Agent đang xử lý lượt trước — dùng /stop hoặc chờ xong.")
            return
        async with app.turn_lock:
            app.active_turn = True
            try:
                await execute_turn(app, message.chat.id, prompt)
            finally:
                app.active_turn = False

    async def cb_stop(query: CallbackQuery) -> None:
        try:
            stopped = await app.driver.stop_generation()
            await query.answer("Đã gửi lệnh dừng." if stopped else "Không thấy tác vụ đang chạy.")
        except CDPError as exc:
            await query.answer(f"Lỗi CDP: {str(exc)[:120]}", show_alert=True)

    async def cb_shot(query: CallbackQuery) -> None:
        await query.answer("Đang chụp...")
        if query.message:
            await send_screenshot(app, query.message.chat.id)

    async def cb_menu(query: CallbackQuery) -> None:
        action = (query.data or "").split(":", 1)[-1]
        if not query.message:
            await query.answer()
            return
        if action == "open":
            await query.answer()
            with contextlib.suppress(TelegramBadRequest):
                await query.message.edit_text(
                    "<b>[MENU] Điều khiển nhanh (Chặng 1–4)</b>",
                    reply_markup=build_menu_keyboard(),
                )
            return
        if action == "status":
            await query.answer()
            try:
                text, markup = await build_status_view(app)
            except CDPError as exc:
                text = f"[ERR] Lỗi CDP: <code>{html.escape(str(exc))}</code>"
                markup = build_menu_keyboard()
            with contextlib.suppress(TelegramBadRequest):
                await query.message.edit_text(text, reply_markup=markup)
            return
        if action == "new":
            try:
                ok = await app.driver.start_new_chat()
            except CDPError as exc:
                await query.answer(f"Lỗi CDP: {str(exc)[:100]}", show_alert=True)
                return
            await query.answer("Đã mở chat mới." if ok else "Không thấy nút chat mới.")
            with contextlib.suppress(TelegramBadRequest):
                await query.message.edit_text(
                    "[OK] Đã mở cuộc hội thoại mới." if ok else "[WARN] Không tìm thấy nút New conversation.",
                    reply_markup=build_menu_keyboard(),
                )
            return
        if action == "inspect":
            await query.answer("Đang kiểm tra DOM...")
            try:
                res = await inspect_dom(app.cdp, app.selectors)
                summary = format_inspection_summary(res)
                with contextlib.suppress(TelegramBadRequest):
                    await query.message.edit_text(
                        f"<pre>{html.escape(summary[:3800])}</pre>",
                        reply_markup=build_menu_keyboard(),
                    )
            except CDPError as exc:
                await query.message.answer(f"[ERR] Không soi được DOM: <code>{html.escape(str(exc))}</code>")
            return
        if action == "dump":
            await query.answer("Đang dump DOM...")
            try:
                res = await dump_live_dom(app.cdp, name="snapshot", output_dir=Path("_inspect_output"))
                with contextlib.suppress(TelegramBadRequest):
                    await query.message.edit_text(
                        f"[OK] Đã lưu <code>{html.escape(str(res.json_path))}</code> (buttons={res.main_button_count})",
                        reply_markup=build_menu_keyboard(),
                    )
            except CDPError as exc:
                await query.message.answer(f"[ERR] Không dump được DOM: <code>{html.escape(str(exc))}</code>")

    app.router.message(Command("start", "help", "menu"))(cmd_help)
    app.router.message(Command("status"))(cmd_status)
    app.router.message(Command("shot"))(cmd_shot)
    app.router.message(Command("stop"))(cmd_stop)
    app.router.message(Command("new"))(cmd_new)
    app.router.message(Command("inspect"))(cmd_inspect)
    app.router.message(Command("dump"))(cmd_dump)
    app.router.message(F.text & ~F.text.startswith("/"))(on_prompt)

    app.router.callback_query(F.data == "ctrl:stop")(cb_stop)
    app.router.callback_query(F.data == "ctrl:shot")(cb_shot)
    app.router.callback_query(F.data.startswith("menu:"))(cb_menu)

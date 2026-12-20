from __future__ import annotations

import contextlib
import html
from typing import TYPE_CHECKING

from aiogram import F
from aiogram.exceptions import TelegramBadRequest
from aiogram.filters import Command
from aiogram.types import CallbackQuery, InlineKeyboardMarkup, Message
from aiogram.utils.keyboard import InlineKeyboardBuilder

from agy_remote.cdp import CDPError
from agy_remote.driver import ModelItem
from agy_remote.handlers.navigation import send_or_edit

if TYPE_CHECKING:
    from agy_remote.bot import RemoteBotApp


def build_models_view(
    app: RemoteBotApp,
    current: str,
    models: list[ModelItem],
) -> tuple[str, InlineKeyboardMarkup]:
    tok = app.store_nav_token([(m.name, m.has_effort, m.is_orchestrator) for m in models])
    kb = InlineKeyboardBuilder()
    row_sizes: list[int] = []
    cur_low = current.lower()
    lines = [
        "<b>[MODEL] Chọn Model</b>",
        f"Hiện tại: <code>{html.escape(current or '(không rõ)')}</code>",
    ]
    if not models:
        lines.append("Không đọc được danh sách model — thử /dump model.")
    else:
        for m in models[:20]:
            is_cur = bool(cur_low) and cur_low.startswith(m.name.lower())
            prefix = "* " if is_cur else ""
            sub = f" ({m.sub_label})" if m.is_orchestrator and m.sub_label else ""
            suffix = " ›" if (m.has_effort or m.is_orchestrator) else ""
            kb.button(
                text=f"{prefix}{m.name}{sub}{suffix}"[:48],
                callback_data=f"mdl:pick:{tok}:{m.index}",
            )
            row_sizes.append(1)

    kb.button(text="← Menu", callback_data="menu:open")
    row_sizes.append(1)
    kb.adjust(*row_sizes)
    return "\n".join(lines), kb.as_markup()


def build_orchestrator_view(
    app: RemoteBotApp,
    current: str,
    submodels: list[tuple[str, str, bool]],
) -> tuple[str, InlineKeyboardMarkup]:
    tok = app.store_nav_token([name for name, _, _ in submodels])
    kb = InlineKeyboardBuilder()
    row_sizes: list[int] = []
    lines = [
        "<b>[MODEL] Orchestrator — Chọn Model con</b>",
        f"Hiện tại: <code>{html.escape(current or '(không rõ)')}</code>",
    ]
    if not submodels:
        lines.append("Không đọc được danh sách model của Orchestrator — thử /dump Orchestrator.")
    else:
        for idx, (name, effort, checked) in enumerate(submodels[:20]):
            mark = "* " if checked else ""
            eff_tag = f" ({effort})" if effort else ""
            kb.button(
                text=f"{mark}{name}{eff_tag} ›"[:48],
                callback_data=f"mdl:opick:{tok}:{idx}",
            )
            row_sizes.append(1)

    kb.button(text="← Models", callback_data="mdl:list")
    kb.button(text="← Menu", callback_data="menu:open")
    row_sizes.append(2)
    kb.adjust(*row_sizes)
    return "\n".join(lines), kb.as_markup()


def build_efforts_view(
    app: RemoteBotApp,
    model_base: str,
    efforts: list[tuple[str, bool]],
    current: str = "",
    *,
    orchestrator: bool = False,
) -> tuple[str, InlineKeyboardMarkup]:
    tok = app.store_nav_token((model_base, orchestrator, [label for label, _ in efforts]))
    kb = InlineKeyboardBuilder()
    row_sizes: list[int] = []
    title = (
        f"<b>[MODEL] Mức Effort — Orchestrator · {html.escape(model_base)}</b>"
        if orchestrator
        else f"<b>[MODEL] Mức Thinking Effort — {html.escape(model_base)}</b>"
    )
    lines = [title]
    if current:
        lines.append(f"Hiện tại: <code>{html.escape(current)}</code>")

    if not efforts:
        lines.append("Không đọc được danh sách Effort — thử /dump model.")
    else:
        for idx, (label, checked) in enumerate(efforts[:10]):
            mark = "* " if checked else ""
            kb.button(text=f"{mark}{label}"[:32], callback_data=f"mdl:eff:{tok}:{idx}")
        count = min(len(efforts), 10)
        while count > 0:
            take = min(2, count)
            row_sizes.append(take)
            count -= take

    if orchestrator:
        kb.button(text="← Orchestrator", callback_data="mdl:orch")
        kb.button(text="← Models", callback_data="mdl:list")
    else:
        kb.button(text="← Models", callback_data="mdl:list")
        kb.button(text="← Menu", callback_data="menu:open")
    row_sizes.append(2)
    kb.adjust(*row_sizes)
    return "\n".join(lines), kb.as_markup()


def _match_model_base(current: str, models: list[ModelItem]) -> ModelItem | None:
    cur_low = current.strip().lower()
    if not cur_low:
        return None
    matches = [m for m in models if cur_low.startswith(m.name.lower())]
    if not matches:
        return None
    return max(matches, key=lambda m: len(m.name))


def _match_orchestrator_submodel(
    current: str,
    submodels: list[tuple[str, str, bool]],
) -> str | None:
    cur = current.strip()
    if cur.lower().startswith("orchestrator"):
        cur = cur[len("orchestrator"):].strip()
    cur_low = cur.lower()
    matches = [name for name, _, _ in submodels if cur_low.startswith(name.lower())]
    if matches:
        return max(matches, key=len)
    for name, _, checked in submodels:
        if checked:
            return name
    return None


def register_model_handlers(app: RemoteBotApp) -> None:
    async def _show_models(target_msg: Message, *, edit: bool) -> None:
        async with app.turn_lock:
            current, models = await app.driver.list_models()
        text, markup = build_models_view(app, current, models)
        await send_or_edit(target_msg, text, markup, edit=edit)

    async def _show_orchestrator(target_msg: Message, *, edit: bool) -> None:
        async with app.turn_lock:
            current = await app.driver.get_current_model()
            submodels = await app.driver.list_orchestrator_models()
        text, markup = build_orchestrator_view(app, current, submodels)
        await send_or_edit(target_msg, text, markup, edit=edit)

    async def cmd_model(message: Message) -> None:
        app.remember_chat(message.chat.id)
        if app.turn_lock.locked():
            await message.answer("[WARN] Agent đang xử lý lượt hiện tại — thử lại sau khi xong.")
            return
        try:
            await _show_models(message, edit=False)
        except CDPError as exc:
            await message.answer(f"[ERR] Lỗi CDP: <code>{html.escape(str(exc))}</code>")

    async def cmd_effort(message: Message) -> None:
        app.remember_chat(message.chat.id)
        if app.turn_lock.locked():
            await message.answer("[WARN] Agent đang xử lý lượt hiện tại — thử lại sau khi xong.")
            return
        try:
            async with app.turn_lock:
                current = await app.driver.get_current_model()
                if current.strip().lower().startswith("orchestrator"):
                    submodels = await app.driver.list_orchestrator_models()
                    sub_name = _match_orchestrator_submodel(current, submodels)
                    if not sub_name:
                        await message.answer(
                            f"[WARN] Không nhận diện được model con của Orchestrator (<code>{html.escape(current or '?')}</code>) — dùng /model."
                        )
                        return
                    efforts = await app.driver.list_model_efforts(sub_name, orchestrator=True)
                    text, markup = build_efforts_view(
                        app,
                        sub_name,
                        efforts,
                        current=current,
                        orchestrator=True,
                    )
                else:
                    current, models = await app.driver.list_models()
                    matched = _match_model_base(current, models)
                    if not matched:
                        await message.answer(
                            f"[WARN] Không nhận diện được model hiện tại (<code>{html.escape(current or '?')}</code>) — dùng /model."
                        )
                        return
                    if not matched.has_effort:
                        await message.answer(
                            f"[WARN] Model <code>{html.escape(matched.name)}</code> không có mức Thinking Effort — dùng /model."
                        )
                        return
                    efforts = await app.driver.list_model_efforts(matched.name)
                    text, markup = build_efforts_view(app, matched.name, efforts, current=current)
        except CDPError as exc:
            await message.answer(f"[ERR] Lỗi CDP: <code>{html.escape(str(exc))}</code>")
            return
        await message.answer(text, reply_markup=markup)

    async def cb_model(query: CallbackQuery) -> None:
        data = query.data or ""
        parts = data.split(":")
        if not query.message:
            await query.answer()
            return

        if app.turn_lock.locked():
            await query.answer("Agent đang chạy lượt hiện tại — thử lại sau khi xong.", show_alert=True)
            return

        if data == "mdl:list":
            await query.answer("Đang đọc danh sách model...")
            try:
                await _show_models(query.message, edit=True)
            except CDPError as exc:
                await query.message.answer(f"[ERR] Lỗi CDP: <code>{html.escape(str(exc))}</code>")
            return

        if data == "mdl:orch":
            await query.answer("Đang đọc Orchestrator...")
            try:
                await _show_orchestrator(query.message, edit=True)
            except CDPError as exc:
                await query.message.answer(f"[ERR] Lỗi CDP: <code>{html.escape(str(exc))}</code>")
            return

        if len(parts) == 4 and parts[1] == "pick":
            _, _, tok, raw_idx = parts
            payload = app.get_nav_token(tok)
            try:
                item = payload[int(raw_idx)] if isinstance(payload, list) else ("", False, False)
                model_name, has_effort = item[0], bool(item[1])
                is_orch = bool(item[2]) if len(item) > 2 else False
            except (ValueError, IndexError, TypeError):
                model_name, has_effort, is_orch = "", False, False
            if not model_name:
                await query.answer("Danh sách hết hạn — gọi /model lại.", show_alert=True)
                return

            if is_orch:
                await query.answer("Đang đọc Orchestrator...")
                try:
                    await _show_orchestrator(query.message, edit=True)
                except CDPError as exc:
                    await query.message.answer(f"[ERR] Lỗi CDP: <code>{html.escape(str(exc))}</code>")
                return

            if has_effort:
                await query.answer(f"Đang đọc Effort của {model_name[:24]}...")
                try:
                    async with app.turn_lock:
                        current = await app.driver.get_current_model()
                        efforts = await app.driver.list_model_efforts(model_name)
                except CDPError as exc:
                    await query.message.answer(f"[ERR] Lỗi CDP: <code>{html.escape(str(exc))}</code>")
                    return
                text, markup = build_efforts_view(app, model_name, efforts, current=current)
                await send_or_edit(query.message, text, markup, edit=True)
                return

            await query.answer(f"Đang đổi sang {model_name[:24]}...")
            try:
                async with app.turn_lock:
                    ok, updated = await app.driver.select_model(model_name)
            except CDPError as exc:
                await query.message.answer(f"[ERR] Lỗi CDP: <code>{html.escape(str(exc))}</code>")
                return
            if ok:
                with contextlib.suppress(TelegramBadRequest):
                    await query.message.edit_text(
                        f"[OK] Model: <b>{html.escape(updated)}</b>",
                        reply_markup=None,
                    )
            else:
                await query.message.answer(
                    f"[WARN] Chưa xác minh đổi sang <b>{html.escape(model_name)}</b> "
                    f"(hiện tại: <code>{html.escape(updated or '?')}</code>) — thử /shot hoặc /dump model."
                )
            return

        if len(parts) == 4 and parts[1] == "opick":
            _, _, tok, raw_idx = parts
            payload = app.get_nav_token(tok)
            try:
                model_name = payload[int(raw_idx)] if isinstance(payload, list) else ""
            except (ValueError, IndexError, TypeError):
                model_name = ""
            if not model_name:
                await query.answer("Danh sách hết hạn — gọi /model lại.", show_alert=True)
                return

            await query.answer(f"Đang đọc Effort của {model_name[:20]}...")
            try:
                async with app.turn_lock:
                    current = await app.driver.get_current_model()
                    efforts = await app.driver.list_model_efforts(model_name, orchestrator=True)
            except CDPError as exc:
                await query.message.answer(f"[ERR] Lỗi CDP: <code>{html.escape(str(exc))}</code>")
                return
            text, markup = build_efforts_view(
                app,
                model_name,
                efforts,
                current=current,
                orchestrator=True,
            )
            await send_or_edit(query.message, text, markup, edit=True)
            return

        if len(parts) == 4 and parts[1] == "eff":
            _, _, tok, raw_idx = parts
            payload = app.get_nav_token(tok)
            try:
                model_base, is_orch, effort_list = payload if isinstance(payload, tuple) else ("", False, [])
                effort_label = effort_list[int(raw_idx)]
            except (ValueError, IndexError, TypeError):
                model_base, is_orch, effort_label = "", False, ""
            if not model_base or not effort_label:
                await query.answer("Danh sách hết hạn — gọi /model lại.", show_alert=True)
                return

            await query.answer(f"Đang chọn {effort_label}...")
            try:
                async with app.turn_lock:
                    ok, updated = await app.driver.select_model(
                        model_base,
                        effort=effort_label,
                        orchestrator=bool(is_orch),
                    )
            except CDPError as exc:
                await query.message.answer(f"[ERR] Lỗi CDP: <code>{html.escape(str(exc))}</code>")
                return
            if ok:
                with contextlib.suppress(TelegramBadRequest):
                    await query.message.edit_text(
                        f"[OK] Model: <b>{html.escape(updated)}</b>",
                        reply_markup=None,
                    )
            else:
                prefix_label = f"Orchestrator · {model_base}" if is_orch else model_base
                await query.message.answer(
                    f"[WARN] Chưa xác minh đổi sang <b>{html.escape(prefix_label)} ({html.escape(effort_label)})</b> "
                    f"(hiện tại: <code>{html.escape(updated or '?')}</code>) — thử /shot hoặc /dump model."
                )

    app.router.message(Command("model"))(cmd_model)
    app.router.message(Command("effort"))(cmd_effort)
    app.router.callback_query(F.data.startswith("mdl:"))(cb_model)

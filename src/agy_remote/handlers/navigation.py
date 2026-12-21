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
from agy_remote.driver import ConversationItem, ProjectItem

if TYPE_CHECKING:
    from agy_remote.bot import RemoteBotApp


def build_projects_view(
    app: RemoteBotApp,
    projects: list[ProjectItem],
) -> tuple[str, InlineKeyboardMarkup]:
    tok = app.store_nav_token([p.name for p in projects])
    kb = InlineKeyboardBuilder()
    lines = ["<b>[PROJECTS] Chọn project trên Antigravity</b>"]
    row_sizes: list[int] = []

    if not projects:
        lines.append("Không tìm thấy project nào trên sidebar.")
    else:
        for p in projects[:20]:
            mark = "* " if p.is_active else ""
            kb.button(text=f"{mark}{p.name}"[:48], callback_data=f"nav:prj:{tok}:{p.index}")
            row_sizes.append(1)

    kb.button(text="Tất cả hội thoại", callback_data="nav:chats:all")
    kb.button(text="← Menu", callback_data="menu:open")
    row_sizes.append(2)
    kb.adjust(*row_sizes)
    return "\n".join(lines), kb.as_markup()


def build_chats_view(
    app: RemoteBotApp,
    chats: list[ConversationItem],
    *,
    project_scope: str = "",
) -> tuple[str, InlineKeyboardMarkup]:
    tok = app.store_nav_token(
        [(c.cascade_id, c.project, c.title) for c in chats]
    )
    kb = InlineKeyboardBuilder()
    row_sizes: list[int] = []

    if project_scope:
        header = f"<b>[CHATS] Project: {html.escape(project_scope)}</b>"
    else:
        header = "<b>[CHATS] Tất cả hội thoại đang hiện</b>"

    lines = [header]
    if not chats:
        lines.append("Không thấy cuộc hội thoại nào.")
    else:
        shown = chats[:18]
        for i, c in enumerate(shown, 1):
            mark = "* " if c.is_selected else ""
            proj_tag = "" if project_scope else (f"[{c.project}] " if c.project else "[Ngoài project] ")
            sub = f" ({c.subtitle})" if c.subtitle else ""
            lines.append(f"<b>{i}.</b> {mark}{html.escape(proj_tag + c.title + sub)}")
            kb.button(text=f"Mở {i}", callback_data=f"nav:cht:{tok}:{i - 1}")
        count = len(shown)
        while count > 0:
            take = min(3, count)
            row_sizes.append(take)
            count -= take

    if project_scope:
        kb.button(text="← Projects", callback_data="nav:projects")
        kb.button(text="Tất cả", callback_data="nav:chats:all")
        row_sizes.append(2)
    else:
        kb.button(text="← Projects", callback_data="nav:projects")
        kb.button(text="← Menu", callback_data="menu:open")
        row_sizes.append(2)

    kb.adjust(*row_sizes)
    return "\n".join(lines)[:3900], kb.as_markup()


async def send_or_edit(
    target_msg: Message,
    text: str,
    markup: InlineKeyboardMarkup,
    *,
    edit: bool,
) -> None:
    if edit:
        try:
            await target_msg.edit_text(text, reply_markup=markup)
            return
        except TelegramBadRequest as exc:
            if "message is not modified" in str(exc).lower():
                return
    await target_msg.answer(text, reply_markup=markup)


def register_navigation_handlers(app: RemoteBotApp) -> None:
    async def cmd_projects(message: Message) -> None:
        app.remember_chat(message.chat.id)
        try:
            projects = await app.driver.list_projects()
        except CDPError as exc:
            await message.answer(f"[ERR] Lỗi CDP: <code>{html.escape(str(exc))}</code>")
            return
        text, markup = build_projects_view(app, projects)
        await message.answer(text, reply_markup=markup)

    async def cmd_chats(message: Message) -> None:
        app.remember_chat(message.chat.id)
        arg_parts = (message.text or "").split(maxsplit=1)
        arg = arg_parts[1].strip() if len(arg_parts) > 1 else ""
        if arg.lower() in {"all", "*"}:
            scope = ""
        elif arg:
            scope = arg
        else:
            scope = app.selected_project
            if not scope:
                with contextlib.suppress(CDPError):
                    scope = await app.driver.get_active_project_name()

        try:
            chats = await app.driver.list_conversations(project_name=scope, limit=18)
        except CDPError as exc:
            await message.answer(f"[ERR] Lỗi CDP: <code>{html.escape(str(exc))}</code>")
            return
        text, markup = build_chats_view(app, chats, project_scope=scope)
        await message.answer(text, reply_markup=markup)

    async def cb_nav(query: CallbackQuery) -> None:
        data = query.data or ""
        parts = data.split(":")
        if not query.message:
            await query.answer()
            return

        if data == "nav:projects":
            await query.answer()
            try:
                projects = await app.driver.list_projects()
            except CDPError as exc:
                await query.message.answer(f"[ERR] Lỗi CDP: <code>{html.escape(str(exc))}</code>")
                return
            text, markup = build_projects_view(app, projects)
            await send_or_edit(query.message, text, markup, edit=True)
            return

        if data == "nav:chats:all":
            await query.answer()
            app.selected_project = ""
            try:
                chats = await app.driver.list_conversations(project_name="", limit=18)
            except CDPError as exc:
                await query.message.answer(f"[ERR] Lỗi CDP: <code>{html.escape(str(exc))}</code>")
                return
            text, markup = build_chats_view(app, chats, project_scope="")
            await send_or_edit(query.message, text, markup, edit=True)
            return

        if len(parts) == 4 and parts[1] == "prj":
            _, _, tok, raw_idx = parts
            names = app.get_nav_token(tok)
            try:
                project_name = names[int(raw_idx)] if isinstance(names, list) else None
            except (ValueError, IndexError):
                project_name = None
            if not project_name:
                await query.answer("Danh sách hết hạn — gọi /projects lại.", show_alert=True)
                return

            await query.answer(f"Đang mở: {project_name[:30]}")
            try:
                ok = await app.driver.expand_project(project_name)
                chats = await app.driver.list_conversations(project_name=project_name, limit=18) if ok else []
            except CDPError as exc:
                await query.message.answer(f"[ERR] Lỗi CDP: <code>{html.escape(str(exc))}</code>")
                return
            if not ok:
                await query.message.answer(f"[WARN] Không thấy project '{html.escape(project_name)}' trên sidebar.")
                return
            app.selected_project = project_name
            text, markup = build_chats_view(app, chats, project_scope=project_name)
            await send_or_edit(query.message, text, markup, edit=True)
            return

        if len(parts) == 4 and parts[1] == "cht":
            _, _, tok, raw_idx = parts
            items = app.get_nav_token(tok)
            try:
                cascade_id, proj, title = items[int(raw_idx)] if isinstance(items, list) else ("", "", "")
            except (ValueError, IndexError, TypeError):
                cascade_id, proj, title = "", "", ""
            if not title and not cascade_id:
                await query.answer("Danh sách hết hạn — gọi /chats lại.", show_alert=True)
                return

            if app.turn_lock.locked():
                await query.answer("Agent đang chạy lượt hiện tại — thử lại sau khi xong.", show_alert=True)
                return

            await query.answer("Đang chuyển hội thoại...")
            async with app.turn_lock:
                try:
                    ok, verified_title = await app.driver.select_conversation(
                        cascade_id,
                        project_name=proj,
                        title=title,
                    )
                except CDPError as exc:
                    await query.message.answer(f"[ERR] Lỗi CDP: <code>{html.escape(str(exc))}</code>")
                    return

            if ok:
                if proj:
                    app.selected_project = proj
                shown_title = verified_title or title
                proj_line = f"\nProject: <code>{html.escape(proj)}</code>" if proj else ""
                with contextlib.suppress(TelegramBadRequest):
                    await query.message.edit_text(
                        f"[OK] Đã chuyển sang: <b>{html.escape(shown_title)}</b>{proj_line}",
                        reply_markup=None,
                    )
            else:
                await query.message.answer(
                    f"[WARN] Chưa xác minh được chuyển sang <b>{html.escape(title)}</b> — thử /shot hoặc /dump."
                )

    app.router.message(Command("projects"))(cmd_projects)
    app.router.message(Command("chats"))(cmd_chats)
    app.router.callback_query(F.data.startswith("nav:"))(cb_nav)

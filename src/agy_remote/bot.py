from __future__ import annotations

import asyncio
import contextlib
import logging
import secrets
from collections import OrderedDict
from typing import Any, Awaitable, Callable

from aiogram import BaseMiddleware, Bot, Dispatcher, Router
from aiogram.client.default import DefaultBotProperties
from aiogram.enums import ParseMode
from aiogram.types import BotCommand, CallbackQuery, TelegramObject

from agy_remote.cdp import AsyncCDPClient, CDPError
from agy_remote.config import SelectorConfig, Settings
from agy_remote.driver import AntigravityDriver, ApprovalPrompt
from agy_remote.handlers import register_handlers
from agy_remote.handlers.approval import maybe_notify_approval

logger = logging.getLogger(__name__)


class AllowlistMiddleware(BaseMiddleware):
    def __init__(self, allowed_user_ids: set[int]) -> None:
        self.allowed_user_ids = allowed_user_ids

    async def __call__(
        self,
        handler: Callable[[TelegramObject, dict[str, Any]], Awaitable[Any]],
        event: TelegramObject,
        data: dict[str, Any],
    ) -> Any:
        user = getattr(event, "from_user", None)
        user_id = getattr(user, "id", None)
        if user_id not in self.allowed_user_ids:
            logger.warning("Blocked unauthorized Telegram event from user_id=%s", user_id)
            if isinstance(event, CallbackQuery):
                with contextlib.suppress(Exception):
                    await event.answer("Không có quyền truy cập.", show_alert=True)
            return None
        return await handler(event, data)


class RemoteBotApp:
    def __init__(
        self,
        settings: Settings,
        selectors: SelectorConfig,
        cdp: AsyncCDPClient | None = None,
    ) -> None:
        settings.validate_for_bot()
        self.settings = settings
        self.selectors = selectors
        self.allowed_user_ids = settings.parsed_allowed_user_ids()

        self.cdp = cdp or AsyncCDPClient(
            host=settings.cdp_host,
            port=settings.cdp_port,
            target_filter=settings.cdp_target_filter,
        )
        self.driver = AntigravityDriver(self.cdp, selectors)

        self.bot = Bot(
            token=settings.telegram_bot_token,
            default=DefaultBotProperties(parse_mode=ParseMode.HTML),
        )
        self.dp = Dispatcher()
        self.router = Router(name="agy-remote")

        self.turn_lock = asyncio.Lock()
        self.active_turn = False
        self.selected_project = ""
        self._notify_chat_id: int = next(iter(sorted(self.allowed_user_ids)))
        self._seen_approvals: OrderedDict[str, tuple[list[str], dict[str, float] | None]] = OrderedDict()
        self._active_approval_fp: str | None = None
        self.approval_lock = asyncio.Lock()
        self.approval_retry_at = 0.0
        self.approval_failures = 0
        self._nav_tokens: OrderedDict[str, Any] = OrderedDict()
        self._media_groups: dict[tuple[int, str], dict[str, Any]] = {}
        self._watcher_task: asyncio.Task[None] | None = None

        mw = AllowlistMiddleware(self.allowed_user_ids)
        self.router.message.middleware(mw)
        self.router.callback_query.middleware(mw)
        register_handlers(self)
        self.dp.include_router(self.router)

    def remember_chat(self, chat_id: int) -> None:
        self._notify_chat_id = chat_id

    def remember_approval(self, approval: ApprovalPrompt) -> bool:
        self._seen_approvals[approval.fingerprint] = (list(approval.buttons), approval.clip_rect)
        while len(self._seen_approvals) > 30:
            self._seen_approvals.popitem(last=False)
        return approval.fingerprint != self._active_approval_fp

    def mark_approval_notified(self, fingerprint: str) -> None:
        self._active_approval_fp = fingerprint
        self.approval_retry_at = 0.0
        self.approval_failures = 0

    def clear_active_approval(self) -> None:
        self._active_approval_fp = None

    def forget_approval(self, fingerprint: str) -> None:
        self._seen_approvals.pop(fingerprint, None)

    def get_approval_record(
        self,
        fingerprint: str,
    ) -> tuple[list[str], dict[str, float] | None] | None:
        return self._seen_approvals.get(fingerprint)

    def store_nav_token(self, payload: Any) -> str:
        tok = secrets.token_hex(4)
        self._nav_tokens[tok] = payload
        while len(self._nav_tokens) > 25:
            self._nav_tokens.popitem(last=False)
        return tok

    def get_nav_token(self, token: str) -> Any:
        return self._nav_tokens.get(token)

    async def _approval_watcher_loop(self) -> None:
        logger.info("Background approval watcher started.")
        while True:
            await asyncio.sleep(self.settings.approval_poll_interval_sec)
            if self.active_turn:
                continue
            try:
                state = await self.driver.get_state()
                await maybe_notify_approval(self, self._notify_chat_id, state.approval)
            except CDPError:
                pass
            except asyncio.CancelledError:
                raise
            except Exception as exc:
                logger.warning("Approval watcher unexpected error: %s", exc)

    async def _register_telegram_menu(self) -> None:
        commands = [
            BotCommand(command="menu", description="Bảng điều khiển nhanh"),
            BotCommand(command="projects", description="Xem & chọn Project"),
            BotCommand(command="chats", description="Xem & chuyển cuộc hội thoại"),
            BotCommand(command="model", description="Đổi Model & Thinking Effort"),
            BotCommand(command="effort", description="Đổi nhanh mức Thinking Effort"),
            BotCommand(command="draft", description="Xem/gửi/gỡ tệp đính kèm nháp"),
            BotCommand(command="clear", description="Xóa sạch tệp đính kèm & chữ nháp"),
            BotCommand(command="status", description="Trạng thái kết nối & Agent"),
            BotCommand(command="shot", description="Chụp ảnh màn hình Antigravity"),
            BotCommand(command="stop", description="Dừng tác vụ đang chạy"),
            BotCommand(command="new", description="Tạo cuộc hội thoại mới"),
            BotCommand(command="inspect", description="Kiểm tra khớp DOM selector"),
            BotCommand(command="dump", description="Chụp DOM thật ra file JSON"),
        ]
        try:
            await self.bot.set_my_commands(commands)
        except Exception as exc:
            logger.warning("Could not register Telegram command menu: %s", exc)

    async def run(self) -> None:
        await self._register_telegram_menu()
        self._watcher_task = asyncio.create_task(
            self._approval_watcher_loop(),
            name="approval-watcher",
        )
        try:
            logger.info(
                "Starting Telegram bot (allowed_users=%s, cdp=%s:%s)...",
                sorted(self.allowed_user_ids),
                self.settings.cdp_host,
                self.settings.cdp_port,
            )
            await self.dp.start_polling(self.bot, handle_signals=True)
        finally:
            if self._watcher_task is not None:
                self._watcher_task.cancel()
                with contextlib.suppress(asyncio.CancelledError):
                    await self._watcher_task
            await self.cdp.close()
            await self.bot.session.close()

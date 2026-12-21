from __future__ import annotations

from typing import TYPE_CHECKING

from agy_remote.handlers.approval import register_approval_handlers
from agy_remote.handlers.core import register_core_handlers
from agy_remote.handlers.draft import register_draft_handlers
from agy_remote.handlers.model import register_model_handlers
from agy_remote.handlers.navigation import register_navigation_handlers

if TYPE_CHECKING:
    from agy_remote.bot import RemoteBotApp


def register_handlers(app: RemoteBotApp) -> None:
    register_core_handlers(app)
    register_approval_handlers(app)
    register_navigation_handlers(app)
    register_model_handlers(app)
    register_draft_handlers(app)

from __future__ import annotations

import asyncio
import json
from pathlib import Path
from typing import Any

from agy_remote.cdp import CDPError, CDPTransport
from agy_remote.config import SelectorConfig
from agy_remote.driver.approval import (
    APPROVAL_DETECT_JS,
    ApprovalClickResult,
    click_approval_action,
    parse_approval_payload,
)
from agy_remote.driver.dom_helpers import DOM_HELPERS_JS
from agy_remote.driver.draft import (
    attach_files,
    clear_draft,
    get_draft_state,
    list_attachments,
    remove_attachment,
    send_draft,
)
from agy_remote.driver.model import (
    get_current_model,
    list_model_efforts,
    list_models,
    list_orchestrator_models,
    select_model,
)
from agy_remote.driver.models import (
    AttachmentChip,
    ConversationItem,
    DraftState,
    ModelItem,
    ProjectItem,
    UIState,
)
from agy_remote.driver.navigation import (
    expand_project,
    get_active_project_name,
    list_conversations,
    list_projects,
    select_conversation,
)


class AntigravityDriver:
    def __init__(self, cdp: CDPTransport, selectors: SelectorConfig) -> None:
        self.cdp = cdp
        self.selectors = selectors

    def _selectors_json(self) -> str:
        return json.dumps(self.selectors.model_dump(), ensure_ascii=False)

    async def get_state(self) -> UIState:
        script = f"""
        (() => {{
          const cfg = {self._selectors_json()};
          {DOM_HELPERS_JS}

          const chatInput = findFirst(cfg.chat_input);
          const stopBtn = findFirst(cfg.stop_button);
          const busyNode = findFirst(cfg.busy_indicators);
          const statusNode = findFirst(cfg.status_banner);

          const messages = findAllVisible(cfg.assistant_message);
          let lastMsg = '';
          if (messages.length) {{
            const lastNode = messages[messages.length - 1];
            const textParts = Array.from(lastNode.querySelectorAll("[data-testid='planner-response-text']"))
              .filter(isVisible)
              .map(cleanText)
              .filter(Boolean);
            if (textParts.length > 0) {{
              lastMsg = textParts.join('\\n\\n');
            }} else {{
              lastMsg = cleanText(lastNode)
                .replace(/^Agent said\\s*\\n?/i, '')
                .replace(/^Worked for\\s+[^\\n]+\\s*\\n?/i, '')
                .trim();
            }}
          }}

          {APPROVAL_DETECT_JS}

          return {{
            page_title: document.title || '',
            is_running: Boolean(stopBtn || busyNode),
            status_text: cleanText(statusNode).slice(0, 300),
            last_response: lastMsg,
            response_count: messages.length,
            has_chat_input: Boolean(chatInput),
            approval,
          }};
        }})()
        """
        raw: dict[str, Any] = await self.cdp.eval_js(script) or {}
        approval = parse_approval_payload(raw.get("approval"))

        warnings: list[str] = []
        if not raw.get("has_chat_input"):
            warnings.append("Chưa khớp chat_input; chạy /inspect hoặc /dump.")

        return UIState(
            page_title=str(raw.get("page_title", "")),
            is_running=bool(raw.get("is_running", False)),
            status_text=str(raw.get("status_text", "")),
            last_response=str(raw.get("last_response", "")),
            response_count=int(raw.get("response_count", 0)),
            has_chat_input=bool(raw.get("has_chat_input", False)),
            approval=approval,
            warnings=warnings,
        )

    async def send_prompt(self, prompt: str) -> None:
        cleaned = prompt.strip()
        if not cleaned:
            raise ValueError("Prompt không được để trống.")

        focus_script = f"""
        (() => {{
          const cfg = {self._selectors_json()};
          {DOM_HELPERS_JS}
          const el = findFirst(cfg.chat_input);
          if (!el) return {{ ok: false }};
          el.focus();
          if (el.tagName === 'TEXTAREA' || el.tagName === 'INPUT') {{
            el.select && el.select();
          }} else if (el.isContentEditable) {{
            const range = document.createRange();
            range.selectNodeContents(el);
            const sel = window.getSelection();
            if (sel) {{
              sel.removeAllRanges();
              sel.addRange(range);
            }}
          }}
          return {{ ok: true }};
        }})()
        """
        focused = await self.cdp.eval_js(focus_script)
        if not isinstance(focused, dict) or not focused.get("ok"):
            raise CDPError("Không tìm thấy ô nhập chat trên Antigravity — chạy /inspect để kiểm tra.")

        await self.cdp.insert_text(cleaned)
        await asyncio.sleep(0.15)

        click_send_script = f"""
        (() => {{
          const cfg = {self._selectors_json()};
          {DOM_HELPERS_JS}
          const btn = findFirst(cfg.send_button);
          if (btn && !btn.disabled && btn.getAttribute('aria-disabled') !== 'true') {{
            return coordsOf(btn);
          }}
          return null;
        }})()
        """
        pos = await self.cdp.eval_js(click_send_script)
        if isinstance(pos, dict) and "x" in pos and "y" in pos:
            await self.cdp.click_at(float(pos["x"]), float(pos["y"]))
        elif pos is not True:
            await self.cdp.press_enter()

    async def stop_generation(self) -> bool:
        script = f"""
        (() => {{
          const cfg = {self._selectors_json()};
          {DOM_HELPERS_JS}
          const btn = findFirst(cfg.stop_button);
          if (btn && !btn.disabled) return coordsOf(btn);
          return null;
        }})()
        """
        res = await self.cdp.eval_js(script)
        if res is True:
            return True
        if isinstance(res, dict) and "x" in res and "y" in res:
            await self.cdp.click_at(float(res["x"]), float(res["y"]))
            return True
        return False

    async def start_new_chat(self) -> bool:
        script = f"""
        (() => {{
          const cfg = {self._selectors_json()};
          {DOM_HELPERS_JS}
          const btn = findFirst(cfg.new_chat_button);
          if (btn && !btn.disabled) return coordsOf(btn);
          return null;
        }})()
        """
        res = await self.cdp.eval_js(script)
        if res is True:
            return True
        if isinstance(res, dict) and "x" in res and "y" in res:
            await self.cdp.click_at(float(res["x"]), float(res["y"]))
            return True
        return False

    async def click_approval_button(self, fingerprint: str, label: str) -> ApprovalClickResult:
        return await click_approval_action(self.cdp, self.selectors, fingerprint, label)

    async def verify_approval_cleared(self, fingerprint: str, *, attempts: int = 4) -> bool:
        for _ in range(attempts):
            await asyncio.sleep(0.25)
            state = await self.get_state()
            if state.approval is None or state.approval.fingerprint != fingerprint:
                return True
        return False

    async def screenshot(self, clip: dict[str, float] | None = None) -> bytes:
        return await self.cdp.screenshot_png(clip=clip)

    async def get_active_project_name(self) -> str:
        return await get_active_project_name(self.cdp)

    async def list_projects(self) -> list[ProjectItem]:
        return await list_projects(self.cdp)

    async def expand_project(self, project_name: str) -> bool:
        return await expand_project(self.cdp, project_name)

    async def list_conversations(
        self,
        *,
        project_name: str = "",
        limit: int = 25,
    ) -> list[ConversationItem]:
        return await list_conversations(self.cdp, project_name=project_name, limit=limit)

    async def select_conversation(
        self,
        cascade_id: str,
        *,
        project_name: str = "",
        title: str = "",
    ) -> tuple[bool, str]:
        return await select_conversation(
            self.cdp,
            cascade_id,
            project_name=project_name,
            title=title,
        )

    async def get_current_model(self) -> str:
        return await get_current_model(self.cdp)

    async def list_models(self) -> tuple[str, list[ModelItem]]:
        return await list_models(self.cdp)

    async def list_orchestrator_models(self) -> list[tuple[str, str, bool]]:
        return await list_orchestrator_models(self.cdp)

    async def list_model_efforts(
        self,
        model_base: str,
        *,
        orchestrator: bool = False,
    ) -> list[tuple[str, bool]]:
        return await list_model_efforts(self.cdp, model_base, orchestrator=orchestrator)

    async def select_model(
        self,
        model_name: str,
        *,
        effort: str = "",
        orchestrator: bool = False,
    ) -> tuple[bool, str]:
        return await select_model(
            self.cdp,
            model_name,
            effort=effort,
            orchestrator=orchestrator,
        )

    async def list_attachments(self) -> list[AttachmentChip]:
        return await list_attachments(self.cdp)

    async def get_draft_state(self) -> DraftState:
        return await get_draft_state(self.cdp, self.selectors)

    async def attach_files(self, file_paths: list[Path]) -> list[AttachmentChip]:
        return await attach_files(self.cdp, self.selectors, file_paths)

    async def remove_attachment(self, index: int) -> tuple[bool, list[AttachmentChip]]:
        return await remove_attachment(self.cdp, self.selectors, index)

    async def clear_draft(self) -> tuple[bool, DraftState]:
        return await clear_draft(self.cdp, self.selectors)

    async def send_draft(self) -> bool:
        return await send_draft(self.cdp, self.selectors)

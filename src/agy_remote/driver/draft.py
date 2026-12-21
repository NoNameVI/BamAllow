from __future__ import annotations

import asyncio
from pathlib import Path
from typing import Any

from agy_remote.cdp import CDPError, CDPTransport
from agy_remote.config import SelectorConfig
from agy_remote.driver.dom_helpers import DOM_HELPERS_JS
from agy_remote.driver.models import AttachmentChip, DraftState

FILE_INPUT_SELECTOR = "[data-testid='agent-input-box'] input[type='file']"

COLLECT_CHIPS_JS = """
const box = document.querySelector("[data-testid='agent-input-box']");
const collectAttachmentEntries = () => {
  if (!box) return [];
  const entries = [];
  const seenAudio = new Set();
  for (const el of box.querySelectorAll("[data-testid='input-attachment']")) {
    if (!isVisible(el)) continue;
    const r = el.getBoundingClientRect();
    const rm = el.querySelector("[data-testid='input-attachment-remove']");
    const op = el.querySelector("[data-testid='input-attachment-open']");
    const rmAria = rm ? (rm.getAttribute('aria-label') || '').trim() : '';
    const opAria = op ? (op.getAttribute('aria-label') || '').trim() : '';
    let name = '';
    if (/^Remove\\s+/i.test(rmAria)) name = rmAria.replace(/^Remove\\s+/i, '').trim();
    else if (/^Open\\s+/i.test(opAria)) name = opAria.replace(/^Open\\s+/i, '').trim();
    else name = cleanText(el).replace(/\\s*\\n+\\s*/g, ' ').trim();
    let kind = 'file';
    if (el.querySelector("img[alt='Image attachment']")) {
      kind = 'image';
    } else if (/\\.(mp4|mov|webm|mkv|avi)$/i.test(name)) {
      kind = 'video';
    }
    entries.push({
      top: r.top,
      left: r.left,
      name: name || 'attachment',
      kind,
      removeBtn: rm,
    });
  }
  for (const rm of box.querySelectorAll("button[aria-label='Remove audio']")) {
    if (!isVisible(rm) || seenAudio.has(rm)) continue;
    seenAudio.add(rm);
    let card = rm.parentElement;
    while (card && card !== box && !card.querySelector("[aria-label='Play']")) {
      card = card.parentElement;
    }
    const target = card || rm;
    const r = target.getBoundingClientRect();
    const label = cleanText(target).replace(/\\s+/g, ' ').trim();
    entries.push({
      top: r.top,
      left: r.left,
      name: label || 'audio',
      kind: 'audio',
      removeBtn: rm,
    });
  }
  entries.sort((a, b) => (Math.abs(a.top - b.top) > 10 ? a.top - b.top : a.left - b.left));
  return entries;
};
"""


def _parse_chips(raw_items: Any) -> list[AttachmentChip]:
    chips: list[AttachmentChip] = []
    for idx, item in enumerate(raw_items or []):
        if not isinstance(item, dict):
            continue
        chips.append(
            AttachmentChip(
                index=int(item.get("index", idx)),
                name=str(item.get("name", "")).strip() or f"attachment-{idx + 1}",
                kind=str(item.get("kind", "file")).strip() or "file",
            )
        )
    return chips


async def list_attachments(cdp: CDPTransport) -> list[AttachmentChip]:
    script = f"""
    (() => {{
      {DOM_HELPERS_JS}
      {COLLECT_CHIPS_JS}
      const attachments = collectAttachmentEntries().map((item, idx) => ({{
        index: idx,
        name: item.name,
        kind: item.kind,
      }}));
      return {{ attachments }};
    }})()
    """
    raw = await cdp.eval_js(script) or {}
    return _parse_chips(raw.get("attachments"))


async def get_draft_state(cdp: CDPTransport, selectors: SelectorConfig) -> DraftState:
    cfg_json = selectors.model_dump_json()
    script = f"""
    (() => {{
      const cfg = {cfg_json};
      {DOM_HELPERS_JS}
      {COLLECT_CHIPS_JS}
      const editor = findFirst(cfg.chat_input);
      const text = editor ? cleanText(editor) : '';
      const sendBtn = findFirst(cfg.send_button.length ? cfg.send_button : ["button[data-testid='send-button']"]);
      const canSend = Boolean(
        sendBtn && !sendBtn.disabled && sendBtn.getAttribute('aria-disabled') !== 'true'
      );
      const attachments = collectAttachmentEntries().map((item, idx) => ({{
        index: idx,
        name: item.name,
        kind: item.kind,
      }}));
      return {{ text, can_send: canSend, attachments }};
    }})()
    """
    raw: dict[str, Any] = await cdp.eval_js(script) or {}
    return DraftState(
        text=str(raw.get("text", "")),
        attachments=_parse_chips(raw.get("attachments")),
        can_send=bool(raw.get("can_send", False)),
    )


async def attach_files(
    cdp: CDPTransport,
    selectors: SelectorConfig,
    file_paths: list[Path],
    *,
    verify_attempts: int = 10,
    poll_delay: float = 0.2,
) -> list[AttachmentChip]:
    if not file_paths:
        return await list_attachments(cdp)
    before = await list_attachments(cdp)
    resolved = [str(Path(p).resolve()) for p in file_paths]
    await cdp.set_file_input_files(resolved, selector=FILE_INPUT_SELECTOR)

    latest = before
    for _ in range(verify_attempts):
        await asyncio.sleep(poll_delay)
        latest = await list_attachments(cdp)
        if len(latest) > len(before):
            return latest
    raise CDPError("Không thấy chip đính kèm xuất hiện trên Antigravity sau khi tải lên.")


async def remove_attachment(
    cdp: CDPTransport,
    selectors: SelectorConfig,
    index: int,
    *,
    verify_attempts: int = 6,
    poll_delay: float = 0.15,
) -> tuple[bool, list[AttachmentChip]]:
    before = await list_attachments(cdp)
    if index < 0 or index >= len(before):
        return False, before

    script = f"""
    (() => {{
      {DOM_HELPERS_JS}
      {COLLECT_CHIPS_JS}
      const entries = collectAttachmentEntries();
      const target = entries[{index}];
      if (!target || !target.removeBtn) return null;
      return coordsOf(target.removeBtn);
    }})()
    """
    pos = await cdp.eval_js(script)
    if not isinstance(pos, dict) or "x" not in pos or "y" not in pos:
        return False, before
    await cdp.click_at(float(pos["x"]), float(pos["y"]))

    latest = before
    for _ in range(verify_attempts):
        await asyncio.sleep(poll_delay)
        latest = await list_attachments(cdp)
        if len(latest) < len(before):
            return True, latest
    return False, latest


async def clear_draft(
    cdp: CDPTransport,
    selectors: SelectorConfig,
    *,
    max_chips: int = 20,
) -> tuple[bool, DraftState]:
    find_next_remove = f"""
    (() => {{
      {DOM_HELPERS_JS}
      {COLLECT_CHIPS_JS}
      const entries = collectAttachmentEntries();
      if (!entries.length || !entries[0].removeBtn) return null;
      return coordsOf(entries[0].removeBtn);
    }})()
    """
    for _ in range(max_chips):
        pos = await cdp.eval_js(find_next_remove)
        if not isinstance(pos, dict) or "x" not in pos or "y" not in pos:
            break
        await cdp.click_at(float(pos["x"]), float(pos["y"]))
        await asyncio.sleep(0.15)

    cfg_json = selectors.model_dump_json()
    focus_script = f"""
    (() => {{
      const cfg = {cfg_json};
      {DOM_HELPERS_JS}
      const el = findFirst(cfg.chat_input);
      if (!el) return {{ ok: false }};
      el.focus();
      return {{ ok: true }};
    }})()
    """
    focused = await cdp.eval_js(focus_script)
    if isinstance(focused, dict) and focused.get("ok"):
        await cdp.clear_focused_input()
        await asyncio.sleep(0.1)

    state = await get_draft_state(cdp, selectors)
    ok = not state.attachments and not state.text.strip()
    return ok, state


async def send_draft(cdp: CDPTransport, selectors: SelectorConfig) -> bool:
    cfg_json = selectors.model_dump_json()
    script = f"""
    (() => {{
      const cfg = {cfg_json};
      {DOM_HELPERS_JS}
      const btn = findFirst(cfg.send_button.length ? cfg.send_button : ["button[data-testid='send-button']"]);
      if (btn && !btn.disabled && btn.getAttribute('aria-disabled') !== 'true') {{
        return coordsOf(btn);
      }}
      return null;
    }})()
    """
    pos = await cdp.eval_js(script)
    if not isinstance(pos, dict) or "x" not in pos or "y" not in pos:
        return False
    await cdp.click_at(float(pos["x"]), float(pos["y"]))
    await asyncio.sleep(0.15)
    after = await get_draft_state(cdp, selectors)
    return not after.attachments and not after.text.strip()

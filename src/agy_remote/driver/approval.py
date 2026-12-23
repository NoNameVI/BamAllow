from __future__ import annotations

import asyncio
import hashlib
import json
from typing import Any, Literal

from agy_remote.cdp import CDPTransport
from agy_remote.config import SelectorConfig
from agy_remote.driver.dom_helpers import DOM_HELPERS_JS
from agy_remote.driver.models import ApprovalPrompt

APPROVAL_DETECT_JS = """
let approval = null;
let approvalTargets = [];
const agyOptions = Array.from(document.querySelectorAll("label[data-testid='ask-question-option']")).filter(isVisible);
const agySubmit = Array.from(document.querySelectorAll("button[data-testid='interaction-continue-button']")).find(b => isVisible(b) && !b.disabled);
const agySkip = Array.from(document.querySelectorAll("button[data-testid='interaction-skip-button']")).find(b => isVisible(b) && !b.disabled);

if (agyOptions.length > 0 && (agySubmit || agySkip)) {
  const anchor = agySubmit || agySkip || agyOptions[0];
  const radioGroup = anchor.closest("[role='radiogroup']");
  let card = radioGroup || anchor.parentElement;
  for (let depth = 0; depth < 6 && card && card.parentElement; depth++) {
    const parent = card.parentElement;
    if (chatInput && parent.contains(chatInput)) break;
    if (parent.querySelector("[data-testid='agent-response'], [data-testid='agent-input-box']")) break;
    const pr = parent.getBoundingClientRect();
    if (pr.height <= 0 || pr.height > 620 || pr.width > 980) break;
    card = parent;
  }

  let promptText = '';
  if (card && radioGroup && card !== radioGroup) {
    const clone = card.cloneNode(true);
    const clonedGroup = clone.querySelector("[role='radiogroup']");
    if (clonedGroup) clonedGroup.remove();
    promptText = (clone.textContent || '').replace(/\\n{3,}/g, '\\n\\n').trim();
    const headerLines = Array.from(card.children)
      .filter(ch => !ch.contains(radioGroup) && ch !== radioGroup && isVisible(ch))
      .map(cleanText)
      .filter(Boolean);
    if (headerLines.length > 0) {
      promptText = headerLines.join('\\n\\n');
    }
  }
  if (!promptText) {
    promptText = cleanText(card || anchor);
  }

  const buttons = [];
  const targets = [];
  let promptRemainder = promptText;
  agyOptions.forEach((opt, idx) => {
    const optId = (opt.getAttribute('data-option-id') || String(idx + 1)).trim();
    const txtNode = opt.querySelector("[data-testid='ask-question-option-text']");
    const optText = cleanText(txtNode || opt).replace(/^\\d+\\s*\\n?/, '').trim();
    if (optText) {
      buttons.push(`${optId}. ${optText}`);
      targets.push({ el: opt, needsSubmit: true });
      promptRemainder = promptRemainder.replace(optText, '');
    }
  });
  if (agySkip) {
    buttons.push(btnLabel(agySkip) || 'Skip');
    targets.push({ el: agySkip, needsSubmit: false });
  } else if (agySubmit && buttons.length === 0) {
    buttons.push(btnLabel(agySubmit) || 'Submit');
    targets.push({ el: agySubmit, needsSubmit: false });
  }
  for (const b of (card || anchor).querySelectorAll('button')) {
    promptRemainder = promptRemainder.replace(btnLabel(b), '');
  }
  if (buttons.length > 0) {
    const r = (card || anchor).getBoundingClientRect();
    approval = {
      prompt_text: promptText,
      buttons: buttons.slice(0, 8),
      clip_rect: makeClip(r, 16),
      prompt_missing: !/\\p{L}{2}/u.test(promptRemainder),
    };
    approvalTargets = targets.slice(0, 8);
  }
}

if (!approval) {
  const wantedLabels = (cfg.approval_button_texts || []).map(s => s.toLowerCase());
  const containers = findAllVisible(cfg.approval_container);
  for (const box of containers) {
    const byLabel = new Map();
    for (const b of box.querySelectorAll('button')) {
      if (!isVisible(b) || b.disabled) continue;
      const label = btnLabel(b);
      if (label && !byLabel.has(label)) byLabel.set(label, b);
    }
    const btns = Array.from(byLabel.keys());
    const matched = btns.filter(label =>
      wantedLabels.some(w => label.toLowerCase() === w || label.toLowerCase().startsWith(w + ' '))
    );
    if (matched.length > 0) {
      const r = box.getBoundingClientRect();
      approval = {
        prompt_text: cleanText(box),
        buttons: btns.slice(0, 8),
        clip_rect: makeClip(r, 16),
      };
      approvalTargets = btns.slice(0, 8).map(l => ({ el: byLabel.get(l), needsSubmit: false }));
      break;
    }
  }
}
"""

ApprovalClickResult = Literal["clicked", "stale", "unconfirmed"]


def parse_approval_payload(raw_approval: Any) -> ApprovalPrompt | None:
    if not isinstance(raw_approval, dict) or not raw_approval.get("buttons"):
        return None
    prompt_text = str(raw_approval.get("prompt_text", "")).strip()
    buttons = [str(b).strip() for b in raw_approval.get("buttons", []) if str(b).strip()]
    if not buttons:
        return None
    fp_src = json.dumps([prompt_text, buttons], ensure_ascii=False)
    fingerprint = hashlib.sha256(fp_src.encode("utf-8", "replace")).hexdigest()[:16]
    clip = raw_approval.get("clip_rect")
    return ApprovalPrompt(
        fingerprint=fingerprint,
        prompt_text=prompt_text,
        buttons=buttons,
        clip_rect=clip if isinstance(clip, dict) else None,
        prompt_missing=bool(raw_approval.get("prompt_missing", False)),
    )


async def _locate_approval_target(
    cdp: CDPTransport,
    selectors: SelectorConfig,
    label: str,
) -> tuple[ApprovalPrompt | None, dict[str, Any]]:
    cfg_json = json.dumps(selectors.model_dump(), ensure_ascii=False)
    wanted_json = json.dumps(label.strip(), ensure_ascii=False)
    script = f"""
    (() => {{
      const cfg = {cfg_json};
      const wanted = {wanted_json};
      {DOM_HELPERS_JS}
      const chatInput = findFirst(cfg.chat_input);
      {APPROVAL_DETECT_JS}
      if (!approval) return {{ approval: null }};
      const idx = approval.buttons.findIndex(b => b.trim() === wanted);
      const target = idx >= 0 ? approvalTargets[idx] : null;
      return {{
        approval,
        needs_submit: Boolean(target && target.needsSubmit),
        submit_pos: target && target.needsSubmit && agySubmit ? coordsOf(agySubmit) : null,
        target_pos: target ? coordsOf(target.el) : null,
      }};
    }})()
    """
    raw = await cdp.eval_js(script)
    if not isinstance(raw, dict):
        return None, {}
    return parse_approval_payload(raw.get("approval")), raw


async def click_approval_action(
    cdp: CDPTransport,
    selectors: SelectorConfig,
    fingerprint: str,
    label: str,
    *,
    submit_attempts: int = 5,
    settle_delay: float = 0.18,
) -> ApprovalClickResult:
    live, raw = await _locate_approval_target(cdp, selectors, label)
    pos = raw.get("target_pos")
    if live is None or live.fingerprint != fingerprint or not isinstance(pos, dict):
        return "stale"
    await cdp.click_at(float(pos["x"]), float(pos["y"]))
    if not raw.get("needs_submit"):
        return "clicked"

    for _ in range(submit_attempts):
        await asyncio.sleep(settle_delay)
        live, raw = await _locate_approval_target(cdp, selectors, label)
        if live is None:
            return "clicked"
        if live.fingerprint != fingerprint:
            return "unconfirmed"
        submit = raw.get("submit_pos")
        if isinstance(submit, dict):
            await cdp.click_at(float(submit["x"]), float(submit["y"]))
            return "clicked"
    return "unconfirmed"

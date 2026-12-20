from __future__ import annotations

import asyncio
import hashlib
import json
from typing import Any

from agy_remote.cdp import CDPTransport
from agy_remote.config import SelectorConfig
from agy_remote.driver.dom_helpers import DOM_HELPERS_JS
from agy_remote.driver.models import ApprovalPrompt

APPROVAL_DETECT_JS = """
let approval = null;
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
  agyOptions.forEach((opt, idx) => {
    const optId = (opt.getAttribute('data-option-id') || String(idx + 1)).trim();
    const txtNode = opt.querySelector("[data-testid='ask-question-option-text']");
    const optText = cleanText(txtNode || opt).replace(/^\\d+\\s*\\n?/, '').trim();
    if (optText) {
      buttons.push(`${optId}. ${optText.slice(0, 300)}`);
    }
  });
  if (agySkip) {
    buttons.push(btnLabel(agySkip) || 'Skip');
  } else if (agySubmit && buttons.length === 0) {
    buttons.push(btnLabel(agySubmit) || 'Submit');
  }
  if (buttons.length > 0) {
    const r = (card || anchor).getBoundingClientRect();
    approval = {
      prompt_text: promptText.slice(0, 1500),
      buttons: buttons.slice(0, 8),
      clip_rect: makeClip(r, 16),
    };
  }
}

if (!approval) {
  const wantedLabels = (cfg.approval_button_texts || []).map(s => s.toLowerCase());
  const containers = findAllVisible(cfg.approval_container);
  for (const box of containers) {
    const btns = Array.from(box.querySelectorAll('button'))
      .filter(b => isVisible(b) && !b.disabled)
      .map(btnLabel)
      .filter(Boolean);
    const matched = btns.filter(label =>
      wantedLabels.some(w => label.toLowerCase() === w || label.toLowerCase().startsWith(w + ' '))
    );
    if (matched.length > 0) {
      const r = box.getBoundingClientRect();
      approval = {
        prompt_text: cleanText(box).slice(0, 1500),
        buttons: Array.from(new Set(btns)).slice(0, 8),
        clip_rect: makeClip(r, 16),
      };
      break;
    }
  }
}
"""


def parse_approval_payload(raw_approval: Any) -> ApprovalPrompt | None:
    if not isinstance(raw_approval, dict) or not raw_approval.get("buttons"):
        return None
    prompt_text = str(raw_approval.get("prompt_text", "")).strip()
    buttons = [str(b).strip() for b in raw_approval.get("buttons", []) if str(b).strip()]
    if not buttons:
        return None
    fp_src = f"{prompt_text[:400]}|{'|'.join(buttons)}"
    fingerprint = hashlib.sha256(fp_src.encode("utf-8")).hexdigest()[:12]
    clip = raw_approval.get("clip_rect")
    return ApprovalPrompt(
        fingerprint=fingerprint,
        prompt_text=prompt_text,
        buttons=buttons,
        clip_rect=clip if isinstance(clip, dict) else None,
    )


async def click_approval_action(
    cdp: CDPTransport,
    selectors: SelectorConfig,
    label: str,
) -> bool:
    cfg_json = json.dumps(selectors.model_dump(), ensure_ascii=False)
    wanted_json = json.dumps(label.strip().lower(), ensure_ascii=False)
    script = f"""
    (() => {{
      const cfg = {cfg_json};
      const wanted = {wanted_json};
      {DOM_HELPERS_JS}

      if (wanted === 'skip') {{
        const skipBtn = Array.from(document.querySelectorAll("button[data-testid='interaction-skip-button']"))
          .find(b => isVisible(b) && !b.disabled);
        if (skipBtn) return coordsOf(skipBtn);
      }}
      if (wanted === 'submit' || wanted === 'continue') {{
        const subBtn = Array.from(document.querySelectorAll("button[data-testid='interaction-continue-button']"))
          .find(b => isVisible(b) && !b.disabled);
        if (subBtn) return coordsOf(subBtn);
      }}

      const agyOpts = Array.from(document.querySelectorAll("label[data-testid='ask-question-option']")).filter(isVisible);
      if (agyOpts.length > 0) {{
        const idMatch = wanted.match(/^(\\d+)\\.\\s*(.*)$/);
        const wantedId = idMatch ? idMatch[1] : '';
        const wantedText = idMatch ? idMatch[2].trim() : wanted;
        let chosen = null;
        if (wantedId) {{
          chosen = agyOpts.find(o => (o.getAttribute('data-option-id') || '').trim() === wantedId)
            || agyOpts[Number(wantedId) - 1]
            || null;
        }}
        if (!chosen && wantedText) {{
          chosen = agyOpts.find(o => {{
            const t = (((o.querySelector("[data-testid='ask-question-option-text']") || o).textContent) || '').trim().toLowerCase();
            return t === wantedText || t.includes(wantedText) || wantedText.includes(t);
          }}) || null;
        }}
        if (chosen) {{
          const optPos = coordsOf(chosen);
          const subBtn = Array.from(document.querySelectorAll("button[data-testid='interaction-continue-button']"))
            .find(b => isVisible(b) && !b.disabled);
          const subPos = subBtn ? coordsOf(subBtn) : null;
          return {{ option_pos: optPos, submit_pos: subPos }};
        }}
      }}

      for (const sel of cfg.approval_container || []) {{
        try {{
          for (const box of document.querySelectorAll(sel)) {{
            if (!isVisible(box)) continue;
            for (const btn of box.querySelectorAll('button')) {{
              if (isVisible(btn) && !btn.disabled && btnLabel(btn).toLowerCase() === wanted) {{
                return coordsOf(btn);
              }}
            }}
          }}
        }} catch (_e) {{}}
      }}

      const allBtns = Array.from(document.querySelectorAll('button')).filter(b => isVisible(b) && !b.disabled);
      for (let i = allBtns.length - 1; i >= 0; i--) {{
        const lbl = btnLabel(allBtns[i]).toLowerCase();
        if (lbl === wanted || (wanted.length >= 4 && lbl.startsWith(wanted))) {{
          return coordsOf(allBtns[i]);
        }}
      }}
      return null;
    }})()
    """
    res = await cdp.eval_js(script)
    if res is True:
        return True
    if isinstance(res, dict):
        if "option_pos" in res and isinstance(res["option_pos"], dict):
            opt = res["option_pos"]
            await cdp.click_at(float(opt["x"]), float(opt["y"]))
            await asyncio.sleep(0.18)
            sub = res.get("submit_pos")
            if isinstance(sub, dict) and "x" in sub and "y" in sub:
                await cdp.click_at(float(sub["x"]), float(sub["y"]))
            return True
        if "x" in res and "y" in res:
            await cdp.click_at(float(res["x"]), float(res["y"]))
            return True
    return False

from __future__ import annotations

import json
import re
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from agy_remote.cdp import AsyncCDPClient, CDPTarget
from agy_remote.config import SelectorConfig


@dataclass(slots=True)
class DomDumpResult:
    name: str
    json_path: Path
    png_path: Path
    target_count: int
    main_button_count: int
    overlay_count: int
    shadow_roots_found: int
    iframes_found: int


@dataclass(slots=True)
class InspectionResult:
    all_targets: list[CDPTarget]
    selected_target: CDPTarget
    selector_matches: dict[str, dict[str, Any]]
    candidates: dict[str, list[dict[str, Any]]]
    report_path: Path | None = None
    screenshot_path: Path | None = None


async def inspect_dom(
    cdp: AsyncCDPClient,
    selectors: SelectorConfig,
    *,
    output_dir: Path | None = None,
) -> InspectionResult:
    all_targets = await cdp.list_targets()
    selected = await cdp.ensure_connected()

    cfg_json = json.dumps(selectors.model_dump(), ensure_ascii=False)
    script = f"""
    (() => {{
      const cfg = {cfg_json};
      const isVisible = (el) => {{
        if (!el) return false;
        const s = window.getComputedStyle(el);
        if (s.display === 'none' || s.visibility === 'hidden' || Number(s.opacity) === 0) return false;
        const r = el.getBoundingClientRect();
        return r.width > 1 && r.height > 1;
      }};
      const describe = (el) => {{
        const r = el.getBoundingClientRect();
        return {{
          tag: el.tagName.toLowerCase(),
          id: el.id || '',
          testid: el.getAttribute('data-testid') || '',
          role: el.getAttribute('role') || '',
          aria_label: el.getAttribute('aria-label') || '',
          title: el.getAttribute('title') || '',
          placeholder: el.getAttribute('placeholder') || '',
          contenteditable: el.getAttribute('contenteditable') || '',
          classes: (typeof el.className === 'string' ? el.className : '').slice(0, 120),
          text: ((el.innerText || el.textContent) || '').trim().slice(0, 120),
          rect: {{ x: Math.round(r.x), y: Math.round(r.y), w: Math.round(r.width), h: Math.round(r.height) }},
        }};
      }};

      const selectorKeys = [
        'chat_input',
        'send_button',
        'stop_button',
        'new_chat_button',
        'status_banner',
        'assistant_message',
        'approval_container',
        'busy_indicators',
      ];
      const matches = {{}};
      for (const key of selectorKeys) {{
        const list = cfg[key] || [];
        let matchedSelector = null;
        let count = 0;
        let sample = null;
        for (const sel of list) {{
          try {{
            const vis = Array.from(document.querySelectorAll(sel)).filter(isVisible);
            if (vis.length > 0) {{
              matchedSelector = sel;
              count = vis.length;
              sample = describe(vis[vis.length - 1]);
              break;
            }}
          }} catch (_e) {{}}
        }}
        matches[key] = {{ matched: Boolean(matchedSelector), selector: matchedSelector, count, sample }};
      }}

      const inputs = Array.from(document.querySelectorAll('textarea, [contenteditable="true"], [role="textbox"]'))
        .filter(isVisible)
        .slice(0, 20)
        .map(describe);
      const buttons = Array.from(document.querySelectorAll('button, [role="button"]'))
        .filter(isVisible)
        .slice(0, 120)
        .map(describe);
      const testids = Array.from(document.querySelectorAll('[data-testid]'))
        .filter(isVisible)
        .slice(0, 200)
        .map(describe);
      const dialogs = Array.from(document.querySelectorAll('[role="dialog"], [role="alertdialog"], [role="status"], [aria-live]'))
        .filter(isVisible)
        .slice(0, 30)
        .map(describe);

      return {{
        page_title: document.title || '',
        url: location.href || '',
        viewport: {{ width: window.innerWidth, height: window.innerHeight }},
        matches,
        candidates: {{ inputs, buttons, testids, dialogs }},
      }};
    }})()
    """
    raw: dict[str, Any] = await cdp.eval_js(script) or {}

    report_path: Path | None = None
    screenshot_path: Path | None = None
    if output_dir is not None:
        output_dir.mkdir(parents=True, exist_ok=True)
        report_payload = {
            "selected_target": {
                "id": selected.id,
                "title": selected.title,
                "url": selected.url,
                "type": selected.type,
            },
            "all_targets": [
                {"id": t.id, "type": t.type, "title": t.title, "url": t.url}
                for t in all_targets
            ],
            "inspection": raw,
        }
        report_path = output_dir / "dom_report.json"
        report_path.write_text(
            json.dumps(report_payload, ensure_ascii=False, indent=2),
            encoding="utf-8",
        )
        png = await cdp.screenshot_png()
        screenshot_path = output_dir / "window.png"
        screenshot_path.write_bytes(png)

    return InspectionResult(
        all_targets=all_targets,
        selected_target=selected,
        selector_matches=raw.get("matches", {}),
        candidates=raw.get("candidates", {}),
        report_path=report_path,
        screenshot_path=screenshot_path,
    )


def format_inspection_summary(result: InspectionResult) -> str:
    lines = [
        f"Target: {result.selected_target.title!r} ({result.selected_target.url})",
        "Selector health:",
    ]
    for key, info in result.selector_matches.items():
        if info.get("matched"):
            lines.append(f"  [OK]   {key}: {info['selector']} (visible={info['count']})")
        else:
            lines.append(f"  [MISS] {key}: no visible match")
    if result.report_path:
        lines.append(f"Report saved: {result.report_path}")
    if result.screenshot_path:
        lines.append(f"Screenshot saved: {result.screenshot_path}")
    return "\n".join(lines)


async def dump_live_dom(
    cdp: AsyncCDPClient,
    *,
    name: str = "snapshot",
    output_dir: Path = Path("_inspect_output"),
) -> DomDumpResult:
    safe_name = re.sub(r"[^a-zA-Z0-9._-]", "_", name.strip()) or "snapshot"
    all_targets = await cdp.list_targets()
    selected = await cdp.ensure_connected()

    script = """
    (() => {
      const isVisible = (el) => {
        if (!el || el.nodeType !== 1) return false;
        const s = window.getComputedStyle(el);
        if (s.display === 'none' || s.visibility === 'hidden' || Number(s.opacity) === 0) return false;
        const r = el.getBoundingClientRect();
        return r.width > 1 && r.height > 1;
      };
      const clean = (el) => ((el && (el.innerText || el.textContent)) || '').trim();
      const ancestorChain = (el) => {
        const chain = [];
        let cur = el.parentElement;
        for (let i = 0; i < 6 && cur; i++) {
          const tag = cur.tagName.toLowerCase();
          const tid = cur.getAttribute('data-testid');
          const role = cur.getAttribute('role');
          const id = cur.id;
          let s = tag;
          if (id) s += '#' + id.slice(0, 30);
          if (tid) s += `[data-testid="${tid}"]`;
          if (role) s += `[role="${role}"]`;
          chain.push(s);
          cur = cur.parentElement;
        }
        return chain;
      };

      let shadowRootsFound = 0;
      let iframesFound = 0;
      const allInteractive = [];
      const floatingOverlays = [];
      const seenOverlay = new Set();

      const walkRoot = (root, inShadow, inIframe) => {
        if (!root) return;
        const interactiveSel = "button, [role='button'], [role='menuitem'], [role='menuitemradio'], [role='option'], [role='radio'], [role='checkbox'], a[href]";
        try {
          for (const el of root.querySelectorAll(interactiveSel)) {
            if (!isVisible(el)) continue;
            const r = el.getBoundingClientRect();
            const inMainOrPopup = r.left >= 240 || el.closest("[role='dialog'], [role='alertdialog'], [data-open], [id^='base-ui-']");
            if (!inMainOrPopup) continue;
            allInteractive.push({
              tag: el.tagName.toLowerCase(),
              id: el.id || '',
              testid: el.getAttribute('data-testid') || '',
              role: el.getAttribute('role') || '',
              aria_label: el.getAttribute('aria-label') || '',
              title: el.getAttribute('title') || '',
              disabled: Boolean(el.disabled || el.getAttribute('aria-disabled') === 'true'),
              text: clean(el).slice(0, 160),
              rect: { x: Math.round(r.x), y: Math.round(r.y), w: Math.round(r.width), h: Math.round(r.height) },
              in_shadow: inShadow,
              in_iframe: inIframe,
              ancestors: ancestorChain(el),
              outer_html: (el.outerHTML || '').slice(0, 500),
            });
          }
        } catch (_e) {}

        const overlaySel = "[role='dialog'], [role='alertdialog'], [data-open], [data-state='open'], [id^='base-ui-'], [aria-modal='true']";
        try {
          for (const el of root.querySelectorAll(overlaySel)) {
            if (!isVisible(el) || el.tagName.toLowerCase() === 'button') continue;
            if (seenOverlay.has(el)) continue;
            seenOverlay.add(el);
            const r = el.getBoundingClientRect();
            floatingOverlays.push({
              tag: el.tagName.toLowerCase(),
              id: el.id || '',
              testid: el.getAttribute('data-testid') || '',
              role: el.getAttribute('role') || '',
              text: clean(el).slice(0, 500),
              rect: { x: Math.round(r.x), y: Math.round(r.y), w: Math.round(r.width), h: Math.round(r.height) },
              outer_html: (el.outerHTML || '').slice(0, 3500),
            });
          }
        } catch (_e) {}

        try {
          for (const el of root.querySelectorAll('div, section, aside')) {
            if (!isVisible(el) || seenOverlay.has(el)) continue;
            const s = window.getComputedStyle(el);
            const z = parseInt(s.zIndex, 10);
            if ((s.position === 'fixed' || s.position === 'absolute') && !Number.isNaN(z) && z >= 20) {
              const txt = clean(el);
              if (txt && el.querySelectorAll('button').length > 0 && txt.length <= 2000) {
                seenOverlay.add(el);
                const r = el.getBoundingClientRect();
                floatingOverlays.push({
                  tag: el.tagName.toLowerCase(),
                  id: el.id || '',
                  testid: el.getAttribute('data-testid') || '',
                  role: el.getAttribute('role') || '',
                  z_index: z,
                  text: txt.slice(0, 500),
                  rect: { x: Math.round(r.x), y: Math.round(r.y), w: Math.round(r.width), h: Math.round(r.height) },
                  outer_html: (el.outerHTML || '').slice(0, 3500),
                });
              }
            }
          }
        } catch (_e) {}

        try {
          for (const el of root.querySelectorAll('*')) {
            if (el.shadowRoot) {
              shadowRootsFound++;
              walkRoot(el.shadowRoot, true, inIframe);
            }
            if (el.tagName === 'IFRAME') {
              iframesFound++;
              try {
                if (el.contentDocument) {
                  walkRoot(el.contentDocument, inShadow, true);
                }
              } catch (_cross) {}
            }
          }
        } catch (_e) {}
      };

      walkRoot(document, false, false);

      const turnCards = Array.from(document.querySelectorAll("[data-testid='turn-cards-container']"))
        .filter(isVisible)
        .slice(-3)
        .map(el => ({
          text: clean(el).slice(0, 800),
          outer_html: (el.outerHTML || '').slice(0, 5000),
        }));

      const inputBox = document.querySelector("[data-testid='agent-input-box']");
      const inputBoxHtml = inputBox ? (inputBox.outerHTML || '').slice(0, 6000) : '';
      const composerSiblings = [];
      if (inputBox && inputBox.parentElement) {
        for (const sib of Array.from(inputBox.parentElement.children)) {
          if (sib === inputBox || !isVisible(sib)) continue;
          composerSiblings.push({
            tag: sib.tagName.toLowerCase(),
            testid: sib.getAttribute('data-testid') || '',
            role: sib.getAttribute('role') || '',
            text: clean(sib).slice(0, 600),
            outer_html: (sib.outerHTML || '').slice(0, 4000),
          });
        }
      }

      const lastResponses = Array.from(document.querySelectorAll("[data-testid='agent-response']"))
        .filter(isVisible)
        .slice(-2)
        .map(el => ({
          text: clean(el).slice(0, 600),
          outer_html: (el.outerHTML || '').slice(0, 5000),
        }));

      return {
        page_title: document.title || '',
        url: location.href || '',
        viewport: { width: window.innerWidth, height: window.innerHeight },
        shadow_roots_found: shadowRootsFound,
        iframes_found: iframesFound,
        main_interactive: allInteractive.slice(0, 160),
        floating_overlays: floatingOverlays.slice(0, 30),
        turn_cards: turnCards,
        composer_siblings: composerSiblings,
        input_box_html: inputBoxHtml,
        last_responses: lastResponses,
      };
    })()
    """
    raw: dict[str, Any] = await cdp.eval_js(script) or {}

    output_dir.mkdir(parents=True, exist_ok=True)
    payload = {
        "name": safe_name,
        "selected_target": {
            "id": selected.id,
            "title": selected.title,
            "url": selected.url,
            "type": selected.type,
        },
        "all_targets": [
            {"id": t.id, "type": t.type, "title": t.title, "url": t.url}
            for t in all_targets
        ],
        "dump": raw,
    }
    json_path = output_dir / f"{safe_name}.json"
    json_path.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")

    png = await cdp.screenshot_png()
    png_path = output_dir / f"{safe_name}.png"
    png_path.write_bytes(png)

    return DomDumpResult(
        name=safe_name,
        json_path=json_path,
        png_path=png_path,
        target_count=len(all_targets),
        main_button_count=len(raw.get("main_interactive") or []),
        overlay_count=len(raw.get("floating_overlays") or []),
        shadow_roots_found=int(raw.get("shadow_roots_found", 0)),
        iframes_found=int(raw.get("iframes_found", 0)),
    )

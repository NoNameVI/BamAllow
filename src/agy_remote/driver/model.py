from __future__ import annotations

import asyncio
import contextlib
import json
from typing import Any

from agy_remote.cdp import CDPError, CDPTransport
from agy_remote.driver.dom_helpers import DOM_HELPERS_JS
from agy_remote.driver.models import ModelItem


async def _close_menu(cdp: CDPTransport) -> None:
    with contextlib.suppress(Exception):
        await cdp.press_escape()
    with contextlib.suppress(Exception):
        await cdp.hover_at(2.0, 2.0)


async def get_current_model(cdp: CDPTransport) -> str:
    script = f"""
    (() => {{
      {DOM_HELPERS_JS}
      const btn = document.querySelector("button[data-testid='model-selector-trigger']");
      if (!btn || !isVisible(btn)) return '';
      return (btn.getAttribute('data-model-label') || cleanText(btn) || '').trim();
    }})()
    """
    return str(await cdp.eval_js(script) or "").strip()


async def _open_model_panel(cdp: CDPTransport) -> bool:
    script = f"""
    (() => {{
      {DOM_HELPERS_JS}
      const panel = document.querySelector("[data-testid='model-selector-panel']");
      if (panel && isVisible(panel)) return {{ open: true }};
      const btn = document.querySelector("button[data-testid='model-selector-trigger']");
      if (!btn || !isVisible(btn) || btn.disabled) return {{ open: false }};
      return {{ open: false, pos: coordsOf(btn) }};
    }})()
    """
    res = await cdp.eval_js(script)
    if not isinstance(res, dict):
        return False
    if res.get("open"):
        return True
    pos = res.get("pos")
    if not isinstance(pos, dict):
        return False
    await cdp.click_at(float(pos["x"]), float(pos["y"]))
    await asyncio.sleep(0.3)
    return True


async def list_models(cdp: CDPTransport) -> tuple[str, list[ModelItem]]:
    current = await get_current_model(cdp)
    if not await _open_model_panel(cdp):
        raise CDPError("Không tìm thấy nút chọn model (model-selector-trigger).")
    try:
        script = f"""
        (() => {{
          {DOM_HELPERS_JS}
          const rows = Array.from(
            document.querySelectorAll(
              "[data-testid='model-selector-panel'] [role='menuitem'][data-model-base], " +
              "[data-testid='model-selector-panel'] [role='menuitem'][data-model-label]"
            )
          ).filter(isVisible);
          const seen = new Set();
          const out = [];
          for (const el of rows) {{
            const base = (el.getAttribute('data-model-base') || '').trim();
            const label = (el.getAttribute('data-model-label') || '').trim();
            const name = base || label;
            if (!name || seen.has(name)) continue;
            seen.add(name);
            out.push({{
              name,
              has_effort: Boolean(base || el.getAttribute('data-testid') === 'model-selector-effort-group-row'),
              is_orchestrator: el.getAttribute('data-testid') === 'model-selector-orchestrator' || label.toLowerCase() === 'orchestrator',
              sub_label: cleanText(el.querySelector("[data-testid='model-selector-orchestrator-model']")),
            }});
          }}
          return out;
        }})()
        """
        raw: list[dict[str, Any]] = await cdp.eval_js(script) or []
        items = [
            ModelItem(
                index=i,
                name=str(x["name"]),
                has_effort=bool(x.get("has_effort")),
                is_orchestrator=bool(x.get("is_orchestrator")),
                sub_label=str(x.get("sub_label") or ""),
            )
            for i, x in enumerate(raw)
            if str(x.get("name", "")).strip()
        ]
        return current, items
    finally:
        await _close_menu(cdp)


async def _hover_orchestrator_row(cdp: CDPTransport) -> bool:
    script = f"""
    (() => {{
      {DOM_HELPERS_JS}
      const row = document.querySelector(
        "[data-testid='model-selector-panel'] [role='menuitem'][data-testid='model-selector-orchestrator'], " +
        "[data-testid='model-selector-panel'] [role='menuitem'][data-model-label='Orchestrator']"
      );
      if (!row || !isVisible(row)) return null;
      return coordsOf(row);
    }})()
    """
    pos = await cdp.eval_js(script)
    if not isinstance(pos, dict) or "x" not in pos:
        return False
    await cdp.hover_at(float(pos["x"]), float(pos["y"]))
    await asyncio.sleep(0.32)
    return True


async def _hover_model_row(
    cdp: CDPTransport,
    model_base: str,
    *,
    orchestrator: bool = False,
) -> bool:
    base_json = json.dumps(model_base.strip().lower(), ensure_ascii=False)
    row_sel = (
        "[data-testid='orchestrator-picker-row'][data-model-base]"
        if orchestrator
        else "[data-testid='model-selector-panel'] [role='menuitem'][data-model-base]"
    )
    script = f"""
    (() => {{
      const wanted = {base_json};
      const isOrch = {'true' if orchestrator else 'false'};
      {DOM_HELPERS_JS}
      let root = document;
      if (isOrch) {{
        const orch = document.querySelector("[data-testid='model-selector-panel'] [role='menuitem'][data-testid='model-selector-orchestrator']");
        const ctrlId = orch ? (orch.getAttribute('aria-controls') || '') : '';
        const menu = ctrlId ? document.getElementById(ctrlId) : null;
        if (menu && isVisible(menu)) root = menu;
      }}
      const rows = Array.from(root.querySelectorAll({json.dumps(row_sel)})).filter(isVisible);
      const row = rows.find(el => (el.getAttribute('data-model-base') || '').trim().toLowerCase() === wanted)
        || rows.find(el => wanted.startsWith((el.getAttribute('data-model-base') || '').trim().toLowerCase()));
      if (!row) return null;
      return coordsOf(row);
    }})()
    """
    pos = await cdp.eval_js(script)
    if not isinstance(pos, dict) or "x" not in pos:
        return False
    await cdp.hover_at(float(pos["x"]), float(pos["y"]))
    await asyncio.sleep(0.32)
    return True


def _efforts_scope_js(model_base: str, orchestrator: bool) -> str:
    base_json = json.dumps(model_base.strip().lower(), ensure_ascii=False)
    row_sel = (
        "[data-testid='orchestrator-picker-row'][data-model-base]"
        if orchestrator
        else "[data-testid='model-selector-panel'] [role='menuitem'][data-model-base]"
    )
    return f"""
      const wantedBase = {base_json};
      const rows = Array.from(document.querySelectorAll({json.dumps(row_sel)})).filter(isVisible);
      const hoveredRow = rows.find(el => (el.getAttribute('data-model-base') || '').trim().toLowerCase() === wantedBase)
        || rows.find(el => wantedBase.startsWith((el.getAttribute('data-model-base') || '').trim().toLowerCase()));
      const ctrlId = hoveredRow ? (hoveredRow.getAttribute('aria-controls') || '') : '';
      const targetMenu = ctrlId ? document.getElementById(ctrlId) : null;
      const scope = (targetMenu && isVisible(targetMenu)) ? targetMenu : document;
      const radioSel = (scope === document) ? "[role='menu'] [role='menuitemradio']" : "[role='menuitemradio']";
      const items = Array.from(scope.querySelectorAll(radioSel)).filter(isVisible);
    """


async def list_orchestrator_models(cdp: CDPTransport) -> list[tuple[str, str, bool]]:
    if not await _open_model_panel(cdp):
        raise CDPError("Không mở được bảng chọn model.")
    try:
        if not await _hover_orchestrator_row(cdp):
            return []
        script = f"""
        (() => {{
          {DOM_HELPERS_JS}
          const orch = document.querySelector("[data-testid='model-selector-panel'] [role='menuitem'][data-testid='model-selector-orchestrator']");
          const ctrlId = orch ? (orch.getAttribute('aria-controls') || '') : '';
          const menu = ctrlId ? document.getElementById(ctrlId) : null;
          const root = (menu && isVisible(menu)) ? menu : document;
          const rows = Array.from(root.querySelectorAll("[data-testid='orchestrator-picker-row'][data-model-base]")).filter(isVisible);
          return rows.map(el => {{
            const name = (el.getAttribute('data-model-base') || '').trim();
            const parts = cleanText(el).split('\\n').map(s => s.trim()).filter(Boolean);
            const effort = parts.find(p => p.toLowerCase() !== name.toLowerCase()) || '';
            const checked = Boolean(el.querySelector(".ml-auto svg"));
            return {{ name, effort, checked }};
          }}).filter(x => x.name);
        }})()
        """
        raw: list[dict[str, Any]] = await cdp.eval_js(script) or []
        return [
            (str(x["name"]), str(x.get("effort") or ""), bool(x.get("checked")))
            for x in raw
            if str(x.get("name", "")).strip()
        ]
    finally:
        await _close_menu(cdp)


async def list_model_efforts(
    cdp: CDPTransport,
    model_base: str,
    *,
    orchestrator: bool = False,
) -> list[tuple[str, bool]]:
    if not await _open_model_panel(cdp):
        raise CDPError("Không mở được bảng chọn model.")
    try:
        if orchestrator and not await _hover_orchestrator_row(cdp):
            return []
        if not await _hover_model_row(cdp, model_base, orchestrator=orchestrator):
            return []
        script = f"""
        (() => {{
          {DOM_HELPERS_JS}
          {_efforts_scope_js(model_base, orchestrator)}
          return items
            .map(el => ({{
              label: (cleanText(el).split('\\n')[0] || '').trim(),
              checked: el.getAttribute('aria-checked') === 'true',
            }}))
            .filter(x => x.label);
        }})()
        """
        raw: list[dict[str, Any]] = await cdp.eval_js(script) or []
        return [(str(x["label"]), bool(x.get("checked"))) for x in raw]
    finally:
        await _close_menu(cdp)


async def select_model(
    cdp: CDPTransport,
    model_name: str,
    *,
    effort: str = "",
    orchestrator: bool = False,
) -> tuple[bool, str]:
    if not await _open_model_panel(cdp):
        raise CDPError("Không mở được bảng chọn model.")
    clicked = False
    try:
        if effort.strip():
            orch_ready = (not orchestrator) or await _hover_orchestrator_row(cdp)
            if orch_ready and await _hover_model_row(cdp, model_name, orchestrator=orchestrator):
                eff_json = json.dumps(effort.strip().lower(), ensure_ascii=False)
                find_eff = f"""
                (() => {{
                  const wanted = {eff_json};
                  {DOM_HELPERS_JS}
                  {_efforts_scope_js(model_name, orchestrator)}
                  const target = items.find(el => (cleanText(el).split('\\n')[0] || '').trim().toLowerCase() === wanted);
                  return target ? coordsOf(target) : null;
                }})()
                """
                pos = await cdp.eval_js(find_eff)
                if isinstance(pos, dict) and "x" in pos:
                    await cdp.click_at(float(pos["x"]), float(pos["y"]))
                    clicked = True
        else:
            name_json = json.dumps(model_name.strip().lower(), ensure_ascii=False)
            find_row = f"""
            (() => {{
              const wanted = {name_json};
              {DOM_HELPERS_JS}
              const rows = Array.from(
                document.querySelectorAll(
                  "[data-testid='model-selector-panel'] [role='menuitem'][data-model-base], " +
                  "[data-testid='model-selector-panel'] [role='menuitem'][data-model-label]"
                )
              ).filter(isVisible);
              const row = rows.find(el => ((el.getAttribute('data-model-base') || el.getAttribute('data-model-label') || '').trim().toLowerCase()) === wanted);
              return row ? coordsOf(row) : null;
            }})()
            """
            pos = await cdp.eval_js(find_row)
            if isinstance(pos, dict) and "x" in pos:
                await cdp.click_at(float(pos["x"]), float(pos["y"]))
                clicked = True
        if clicked:
            await asyncio.sleep(0.3)
    finally:
        await _close_menu(cdp)

    updated = await get_current_model(cdp)
    up_low = updated.lower()
    want_name = model_name.strip().lower()
    want_eff = effort.strip().lower()
    eff_ok = (
        not want_eff
        or want_eff in up_low
        or (want_eff == "extra high" and "xhigh" in up_low)
    )
    if orchestrator:
        orch_ok = "orchestrator" in up_low
    elif want_name != "orchestrator":
        orch_ok = "orchestrator" not in up_low
    else:
        orch_ok = True
    verified = clicked and orch_ok and (want_name in up_low) and eff_ok
    return verified, updated

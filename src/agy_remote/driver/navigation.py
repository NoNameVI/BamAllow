from __future__ import annotations

import asyncio
import json
from typing import Any

from agy_remote.cdp import CDPTransport
from agy_remote.driver.dom_helpers import DOM_HELPERS_JS
from agy_remote.driver.models import ConversationItem, ProjectItem


async def ensure_sidebar_visible(cdp: CDPTransport) -> bool:
    script = f"""
    (() => {{
      {DOM_HELPERS_JS}
      const sb = document.querySelector("[data-testid='conversation-list-sidebar']");
      if (sb && isVisible(sb)) return {{ state: 'already_open' }};
      const toggle = document.querySelector("button[data-testid='sidebar-toggle'], button[aria-label='Toggle Sidebar']");
      if (toggle && isVisible(toggle) && !toggle.disabled) {{
        return {{ state: 'need_toggle', pos: coordsOf(toggle) }};
      }}
      return {{ state: 'missing' }};
    }})()
    """
    res = await cdp.eval_js(script)
    if isinstance(res, dict):
        if res.get("state") == "already_open":
            return True
        if res.get("state") == "need_toggle" and isinstance(res.get("pos"), dict):
            pos = res["pos"]
            await cdp.click_at(float(pos["x"]), float(pos["y"]))
            await asyncio.sleep(0.35)
            return True
    return res == "already_open"


async def get_active_project_name(cdp: CDPTransport) -> str:
    script = f"""
    (() => {{
      {DOM_HELPERS_JS}
      const crumbs = Array.from(document.querySelectorAll("[data-testid='breadcrumb-segment']")).filter(isVisible);
      if (crumbs.length >= 2) {{
        const first = cleanText(crumbs[0]);
        if (first) return first;
      }}
      const trigger = document.querySelector("button[data-testid='project-selector-trigger']");
      if (trigger && isVisible(trigger)) {{
        const text = cleanText(trigger);
        if (text) return text;
      }}
      return '';
    }})()
    """
    return str(await cdp.eval_js(script) or "").strip()


async def list_projects(cdp: CDPTransport) -> list[ProjectItem]:
    await ensure_sidebar_visible(cdp)
    active_name = await get_active_project_name(cdp)
    script = f"""
    (() => {{
      {DOM_HELPERS_JS}
      const headers = Array.from(document.querySelectorAll("button[data-testid='project-header']"))
        .filter(isVisible)
        .sort((a, b) => a.getBoundingClientRect().top - b.getBoundingClientRect().top);
      const seen = new Set();
      const out = [];
      for (const el of headers) {{
        const name = (cleanText(el).split('\\n')[0] || '').trim();
        if (name && !seen.has(name)) {{
          seen.add(name);
          out.push(name);
        }}
      }}
      return out;
    }})()
    """
    raw_names: list[str] = await cdp.eval_js(script) or []
    active_low = active_name.lower()
    return [
        ProjectItem(
            index=idx,
            name=str(name),
            is_active=bool(active_low and str(name).lower() == active_low),
        )
        for idx, name in enumerate(raw_names)
    ]


async def expand_project(cdp: CDPTransport, project_name: str) -> bool:
    await ensure_sidebar_visible(cdp)
    wanted_json = json.dumps(project_name.strip().lower(), ensure_ascii=False)
    script = f"""
    (() => {{
      const wanted = {wanted_json};
      {DOM_HELPERS_JS}
      const nodes = Array.from(
        document.querySelectorAll(
          "[data-testid='section-header'], button[data-testid='project-header'], [data-testid='conversation-row-sidebar']"
        )
      )
        .filter(isVisible)
        .sort((a, b) => a.getBoundingClientRect().top - b.getBoundingClientRect().top);

      for (let i = 0; i < nodes.length; i++) {{
        const el = nodes[i];
        if (el.getAttribute('data-testid') !== 'project-header') continue;
        const name = (cleanText(el).split('\\n')[0] || '').trim().toLowerCase();
        if (name !== wanted) continue;

        const ariaExp = el.getAttribute('aria-expanded');
        if (ariaExp === 'true') return {{ found: true, expanded: true }};

        const headerRect = el.getBoundingClientRect();
        const next = nodes[i + 1];
        if (ariaExp !== 'false' && next && next.getAttribute('data-testid') === 'conversation-row-sidebar') {{
          const nextRect = next.getBoundingClientRect();
          if (nextRect.left >= headerRect.left + 10) {{
            return {{ found: true, expanded: true }};
          }}
        }}
        el.scrollIntoView({{ block: 'center' }});
        const r = el.getBoundingClientRect();
        return {{
          found: true,
          expanded: false,
          x: Math.round(r.left + Math.min(48, Math.max(16, r.width * 0.3))),
          y: Math.round(r.top + r.height / 2),
        }};
      }}
      return {{ found: false }};
    }})()
    """
    res = await cdp.eval_js(script)
    if not isinstance(res, dict) or not res.get("found"):
        return False
    if res.get("expanded"):
        return True
    await cdp.click_at(float(res["x"]), float(res["y"]))
    await asyncio.sleep(0.45)
    return True


async def list_conversations(
    cdp: CDPTransport,
    *,
    project_name: str = "",
    limit: int = 25,
) -> list[ConversationItem]:
    if project_name.strip():
        await expand_project(cdp, project_name)
    else:
        await ensure_sidebar_visible(cdp)

    wanted_json = json.dumps(project_name.strip().lower(), ensure_ascii=False)
    script = f"""
    (() => {{
      const wantedProject = {wanted_json};
      const limit = {int(limit)};
      {DOM_HELPERS_JS}
      const nodes = Array.from(
        document.querySelectorAll(
          "[data-testid='section-header'], button[data-testid='project-header'], [data-testid='conversation-row-sidebar']"
        )
      )
        .filter(isVisible)
        .sort((a, b) => a.getBoundingClientRect().top - b.getBoundingClientRect().top);

      const out = [];
      const seen = new Set();
      let currentProject = '';
      let projectLeft = 8;

      for (const el of nodes) {{
        const tid = el.getAttribute('data-testid') || '';
        if (tid === 'section-header') {{
          const secId = (el.getAttribute('data-section-id') || '').toLowerCase();
          const secText = cleanText(el).toLowerCase();
          if (secId === 'standalone' || secText.includes('conversation')) {{
            currentProject = '';
          }}
          continue;
        }}
        if (tid === 'project-header') {{
          currentProject = (cleanText(el).split('\\n')[0] || '').trim();
          projectLeft = el.getBoundingClientRect().left;
          continue;
        }}
        if (tid === 'conversation-row-sidebar') {{
          const rowLeft = el.getBoundingClientRect().left;
          const ownerProject = (currentProject && rowLeft >= projectLeft + 10) ? currentProject : '';
          if (wantedProject && ownerProject.toLowerCase() !== wantedProject) {{
            continue;
          }}
          const link = el.querySelector("a[href]");
          const href = link ? (link.getAttribute('href') || '') : '';
          const cascadeId = (el.getAttribute('data-cascade-id') || '').trim()
            || (href.startsWith('/c/') ? href.slice(3).split('?')[0] : '');
          const ariaTitle = link ? (link.getAttribute('aria-label') || '').trim() : '';
          const lines = cleanText(el).split('\\n').map(s => s.trim()).filter(Boolean);
          const title = ariaTitle || (lines[0] || '').trim();
          if (!title) continue;
          const subtitle = lines.slice(1).filter(s => !/^Ctrl\\+/i.test(s)).join(' · ');
          const key = cascadeId || (ownerProject + '|' + title);
          if (seen.has(key)) continue;
          seen.add(key);
          const isSelected = el.getAttribute('data-selected') === 'true'
            || (cascadeId && (location.pathname || '').includes(cascadeId));
          out.push({{
            cascade_id: cascadeId,
            href,
            title,
            subtitle,
            project: ownerProject,
            is_selected: Boolean(isSelected),
          }});
          if (out.length >= limit) break;
        }}
      }}
      return out;
    }})()
    """
    raw_items: list[dict[str, Any]] = await cdp.eval_js(script) or []
    return [
        ConversationItem(
            index=idx,
            cascade_id=str(item.get("cascade_id", "")).strip(),
            href=str(item.get("href", "")).strip(),
            title=str(item.get("title", "")).strip(),
            subtitle=str(item.get("subtitle", "")).strip(),
            project=str(item.get("project", "")).strip(),
            is_selected=bool(item.get("is_selected", False)),
        )
        for idx, item in enumerate(raw_items)
        if str(item.get("title", "")).strip()
    ]


async def select_conversation(
    cdp: CDPTransport,
    cascade_id: str,
    *,
    project_name: str = "",
    title: str = "",
) -> tuple[bool, str]:
    if project_name.strip():
        await expand_project(cdp, project_name)
    else:
        await ensure_sidebar_visible(cdp)

    cid_json = json.dumps(cascade_id.strip(), ensure_ascii=False)
    title_json = json.dumps(title.strip().lower(), ensure_ascii=False)

    locate_script = f"""
    (() => {{
      const wantedId = {cid_json};
      const wantedTitle = {title_json};
      {DOM_HELPERS_JS}

      let row = null;
      if (wantedId) {{
        row = document.querySelector(`[data-testid='conversation-row-sidebar'][data-cascade-id="${{wantedId}}"]`);
      }}
      if (!row && wantedTitle) {{
        for (const el of document.querySelectorAll("[data-testid='conversation-row-sidebar']")) {{
          if (!isVisible(el)) continue;
          const link = el.querySelector("a[href]");
          const aria = link ? (link.getAttribute('aria-label') || '').trim().toLowerCase() : '';
          const first = (cleanText(el).split('\\n')[0] || '').trim().toLowerCase();
          if (aria === wantedTitle || first === wantedTitle || first.includes(wantedTitle)) {{
            row = el;
            break;
          }}
        }}
      }}
      if (!row || !isVisible(row)) return {{ found: false }};

      row.scrollIntoView({{ block: 'center' }});
      const link = row.querySelector("a[href]");
      const targetEl = link || row;
      const r = targetEl.getBoundingClientRect();
      const rowCid = (row.getAttribute('data-cascade-id') || wantedId || '').trim();
      const already = row.getAttribute('data-selected') === 'true'
        || (rowCid && (location.pathname || '').includes(rowCid));
      const clickX = Math.round(r.left + Math.min(36, Math.max(12, r.width * 0.2)));
      const clickY = Math.round(r.top + r.height / 2);
      return {{
        found: true,
        cascade_id: rowCid,
        already_selected: Boolean(already),
        x: clickX,
        y: clickY,
      }};
    }})()
    """
    info = await cdp.eval_js(locate_script)
    if not isinstance(info, dict) or not info.get("found"):
        return False, ""

    target_cid = str(info.get("cascade_id", cascade_id)).strip()
    if info.get("already_selected"):
        return True, title

    await asyncio.sleep(0.06)
    await cdp.click_at(float(info["x"]), float(info["y"]))

    target_cid_json = json.dumps(target_cid, ensure_ascii=False)
    for attempt in range(7):
        await asyncio.sleep(0.25)
        verify_script = f"""
        (() => {{
          const cid = {target_cid_json};
          {DOM_HELPERS_JS}
          const path = location.pathname || '';
          const row = cid
            ? document.querySelector(`[data-testid='conversation-row-sidebar'][data-cascade-id="${{cid}}"]`)
            : null;
          const selected = Boolean((cid && path.includes(cid)) || (row && row.getAttribute('data-selected') === 'true'));
          const crumbs = Array.from(document.querySelectorAll("[data-testid='breadcrumb-segment']"))
            .filter(isVisible)
            .map(cleanText)
            .filter(Boolean);
          const activeTitle = crumbs.length ? crumbs[crumbs.length - 1] : (document.title || '');
          return {{ selected, active_title: activeTitle, path }};
        }})()
        """
        chk = await cdp.eval_js(verify_script)
        if isinstance(chk, dict) and chk.get("selected"):
            await asyncio.sleep(0.2)
            return True, str(chk.get("active_title") or title)

        if attempt == 2 and target_cid:
            direct_link_click = f"""
            (() => {{
              const link = document.querySelector(`a[href="/c/{target_cid}"]`)
                || document.querySelector(`[data-testid='conversation-row-sidebar'][data-cascade-id="{target_cid}"] a[href]`);
              if (link) {{
                link.click();
                return true;
              }}
              return false;
            }})()
            """
            await cdp.eval_js(direct_link_click)

    return False, ""

from __future__ import annotations

DOM_HELPERS_JS = """
const isVisible = (el) => {
  if (!el || el.nodeType !== 1) return false;
  const style = window.getComputedStyle(el);
  if (style.display === 'none' || style.visibility === 'hidden' || Number(style.opacity) === 0) {
    return false;
  }
  const r = el.getBoundingClientRect();
  return r.width > 1 && r.height > 1;
};
const findFirst = (list) => {
  for (const sel of list || []) {
    try {
      for (const n of document.querySelectorAll(sel)) {
        if (isVisible(n)) return n;
      }
    } catch (_e) {}
  }
  return null;
};
const findAllVisible = (list) => {
  for (const sel of list || []) {
    try {
      const nodes = Array.from(document.querySelectorAll(sel)).filter(isVisible);
      if (nodes.length > 0) return nodes;
    } catch (_e) {}
  }
  return [];
};
const cleanText = (el) => ((el && (el.innerText || el.textContent)) || '').trim();
const btnLabel = (el) => {
  if (!el) return '';
  const clone = el.cloneNode(true);
  clone.querySelectorAll('kbd').forEach(k => k.remove());
  const raw = (clone.textContent || el.innerText || '').trim();
  const first = (raw.split(/\\r?\\n/).map(s => s.trim()).filter(Boolean)[0] || '');
  return first.replace(/\\s*(?:ctrl|alt|cmd|shift|⌘|⌥|⇧)\\+[^\\s]+$/i, '').trim();
};
const coordsOf = (el) => {
  el.scrollIntoView({ block: 'center' });
  const r = el.getBoundingClientRect();
  return { x: Math.round(r.left + r.width / 2), y: Math.round(r.top + r.height / 2) };
};
const makeClip = (r, pad = 16) => ({
  x: Math.max(0, Math.round(r.left - pad)),
  y: Math.max(0, Math.round(r.top - pad)),
  width: Math.max(10, Math.min(window.innerWidth, Math.round(r.width + pad * 2))),
  height: Math.max(10, Math.min(window.innerHeight, Math.round(r.height + pad * 2))),
});
"""

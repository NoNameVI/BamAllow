from __future__ import annotations

import html

TELEGRAM_TEXT_LIMIT = 4096
SAFE_CHUNK_LIMIT = 3850


def split_telegram_message(text: str, max_len: int = SAFE_CHUNK_LIMIT) -> list[str]:
    cleaned = text.strip()
    if not cleaned:
        return ["(Không có nội dung phản hồi)"]
    if len(cleaned) <= max_len:
        return [cleaned]

    chunks: list[str] = []
    remaining = cleaned
    open_fence: str | None = None

    while remaining:
        prefix = f"{open_fence}\n" if open_fence else ""
        budget = max(200, max_len - len(prefix) - 8)

        if len(remaining) <= budget:
            chunk = prefix + remaining
            if open_fence:
                fence_count = _count_fences(remaining)
                if fence_count % 2 == 0:
                    chunk = chunk.rstrip() + "\n```"
            chunks.append(chunk)
            break

        split_at = _find_split_point(remaining, budget)
        piece = remaining[:split_at].rstrip()
        remaining = remaining[split_at:].lstrip("\n")

        chunk = prefix + piece
        new_fence = _track_open_fence(piece, open_fence)
        if new_fence:
            chunk = chunk + "\n```"
        open_fence = new_fence
        chunks.append(chunk)

    return chunks


def _find_split_point(text: str, budget: int) -> int:
    para = text.rfind("\n\n", 0, budget)
    if para >= budget // 3:
        return para + 2
    newline = text.rfind("\n", 0, budget)
    if newline >= budget // 3:
        return newline + 1
    space = text.rfind(" ", 0, budget)
    if space >= budget // 2:
        return space + 1
    return budget


def _count_fences(text: str) -> int:
    return sum(1 for line in text.splitlines() if line.lstrip().startswith("```"))


def _track_open_fence(text: str, active_fence: str | None) -> str | None:
    fence = active_fence
    for line in text.splitlines():
        stripped = line.lstrip()
        if stripped.startswith("```"):
            if fence is None:
                fence = stripped.split()[0] if stripped != "```" else "```"
            else:
                fence = None
    return fence


def format_status_html(
    *,
    elapsed_sec: float,
    status_text: str,
    page_title: str = "",
    has_approval: bool = False,
) -> str:
    mins, secs = divmod(int(elapsed_sec), 60)
    timer = f"{mins:02d}:{secs:02d}"
    tag = "[CONFIRM] Đang chờ duyệt quyền" if has_approval else "[RUN] Đang xử lý"
    lines = [f"<b>{tag}</b>  <code>{timer}</code>"]
    if page_title:
        lines.append(f"Cửa sổ: <i>{html.escape(page_title[:80])}</i>")
    if status_text:
        lines.append(f"Bước: {html.escape(status_text[:240])}")
    return "\n".join(lines)


def _utf16_len(text: str) -> int:
    return len(text.encode("utf-16-le", "replace")) // 2


def _cut_middle(text: str, limit: int) -> tuple[str, bool]:
    if len(text) <= limit:
        return text, False
    head = limit * 3 // 5
    tail = limit - head
    dropped = len(text) - limit
    return f"{text[:head]}\n[... ĐÃ CẮT {dropped} KÝ TỰ ...]\n{text[-tail:]}", True


def build_approval_message(
    prompt_text: str,
    buttons: list[str],
    *,
    prompt_missing: bool = False,
) -> tuple[str, bool]:
    text, truncated = "", False
    for limit in (1800, 900, 300):
        text, truncated = _render_approval(prompt_text, buttons, limit, prompt_missing)
        if _utf16_len(text) <= 4000:
            break
    return text, truncated


def _render_approval(
    prompt_text: str,
    buttons: list[str],
    limit: int,
    prompt_missing: bool,
) -> tuple[str, bool]:
    lines = [ln.rstrip() for ln in prompt_text.strip().splitlines() if ln.strip()]
    title = "Antigravity cần xác nhận"
    if len(lines) > 1 and len(lines[0]) <= 240:
        title = lines.pop(0)
    body, truncated = _cut_middle("\n".join(lines), limit)

    choices = [b.strip() for b in buttons if b.strip() and b.strip().lower() != "skip"]
    per_choice = max(80, limit * 2 // 3 // max(1, len(choices)))
    option_lines: list[str] = []
    for choice in choices:
        shown, cut = _cut_middle(choice, per_choice)
        truncated = truncated or cut
        option_lines.append(html.escape(shown))

    parts = [f"<b>[CONFIRM] {html.escape(title)}</b>"]
    if prompt_missing:
        parts.append("<b>[WARN] Không đọc được nội dung lệnh. Xem Ảnh gốc hoặc /shot trước khi duyệt.</b>")
    if truncated:
        parts.append(
            "<b>[WARN] Nội dung quá dài nên đã bị cắt. Đọc toàn văn trong approval.txt trước khi duyệt; "
            "nếu không thấy tệp, hãy xem trên máy.</b>"
        )
    if body:
        parts.append(f"<pre>{html.escape(body)}</pre>")
    if option_lines:
        parts.append("<b>Lựa chọn:</b>\n" + "\n".join(option_lines))
    return "\n\n".join(parts), truncated


def format_approval_html(prompt_text: str, buttons: list[str]) -> str:
    return build_approval_message(prompt_text, buttons)[0]

from __future__ import annotations

from agy_remote.formatting import (
    format_approval_html,
    format_status_html,
    split_telegram_message,
)


def test_split_short_message_single_chunk() -> None:
    assert split_telegram_message("Hello world", max_len=100) == ["Hello world"]


def test_split_empty_message_fallback() -> None:
    chunks = split_telegram_message("   ")
    assert len(chunks) == 1
    assert "Không có nội dung" in chunks[0]


def test_split_preserves_fenced_code_blocks() -> None:
    code_lines = "\n".join(f"print({i})" for i in range(60))
    text = f"Intro paragraph.\n\n```python\n{code_lines}\n```\n\nDone."
    chunks = split_telegram_message(text, max_len=280)
    assert len(chunks) >= 2
    for chunk in chunks:
        assert len(chunk) <= 280
        fence_lines = [ln for ln in chunk.splitlines() if ln.lstrip().startswith("```")]
        assert len(fence_lines) % 2 == 0


def test_status_and_approval_html_escape_special_chars() -> None:
    status = format_status_html(
        elapsed_sec=65,
        status_text="Running <cmd> & test",
        page_title="Antigravity <2.0>",
        has_approval=True,
    )
    assert "[CONFIRM]" in status
    assert "01:05" in status
    assert "&lt;cmd&gt; &amp; test" in status
    assert "&lt;2.0&gt;" in status

    approval = format_approval_html(
        "Allow run command?\nrm -rf <tmp>",
        ["1. Yes, allow this time", "2. Yes, and always allow 'rm -rf <tmp>' in this conversation", "Skip"],
    )
    assert "[CONFIRM] Allow run command?" in approval
    assert "&lt;tmp&gt;" in approval
    assert "1. Yes, allow this time" in approval
    assert "always allow" in approval

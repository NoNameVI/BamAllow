from __future__ import annotations

from agy_remote.formatting import (
    format_approval_html,
    format_status_html,
    split_telegram_message,
)


def test_split_short_and_empty_messages() -> None:
    assert split_telegram_message("  hello  ") == ["hello"]
    assert split_telegram_message("   ") == ["(Không có nội dung phản hồi)"]


def test_split_preserves_fenced_code_blocks() -> None:
    lines = ["```python"] + [f"print({i})" for i in range(40)] + ["```"]
    chunks = split_telegram_message("\n".join(lines), max_len=240)
    assert len(chunks) > 1
    for chunk in chunks:
        assert len(chunk) <= 260
        assert chunk.count("```") % 2 == 0


def test_status_and_approval_html_escape_special_chars() -> None:
    status = format_status_html(
        elapsed_sec=75,
        status_text="Run <tag> & ok",
        page_title="Repo <main>",
        has_approval=True,
    )
    assert "[CONFIRM]" in status
    assert "01:15" in status
    assert "&lt;tag&gt;" in status
    assert "&lt;main&gt;" in status

    approval = format_approval_html(
        "Allow <cmd>?\necho 1 & 2",
        ["1. Allow <once>", "Skip"],
    )
    assert "&lt;cmd&gt;" in approval
    assert "1. Allow &lt;once&gt;" in approval
    assert "Skip" not in approval

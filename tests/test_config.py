from __future__ import annotations

from pathlib import Path

import pytest

from agy_remote.config import Settings


def test_parse_allowed_user_ids_multiple() -> None:
    s = Settings(_env_file=None, allowed_user_ids="111, 222 ,333")
    assert s.parsed_allowed_user_ids() == {111, 222, 333}


def test_validate_for_bot_fails_closed_when_allowlist_empty() -> None:
    s = Settings(_env_file=None, telegram_bot_token="123:abc", allowed_user_ids="")
    with pytest.raises(ValueError, match="ALLOWED_USER_IDS"):
        s.validate_for_bot()


def test_validate_for_bot_fails_when_token_empty() -> None:
    s = Settings(_env_file=None, telegram_bot_token="", allowed_user_ids="12345")
    with pytest.raises(ValueError, match="TELEGRAM_BOT_TOKEN"):
        s.validate_for_bot()


def test_cdp_host_rejects_non_loopback() -> None:
    with pytest.raises(ValueError, match="loopback-only"):
        Settings(_env_file=None, cdp_host="0.0.0.0")


def test_load_default_selectors() -> None:
    project_root = Path(__file__).resolve().parents[1]
    s = Settings(_env_file=None)
    selectors = s.load_selectors(project_root)
    assert len(selectors.chat_input) > 0
    assert "button[data-testid='input-cancel-button']" in selectors.stop_button
    assert "Allow" in selectors.approval_button_texts

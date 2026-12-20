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


def test_setup_wizard_writes_env_from_example(tmp_path: Path) -> None:
    from agy_remote.__main__ import run_setup_wizard

    (tmp_path / ".env.example").write_text(
        "TELEGRAM_BOT_TOKEN=\nALLOWED_USER_IDS=\nCDP_PORT=9222\n",
        encoding="utf-8",
    )
    answers = iter(["12345:token_xyz", "987654321"])
    code = run_setup_wizard(tmp_path, input_fn=lambda _: next(answers))

    assert code == 0
    env_text = (tmp_path / ".env").read_text(encoding="utf-8")
    assert "TELEGRAM_BOT_TOKEN=12345:token_xyz" in env_text
    assert "ALLOWED_USER_IDS=987654321" in env_text
    assert "CDP_PORT=9222" in env_text


def test_setup_wizard_retries_invalid_user_id(tmp_path: Path) -> None:
    from agy_remote.__main__ import run_setup_wizard

    answers = iter(["12345:token_xyz", "@not_a_number", "111222333"])
    code = run_setup_wizard(tmp_path, input_fn=lambda _: next(answers))

    assert code == 0
    env_text = (tmp_path / ".env").read_text(encoding="utf-8")
    assert "ALLOWED_USER_IDS=111222333" in env_text

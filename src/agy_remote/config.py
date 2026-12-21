from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from pydantic import BaseModel, Field, field_validator
from pydantic_settings import BaseSettings, SettingsConfigDict


class SelectorConfig(BaseModel):
    version: int = 1
    notes: str = ""
    chat_input: list[str] = Field(default_factory=list)
    send_button: list[str] = Field(default_factory=list)
    stop_button: list[str] = Field(default_factory=list)
    new_chat_button: list[str] = Field(default_factory=list)
    status_banner: list[str] = Field(default_factory=list)
    assistant_message: list[str] = Field(default_factory=list)
    approval_container: list[str] = Field(default_factory=list)
    approval_button_texts: list[str] = Field(default_factory=list)
    busy_indicators: list[str] = Field(default_factory=list)


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        extra="ignore",
    )

    telegram_bot_token: str = ""
    allowed_user_ids: str = ""
    cdp_host: str = "127.0.0.1"
    cdp_port: int = 9222
    cdp_target_filter: str = "Antigravity"
    selectors_file: Path = Path("selectors.json")
    status_poll_interval_sec: float = 1.5
    status_edit_interval_sec: float = 3.5
    approval_poll_interval_sec: float = 2.0
    max_inline_chars: int = 12000
    prevent_sleep: bool = True
    antigravity_exe: str = ""
    upload_dir: Path = Path("_remote_uploads")
    max_upload_mb: int = 20
    upload_ttl_hours: int = 24
    log_level: str = "INFO"

    @field_validator("max_upload_mb", "upload_ttl_hours")
    @classmethod
    def _validate_positive_int(cls, value: int) -> int:
        if value < 1:
            raise ValueError("Upload settings must be at least 1")
        return value

    @field_validator("cdp_port")
    @classmethod
    def _validate_port(cls, value: int) -> int:
        if not (1 <= value <= 65535):
            raise ValueError("CDP_PORT must be between 1 and 65535")
        return value

    @field_validator("cdp_host")
    @classmethod
    def _validate_host(cls, value: str) -> str:
        cleaned = value.strip()
        if cleaned not in {"127.0.0.1", "localhost", "::1"}:
            raise ValueError(
                "CDP_HOST must remain loopback-only (127.0.0.1, localhost, or ::1) for security."
            )
        return cleaned

    def parsed_allowed_user_ids(self) -> set[int]:
        raw = self.allowed_user_ids.strip()
        if not raw:
            return set()
        ids: set[int] = set()
        for part in raw.split(","):
            token = part.strip()
            if not token:
                continue
            try:
                user_id = int(token)
            except ValueError as exc:
                raise ValueError(f"Invalid Telegram user ID in ALLOWED_USER_IDS: {token!r}") from exc
            if user_id <= 0:
                raise ValueError(f"Telegram user ID must be positive: {user_id}")
            ids.add(user_id)
        return ids

    def validate_for_bot(self) -> None:
        if not self.telegram_bot_token.strip():
            raise ValueError("TELEGRAM_BOT_TOKEN is missing in .env")
        if not self.parsed_allowed_user_ids():
            raise ValueError(
                "ALLOWED_USER_IDS is empty. Refusing to start without a Telegram user allowlist."
            )

    def load_selectors(self, base_dir: Path | None = None) -> SelectorConfig:
        path = self.selectors_file
        if not path.is_absolute() and base_dir is not None:
            path = base_dir / path
        if not path.exists():
            raise FileNotFoundError(f"Selectors file not found: {path}")
        data: dict[str, Any] = json.loads(path.read_text(encoding="utf-8"))
        return SelectorConfig.model_validate(data)

from __future__ import annotations

from dataclasses import dataclass, field


@dataclass(slots=True)
class ApprovalPrompt:
    fingerprint: str
    prompt_text: str
    buttons: list[str]
    clip_rect: dict[str, float] | None = None
    prompt_missing: bool = False


@dataclass(slots=True)
class UIState:
    page_title: str = ""
    is_running: bool = False
    status_text: str = ""
    last_response: str = ""
    response_count: int = 0
    has_chat_input: bool = False
    approval: ApprovalPrompt | None = None
    warnings: list[str] = field(default_factory=list)


@dataclass(slots=True)
class ProjectItem:
    index: int
    name: str
    is_active: bool = False


@dataclass(slots=True)
class ConversationItem:
    index: int
    cascade_id: str
    href: str
    title: str
    subtitle: str = ""
    project: str = ""
    is_selected: bool = False


@dataclass(slots=True)
class ModelItem:
    index: int
    name: str
    has_effort: bool = False
    is_orchestrator: bool = False
    sub_label: str = ""


@dataclass(slots=True)
class AttachmentChip:
    index: int
    name: str
    kind: str = "file"


@dataclass(slots=True)
class DraftState:
    text: str = ""
    attachments: list[AttachmentChip] = field(default_factory=list)
    can_send: bool = False

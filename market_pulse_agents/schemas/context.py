from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, Field


ContextItemKind = Literal[
    "system_instruction",
    "user_input",
    "task_state",
    "history",
    "evidence",
    "tool_result",
]


class ContextItemPreview(BaseModel):
    """Inspectable, redacted metadata for one item admitted to a model prompt."""

    id: str
    kind: ContextItemKind
    label: str
    source: str | None = None
    token_estimate: int = Field(ge=0)
    preview: str = ""


class ContextManifest(BaseModel):
    """The context contract for one Agent turn, without exposing full prompt content."""

    token_budget: int = Field(ge=1)
    token_estimate: int = Field(ge=0)
    included: list[ContextItemPreview] = Field(default_factory=list)
    omitted: dict[str, int] = Field(default_factory=dict)
    policy: str = "minimal-grounded-context-v1"

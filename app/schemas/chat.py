"""DTOs of the chat API (API_CONTRACT.md §6)."""

from __future__ import annotations

import datetime as dt
import re
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator

from app.domain.retrieval import MAX_QUESTION_CHARS, MIN_QUESTION_CHARS
from app.schemas.common import DataCoverage, Pagination, UtcDateTime

EvidenceTypeName = Literal["commit", "pull_request", "issue"]
ALL_TYPES: tuple[EvidenceTypeName, ...] = ("commit", "pull_request", "issue")
_DAY = re.compile(r"\d{4}-\d{2}-\d{2}")


class ChatRequest(BaseModel):
    """``POST /api/repositories/{id}/chat``. Unknown fields are refused (422)."""

    model_config = ConfigDict(extra="forbid")

    question: str
    session_id: int | None = Field(default=None, ge=1, le=9_223_372_036_854_775_807)
    date_from: str | None = None
    date_to: str | None = None
    types: list[EvidenceTypeName] = Field(default_factory=lambda: list(ALL_TYPES), max_length=3)
    include_diff: bool = False

    @field_validator("question")
    @classmethod
    def _question(cls, value: str) -> str:
        stripped = value.strip()
        if not MIN_QUESTION_CHARS <= len(stripped) <= MAX_QUESTION_CHARS:
            raise ValueError(
                f"question must be {MIN_QUESTION_CHARS}-{MAX_QUESTION_CHARS} characters"
            )
        return stripped

    @field_validator("date_from", "date_to")
    @classmethod
    def _day(cls, value: str | None) -> str | None:
        if value is None:
            return None
        if not _DAY.fullmatch(value):
            raise ValueError("dates must be YYYY-MM-DD")
        dt.date.fromisoformat(value)  # impossible days (2026-02-30) raise ValueError
        return value

    @field_validator("types")
    @classmethod
    def _types(cls, value: list[EvidenceTypeName]) -> list[EvidenceTypeName]:
        unique = list(dict.fromkeys(value))
        if not unique:
            raise ValueError("types must name at least one evidence type")
        return unique


class ChatSourceView(BaseModel):
    model_config = ConfigDict(extra="forbid")

    evidence_id: str
    type: EvidenceTypeName
    title: str
    event_at: UtcDateTime
    html_url: str
    confidence: Literal["verified"]


class ChatResponse(BaseModel):
    model_config = ConfigDict(extra="forbid")

    session_id: int
    user_message_id: int
    assistant_message_id: int
    repository_id: int
    answer: str
    sources: list[ChatSourceView]
    uncertainty_notes: list[str]
    insufficient_evidence: bool
    model_id: str | None
    coverage: DataCoverage


class ChatSessionView(BaseModel):
    model_config = ConfigDict(extra="forbid")

    id: int
    repository_id: int
    title: str
    created_at: UtcDateTime
    updated_at: UtcDateTime


class ChatSessionListItem(ChatSessionView):
    message_count: int


class ChatSessionListResponse(BaseModel):
    model_config = ConfigDict(extra="forbid")

    items: list[ChatSessionListItem]
    pagination: Pagination


class StoredEvidence(BaseModel):
    """Snapshot of a source at answer time (``chat_messages.evidence_json``)."""

    model_config = ConfigDict(extra="forbid")

    evidence_id: str
    type: EvidenceTypeName
    url: str


class ChatMessageView(BaseModel):
    model_config = ConfigDict(extra="forbid")

    id: int
    role: Literal["user", "assistant"]
    content: str
    created_at: UtcDateTime
    evidence: list[StoredEvidence]
    model_id: str | None


class ChatMessagesResponse(BaseModel):
    model_config = ConfigDict(extra="forbid")

    session: ChatSessionView
    items: list[ChatMessageView]
    pagination: Pagination

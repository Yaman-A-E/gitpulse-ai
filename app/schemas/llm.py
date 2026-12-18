"""Structured model outputs (AI_AND_EVIDENCE §5.3) and their provider-side JSON schema.

The schema sent to the provider is deliberately small (types, required fields, no extra
properties), because strict structured-output modes do not support every JSON Schema
keyword. Length and count limits are enforced afterwards by these Pydantic models; an
answer that breaks them is an invalid output, never a success.
"""

from __future__ import annotations

from typing import Any

from pydantic import BaseModel, ConfigDict, Field, field_validator

MAX_ANSWER_CHARS = 4000
MAX_EVIDENCE_IDS = 25
MAX_NOTES = 10
MAX_NOTE_CHARS = 300


class ChatAnswer(BaseModel):
    """The model's answer to a repository question (chat, WP-18)."""

    model_config = ConfigDict(extra="forbid", strict=True)

    answer: str = Field(min_length=1, max_length=MAX_ANSWER_CHARS)
    evidence_ids: list[str] = Field(max_length=MAX_EVIDENCE_IDS)
    uncertainty_notes: list[str] = Field(max_length=MAX_NOTES)
    insufficient_evidence: bool

    @field_validator("answer")
    @classmethod
    def _not_blank(cls, value: str) -> str:
        if not value.strip():
            raise ValueError("answer must not be blank")
        return value

    @field_validator("evidence_ids")
    @classmethod
    def _unique(cls, value: list[str]) -> list[str]:
        if len(set(value)) != len(value):
            raise ValueError("evidence_ids must be unique")
        return value

    @field_validator("uncertainty_notes")
    @classmethod
    def _short_notes(cls, value: list[str]) -> list[str]:
        if any(len(note) > MAX_NOTE_CHARS for note in value):
            raise ValueError("uncertainty notes must be short")
        return value


MAX_SUMMARY_CHARS = 1200
MAX_HIGHLIGHTS = 12  # the prompt asks for at most 10; a little headroom
MAX_HIGHLIGHT_CHARS = 500
MAX_COMMENTARY_CHARS = 1200


class ReportNarrativeAnswer(BaseModel):
    """The model's narrative of a report period (``report-v1``, WP-21).

    ``highlights`` cite their evidence inline as ``[pr:12]``; the backend checks every
    citation against the evidence that was sent and builds the sources itself.
    """

    model_config = ConfigDict(extra="forbid", strict=True)

    summary: str = Field(min_length=1, max_length=MAX_SUMMARY_CHARS)
    highlights: list[str] = Field(max_length=MAX_HIGHLIGHTS)
    signals_commentary: str = Field(max_length=MAX_COMMENTARY_CHARS)
    uncertainty_notes: list[str] = Field(max_length=MAX_NOTES)
    evidence_ids: list[str] = Field(max_length=MAX_EVIDENCE_IDS)
    insufficient_evidence: bool

    @field_validator("summary")
    @classmethod
    def _summary_not_blank(cls, value: str) -> str:
        if not value.strip():
            raise ValueError("summary must not be blank")
        return value

    @field_validator("highlights")
    @classmethod
    def _short_highlights(cls, value: list[str]) -> list[str]:
        if any(len(item) > MAX_HIGHLIGHT_CHARS or not item.strip() for item in value):
            raise ValueError("highlights must be short and not blank")
        return value

    @field_validator("evidence_ids")
    @classmethod
    def _unique_ids(cls, value: list[str]) -> list[str]:
        if len(set(value)) != len(value):
            raise ValueError("evidence_ids must be unique")
        return value

    @field_validator("uncertainty_notes")
    @classmethod
    def _short_report_notes(cls, value: list[str]) -> list[str]:
        if any(len(note) > MAX_NOTE_CHARS for note in value):
            raise ValueError("uncertainty notes must be short")
        return value


_DROPPED_KEYWORDS = frozenset(
    {"title", "description", "default", "minLength", "maxLength", "minItems", "maxItems",
     "uniqueItems", "pattern", "format", "minimum", "maximum"}
)  # fmt: skip


def _strict(node: Any) -> Any:
    if isinstance(node, dict):
        cleaned = {k: _strict(v) for k, v in node.items() if k not in _DROPPED_KEYWORDS}
        if cleaned.get("type") == "object":
            cleaned["additionalProperties"] = False
            cleaned["required"] = sorted(cleaned.get("properties", {}))
        return cleaned
    if isinstance(node, list):
        return [_strict(item) for item in node]
    return node


def strict_json_schema(model: type[BaseModel]) -> dict[str, Any]:
    """Provider schema: every property required, no additional properties, no limits."""
    schema = model.model_json_schema()
    if "$defs" in schema:
        raise ValueError("nested model definitions are not supported in provider schemas")
    result: dict[str, Any] = _strict(schema)
    return result

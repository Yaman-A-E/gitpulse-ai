"""Timeline events and their relations (WP-15; FR-033, FR-034, API_CONTRACT §5.2).

Only moments GitHub actually recorded become events: a commit's ``committed_at`` and the
opening, merge or closing of a pull request or issue. ``updated_at`` is not an event (it
is no audit log). A merged pull request is ``merged``, not additionally ``closed``.

Relations keep their evidence grade: ``verified`` for GitHub's own records and
``reference_only`` for a mention in text, which never means "fixed" or "closed".
Standard library only.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from enum import StrEnum

from app.domain.enums import IssuePrSourceKind, LinkConfidence
from app.domain.evidence import EvidenceId

MAX_TITLE_CHARS = 300
MAX_SUMMARY_CHARS = 280

_HTML_COMMENT = re.compile(r"<!--.*?(?:-->|\Z)", re.DOTALL)
_SPACES = re.compile(r"\s+")


class EventKind(StrEnum):
    COMMITTED = "committed"
    OPENED = "opened"
    MERGED = "merged"
    CLOSED = "closed"


class RelationType(StrEnum):
    PR_CONTAINS_COMMIT = "pr_contains_commit"
    ISSUE_PR_REFERENCE = "issue_pr_reference"
    ISSUE_PR_VERIFIED_REFERENCE = "issue_pr_verified_reference"


ISSUE_PR_RELATION: dict[IssuePrSourceKind, RelationType] = {
    IssuePrSourceKind.VERIFIED_REFERENCE: RelationType.ISSUE_PR_VERIFIED_REFERENCE,
    IssuePrSourceKind.EXPLICIT_TEXT_REFERENCE: RelationType.ISSUE_PR_REFERENCE,
}


@dataclass(frozen=True)
class Relation:
    target: EvidenceId
    relation_type: RelationType
    confidence: LinkConfidence


def event_id(evidence_id: EvidenceId, kind: EventKind) -> str:
    """Deterministic inside one repository, e.g. ``pr:12:merged``."""
    return f"{evidence_id}:{kind.value}"


def _cut(text: str, limit: int) -> str:
    return text if len(text) <= limit else text[: limit - 1].rstrip() + "…"


def one_line(text: str, limit: int = MAX_TITLE_CHARS) -> str:
    return _cut(_SPACES.sub(" ", text).strip(), limit)


def excerpt(text: str | None, limit: int = MAX_SUMMARY_CHARS) -> str | None:
    """Short plain-text summary of a body without HTML comments; ``None`` when empty."""
    if not text:
        return None
    return one_line(_HTML_COMMENT.sub(" ", text), limit) or None


def plain_text(text: str | None) -> str:
    """The whole body as one line of plain text (HTML comments removed), uncut."""
    if not text:
        return ""
    return _SPACES.sub(" ", _HTML_COMMENT.sub(" ", text)).strip()


def split_commit_message(message: str) -> tuple[str, str | None]:
    """``(subject line, excerpt of the rest)``; the subject may be empty."""
    subject, _, rest = message.strip().partition("\n")
    return one_line(subject), excerpt(rest)


def ordered_relations(relations: set[Relation]) -> list[Relation]:
    """Verified relations first, then a stable order by type and target."""

    def key(relation: Relation) -> tuple[bool, str, str, int, str]:
        target = relation.target
        return (
            relation.confidence is not LinkConfidence.VERIFIED,
            relation.relation_type.value,
            target.type.value,
            target.number or 0,
            target.key,
        )

    return sorted(relations, key=key)

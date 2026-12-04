"""Evidence identity and the canonical evidence item (AI_AND_EVIDENCE.md §2.1, §3.3, §3.4).

* Evidence ids have exactly three shapes: ``commit:<sha>``, ``pr:<positive-integer>`` and
  ``issue:<positive-integer>``. Anything else is rejected — looking like an id is not
  enough (no whitespace, upper case, signs, leading zeros, URLs or extra parts).
* An evidence id alone is not global: ``pr:12`` of one repository is never ``pr:12`` of
  another. :class:`ScopedEvidenceId` pairs it with the local ``repository_id``.
* :class:`EvidenceItem` is the value object selected evidence is carried in. Selection,
  ranking, budgets and the per-request allowlist belong to the evidence service.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from datetime import datetime

from app.domain.entities import (
    MAX_ITEM_NUMBER,
    DomainError,
    require_aware,
    require_positive,
    require_sha,
)
from app.domain.enums import EvidenceType, RelationConfidence

_PREFIX: dict[EvidenceType, str] = {
    EvidenceType.COMMIT: "commit",
    EvidenceType.PULL_REQUEST: "pr",
    EvidenceType.ISSUE: "issue",
}
_BY_PREFIX: dict[str, EvidenceType] = {prefix: kind for kind, prefix in _PREFIX.items()}
_ID_RE = re.compile(r"^(commit|pr|issue):([0-9a-f]{40,64}|[1-9][0-9]{0,9})$")


class InvalidEvidenceId(DomainError):
    """The text is not a canonical GitPulse evidence id."""


@dataclass(frozen=True, order=True)
class EvidenceId:
    type: EvidenceType
    key: str  # lowercase SHA for commits; decimal number for PRs and issues

    def __post_init__(self) -> None:
        if self.type is EvidenceType.COMMIT:
            try:
                require_sha(self.key)
            except DomainError:
                raise InvalidEvidenceId("commit evidence needs a full Git hash") from None
        elif not (self.key.isascii() and self.key.isdigit() and not self.key.startswith("0")):
            raise InvalidEvidenceId("PR/issue evidence needs a positive number")
        elif int(self.key) > MAX_ITEM_NUMBER:
            raise InvalidEvidenceId("PR/issue number is out of range")

    @classmethod
    def for_commit(cls, sha: str) -> EvidenceId:
        return cls(EvidenceType.COMMIT, sha)

    @classmethod
    def for_pull_request(cls, number: int) -> EvidenceId:
        require_positive(number, "number", MAX_ITEM_NUMBER)
        return cls(EvidenceType.PULL_REQUEST, str(number))

    @classmethod
    def for_issue(cls, number: int) -> EvidenceId:
        require_positive(number, "number", MAX_ITEM_NUMBER)
        return cls(EvidenceType.ISSUE, str(number))

    @classmethod
    def parse(cls, text: str) -> EvidenceId:
        """Parse a canonical id exactly; never normalises or guesses."""
        match = _ID_RE.fullmatch(text) if isinstance(text, str) else None
        if match is None:
            raise InvalidEvidenceId("not a canonical evidence id")
        kind = _BY_PREFIX[match.group(1)]
        key = match.group(2)
        if kind is EvidenceType.COMMIT and key.isdigit() and len(key) < 40:
            raise InvalidEvidenceId("commit evidence needs a full Git hash")
        if kind is not EvidenceType.COMMIT and not key.isdigit():
            raise InvalidEvidenceId("PR/issue evidence needs a positive number")
        return cls(kind, key)

    @property
    def number(self) -> int | None:
        """PR/issue number, or ``None`` for commits."""
        return None if self.type is EvidenceType.COMMIT else int(self.key)

    def __str__(self) -> str:
        return f"{_PREFIX[self.type]}:{self.key}"


@dataclass(frozen=True, order=True)
class ScopedEvidenceId:
    """Repository-scoped identity used for storage and lookup."""

    repository_id: int
    evidence_id: EvidenceId

    def __post_init__(self) -> None:
        require_positive(self.repository_id, "repository_id")


@dataclass(frozen=True)
class EvidenceItem:
    """One selected, size-limited piece of evidence (AI_AND_EVIDENCE §3.3).

    ``html_url`` must already be validated by the GitHub adapter; ``relevance`` is the
    versioned ranking score in [0, 1], not a probability of truth.
    """

    evidence_id: EvidenceId
    repository_id: int
    event_at: datetime
    title: str
    excerpt: str
    html_url: str
    source_kind: str
    relation_confidence: RelationConfidence = RelationConfidence.NOT_APPLICABLE
    relevance: float = 0.0
    truncated: bool = False

    def __post_init__(self) -> None:
        require_positive(self.repository_id, "repository_id")
        require_aware(self.event_at, "event_at")
        if not self.source_kind.strip():
            raise DomainError("source_kind must not be blank")
        if not 0.0 <= self.relevance <= 1.0:
            raise DomainError("relevance must be within [0, 1]")

    @property
    def type(self) -> EvidenceType:
        return self.evidence_id.type

    @property
    def scoped_id(self) -> ScopedEvidenceId:
        return ScopedEvidenceId(self.repository_id, self.evidence_id)

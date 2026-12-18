"""Checks on a report narrative before it is stored (WP-21; AI_AND_EVIDENCE §7.1, §9.1).

The model writes the narrative of a report and cites evidence inline as ``[pr:12]``.
Nothing it writes is trusted; every sentence passes these mechanical checks:

* **Citations** - a bracketed id that was not sent with this request (or is not a
  canonical id) means a made-up source: the sentence is dropped.
* **Merge claims** - a sentence that says a cited pull request was merged is dropped
  unless that pull request was merged inside the period. Saying that it was *not* merged
  is allowed for pull requests closed without a merge.
* **Relation claims** - a sentence that ties two cited records together with words like
  "closes", "fixes", "linked" is dropped unless that relation is stored (PR-commit
  membership or an issue-PR reference). Similar words or dates are never a relation.
* **Numbers, hashes, references and URLs** - the chat rules of
  :func:`app.domain.answer_gate.gate_answer`: numbers and hashes must occur in the data
  sent to the model (the precomputed analytics included), ``#12``-style references must
  name sent records, and URLs are removed.

The narrative is then composed by the backend from fixed section titles; it is plain
text and is escaped again wherever it is rendered. Standard library only.
"""

from __future__ import annotations

import re
from collections.abc import Collection, Iterable, Mapping
from dataclasses import dataclass, field

from app.domain.answer_gate import gate_answer

_SENTENCE = re.compile(r"(?<=[.!?…])\s+|\n+")
_BRACKETED = re.compile(r"\[\s*(commit|pr|issue)\s*:\s*([^\]]*)\]", re.IGNORECASE)
_CANONICAL = re.compile(r"(commit:[0-9a-f]{40,64}|pr:[1-9][0-9]{0,9}|issue:[1-9][0-9]{0,9})")
_MERGE = re.compile(r"merge|birleş|birlesti", re.IGNORECASE)
_NOT_MERGED = re.compile(
    r"merge\s+edil(?:me|mi)|birleştiril(?:me|mi)|not\s+merged|without\s+(?:being\s+)?merg|"
    r"unmerged|merge\s+olma",
    re.IGNORECASE,
)
_RELATION = re.compile(
    r"kapat|çöz|düzelt|bağl|ilişki|fix|close|resolv|link|relat|address",
    re.IGNORECASE,
)
_CONTROL = re.compile(r"[\x00-\x08\x0b\x0c\x0e-\x1f\x7f]")

SECTION_SUMMARY = "Özet"
SECTION_HIGHLIGHTS = "Önemli değişiklikler"
SECTION_SIGNALS = "Gözlenen sinyaller"
SECTION_UNCERTAINTY = "Belirsizlikler"
SECTION_TITLES = (SECTION_SUMMARY, SECTION_HIGHLIGHTS, SECTION_SIGNALS, SECTION_UNCERTAINTY)


@dataclass(frozen=True)
class ReportFacts:
    """What the narrative may refer to: exactly the data sent to the model."""

    allowed_ids: frozenset[str]
    merged_prs: frozenset[str]
    unmerged_closed_prs: frozenset[str]
    relations: frozenset[frozenset[str]]
    numbers: frozenset[str]
    hashes: frozenset[str]
    references: frozenset[int]


@dataclass
class GateTally:
    unknown_citations: int = 0
    merge_claims: int = 0
    relation_claims: int = 0
    unsupported: int = 0
    urls: int = 0
    cited: list[str] = field(default_factory=list)

    @property
    def removed(self) -> int:
        return self.unknown_citations + self.merge_claims + self.relation_claims + self.unsupported


def clean(text: str) -> str:
    """Control characters removed, runs of spaces collapsed (newlines kept)."""
    text = _CONTROL.sub("", text).replace("\r\n", "\n").replace("\r", "\n")
    return "\n".join(re.sub(r"[ \t]{2,}", " ", line).strip() for line in text.split("\n"))


def _citations(sentence: str) -> tuple[list[str], bool]:
    """Canonical citations of a sentence and whether any bracketed id was malformed."""
    found: list[str] = []
    malformed = False
    for kind, key in _BRACKETED.findall(sentence):
        candidate = f"{kind.lower()}:{key.strip().lower()}"
        if _CANONICAL.fullmatch(candidate):
            found.append(candidate)
        else:
            malformed = True
    return found, malformed


def citations_in(text: str) -> list[str]:
    """Canonical ``[type:key]`` citations in ``text`` (malformed ones are ignored)."""
    return _citations(text)[0]


def _claims_merge(sentence: str, cited: list[str], facts: ReportFacts) -> bool:
    if not _MERGE.search(sentence):
        return False
    prs = [c for c in cited if c.startswith("pr:")]
    if _NOT_MERGED.search(sentence):
        return any(pr not in facts.unmerged_closed_prs for pr in prs)
    return any(pr not in facts.merged_prs for pr in prs)


def _claims_relation(cited: list[str], sentence: str, facts: ReportFacts) -> bool:
    if len(set(cited)) < 2 or not _RELATION.search(sentence):
        return False
    distinct = list(dict.fromkeys(cited))
    for i, first in enumerate(distinct):
        for second in distinct[i + 1 :]:
            kinds = {first.split(":", 1)[0], second.split(":", 1)[0]}
            if kinds in ({"issue", "pr"}, {"pr", "commit"}) and (
                frozenset((first, second)) not in facts.relations
            ):
                return True
    return False


def gate_report_text(text: str, facts: ReportFacts, tally: GateTally) -> str:
    """Sentences of ``text`` that pass every check, joined with single spaces."""
    kept: list[str] = []
    for sentence in _SENTENCE.split(clean(text)):
        if not sentence.strip():
            continue
        cited, malformed = _citations(sentence)
        if malformed or any(c not in facts.allowed_ids for c in cited):
            tally.unknown_citations += 1
            continue
        if _claims_merge(sentence, cited, facts):
            tally.merge_claims += 1
            continue
        if _claims_relation(cited, sentence, facts):
            tally.relation_claims += 1
            continue
        gated = gate_answer(sentence, facts.numbers, facts.hashes, references=facts.references)
        tally.urls += gated.removed_urls
        if gated.removed_sentences or not gated.text:
            tally.unsupported += 1
            continue
        kept.append(gated.text)
        for citation in cited:
            if citation not in tally.cited:
                tally.cited.append(citation)
    return " ".join(kept).strip()


def facts_for(
    *,
    allowed_ids: Iterable[str],
    events: Mapping[str, str],
    relations: Iterable[tuple[str, str]],
    numbers: frozenset[str],
    hashes: frozenset[str],
) -> ReportFacts:
    allowed = frozenset(allowed_ids)
    references = frozenset(
        int(i.split(":", 1)[1]) for i in allowed if i.startswith(("pr:", "issue:"))
    )
    return ReportFacts(
        allowed_ids=allowed,
        merged_prs=frozenset(i for i, e in events.items() if e == "merged"),
        unmerged_closed_prs=frozenset(i for i, e in events.items() if e == "closed_unmerged"),
        relations=frozenset(frozenset(pair) for pair in relations),
        numbers=numbers,
        hashes=hashes,
        references=references,
    )


def compose_narrative(
    summary: str, highlights: Collection[str], signals: str, uncertainty: Collection[str]
) -> str:
    """Plain text with fixed section titles; empty sections are left out."""
    parts = [f"{SECTION_SUMMARY}\n{summary}"]
    if highlights:
        parts.append(SECTION_HIGHLIGHTS + "\n" + "\n".join(f"- {h}" for h in highlights))
    if signals:
        parts.append(f"{SECTION_SIGNALS}\n{signals}")
    if uncertainty:
        parts.append(SECTION_UNCERTAINTY + "\n" + "\n".join(f"- {n}" for n in uncertainty))
    return "\n\n".join(parts)

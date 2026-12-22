"""Deterministic evidence retrieval rules, version ``retrieval-v1`` (WP-16; AI_AND_EVIDENCE §3).

The question is never executed or turned into SQL. It only yields

* explicit references - ``#12``, ``PR 12``, ``issue 7`` (numbers of the selected
  repository) and commit hashes of at least 7 hexadecimal characters;
* up to :data:`MAX_TERMS` keywords - words of at least 3 letters that are not stop words,
  long words shortened by :func:`stem` so that Turkish suffixes do not hide a match.

Stop words are compared without Turkish diacritics (``nasil`` = ``nasıl``), so a question
typed on a keyboard without Turkish letters is read the same way. General questions about
the state of the repository ("reponun durumu nasıl", "give me an overview") carry no
search word and therefore use the recent-events mode instead of an empty package; a
suffix written after an apostrophe (``repository'nin``) is dropped, not used as a keyword.

Candidates are ranked by a fixed, positive weighting (exact reference > title > text >
recency), then by time and id, so the same data and question always give the same
package. ``relevance`` is this ranking score in [0, 1], not a probability of truth.
Standard library only.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from datetime import datetime

RETRIEVAL_VERSION = "retrieval-v1"
MAX_TERMS = 8
MIN_TERM_CHARS = 3
MAX_QUESTION_CHARS = 2000
MIN_QUESTION_CHARS = 3

# retrieval-v1 weights; they add up to 1.0
W_REFERENCE, W_TITLE, W_TEXT, W_RECENCY = 0.5, 0.3, 0.15, 0.05

_NUMBER_REF = re.compile(r"(?:#|\b(?:pr|pull\s+request|issue)\s*#?\s*)(\d{1,10})\b", re.IGNORECASE)
_SHA = re.compile(r"\b[0-9a-f]{7,40}\b")
_WORD = re.compile(r"[^\W_]+", re.UNICODE)

STOP_WORDS = frozenset(
    {
        "acaba",
        "ait",
        "ama",
        "ancak",
        "aynı",
        "az",
        "bana",
        "bazı",
        "belli",
        "ben",
        "beni",
        "bir",
        "biraz",
        "birkaç",
        "bize",
        "bu",
        "bunlar",
        "bunu",
        "buna",
        "burada",
        "daha",
        "dahil",
        "defa",
        "diye",
        "değil",
        "değişiklik",
        "değişiklikler",
        "değişti",
        "dönem",
        "dönemde",
        "en",
        "gibi",
        "gün",
        "günde",
        "hangi",
        "hangisi",
        "hem",
        "hep",
        "her",
        "hiç",
        "için",
        "ile",
        "ilgili",
        "ise",
        "kadar",
        "kim",
        "kimin",
        "mı",
        "mi",
        "mu",
        "mü",
        "nasıl",
        "ne",
        "neden",
        "nedir",
        "neler",
        "nerede",
        "niye",
        "olan",
        "olarak",
        "oldu",
        "olduğu",
        "olmuş",
        "proje",
        "projede",
        "repo",
        "repository",
        "sadece",
        "son",
        "sonra",
        "şey",
        "şu",
        "şunlar",
        "tüm",
        "var",
        "veya",
        "ve",
        "yani",
        "yapıldı",
        "yapılan",
        "yeni",
        "yok",
        "çok",
        "ay",
        "ayda",
        "hafta",
        "haftada",
        "yıl",
        "geçen",
        "bugün",
        "dün",
        "about",
        "after",
        "all",
        "also",
        "and",
        "any",
        "are",
        "been",
        "before",
        "but",
        "can",
        "changed",
        "changes",
        "change",
        "did",
        "does",
        "for",
        "from",
        "had",
        "has",
        "have",
        "how",
        "into",
        "last",
        "more",
        "not",
        "now",
        "of",
        "off",
        "on",
        "one",
        "only",
        "or",
        "other",
        "over",
        "since",
        "some",
        "than",
        "that",
        "the",
        "their",
        "them",
        "then",
        "there",
        "these",
        "this",
        "those",
        "was",
        "were",
        "what",
        "when",
        "where",
        "which",
        "who",
        "why",
        "will",
        "with",
        "week",
        "month",
        "year",
        # general questions about the repository as a whole: no topic to search for
        "durum",
        "durumu",
        "durumda",
        "durumunu",
        "genel",
        "genelde",
        "özet",
        "özeti",
        "özetini",
        "özetle",
        "özetler",
        "gidiyor",
        "gidişat",
        "gidişatı",
        "reponun",
        "repoda",
        "repodaki",
        "repodan",
        "repoya",
        "repoyu",
        "reposu",
        "projenin",
        "projedeki",
        "projeden",
        "projeye",
        "projeyi",
        "çalışıyor",
        "çalışır",
        "anlat",
        "anlatır",
        "anlatırmısın",
        "misin",
        "mısın",
        "musun",
        "müsün",
        "bilgi",
        "bilgiler",
        "ver",
        "verir",
        "verebilir",
        "hakkında",
        "şimdi",
        "şuan",
        "güncel",
        "mevcut",
        "lütfen",
        "status",
        "state",
        "overview",
        "summary",
        "summarize",
        "going",
        "project",
        "current",
        "recent",
        "latest",
        "doing",
        "tell",
        "give",
        "show",
        "please",
        "explain",
        "describe",
        "you",
        "your",
        # the kind of change or record asked about: as a search word these only match
        # titles such as "Merge pull request #12", not the records themselves
        "merge",
        "merged",
        "merges",
        "edildi",
        "edilen",
        "edilmiş",
        "birleşti",
        "birleştirildi",
        "birleştirilen",
        "birleştirilmiş",
        "açıldı",
        "açılan",
        "kapandı",
        "kapanan",
        "kapatıldı",
        "kapatılan",
        "opened",
        "closed",
        "pull",
        "request",
        "requests",
        "prs",
        "issue",
        "issues",
        "issuelar",
        "commit",
        "commits",
        "commitler",
        "kayıt",
        "kayıtlar",
        "iki",
        "üç",
        "dört",
        "beş",
        "kaç",
        "liste",
        "listele",
        "listeler",
    }
)

# A suffix written after an apostrophe ("repository'nin", "PR'daki") is not a word of its own.
# Both the ASCII apostrophe and the typographic one (U+2019) that phones often insert.
_APOSTROPHE_SUFFIX = re.compile(r"(?<=[^\W_])['\u2019][^\W\d_]+")

_PLAIN = str.maketrans("ıişğüöçâîû", "iisguocaiu")


def _plain(word: str) -> str:
    """A folded word without Turkish diacritics, only for the stop word check."""
    return word.translate(_PLAIN)


_PLAIN_STOP_WORDS = frozenset(_plain(w) for w in STOP_WORDS)


@dataclass(frozen=True)
class QueryPlan:
    terms: tuple[str, ...]
    numbers: frozenset[int]
    sha_prefixes: tuple[str, ...]

    @property
    def has_criteria(self) -> bool:
        return bool(self.terms or self.numbers or self.sha_prefixes)


def fold(text: str) -> str:
    """Lower case for matching; the Turkish dotted capital I becomes ``i``."""
    return text.replace("İ", "i").lower()


def stem(word: str) -> str:
    """Drop likely suffixes of long words so that ``modülünde`` still finds ``modül``.

    A fixed rule, not a dictionary: words of 7+ letters lose their last 4 letters but keep
    at least 5 (``authentication`` -> ``authentica``, ``değişiklikleri`` -> ``değişiklik``).
    """
    if len(word) < 7:
        return word
    return word[: max(5, len(word) - 4)]


def plan_query(question: str) -> QueryPlan:
    text = question.strip()
    numbers = frozenset(int(n) for n in _NUMBER_REF.findall(text) if 0 < int(n) <= 2_147_483_647)
    lowered = fold(text)
    shas = tuple(
        dict.fromkeys(
            token for token in _SHA.findall(lowered)
            if any(c.isdigit() for c in token) and any(c.isalpha() for c in token)
        )
    )  # fmt: skip
    accepted = set(shas)
    without_refs = _SHA.sub(
        lambda m: " " if m.group(0) in accepted else m.group(0), _NUMBER_REF.sub(" ", lowered)
    )
    terms: list[str] = []
    for word in _WORD.findall(_APOSTROPHE_SUFFIX.sub("", without_refs)):
        if len(word) < MIN_TERM_CHARS or word.isdigit() or _plain(word) in _PLAIN_STOP_WORDS:
            continue
        term = stem(word)
        if term in terms:
            continue
        terms.append(term)
        if len(terms) == MAX_TERMS:
            break
    return QueryPlan(tuple(terms), numbers, shas)


@dataclass(frozen=True)
class Candidate:
    """One stored object that passed the repository/type/period filter."""

    key: str  # canonical evidence id, e.g. ``pr:12``
    number: int | None
    sha: str | None
    title: str
    text: str
    event_at: datetime


def relevance(candidate: Candidate, plan: QueryPlan, start: datetime, end: datetime) -> float:
    reference = (candidate.number is not None and candidate.number in plan.numbers) or (
        candidate.sha is not None and any(candidate.sha.startswith(p) for p in plan.sha_prefixes)
    )
    title, text = fold(candidate.title), fold(candidate.text)
    terms = plan.terms
    in_title = sum(term in title for term in terms) / len(terms) if terms else 0.0
    in_text = sum(term in text for term in terms) / len(terms) if terms else 0.0
    span = (end - start).total_seconds()
    recency = (candidate.event_at - start).total_seconds() / span if span > 0 else 0.0
    score = (
        W_REFERENCE * reference
        + W_TITLE * in_title
        + W_TEXT * in_text
        + W_RECENCY * min(max(recency, 0.0), 1.0)
    )
    return round(min(max(score, 0.0), 1.0), 4)


def is_match(candidate: Candidate, plan: QueryPlan) -> bool:
    """Without any criterion everything in scope matches (recent-events mode)."""
    if not plan.has_criteria:
        return True
    if candidate.number is not None and candidate.number in plan.numbers:
        return True
    if candidate.sha is not None and any(candidate.sha.startswith(p) for p in plan.sha_prefixes):
        return True
    haystack = fold(candidate.title) + "\n" + fold(candidate.text)
    return any(term in haystack for term in plan.terms)

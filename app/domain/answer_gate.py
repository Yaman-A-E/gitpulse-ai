"""Deterministic checks on a model answer before anyone sees it (AI_AND_EVIDENCE §7.1).

The model is not trusted to follow its instructions, so its text is filtered:

* **URLs** (step 7) - removed from the answer text; trusted links exist only in the
  backend-built ``sources`` list.
* **Numbers and hashes** (steps 4-5) - a sentence that contains a number or a Git hash
  which does not appear in the data the model was given is not published (the model
  must not compute metrics or invent SHAs).
* **References** (step 3) - ``#12``, ``PR 12`` or ``issue 12`` must name a pull request or
  issue that was actually given as evidence. A number that merely occurs in some text
  (for example in an injected instruction) is not enough.

These are narrow, mechanical checks: they do not prove that every sentence is true, and
the UI keeps showing the sources and uncertainty notes. Standard library only.
"""

from __future__ import annotations

import re
from collections.abc import Iterable
from dataclasses import dataclass

_URL = re.compile(r"(?:https?://|www\.)[^\s<>()\[\]{}\"']+", re.IGNORECASE)
_NUMBER = re.compile(r"(?<![\w.])\d+(?:[.,]\d+)?(?![\w])")
_HASH = re.compile(r"\b[0-9a-f]{7,40}\b", re.IGNORECASE)
_REFERENCE = re.compile(r"(?:#|\b(?:pr|pull\s+request|issue)\s*#?\s*)(\d{1,10})\b", re.IGNORECASE)
# A list marker ("1. ", "12. ") stays with its item, so a filtered item does not leave a
# bare number behind.
_SENTENCE = re.compile(r"(?<=[.!?…])(?<!(?<![\w.])\d\.)(?<!(?<![\w.])\d\d\.)\s+|\n+")


@dataclass(frozen=True)
class GateResult:
    text: str
    removed_urls: int
    removed_sentences: int


def allowed_tokens(texts: Iterable[str]) -> tuple[frozenset[str], frozenset[str]]:
    """Numbers and hex hashes that appear anywhere in the data given to the model."""
    numbers: set[str] = set()
    hashes: set[str] = set()
    for text in texts:
        numbers.update(_normalise(n) for n in _NUMBER.findall(text))
        numbers.update(re.findall(r"\d+", text))  # parts of dates, ids and versions
        hashes.update(h.lower() for h in _HASH.findall(text) if any(c.isalpha() for c in h))
    return frozenset(numbers), frozenset(hashes)


def _normalise(number: str) -> str:
    return number.replace(",", ".")


def _hash_known(token: str, hashes: frozenset[str]) -> bool:
    token = token.lower()
    return any(h.startswith(token) or token.startswith(h) for h in hashes)


def gate_answer(
    answer: str,
    numbers: frozenset[str],
    hashes: frozenset[str],
    extra_numbers: Iterable[int] = (),
    references: frozenset[int] | None = None,
) -> GateResult:
    """Filter ``answer``. With ``references`` given, ``#N``-style mentions must be in it."""
    allowed = numbers | {str(n) for n in extra_numbers}
    without_urls, removed_urls = _URL.subn("", answer)
    kept: list[str] = []
    removed = 0
    for sentence in _SENTENCE.split(without_urls):
        if not sentence.strip():
            continue
        bad_number = any(_normalise(n) not in allowed for n in _NUMBER.findall(sentence))
        bad_hash = any(
            any(c.isalpha() for c in h)
            and any(c.isdigit() for c in h)
            and not _hash_known(h, hashes)
            for h in _HASH.findall(sentence)
        )
        bad_reference = references is not None and any(
            int(n) not in references for n in _REFERENCE.findall(sentence)
        )
        if bad_number or bad_hash or bad_reference:
            removed += 1
            continue
        kept.append(sentence.strip())
    text = re.sub(r"[ \t]{2,}", " ", " ".join(kept)).strip()
    return GateResult(text=text, removed_urls=removed_urls, removed_sentences=removed)

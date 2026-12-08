"""Explicit issue/PR references in GitHub text (WP-11; FR-019, FR-034).

Only references that point unambiguously at an item of **the same repository** are
returned: ``#12``, ``GH-12``, ``owner/repo#12`` and ``https://github.com/owner/repo/
issues/12`` (or ``/pull/12``). References to other repositories, numbers inside code
(fenced blocks, inline code) and HTML comments (pull request templates often contain
``#123`` examples there) are ignored.

A reference is only *text*: it says that the author mentioned the item, not that one
closed or fixed the other. Callers keep it as ``explicit_text_reference`` /
``reference_only``; dates or similar words are never turned into a link. Standard
library only.
"""

from __future__ import annotations

import re

from app.domain.entities import MAX_ITEM_NUMBER

MAX_TEXT_CHARS = 65_536  # longer bodies are cut before scanning

_HTML_COMMENT = re.compile(r"<!--.*?(?:-->|\Z)", re.DOTALL)
_FENCED_CODE = re.compile(r"(?ms)^[ \t]*(```|~~~).*?(?:^[ \t]*\1[^\n]*$|\Z)")
_INLINE_CODE = re.compile(r"(`+)[^`]*?\1")
_URL = re.compile(
    r"https?://(?:www\.)?github\.com/([A-Za-z0-9-]+)/([A-Za-z0-9._-]+)/(?:issues|pull)/(\d+)\b",
    re.IGNORECASE,
)
_QUALIFIED = re.compile(r"(?<![\w./-])([A-Za-z0-9-]+)/([A-Za-z0-9._-]+)#(\d+)\b")
_SHORT = re.compile(r"(?<![\w&/#])(?:#|GH-)(\d+)\b", re.IGNORECASE)


def _visible_text(text: str) -> str:
    text = text[:MAX_TEXT_CHARS]
    text = _HTML_COMMENT.sub(" ", text)
    text = _FENCED_CODE.sub(" ", text)
    return _INLINE_CODE.sub(" ", text)


def _number(raw: str) -> int | None:
    if len(raw) > 10:
        return None
    value = int(raw)
    return value if 0 < value <= MAX_ITEM_NUMBER else None


def referenced_numbers(text: str | None, full_name: str) -> frozenset[int]:
    """Issue/PR numbers of repository ``full_name`` that ``text`` explicitly mentions."""
    if not text:
        return frozenset()
    owner, _, name = full_name.lower().partition("/")
    visible = _visible_text(text)
    found: set[int] = set()

    def keep(raw_owner: str, raw_name: str, raw_number: str) -> None:
        if raw_owner.lower() != owner:
            return
        repo_name = raw_name.lower()
        if repo_name.endswith(".git"):
            repo_name = repo_name[:-4]
        if repo_name != name:
            return
        number = _number(raw_number)
        if number is not None:
            found.add(number)

    for match in _URL.finditer(visible):
        keep(*match.groups())
    without_urls = _URL.sub(" ", visible)
    for match in _QUALIFIED.finditer(without_urls):
        keep(*match.groups())
    short_only = _QUALIFIED.sub(" ", without_urls)
    for match in _SHORT.finditer(short_only):
        number = _number(match.group(1))
        if number is not None:
            found.add(number)
    return frozenset(found)

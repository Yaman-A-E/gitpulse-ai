"""Data access for ``pr_commit_links`` and ``issue_pr_links`` (WP-11).

Every statement is limited to one ``repository_id``; the composite foreign keys make a
link to another repository's pull request or issue impossible (UNIT-REL-04). Links are
replaced per source, so a link whose source disappeared is removed instead of kept as a
false claim (DATABASE_SCHEMA §3.6-§3.7):

* PR-commit links of one pull request, when GitHub returned that PR's complete list;
* GitHub's own issue-PR links (``verified_reference``) of one issue, after its timeline
  was read;
* text references (``explicit_text_reference``) of the whole repository, recomputed from
  the stored titles and bodies.

``pr_commit_links.commit_sha`` deliberately has no foreign key to ``commits``: a pull
request's commit need not be on the default branch (UNIT-REL-03, SYNC-11).
"""

from __future__ import annotations

from collections.abc import Collection, Iterable, Sequence
from dataclasses import dataclass
from datetime import datetime
from typing import Any

from sqlalchemy import and_, delete, or_, select, tuple_
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.orm import Session

from app.db.models import IssuePrLinkRow, IssueRow, PrCommitLinkRow, PullRequestRow
from app.domain.enums import ISSUE_PR_CONFIDENCE, IssuePrSourceKind, ItemState, PrCommitSourceKind


@dataclass(frozen=True)
class LinkChanges:
    inserted: int = 0
    deleted: int = 0

    def __add__(self, other: LinkChanges) -> LinkChanges:
        return LinkChanges(self.inserted + other.inserted, self.deleted + other.deleted)


@dataclass(frozen=True)
class TextItem:
    number: int
    title: str
    body: str | None


@dataclass(frozen=True)
class TextSources:
    pull_requests: tuple[TextItem, ...]
    issues: tuple[TextItem, ...]

    @property
    def pr_numbers(self) -> frozenset[int]:
        return frozenset(item.number for item in self.pull_requests)

    @property
    def issue_numbers(self) -> frozenset[int]:
        return frozenset(item.number for item in self.issues)


def _rowcount(result: Any) -> int:
    return int(result.rowcount or 0)


# ------------------------------------------------------------------ what to look up


def pull_requests_in_scope(
    session: Session, repository_id: int, window_from: datetime
) -> list[int]:
    """Open pull requests and those updated in the window, most recently updated first."""
    query = (
        select(PullRequestRow.number)
        .where(
            PullRequestRow.repository_id == repository_id,
            or_(
                PullRequestRow.state == ItemState.OPEN.value,
                PullRequestRow.updated_at >= window_from,
            ),
        )
        .order_by(PullRequestRow.updated_at.desc(), PullRequestRow.number.desc())
    )
    return list(session.execute(query).scalars())


def issues_in_scope(session: Session, repository_id: int, window_from: datetime) -> list[int]:
    """Open issues and those updated in the window, most recently updated first."""
    query = (
        select(IssueRow.number)
        .where(
            IssueRow.repository_id == repository_id,
            or_(IssueRow.state == ItemState.OPEN.value, IssueRow.updated_at >= window_from),
        )
        .order_by(IssueRow.updated_at.desc(), IssueRow.number.desc())
    )
    return list(session.execute(query).scalars())


def text_sources(session: Session, repository_id: int) -> TextSources:
    prs = session.execute(
        select(PullRequestRow.number, PullRequestRow.title, PullRequestRow.body).where(
            PullRequestRow.repository_id == repository_id
        )
    ).all()
    issues = session.execute(
        select(IssueRow.number, IssueRow.title, IssueRow.body).where(
            IssueRow.repository_id == repository_id
        )
    ).all()
    return TextSources(
        pull_requests=tuple(TextItem(n, t, b) for n, t, b in prs),
        issues=tuple(TextItem(n, t, b) for n, t, b in issues),
    )


def existing_numbers(session: Session, repository_id: int) -> tuple[frozenset[int], frozenset[int]]:
    """``(pull request numbers, issue numbers)`` stored for the repository."""
    prs = session.execute(
        select(PullRequestRow.number).where(PullRequestRow.repository_id == repository_id)
    ).scalars()
    issues = session.execute(
        select(IssueRow.number).where(IssueRow.repository_id == repository_id)
    ).scalars()
    return frozenset(prs), frozenset(issues)


# ------------------------------------------------------------------ PR-commit links


def replace_pr_commit_links(
    session: Session,
    repository_id: int,
    pr_number: int,
    shas: Sequence[str],
    *,
    complete: bool,
) -> LinkChanges:
    """Store GitHub's commit list of one pull request.

    With ``complete`` (GitHub returned the whole list) links that are no longer listed
    are removed; a truncated list only adds links.
    """
    source = PrCommitSourceKind.VERIFIED_API.value
    unique = list(dict.fromkeys(shas))
    deleted = 0
    if complete:
        statement = delete(PrCommitLinkRow).where(
            PrCommitLinkRow.repository_id == repository_id,
            PrCommitLinkRow.pr_number == pr_number,
            PrCommitLinkRow.source_kind == source,
        )
        if unique:
            statement = statement.where(PrCommitLinkRow.commit_sha.not_in(unique))
        deleted = _rowcount(session.execute(statement))
    inserted = 0
    if unique:
        insert = pg_insert(PrCommitLinkRow).values([
            {"repository_id": repository_id, "pr_number": pr_number, "commit_sha": sha,
             "source_kind": source}
            for sha in unique
        ])  # fmt: skip
        statement_insert: Any = insert.on_conflict_do_nothing(
            constraint="uq_pr_commit_links_repo_pr_sha_source"
        ).returning(PrCommitLinkRow.id)
        inserted = len(session.execute(statement_insert).scalars().all())
    return LinkChanges(inserted, deleted)


# ------------------------------------------------------------------ issue-PR links


def _insert_issue_links(
    session: Session,
    repository_id: int,
    pairs: Iterable[tuple[int, int]],
    source: IssuePrSourceKind,
) -> int:
    rows = [
        {"repository_id": repository_id, "issue_number": issue, "pr_number": pr,
         "source_kind": source.value, "confidence": ISSUE_PR_CONFIDENCE[source].value}
        for issue, pr in sorted(set(pairs))
    ]  # fmt: skip
    if not rows:
        return 0
    statement: Any = (
        pg_insert(IssuePrLinkRow)
        .values(rows)
        .on_conflict_do_nothing(constraint="uq_issue_pr_links_repo_issue_pr_source")
        .returning(IssuePrLinkRow.id)
    )
    return len(session.execute(statement).scalars().all())


def replace_text_links(
    session: Session, repository_id: int, pairs: Collection[tuple[int, int]]
) -> LinkChanges:
    """The repository's ``explicit_text_reference`` links become exactly ``pairs``."""
    source = IssuePrSourceKind.EXPLICIT_TEXT_REFERENCE
    statement = delete(IssuePrLinkRow).where(
        IssuePrLinkRow.repository_id == repository_id,
        IssuePrLinkRow.source_kind == source.value,
    )
    if pairs:
        statement = statement.where(
            tuple_(IssuePrLinkRow.issue_number, IssuePrLinkRow.pr_number).not_in(list(pairs))
        )
    deleted = _rowcount(session.execute(statement))
    return LinkChanges(_insert_issue_links(session, repository_id, pairs, source), deleted)


def replace_verified_links(
    session: Session, repository_id: int, issue_number: int, pr_numbers: Collection[int]
) -> LinkChanges:
    """One issue's ``verified_reference`` links become exactly ``pr_numbers``."""
    source = IssuePrSourceKind.VERIFIED_REFERENCE
    condition = and_(
        IssuePrLinkRow.repository_id == repository_id,
        IssuePrLinkRow.issue_number == issue_number,
        IssuePrLinkRow.source_kind == source.value,
    )
    statement = delete(IssuePrLinkRow).where(condition)
    if pr_numbers:
        statement = statement.where(IssuePrLinkRow.pr_number.not_in(list(pr_numbers)))
    deleted = _rowcount(session.execute(statement))
    inserted = _insert_issue_links(
        session, repository_id, ((issue_number, pr) for pr in pr_numbers), source
    )
    return LinkChanges(inserted, deleted)

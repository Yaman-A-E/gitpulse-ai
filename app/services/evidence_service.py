"""Evidence retrieval: a small, verified evidence package per question (WP-16).

AI_AND_EVIDENCE §3: instead of the whole database, a language model only ever sees the
records selected here, and may only cite them:

1. **Scope** - the repository must exist and have a usable sync (``404`` / ``409``); the
   period follows the analytics rules (``422``); coverage notes travel with the package.
2. **Pre-filter** - repository, allowed types and period (see ``evidence_store``).
3. **Search** - keywords and explicit references from :mod:`app.domain.retrieval`, only
   as bound ``ILIKE`` parameters. Without any keyword or reference the most recent
   records are used and the package says so (``evidence_recent_events_only``); with
   criteria but no match the package is empty and ``insufficient_evidence`` is set.
4. **Rank and budget** - ``retrieval-v1`` relevance, at most ``GITPULSE_MAX_EVIDENCE``
   items and ``GITPULSE_MAX_EVIDENCE_CHARS`` characters, excerpts cut and marked.
5. **Verify** - every item gets a canonical evidence id and a GitHub URL re-checked
   against the repository; anything else is dropped. :meth:`EvidencePackage.resolve`
   is the per-request allowlist later answers are checked against.
6. **Optional diff** - for at most ``GITPULSE_MAX_DIFF_COMMITS`` selected commits, read
   from GitHub on request; binary, oversized and over-budget patches are skipped.

Reports (WP-21) use :meth:`EvidenceService.report_evidence_in`: no question, only records
with a real event inside the period (merged/closed/opened pull requests, closed/opened
issues, commits), merged pull requests and closed issues first, read inside the report's
own transaction together with the known relations between the selected records.

Texts of commits, pull requests and issues are untrusted data. Nothing in them changes
the repository, the period, the budget or what is selected; they are only matched and
shown as plain text.
"""

from __future__ import annotations

from collections.abc import Callable, Iterable, Mapping
from dataclasses import dataclass, field, replace
from datetime import UTC, date, datetime
from typing import Literal

from sqlalchemy.orm import Session
from starlette.concurrency import run_in_threadpool

from app.db.models import CommitRow, IssueRow, PullRequestRow, RepositoryRow
from app.db.repositories import evidence_store, repository_store, timeline_store
from app.db.repositories.evidence_store import MAX_CANDIDATES_PER_TYPE
from app.db.session import Database
from app.domain.entities import DomainError
from app.domain.enums import EvidenceType
from app.domain.evidence import EvidenceId, EvidenceItem
from app.domain.periods import Period
from app.domain.retrieval import (
    MAX_QUESTION_CHARS,
    MIN_QUESTION_CHARS,
    RETRIEVAL_VERSION,
    Candidate,
    QueryPlan,
    is_match,
    plan_query,
    relevance,
)
from app.domain.timeline import one_line, plain_text, split_commit_message
from app.integrations.github_client import GitHubClient, GitHubError
from app.integrations.github_models import (
    GitHubItemRejected,
    GitHubRepository,
    HtmlKind,
    verified_html_url,
)
from app.schemas.common import Caps, DataCoverage
from app.services.analytics_service import AnalyticsService, coverage_for_period
from app.services.repository_service import guarded_session

SOURCE_KIND = "github_api_normalized"
MAX_EXCERPT_CHARS = 800
MIN_USEFUL_EXCERPT = 80
MAX_DIFF_FILES = 20
DIFF_SHARE = 0.4  # part of the character budget kept for diffs when they are requested

_TYPE_ORDER = {EvidenceType.PULL_REQUEST: 0, EvidenceType.ISSUE: 1, EvidenceType.COMMIT: 2}
_URL_KIND: dict[EvidenceType, HtmlKind] = {
    EvidenceType.COMMIT: "commit",
    EvidenceType.PULL_REQUEST: "pull_request",
    EvidenceType.ISSUE: "issue",
}


class EvidenceRequestError(DomainError):
    """The request itself is invalid (question length, types)."""


@dataclass(frozen=True)
class EvidenceLimits:
    max_items: int = 25
    max_total_chars: int = 30_000
    max_diff_commits: int = 3


@dataclass(frozen=True)
class EvidenceRequest:
    repository_id: int
    question: str
    date_from: date | None = None
    date_to: date | None = None
    types: frozenset[EvidenceType] = frozenset(EvidenceType)
    include_diff: bool = False

    def __post_init__(self) -> None:
        length = len(self.question.strip())
        if not MIN_QUESTION_CHARS <= length <= MAX_QUESTION_CHARS:
            raise EvidenceRequestError(
                f"question must be {MIN_QUESTION_CHARS}-{MAX_QUESTION_CHARS} characters"
            )
        if not self.types or not self.types <= frozenset(EvidenceType):
            raise EvidenceRequestError("types must name 1-3 evidence types")


@dataclass(frozen=True)
class DiffFile:
    filename: str
    status: str
    additions: int
    deletions: int
    patch: str | None
    skipped: Literal["binary_or_no_patch", "too_large", "budget", "file_limit"] | None = None


@dataclass(frozen=True)
class CommitDiff:
    evidence_id: EvidenceId
    files: tuple[DiffFile, ...]


@dataclass(frozen=True)
class EvidencePackage:
    repository_id: int
    period: Period
    coverage: DataCoverage
    items: tuple[EvidenceItem, ...]
    mode: Literal["search", "recent", "report"]
    total_chars: int
    diffs: tuple[CommitDiff, ...] = ()
    notes: tuple[str, ...] = ()
    version: str = RETRIEVAL_VERSION
    repository_full_name: str = ""
    _by_id: Mapping[str, EvidenceItem] = field(default_factory=dict, repr=False)

    @property
    def insufficient_evidence(self) -> bool:
        return not self.items

    @property
    def allowlist(self) -> frozenset[str]:
        """Evidence ids an answer to this request may cite - nothing else."""
        return frozenset(self._by_id)

    def resolve(self, evidence_ids: Iterable[str]) -> list[EvidenceItem]:
        """Items for the given ids, in request order; unknown or repeated ids are dropped."""
        seen: set[str] = set()
        found: list[EvidenceItem] = []
        for evidence_id in evidence_ids:
            item = self._by_id.get(evidence_id) if isinstance(evidence_id, str) else None
            if item is not None and evidence_id not in seen:
                seen.add(evidence_id)
                found.append(item)
        return found


ReportEvent = Literal["merged", "closed_unmerged", "closed", "opened", "committed"]
REPORT_EVENT_ORDER: dict[ReportEvent, int] = {
    "merged": 0, "closed": 1, "closed_unmerged": 2, "opened": 3, "committed": 4,
}  # fmt: skip
EMPTY_PLAN = QueryPlan(terms=(), numbers=frozenset(), sha_prefixes=())


@dataclass(frozen=True)
class EvidenceRelation:
    """A stored relation between two selected records (never inferred from text here)."""

    source_id: str
    target_id: str
    relation_type: Literal["pr_contains_commit", "issue_pr_reference"]
    confidence: Literal["verified", "reference_only"]


@dataclass(frozen=True)
class ReportEvidence:
    package: EvidencePackage
    events: Mapping[str, ReportEvent]
    relations: tuple[EvidenceRelation, ...]


@dataclass(frozen=True)
class _Ranked:
    evidence_id: EvidenceId
    candidate: Candidate
    html_url: str
    score: float


def _in(period: Period, moment: datetime | None) -> bool:
    return moment is not None and period.contains(moment)


def _item_event_at(period: Period, *moments: datetime | None) -> datetime | None:
    """The first of the given moments that lies in the period (merge/close/open order)."""
    return next((m for m in moments if _in(period, m)), None)


def _github_repository(row: RepositoryRow) -> GitHubRepository:
    return GitHubRepository(
        github_id=row.github_id, owner=row.owner, name=row.name, full_name=row.full_name,
        default_branch=row.default_branch, html_url=row.html_url, is_private=False,
    )  # fmt: skip


def _utc_now() -> datetime:
    return datetime.now(UTC)


class EvidenceService(AnalyticsService):
    """Builds evidence packages; shares period rules and coverage with the analytics."""

    def __init__(
        self,
        *,
        database: Database | None,
        caps: Caps,
        max_range_days: int,
        limits: EvidenceLimits,
        github: GitHubClient | None = None,
        clock: Callable[[], datetime] = _utc_now,
    ) -> None:
        super().__init__(database=database, caps=caps, max_range_days=max_range_days, clock=clock)
        self._limits = limits
        self._github = github

    async def collect(self, request: EvidenceRequest) -> EvidencePackage:
        package, repo = await run_in_threadpool(self._select, request)
        if not request.include_diff or self._limits.max_diff_commits == 0:
            return package
        return await self._with_diffs(package, repo)

    # ------------------------------------------------------------------ selection
    def _select(self, request: EvidenceRequest) -> tuple[EvidencePackage, GitHubRepository]:
        period = self.period(request.date_from, request.date_to)
        plan = plan_query(request.question)
        start, end = period.start_utc, period.end_utc
        with guarded_session(self._database) as session:
            coverage, _ = self._usable_data(session, request.repository_id)
            row = repository_store.get_repository(session, request.repository_id)
            assert row is not None  # noqa: S101 - checked by _usable_data in this session
            repo = _github_repository(row)
            commits = (
                evidence_store.commits(session, row.id, start, end, plan)
                if EvidenceType.COMMIT in request.types
                else []
            )
            prs = (
                evidence_store.pull_requests(session, row.id, start, end, plan)
                if EvidenceType.PULL_REQUEST in request.types
                else []
            )
            issues = (
                evidence_store.issues(session, row.id, start, end, plan)
                if EvidenceType.ISSUE in request.types
                else []
            )
        notes: list[str] = []
        if max(len(commits), len(prs), len(issues)) >= MAX_CANDIDATES_PER_TYPE:
            notes.append("evidence_candidate_limit_reached")
        ranked, rejected = self._rank(repo, period, plan, commits, prs, issues)
        if rejected:
            notes.append("evidence_url_rejected")
        reserve = (
            int(self._limits.max_total_chars * DIFF_SHARE)
            if request.include_diff and self._limits.max_diff_commits
            else 0
        )
        items, total, exhausted = self._fit(
            request.repository_id, ranked, self._limits.max_total_chars - reserve
        )
        if exhausted:
            notes.append("evidence_budget_reached")
        mode: Literal["search", "recent"] = "search" if plan.has_criteria else "recent"
        if mode == "recent" and items:
            notes.append("evidence_recent_events_only")
        coverage = coverage_for_period(coverage, period)
        package = EvidencePackage(
            repository_id=request.repository_id,
            period=period,
            coverage=coverage,
            items=tuple(items),
            mode=mode,
            total_chars=total,
            notes=tuple(notes),
            repository_full_name=repo.full_name,
            _by_id={str(item.evidence_id): item for item in items},
        )
        return package, repo

    def _rank(
        self,
        repo: GitHubRepository,
        period: Period,
        plan: QueryPlan,
        commits: list[CommitRow],
        prs: list[PullRequestRow],
        issues: list[IssueRow],
    ) -> tuple[list[_Ranked], int]:
        start, end = period.start_utc, period.end_utc
        ranked: list[_Ranked] = []
        rejected = 0

        def add(evidence: EvidenceId, candidate: Candidate, raw_url: str) -> None:
            nonlocal rejected
            if not is_match(candidate, plan):
                return
            try:
                url = verified_html_url(
                    raw_url, repo.full_name, _URL_KIND[evidence.type], evidence.key
                )
            except GitHubItemRejected:
                rejected += 1
                return
            ranked.append(_Ranked(evidence, candidate, url, relevance(candidate, plan, start, end)))

        for commit in commits:
            subject, _ = split_commit_message(commit.message)
            body = plain_text(commit.message.strip().partition("\n")[2])
            evidence = EvidenceId.for_commit(commit.sha)
            add(
                evidence,
                Candidate(str(evidence), None, commit.sha, subject or f"Commit {commit.sha[:7]}",
                          body, commit.committed_at),
                commit.html_url,
            )  # fmt: skip
        for pr in prs:
            when = _item_event_at(period, pr.merged_at, pr.closed_at, pr.created_at)
            evidence = EvidenceId.for_pull_request(pr.number)
            add(
                evidence,
                Candidate(str(evidence), pr.number, None, one_line(pr.title) or f"PR #{pr.number}",
                          plain_text(pr.body), when or pr.updated_at),
                pr.html_url,
            )  # fmt: skip
        for issue in issues:
            when = _item_event_at(period, issue.closed_at, issue.created_at)
            evidence = EvidenceId.for_issue(issue.number)
            add(
                evidence,
                Candidate(str(evidence), issue.number, None,
                          one_line(issue.title) or f"Issue #{issue.number}",
                          plain_text(issue.body), when or issue.updated_at),
                issue.html_url,
            )  # fmt: skip
        ranked.sort(
            key=lambda r: (
                -r.score,
                -r.candidate.event_at.timestamp(),
                _TYPE_ORDER[r.evidence_id.type],
                r.evidence_id.number or 0,
                r.evidence_id.key,
            )
        )
        return ranked, rejected

    def _fit(
        self, repository_id: int, ranked: list[_Ranked], budget: int
    ) -> tuple[list[EvidenceItem], int, bool]:
        items: list[EvidenceItem] = []
        total = 0
        exhausted = False
        for entry in ranked:
            if len(items) == self._limits.max_items:
                exhausted = exhausted or len(ranked) > len(items)
                break
            candidate = entry.candidate
            text = candidate.text
            limit = min(MAX_EXCERPT_CHARS, budget - total - len(candidate.title))
            if limit < MIN_USEFUL_EXCERPT and text:
                exhausted = True
                break
            cut = text[: max(limit, 0)]
            if len(cut) < len(text):
                cut = cut[: max(limit - 1, 0)].rstrip() + "…"
            cost = len(candidate.title) + len(cut)
            if total + cost > budget:
                exhausted = True
                break
            total += cost
            items.append(
                EvidenceItem(
                    evidence_id=entry.evidence_id,
                    repository_id=repository_id,
                    event_at=candidate.event_at,
                    title=candidate.title,
                    excerpt=cut,
                    html_url=entry.html_url,
                    source_kind=SOURCE_KIND,
                    relevance=entry.score,
                    truncated=len(cut) < len(text),
                )
            )
        return items, total, exhausted

    # ------------------------------------------------------------------ reports
    def report_evidence_in(
        self, session: Session, repository_id: int, period: Period
    ) -> ReportEvidence:
        """Evidence of the period's events for a report, inside the caller's transaction."""
        start, end = period.start_utc, period.end_utc
        coverage, _ = self._usable_data(session, repository_id)
        row = repository_store.get_repository(session, repository_id)
        assert row is not None  # noqa: S101 - checked by _usable_data in this session
        repo = _github_repository(row)
        commits = evidence_store.commits(session, row.id, start, end, EMPTY_PLAN)
        prs = evidence_store.pull_requests(session, row.id, start, end, EMPTY_PLAN)
        issues = evidence_store.issues(session, row.id, start, end, EMPTY_PLAN)

        events: dict[str, ReportEvent] = {}
        for pr in prs:
            pr_event: ReportEvent | None = (
                "merged" if _in(period, pr.merged_at)
                else "closed_unmerged" if _in(period, pr.closed_at)
                else "opened" if _in(period, pr.created_at)
                else None
            )  # fmt: skip
            if pr_event is not None:
                events[f"pr:{pr.number}"] = pr_event
        for issue in issues:
            issue_event: ReportEvent | None = (
                "closed" if _in(period, issue.closed_at)
                else "opened" if _in(period, issue.created_at)
                else None
            )  # fmt: skip
            if issue_event is not None:
                events[f"issue:{issue.number}"] = issue_event
        for commit in commits:
            events[str(EvidenceId.for_commit(commit.sha))] = "committed"

        notes: list[str] = []
        if max(len(commits), len(prs), len(issues)) >= MAX_CANDIDATES_PER_TYPE:
            notes.append("evidence_candidate_limit_reached")
        ranked, rejected = self._rank(
            repo,
            period,
            EMPTY_PLAN,
            commits,
            [pr for pr in prs if f"pr:{pr.number}" in events],
            [issue for issue in issues if f"issue:{issue.number}" in events],
        )
        if rejected:
            notes.append("evidence_url_rejected")
        ranked.sort(
            key=lambda r: (
                REPORT_EVENT_ORDER[events[str(r.evidence_id)]],
                -r.candidate.event_at.timestamp(),
                _TYPE_ORDER[r.evidence_id.type],
                r.evidence_id.number or 0,
                r.evidence_id.key,
            )
        )
        items, total, exhausted = self._fit(repository_id, ranked, self._limits.max_total_chars)
        if exhausted:
            notes.append("evidence_budget_reached")
        package = EvidencePackage(
            repository_id=repository_id,
            period=period,
            coverage=coverage_for_period(coverage, period),
            items=tuple(items),
            mode="report",
            total_chars=total,
            notes=tuple(notes),
            repository_full_name=repo.full_name,
            _by_id={str(item.evidence_id): item for item in items},
        )
        selected = {str(item.evidence_id) for item in items}
        return ReportEvidence(
            package=package,
            events={key: value for key, value in events.items() if key in selected},
            relations=tuple(self._relations(session, repository_id, items, selected)),
        )

    @staticmethod
    def _relations(
        session: Session, repository_id: int, items: list[EvidenceItem], selected: set[str]
    ) -> list[EvidenceRelation]:
        def numbers(kind: EvidenceType) -> set[int]:
            return {n for i in items if i.type is kind and (n := i.evidence_id.number) is not None}

        pr_numbers = numbers(EvidenceType.PULL_REQUEST)
        issue_numbers = numbers(EvidenceType.ISSUE)
        shas = {i.evidence_id.key for i in items if i.type is EvidenceType.COMMIT}
        relations: list[EvidenceRelation] = []
        for number, sha in sorted(
            timeline_store.pr_commit_links(session, repository_id, pr_numbers, shas)
        ):
            pr_id, commit_id = f"pr:{number}", f"commit:{sha}"
            if pr_id in selected and commit_id in selected:
                relations.append(
                    EvidenceRelation(pr_id, commit_id, "pr_contains_commit", "verified")
                )
        for issue, pr, source_kind in sorted(
            timeline_store.issue_pr_links(session, repository_id, issue_numbers, pr_numbers)
        ):
            issue_id, pr_id = f"issue:{issue}", f"pr:{pr}"
            if issue_id in selected and pr_id in selected:
                confidence: Literal["verified", "reference_only"] = (
                    "verified" if source_kind == "verified_reference" else "reference_only"
                )
                relations.append(
                    EvidenceRelation(issue_id, pr_id, "issue_pr_reference", confidence)
                )
        return list(dict.fromkeys(relations))

    # ------------------------------------------------------------------ diffs
    async def _with_diffs(
        self, package: EvidencePackage, repo: GitHubRepository
    ) -> EvidencePackage:
        commits = [i for i in package.items if i.type is EvidenceType.COMMIT]
        commits = commits[: self._limits.max_diff_commits]
        if not commits:
            return package
        notes = list(package.notes)
        if self._github is None:
            return replace(package, notes=(*notes, "diff_unavailable"))
        budget = self._limits.max_total_chars - package.total_chars
        diffs: list[CommitDiff] = []
        used = 0
        for item in commits:
            try:
                commit = await self._github.get_commit(repo, item.evidence_id.key)
            except GitHubError:
                notes.append("diff_unavailable")
                break
            files: list[DiffFile] = []
            for index, changed in enumerate(commit.files or ()):
                skipped: Literal["binary_or_no_patch", "too_large", "budget", "file_limit"] | None
                patch = changed.patch
                if index >= MAX_DIFF_FILES:
                    skipped, patch = "file_limit", None
                elif patch is None:
                    skipped = "binary_or_no_patch"
                elif changed.patch_truncated:
                    skipped, patch = "too_large", None
                elif used + len(patch) > budget:
                    skipped, patch = "budget", None
                else:
                    skipped = None
                    used += len(patch)
                files.append(
                    DiffFile(changed.filename, changed.status, changed.additions,
                             changed.deletions, patch, skipped)
                )  # fmt: skip
            diffs.append(CommitDiff(item.evidence_id, tuple(files)))
        if any(f.skipped for d in diffs for f in d.files):
            notes.append("diff_partly_skipped")
        return replace(
            package, diffs=tuple(diffs), notes=tuple(dict.fromkeys(notes)),
            total_chars=package.total_chars + used,
        )  # fmt: skip

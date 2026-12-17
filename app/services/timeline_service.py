"""Timeline of development events with graded relations (WP-15; FR-033, FR-034, FR-039).

Every event belongs to the selected repository and links to the GitHub object behind it.
Relations are the stored, graded links of WP-11; nothing is inferred from close dates or
similar words. A pull request's commit may be missing on the default branch: the link is
still shown as a reference, without claiming that the commit is stored.
"""

from __future__ import annotations

from collections import defaultdict
from datetime import date

from app.db.repositories import timeline_store
from app.db.repositories.timeline_store import EventKey, PageRows
from app.domain.enums import (
    ISSUE_PR_CONFIDENCE,
    EvidenceType,
    IssuePrSourceKind,
    LinkConfidence,
)
from app.domain.evidence import EvidenceId
from app.domain.timeline import (
    ISSUE_PR_RELATION,
    Relation,
    RelationType,
    event_id,
    excerpt,
    one_line,
    ordered_relations,
    split_commit_message,
)
from app.schemas.analytics import PeriodView, RelationView, TimelineItem, TimelineResponse
from app.schemas.common import Pagination
from app.services.analytics_service import AnalyticsService, coverage_for_period
from app.services.repository_service import guarded_session

ALL_TYPES = frozenset(EvidenceType)
MAX_RELATIONS_PER_ITEM = 100
RELATIONS_TRUNCATED = "timeline_relations_truncated"


def _describe(key: EventKey, rows: PageRows) -> tuple[EvidenceId, str, str | None, str]:
    """``(evidence id, title, summary, html_url)`` of the object behind an event."""
    if key.type is EvidenceType.COMMIT:
        commit = rows.commits[key.row_id]
        title, summary = split_commit_message(commit.message)
        evidence = EvidenceId.for_commit(commit.sha)
        return evidence, title or f"Commit {commit.sha[:7]}", summary, commit.html_url
    if key.type is EvidenceType.PULL_REQUEST:
        pr = rows.pull_requests[key.row_id]
        evidence = EvidenceId.for_pull_request(pr.number)
        return evidence, one_line(pr.title) or f"PR #{pr.number}", excerpt(pr.body), pr.html_url
    issue = rows.issues[key.row_id]
    evidence = EvidenceId.for_issue(issue.number)
    return (
        evidence,
        one_line(issue.title) or f"Issue #{issue.number}",
        excerpt(issue.body),
        issue.html_url,
    )


def _relations(
    commit_links: list[tuple[int, str]], issue_links: list[tuple[int, int, str]]
) -> dict[EvidenceId, set[Relation]]:
    """Both directions of every link, keyed by the object that shows it."""
    related: dict[EvidenceId, set[Relation]] = defaultdict(set)
    for pr_number, sha in commit_links:
        pr, commit = EvidenceId.for_pull_request(pr_number), EvidenceId.for_commit(sha)
        kind, grade = RelationType.PR_CONTAINS_COMMIT, LinkConfidence.VERIFIED
        related[pr].add(Relation(commit, kind, grade))
        related[commit].add(Relation(pr, kind, grade))
    for issue_number, pr_number, source in issue_links:
        issue, pr = EvidenceId.for_issue(issue_number), EvidenceId.for_pull_request(pr_number)
        source_kind = IssuePrSourceKind(source)
        kind, grade = ISSUE_PR_RELATION[source_kind], ISSUE_PR_CONFIDENCE[source_kind]
        related[pr].add(Relation(issue, kind, grade))
        related[issue].add(Relation(pr, kind, grade))
    return related


class TimelineService(AnalyticsService):
    """Shares period validation and coverage with the other analytics endpoints."""

    def timeline(
        self,
        repository_id: int,
        *,
        date_from: date | None,
        date_to: date | None,
        event_type: EvidenceType | None,
        page: int,
        per_page: int,
    ) -> TimelineResponse:
        period = self.period(date_from, date_to)
        types = ALL_TYPES if event_type is None else frozenset({event_type})
        with guarded_session(self._database) as session:
            coverage, _ = self._usable_data(session, repository_id)
            keys, total = timeline_store.event_page(
                session, repository_id, period.start_utc, period.end_utc, types,
                page=page, per_page=per_page,
            )  # fmt: skip
            rows = timeline_store.page_rows(session, repository_id, keys)
            prs = {row.number for row in rows.pull_requests.values()}
            related = _relations(
                timeline_store.pr_commit_links(
                    session, repository_id, prs, {row.sha for row in rows.commits.values()}
                ),
                timeline_store.issue_pr_links(
                    session, repository_id, {row.number for row in rows.issues.values()}, prs
                ),
            )
            items: list[TimelineItem] = []
            truncated = False
            for key in keys:
                evidence, title, summary, html_url = _describe(key, rows)
                relations = ordered_relations(related.get(evidence, set()))
                truncated = truncated or len(relations) > MAX_RELATIONS_PER_ITEM
                items.append(
                    TimelineItem(
                        event_id=event_id(evidence, key.kind),
                        type=key.type.value,
                        event_kind=key.kind.value,
                        event_at=key.event_at,
                        title=title,
                        summary=summary,
                        evidence_id=str(evidence),
                        html_url=html_url,
                        relations=[
                            RelationView(
                                target_evidence_id=str(relation.target),
                                relation_type=relation.relation_type.value,
                                confidence=relation.confidence.value,
                            )
                            for relation in relations[:MAX_RELATIONS_PER_ITEM]
                        ],
                    )
                )
        coverage = coverage_for_period(coverage, period)
        if truncated:
            coverage = coverage.model_copy(update={"notes": [*coverage.notes, RELATIONS_TRUNCATED]})
        return TimelineResponse(
            repository_id=repository_id,
            period=PeriodView(date_from=period.date_from, date_to=period.date_to),
            items=items,
            pagination=Pagination.of(page, per_page, total),
            coverage=coverage,
        )

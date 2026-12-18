"""Report generation, immutable archive and export (WP-22; FR-055-FR-057, FR-064).

* **Create** - the draft (WP-20 basis + WP-21 narrative) is stored with a single INSERT
  only after it is complete: a failure before that stores nothing, so no half report
  can exist. Without usable data ``409 NO_SYNC_DATA``; a model rate limit ``429`` and no
  row. Every other model problem gives a stored ``partial_without_narrative`` report.
* **Read** - archive list and detail return the stored snapshot exactly as saved; a later
  sync or a changed pull request never changes an existing report (the database also
  rejects UPDATE/DELETE).
* **Export** - Markdown from the stored snapshot only (:mod:`report_export`); no model,
  GitHub or analytics call.
"""

from __future__ import annotations

import re
from datetime import date

from starlette.concurrency import run_in_threadpool

from app.core.errors import AppError
from app.db.models import ReportRow
from app.db.repositories import report_store, repository_store
from app.db.session import Database
from app.schemas.analytics import PeriodView
from app.schemas.common import Pagination
from app.schemas.reports import (
    ReportCreateRequest,
    ReportListItem,
    ReportListResponse,
    ReportView,
)
from app.services.report_export import StoredReport, render_markdown
from app.services.report_narrative import ReportDraft, ReportNarrator, draft_report
from app.services.report_service import ReportService
from app.services.repository_service import guarded_session, repository_not_found

SUMMARY_CHARS = 200
_CITATION = re.compile(r"\s*\[(?:commit|pr|issue):[0-9a-z]+\]")


def report_not_found() -> AppError:
    return AppError(
        status_code=404,
        code="REPORT_NOT_FOUND",
        message="Bu kimlikle kayıtlı bir rapor yok.",
        retryable=False,
    )


def _day(value: str | None) -> date | None:
    return date.fromisoformat(value) if value is not None else None


def _notes(row: ReportRow) -> list[str]:
    metrics = row.metrics_json if isinstance(row.metrics_json, dict) else {}
    coverage = metrics.get("coverage")
    notes = list(coverage.get("notes") or []) if isinstance(coverage, dict) else []
    notes += list(metrics.get("report_notes") or [])
    return [n for n in dict.fromkeys(notes) if isinstance(n, str)]


def summary_of(narrative: str | None) -> str | None:
    """The first lines of the narrative's summary section, without citations."""
    if not narrative:
        return None
    lines = narrative.split("\n")
    body = []
    for line in lines[1:]:
        if not line.strip():
            break
        body.append(line.strip())
    text = _CITATION.sub("", " ".join(body)).strip()
    if not text:
        return None
    return text if len(text) <= SUMMARY_CHARS else text[: SUMMARY_CHARS - 1].rstrip() + "…"


def view_of(row: ReportRow) -> ReportView:
    return ReportView(
        id=row.id,
        repository_id=row.repository_id,
        status=row.status,
        period=PeriodView(date_from=row.date_from, date_to=row.date_to),
        generated_at=row.generated_at,
        data_cutoff_at=row.data_cutoff_at,
        is_partial=row.is_partial,
        model_id=row.model_id,
        prompt_version=row.prompt_version,
        metrics=row.metrics_json,
        signals=row.signals_json,
        narrative=row.narrative,
        sources=row.sources_json,
        notes=_notes(row),
    )


def stored_report(row: ReportRow) -> StoredReport:
    return StoredReport(
        id=row.id,
        date_from=row.date_from,
        date_to=row.date_to,
        data_cutoff_at=row.data_cutoff_at,
        generated_at=row.generated_at,
        status=row.status,
        is_partial=row.is_partial,
        model_id=row.model_id,
        prompt_version=row.prompt_version,
        metrics_json=row.metrics_json,
        signals_json=row.signals_json,
        narrative=row.narrative,
        sources_json=row.sources_json,
    )


class ReportArchive:
    def __init__(
        self, *, database: Database | None, service: ReportService, narrator: ReportNarrator
    ) -> None:
        self._database = database
        self._service = service
        self._narrator = narrator

    async def create(self, repository_id: int, request: ReportCreateRequest) -> ReportView:
        draft = await draft_report(
            self._service,
            self._narrator,
            repository_id,
            date_from=_day(request.date_from),
            date_to=_day(request.date_to),
        )
        return await run_in_threadpool(self._insert, draft)

    def _insert(self, draft: ReportDraft) -> ReportView:
        basis = draft.basis
        with guarded_session(self._database) as session:
            row = report_store.insert_report(
                session,
                repository_id=basis.repository_id,
                date_from=basis.period.date_from,
                date_to=basis.period.date_to,
                data_cutoff_at=basis.data_cutoff_at,
                status=draft.status.value,
                metrics_json=draft.metrics_json(),
                signals_json=draft.signals_json(),
                narrative=draft.narrative,
                sources_json=draft.sources_json(),
                model_id=draft.model_id,
                prompt_version=draft.prompt_version,
                is_partial=draft.is_partial,
            )
            return view_of(row)

    def list(self, repository_id: int, *, page: int, per_page: int) -> ReportListResponse:
        with guarded_session(self._database) as session:
            if repository_store.get_repository(session, repository_id) is None:
                raise repository_not_found()
            rows, total = report_store.list_reports(
                session, repository_id, page=page, per_page=per_page
            )
            items = [
                ReportListItem(
                    id=row.id,
                    status=row.status,
                    period=PeriodView(date_from=row.date_from, date_to=row.date_to),
                    generated_at=row.generated_at,
                    data_cutoff_at=row.data_cutoff_at,
                    is_partial=row.is_partial,
                    summary=summary_of(row.narrative),
                )
                for row in rows
            ]
        return ReportListResponse(
            repository_id=repository_id,
            items=items,
            pagination=Pagination.of(page, per_page, total),
        )

    def get(self, report_id: int) -> ReportView:
        with guarded_session(self._database) as session:
            row = report_store.get_report(session, report_id)
            if row is None:
                raise report_not_found()
            return view_of(row)

    def export(self, report_id: int) -> str:
        with guarded_session(self._database) as session:
            row = report_store.get_report(session, report_id)
            if row is None:
                raise report_not_found()
            report = stored_report(row)
        return render_markdown(report)

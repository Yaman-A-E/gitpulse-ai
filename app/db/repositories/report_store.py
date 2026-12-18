"""Data access for ``reports`` (WP-22; DATABASE_SCHEMA §3.10).

A report is written exactly once (:func:`insert_report`) and never changed or deleted:
there is no update or delete function here, and the database triggers reject both. The
archive is listed newest first (``generated_at DESC, id DESC``).
"""

from __future__ import annotations

from datetime import date, datetime
from typing import Any

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.db.models import ReportRow


def insert_report(
    session: Session,
    *,
    repository_id: int,
    date_from: date,
    date_to: date,
    data_cutoff_at: datetime,
    status: str,
    metrics_json: dict[str, Any],
    signals_json: list[dict[str, Any]],
    narrative: str | None,
    sources_json: list[dict[str, Any]],
    model_id: str | None,
    prompt_version: str | None,
    is_partial: bool,
) -> ReportRow:
    row = ReportRow(
        repository_id=repository_id,
        date_from=date_from,
        date_to=date_to,
        data_cutoff_at=data_cutoff_at,
        status=status,
        metrics_json=metrics_json,
        signals_json=signals_json,
        narrative=narrative,
        sources_json=sources_json,
        model_id=model_id,
        prompt_version=prompt_version,
        is_partial=is_partial,
    )
    session.add(row)
    session.flush()
    session.refresh(row)  # generated_at comes from the database clock
    return row


def get_report(session: Session, report_id: int) -> ReportRow | None:
    return session.get(ReportRow, report_id)


def list_reports(
    session: Session, repository_id: int, *, page: int, per_page: int
) -> tuple[list[ReportRow], int]:
    total = session.execute(
        select(func.count()).select_from(ReportRow).where(ReportRow.repository_id == repository_id)
    ).scalar_one()
    rows = session.execute(
        select(ReportRow)
        .where(ReportRow.repository_id == repository_id)
        .order_by(ReportRow.generated_at.desc(), ReportRow.id.desc())
        .offset((page - 1) * per_page)
        .limit(per_page)
    ).scalars()
    return list(rows), int(total)

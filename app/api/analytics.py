"""Analytics endpoints (API_CONTRACT.md §5): overview, timeline, health signals, compare.

Routes only parse and validate the query and call the analytics service: no SQL and no
language model here. Dates must be exactly ``YYYY-MM-DD`` (UTC calendar days, both ends
inclusive); both or neither of ``date_from``/``date_to`` must be given.
"""

from __future__ import annotations

from datetime import date
from typing import Annotated, Any, Literal

from fastapi import APIRouter, Depends, Path, Query, Request

from app.core.config import Settings
from app.core.errors import AppError
from app.domain.enums import EvidenceType
from app.domain.health import Thresholds
from app.schemas.analytics import (
    CompareResponse,
    HealthSignalsResponse,
    OverviewResponse,
    TimelineResponse,
)
from app.schemas.common import Caps, ErrorResponse
from app.services.analytics_service import AnalyticsService
from app.services.compare_service import CompareService
from app.services.health_service import HealthService
from app.services.timeline_service import TimelineService

router = APIRouter(prefix="/api/repositories", tags=["analytics"])

MAX_BIGINT = 9_223_372_036_854_775_807
MAX_PAGE = 100_000
DAY_PATTERN = r"^\d{4}-\d{2}-\d{2}$"


def _errors(*codes: int) -> dict[int | str, dict[str, Any]]:
    return {code: {"model": ErrorResponse} for code in codes}


def _service_options(request: Request) -> dict[str, Any]:
    state = request.app.state
    settings: Settings = state.settings
    return {
        "database": state.database,
        "caps": Caps(
            commits=settings.GITPULSE_MAX_COMMITS,
            pull_requests=settings.GITPULSE_MAX_PRS,
            issues=settings.GITPULSE_MAX_ISSUES,
        ),
        "max_range_days": settings.GITPULSE_MAX_DATE_RANGE_DAYS,
    }


def get_analytics_service(request: Request) -> AnalyticsService:
    return AnalyticsService(**_service_options(request))


def get_health_service(request: Request) -> HealthService:
    return HealthService(**_service_options(request))


def get_timeline_service(request: Request) -> TimelineService:
    return TimelineService(**_service_options(request))


def get_compare_service(request: Request) -> CompareService:
    return CompareService(**_service_options(request))


Service = Annotated[AnalyticsService, Depends(get_analytics_service)]
Health = Annotated[HealthService, Depends(get_health_service)]
Timeline = Annotated[TimelineService, Depends(get_timeline_service)]
Compare = Annotated[CompareService, Depends(get_compare_service)]
Day = Annotated[str | None, Query(pattern=DAY_PATTERN, max_length=10)]


def parse_day(value: str | None, name: str) -> date | None:
    """``YYYY-MM-DD`` to a date; an impossible day (``2026-02-30``) is a 422."""
    if value is None:
        return None
    try:
        return date.fromisoformat(value)
    except ValueError:
        raise AppError(
            status_code=422,
            code="VALIDATION_ERROR",
            message="İstek alanları geçerli değil.",
            details={
                "fields": [{"location": ["query", name], "type": "date_from_datetime_parsing"}]
            },
        ) from None


@router.get(
    "/{id}/overview",
    response_model=OverviewResponse,
    responses=_errors(404, 409, 422, 503),
)
def get_overview(
    id: Annotated[int, Path(ge=1, le=MAX_BIGINT)],
    service: Service,
    date_from: Day = None,
    date_to: Day = None,
    interval: Literal["day", "week"] = "week",
) -> OverviewResponse:
    return service.overview(
        id,
        date_from=parse_day(date_from, "date_from"),
        date_to=parse_day(date_to, "date_to"),
        interval=interval,
    )


@router.get(
    "/{id}/health-signals",
    response_model=HealthSignalsResponse,
    responses=_errors(404, 409, 422, 503),
)
def get_health_signals(
    id: Annotated[int, Path(ge=1, le=MAX_BIGINT)],
    service: Health,
    date_from: Day = None,
    date_to: Day = None,
    pr_wait_days: Annotated[int, Query(ge=1, le=365)] = 7,
    issue_idle_days: Annotated[int, Query(ge=1, le=365)] = 14,
    drop_ratio: Annotated[float, Query(ge=0, le=1, allow_inf_nan=False)] = 0.30,
) -> HealthSignalsResponse:
    return service.signals(
        id,
        date_from=parse_day(date_from, "date_from"),
        date_to=parse_day(date_to, "date_to"),
        thresholds=Thresholds(pr_wait_days, issue_idle_days, drop_ratio),
    )


@router.get(
    "/{id}/timeline",
    response_model=TimelineResponse,
    responses=_errors(404, 409, 422, 503),
)
def get_timeline(
    id: Annotated[int, Path(ge=1, le=MAX_BIGINT)],
    service: Timeline,
    date_from: Day = None,
    date_to: Day = None,
    type: Literal["all", "commit", "pull_request", "issue"] = "all",
    page: Annotated[int, Query(ge=1, le=MAX_PAGE)] = 1,
    per_page: Annotated[int, Query(ge=1, le=100)] = 20,
) -> TimelineResponse:
    return service.timeline(
        id,
        date_from=parse_day(date_from, "date_from"),
        date_to=parse_day(date_to, "date_to"),
        event_type=None if type == "all" else EvidenceType(type),
        page=page,
        per_page=per_page,
    )


@router.get(
    "/{id}/compare",
    response_model=CompareResponse,
    responses=_errors(404, 409, 422, 503),
)
def get_compare(
    id: Annotated[int, Path(ge=1, le=MAX_BIGINT)],
    service: Compare,
    date_from: Day = None,
    date_to: Day = None,
) -> CompareResponse:
    return service.compare(
        id,
        date_from=parse_day(date_from, "date_from"),
        date_to=parse_day(date_to, "date_to"),
    )

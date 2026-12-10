"""Analytics endpoints (API_CONTRACT.md §5): ``GET /api/repositories/{id}/overview``.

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
from app.schemas.analytics import OverviewResponse
from app.schemas.common import Caps, ErrorResponse
from app.services.analytics_service import AnalyticsService

router = APIRouter(prefix="/api/repositories", tags=["analytics"])

MAX_BIGINT = 9_223_372_036_854_775_807
DAY_PATTERN = r"^\d{4}-\d{2}-\d{2}$"


def _errors(*codes: int) -> dict[int | str, dict[str, Any]]:
    return {code: {"model": ErrorResponse} for code in codes}


def get_analytics_service(request: Request) -> AnalyticsService:
    state = request.app.state
    settings: Settings = state.settings
    return AnalyticsService(
        database=state.database,
        caps=Caps(
            commits=settings.GITPULSE_MAX_COMMITS,
            pull_requests=settings.GITPULSE_MAX_PRS,
            issues=settings.GITPULSE_MAX_ISSUES,
        ),
        max_range_days=settings.GITPULSE_MAX_DATE_RANGE_DAYS,
    )


Service = Annotated[AnalyticsService, Depends(get_analytics_service)]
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

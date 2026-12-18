"""Report endpoints (API_CONTRACT.md §7): create, archive list, detail, Markdown export.

Routes only translate HTTP to the report archive: no SQL, no prompts here. ``POST`` is
protected by the same-origin guard like every state-changing request. Archive, detail
and export never call the model.
"""

from __future__ import annotations

from typing import Annotated, Any

from fastapi import APIRouter, Depends, Path, Query, Request, Response

from app.core.config import Settings
from app.schemas.common import Caps, ErrorResponse
from app.schemas.reports import ReportCreateRequest, ReportListResponse, ReportView
from app.services.evidence_service import EvidenceLimits
from app.services.report_archive import ReportArchive
from app.services.report_narrative import ReportNarrator
from app.services.report_service import ReportService

router = APIRouter(prefix="/api", tags=["reports"])

MAX_BIGINT = 9_223_372_036_854_775_807
MAX_PAGE = 100_000


def _errors(*codes: int) -> dict[int | str, dict[str, Any]]:
    return {code: {"model": ErrorResponse} for code in codes}


def get_report_archive(request: Request) -> ReportArchive:
    state = request.app.state
    settings: Settings = state.settings
    service = ReportService(
        database=state.database,
        caps=Caps(
            commits=settings.GITPULSE_MAX_COMMITS,
            pull_requests=settings.GITPULSE_MAX_PRS,
            issues=settings.GITPULSE_MAX_ISSUES,
        ),
        max_range_days=settings.GITPULSE_MAX_DATE_RANGE_DAYS,
        evidence_limits=EvidenceLimits(
            max_items=settings.GITPULSE_MAX_EVIDENCE,
            max_total_chars=settings.GITPULSE_MAX_EVIDENCE_CHARS,
            max_diff_commits=settings.GITPULSE_MAX_DIFF_COMMITS,
        ),
    )
    narrator = ReportNarrator(
        llm=getattr(state, "llm_client", None),
        max_input_tokens=settings.GITPULSE_LLM_MAX_INPUT_TOKENS,
        max_output_tokens=settings.GITPULSE_LLM_REPORT_MAX_OUTPUT_TOKENS,
    )
    return ReportArchive(database=state.database, service=service, narrator=narrator)


Archive = Annotated[ReportArchive, Depends(get_report_archive)]
Id = Annotated[int, Path(ge=1, le=MAX_BIGINT)]
Page = Annotated[int, Query(ge=1, le=MAX_PAGE)]
PerPage = Annotated[int, Query(ge=1, le=100)]


@router.post(
    "/repositories/{id}/reports",
    response_model=ReportView,
    status_code=201,
    responses=_errors(403, 404, 409, 422, 429, 503),
)
async def create_report(
    id: Id, archive: Archive, response: Response, body: ReportCreateRequest | None = None
) -> ReportView:
    report = await archive.create(id, body or ReportCreateRequest())
    response.headers["Location"] = f"/api/reports/{report.id}"
    return report


@router.get(
    "/repositories/{id}/reports",
    response_model=ReportListResponse,
    responses=_errors(404, 422, 503),
)
def list_reports(
    id: Id, archive: Archive, page: Page = 1, per_page: PerPage = 20
) -> ReportListResponse:
    return archive.list(id, page=page, per_page=per_page)


@router.get("/reports/{id}", response_model=ReportView, responses=_errors(404, 422, 503))
def get_report(id: Id, archive: Archive) -> ReportView:
    return archive.get(id)


@router.get(
    "/reports/{id}/export.md",
    response_class=Response,
    responses={200: {"content": {"text/markdown": {}}}, **_errors(404, 422, 503)},
)
def export_report(id: Id, archive: Archive) -> Response:
    body = archive.export(id).encode("utf-8")
    return Response(
        content=body,
        media_type="text/markdown; charset=utf-8",
        headers={"Content-Disposition": f'attachment; filename="gitpulse-report-{id}.md"'},
    )

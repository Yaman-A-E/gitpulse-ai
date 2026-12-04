"""DTOs of the repository API (API_CONTRACT.md §3)."""

from __future__ import annotations

from pydantic import BaseModel, ConfigDict, Field

from app.schemas.common import DataCoverage, Pagination, SyncStatusValue, UtcDateTime

MAX_REPOSITORY_INPUT_LENGTH = 300


class RepositoryCreateRequest(BaseModel):
    """Exactly one ``repository`` string; anything else is a 422 validation error."""

    model_config = ConfigDict(extra="forbid", strict=True)

    repository: str = Field(max_length=MAX_REPOSITORY_INPUT_LENGTH)


class RepositoryResponse(BaseModel):
    model_config = ConfigDict(extra="forbid")

    id: int
    github_id: int
    full_name: str
    owner: str
    name: str
    default_branch: str
    html_url: str
    added_at: UtcDateTime  # alias of repositories.created_at (not GitHub's creation date)
    last_successful_sync_at: UtcDateTime | None
    sync_status: SyncStatusValue
    data_partial: bool


class LatestSyncRun(BaseModel):
    model_config = ConfigDict(extra="forbid")

    id: int
    status: str
    stage: str
    created_at: UtcDateTime
    finished_at: UtcDateTime | None


class RepositoryDetailResponse(RepositoryResponse):
    coverage: DataCoverage
    latest_sync_run: LatestSyncRun | None


class RepositoryListResponse(BaseModel):
    model_config = ConfigDict(extra="forbid")

    items: list[RepositoryResponse]
    pagination: Pagination

"""DTOs for ``GET /api/health`` (API_CONTRACT.md §2.1)."""

from __future__ import annotations

from datetime import datetime
from typing import Literal

from pydantic import BaseModel, ConfigDict


class HealthResponse(BaseModel):
    model_config = ConfigDict(extra="forbid")

    status: Literal["ok"]
    database: Literal["ok"]
    service: Literal["gitpulse-ai"]
    timestamp: datetime

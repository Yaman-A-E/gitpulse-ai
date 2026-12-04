"""Baseline: start of the GitPulse migration history (no application tables).

Revision ID: 0001
Revises:
Create Date: 2026-12-04 00:00:00+00:00

Applying it only creates Alembic's ``alembic_version`` bookkeeping table. It proves the
guarded migration path end to end before the canonical schema revision is added.
"""

from __future__ import annotations

from collections.abc import Sequence

revision: str = "0001"
down_revision: str | None = None
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    """Intentionally empty: the canonical tables arrive in the next revision."""


def downgrade() -> None:
    """Nothing to undo."""

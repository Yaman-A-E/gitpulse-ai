"""The single SQLAlchemy metadata of GitPulse.

Every ORM model derives from :class:`Base`; Alembic reads ``Base.metadata`` as its only
target. ``metadata.create_all()`` is never used to build the production schema — the
schema is owned by the reviewed Alembic revision chain in ``migrations/``.
"""

from __future__ import annotations

from sqlalchemy.orm import DeclarativeBase


class Base(DeclarativeBase):
    """Declarative base for all GitPulse ORM models."""

"""The single SQLAlchemy metadata of GitPulse.

Every ORM model derives from :class:`Base`; Alembic reads ``Base.metadata`` as its only
target. ``metadata.create_all()`` is never used to build the production schema — the
schema is owned by the reviewed Alembic revision chain in ``migrations/``.

Constraint names are fixed and readable (``pk_<table>``, ``fk_<table>_<columns>_<target>``;
unique and check constraints and indexes carry explicit names in the models), so errors
can be recognised by name and migrations stay reproducible.
"""

from __future__ import annotations

from sqlalchemy import MetaData
from sqlalchemy.orm import DeclarativeBase

NAMING_CONVENTION: dict[str, str] = {
    "pk": "pk_%(table_name)s",
    "fk": "fk_%(table_name)s_%(column_0_N_name)s_%(referred_table_name)s",
    "uq": "uq_%(table_name)s_%(column_0_N_name)s",
    "ck": "ck_%(table_name)s_%(constraint_name)s",
    "ix": "ix_%(table_name)s_%(column_0_N_name)s",
}


class Base(DeclarativeBase):
    """Declarative base for all GitPulse ORM models."""

    metadata = MetaData(naming_convention=NAMING_CONVENTION)

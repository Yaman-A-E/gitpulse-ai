"""Alembic environment for GitPulse — fail-closed migration entry point.

Order of protections before any migration statement runs:

1. Offline (``--sql``) mode is refused: it would produce SQL without proving which
   database it is meant for.
2. A ``sqlalchemy.url`` in the Alembic configuration is refused; the target comes only
   from the validated GitPulse settings (``db:5432/gitpulse_db/gitpulse_user``,
   ``URL.create``). ``DATABASE_URL`` and libpq ``PG*`` variables stop the run.
3. The connection passes the identity guard (``current_database()``, ``current_user``,
   PostgreSQL 16, server port 5432) before any other statement.
4. The database must be empty or contain only GitPulse objects and known GitPulse
   revisions; otherwise it may belong to another project and nothing is changed.

Only then are the reviewed revisions applied, inside one transaction.
"""

from __future__ import annotations

from logging.config import fileConfig

from alembic import context
from alembic.script import ScriptDirectory
from sqlalchemy.exc import SQLAlchemyError

from app.core.config import load_settings
from app.core.errors import ConfigurationError
from app.db.base import Base
from app.db.identity import (
    DatabaseContentError,
    DatabaseIdentityError,
    verify_database_contents,
)
from app.db.session import create_db_engine
from app.db.target import DatabaseTarget, application_target

TARGET_ATTRIBUTE = "gitpulse_target"
config = context.config
if (
    config.config_file_name is not None
    and config.file_config.has_section("loggers")
    and config.attributes.get(TARGET_ATTRIBUTE) is None
):
    # CLI runs show Alembic's progress lines ("Running upgrade -> 0001"); they contain
    # revision ids only, never connection details. Programmatic (test) runs keep their
    # own logging untouched.
    fileConfig(config.config_file_name, disable_existing_loggers=False)


def _stop(reason: str) -> SystemExit:
    return SystemExit(f"GitPulse migration durduruldu: {reason}")


def _resolve_target() -> DatabaseTarget:
    supplied = config.attributes.get(TARGET_ATTRIBUTE)
    if supplied is not None:
        # Programmatic use only (integration tests pass their ephemeral test target).
        if not isinstance(supplied, DatabaseTarget):
            raise _stop("geçersiz veritabanı hedefi nesnesi.")
        return supplied
    return application_target(load_settings())


def run_migrations_online() -> None:
    if config.get_main_option("sqlalchemy.url"):
        raise _stop(
            "alembic yapılandırmasında sqlalchemy.url tanımlı; GitPulse bağlantıyı yalnız "
            "GITPULSE_DB_* ayarlarından kurar."
        )
    try:
        target = _resolve_target()
        engine = create_db_engine(target, single_use=True)
    except ConfigurationError as exc:
        raise _stop(exc.message) from None
    known_revisions = [
        script.revision for script in ScriptDirectory.from_config(config).walk_revisions()
    ]
    try:
        try:
            connection = engine.connect()  # identity guard runs here, before anything else
        except DatabaseIdentityError as exc:
            raise _stop(str(exc)) from None
        except SQLAlchemyError:
            # Driver messages may name hosts/users; report a fixed, secret-free reason.
            raise _stop(
                "GitPulse veritabanına bağlanılamadı (GitPulse db servisi çalışıyor mu?)."
            ) from None
        with connection:
            try:
                verify_database_contents(connection, known_revisions)
            except DatabaseContentError as exc:
                raise _stop(str(exc)) from None
            # The checks above were read-only; end their transaction so Alembic owns the
            # migration transaction (and commits it) from a clean state.
            connection.rollback()
            context.configure(connection=connection, target_metadata=Base.metadata)
            with context.begin_transaction():
                context.run_migrations()
    finally:
        engine.dispose()


if context.is_offline_mode():
    raise _stop(
        "offline (--sql) mod desteklenmez; SQL yalnız kimliği doğrulanmış GitPulse "
        "veritabanında çalıştırılır."
    )
run_migrations_online()

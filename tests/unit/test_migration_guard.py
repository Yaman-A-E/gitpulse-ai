"""Alembic entry point refuses unsafe runs before touching any database.

TEST_PLAN DB-05/06/16 (no-connection parts), SAFE-012. The real ``alembic`` CLI runs in a
subprocess with a sanitised environment from an empty directory, so neither the
developer's shell nor the GitPulse ``.env`` is used. No test here reaches a database.

Requirements also covered here: AT-13.
"""

from __future__ import annotations

import os
import subprocess
import sys
from pathlib import Path

import pytest

from tests.conftest import FAKE_DB_PASSWORD, REPO_ROOT

pytestmark = pytest.mark.unit

ALEMBIC_INI = REPO_ROOT / "alembic.ini"


def _base_env() -> dict[str, str]:
    keep = ("SYSTEMROOT", "WINDIR", "PATH", "TEMP", "TMP", "HOME", "USERPROFILE", "LANG")
    return {k: v for k, v in os.environ.items() if k in keep}


def _alembic(
    tmp_path: Path, *args: str, extra_env: dict[str, str] | None = None, ini: Path = ALEMBIC_INI
) -> subprocess.CompletedProcess[str]:
    env = _base_env()
    env.update(extra_env or {})
    return subprocess.run(  # noqa: S603 - fixed interpreter and arguments
        [sys.executable, "-I", "-X", "utf8", "-m", "alembic", "-c", str(ini), *args],
        cwd=tmp_path,  # empty directory: no .env is found
        env=env,
        capture_output=True,
        text=True,
        encoding="utf-8",
        timeout=120,
        check=False,
    )


def test_offline_sql_mode_is_refused(tmp_path: Path) -> None:
    result = _alembic(tmp_path, "upgrade", "head", "--sql")
    assert result.returncode != 0
    assert "offline (--sql) mod desteklenmez" in result.stderr
    assert "CREATE TABLE" not in result.stdout


def test_configured_sqlalchemy_url_is_refused(tmp_path: Path) -> None:
    """The ini file can never point Alembic at another server."""
    ini = tmp_path / "alembic.ini"
    ini.write_text(
        "[alembic]\n"
        f"script_location = {(REPO_ROOT / 'migrations').as_posix()}\n"
        f"prepend_sys_path = {REPO_ROOT.as_posix()}\n"
        "path_separator = os\n"
        "sqlalchemy.url = postgresql+psycopg://other:other-secret@localhost:5432/other_db\n",
        encoding="utf-8",
    )
    result = _alembic(tmp_path, "upgrade", "head", ini=ini)
    assert result.returncode != 0
    assert "sqlalchemy.url tanımlı" in result.stderr
    assert "other-secret" not in result.stderr + result.stdout


@pytest.mark.parametrize("name", ["DATABASE_URL", "PGHOSTADDR", "PGSERVICE"])
def test_steering_environment_stops_migration(tmp_path: Path, name: str) -> None:
    value = "postgresql://u:steer-secret@10.9.8.7/other"
    result = _alembic(
        tmp_path,
        "upgrade",
        "head",
        extra_env={name: value, "GITPULSE_DB_PASSWORD": FAKE_DB_PASSWORD},
    )
    assert result.returncode != 0
    assert "GitPulse migration durduruldu" in result.stderr
    assert name in result.stderr
    assert "steer-secret" not in result.stderr + result.stdout


def test_missing_password_stops_migration(tmp_path: Path) -> None:
    result = _alembic(tmp_path, "upgrade", "head")
    assert result.returncode != 0
    assert "GITPULSE_DB_PASSWORD tanımlı değil" in result.stderr


@pytest.mark.parametrize("value", ["localhost", "host.docker.internal", "10.0.0.5"])
def test_wrong_host_stops_migration_before_connecting(tmp_path: Path, value: str) -> None:
    """DB-05: normal mode never connects to localhost, host.docker.internal or an IP."""
    result = _alembic(
        tmp_path,
        "upgrade",
        "head",
        extra_env={"GITPULSE_DB_PASSWORD": FAKE_DB_PASSWORD, "GITPULSE_DB_HOST": value},
    )
    assert result.returncode != 0
    assert "GITPULSE_DB_HOST" in result.stderr
    assert FAKE_DB_PASSWORD not in result.stderr + result.stdout


def test_revision_chain_is_linear_and_readable() -> None:
    from alembic.config import Config
    from alembic.script import ScriptDirectory

    script = ScriptDirectory.from_config(Config(str(ALEMBIC_INI)))
    revisions = list(script.walk_revisions())
    assert [r.revision for r in revisions] == ["0002", "0001"]
    assert script.get_heads() == ["0002"]
    assert [r.down_revision for r in revisions] == ["0001", None]

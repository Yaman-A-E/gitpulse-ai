"""Disposable PostgreSQL 16 for DB integration tests (opt-in with ``pytest --gitpulse-db``).

Safety contract (docs/DATABASE_SCHEMA.md §8.3, docs/TEST_PLAN.md §2.1):

* Runs only after ``scripts/check_isolation.py`` reports PASS (local Docker Desktop, no
  steering variables, GitPulse resources provably owned).
* Refuses to start while an earlier test-DB container still exists; it never stops or
  removes anything it did not create in this run (leftovers are reported, not touched).
* One container per test session, from the same pinned image as the GitPulse ``db``:
  database ``gitpulse_test_db``, published only on ``127.0.0.1`` (random port), data in
  RAM (tmpfs), CPU/memory limits, ``--rm`` so stopping it removes it. Its name
  (``gitpulse-testdb-…``) stays outside the ``gitpulse-ai`` Compose namespace.
* A random password (containing ``@ : / %``) is created per run and handed to Docker via
  the environment, never on the command line. It is the ownership proof: a different
  server on that port cannot accept it.
* Only an exact allowlist of Docker commands is executed.
"""

from __future__ import annotations

import os
import re
import secrets
import subprocess
import time
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field

from pydantic import SecretStr

from app.db.target import TEST_DB_NAME, TEST_DB_USER, DatabaseTarget, ephemeral_test_target
from scripts import check_isolation

IMAGE = check_isolation.DB_IMAGE
ROLE_LABEL = "ai.gitpulse.role"
ROLE = "test-db"
RUN_LABEL = "ai.gitpulse.test-run"
NAME_PREFIX = "gitpulse-testdb-"
CONTAINER_PORT = "5432/tcp"
HEALTH_TIMEOUT_SECONDS = 120
_ID_RE = re.compile(r"^[0-9a-f]{64}$")
_PORT_RE = re.compile(r"^127\.0\.0\.1:(\d{4,5})$")


class EphemeralDatabaseBlocked(RuntimeError):
    """The safe preconditions are not met; nothing was started."""


@dataclass(frozen=True)
class EphemeralDatabase:
    container_id: str
    name: str
    run_id: str
    port: int
    password: SecretStr = field(repr=False)

    @property
    def target(self) -> DatabaseTarget:
        return ephemeral_test_target(self.port, self.password)


def _ensure_allowed(args: Sequence[str], own_id: str | None) -> None:
    """Exact allowlist of the Docker commands this helper may run."""
    verb = args[0] if args else ""
    if verb == "run":
        if args[1:3] != ["--rm", "--detach"] or args[-1] != IMAGE:
            raise AssertionError("unexpected docker run shape")
    elif verb == "ps":
        if list(args[1:5]) != ["-a", "--no-trunc", "--filter", f"label={ROLE_LABEL}={ROLE}"]:
            raise AssertionError("unexpected docker ps shape")
    elif verb == "container":
        if args[1] != "inspect" or own_id is None or args[-1] != own_id:
            raise AssertionError("docker container inspect only on the own container")
    elif verb == "port":
        if own_id is None or list(args[1:]) != [own_id, CONTAINER_PORT]:
            raise AssertionError("docker port only on the own container")
    elif verb == "stop":
        if own_id is None or list(args[1:]) != ["--time", "5", own_id]:
            raise AssertionError("docker stop only on the own container")
    else:
        raise AssertionError(f"docker {verb!r} is not allowed")


def _docker(
    args: list[str],
    *,
    own_id: str | None = None,
    env: Mapping[str, str] | None = None,
    timeout: int = 60,
) -> subprocess.CompletedProcess[str]:
    _ensure_allowed(args, own_id)
    return subprocess.run(  # noqa: S603 - allowlisted docker command
        ["docker", *args],  # noqa: S607 - docker CLI from PATH (Docker Desktop)
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        timeout=timeout,
        env=dict(env) if env is not None else None,
        check=False,
    )


def _preflight() -> None:
    report = check_isolation.run_preflight(check_isolation.build_context())
    if report.result is not check_isolation.Status.PASS:
        codes = [c["code"] for c in report.as_dict()["checks"] if c["status"] != "PASS"]
        raise EphemeralDatabaseBlocked(
            f"Docker ön kontrolü {report.result.value} ({', '.join(codes)}); "
            "test veritabanı başlatılmadı."
        )


def _refuse_leftovers() -> None:
    listed = _docker(
        ["ps", "-a", "--no-trunc", "--filter", f"label={ROLE_LABEL}={ROLE}", "--format",
         "{{.Names}}"]
    )  # fmt: skip
    if listed.returncode != 0:
        raise EphemeralDatabaseBlocked("Docker container listesi okunamadı.")
    names = [line.strip() for line in listed.stdout.splitlines() if line.strip()]
    if names:
        raise EphemeralDatabaseBlocked(
            "Önceki bir test veritabanı container'ı hâlâ var ("
            + ", ".join(names)
            + "). Otomatik dokunulmaz; sizin olduğundan eminseniz elle durdurun: "
            "docker stop <ad>"
        )


def _inspect(own_id: str, template: str) -> str | None:
    result = _docker(["container", "inspect", "--format", template, own_id], own_id=own_id)
    return result.stdout.strip() if result.returncode == 0 else None


def _wait_healthy(own_id: str) -> None:
    deadline = time.monotonic() + HEALTH_TIMEOUT_SECONDS
    while time.monotonic() < deadline:
        status = _inspect(own_id, "{{json .State.Health.Status}}")
        if status is None:
            raise EphemeralDatabaseBlocked("Test veritabanı container'ı beklenmedik biçimde durdu.")
        if status == '"healthy"':
            return
        time.sleep(1)
    raise EphemeralDatabaseBlocked("Test veritabanı zamanında hazır olmadı.")


def _published_port(own_id: str) -> int:
    result = _docker(["port", own_id, CONTAINER_PORT], own_id=own_id)
    lines = [line.strip() for line in result.stdout.splitlines() if line.strip()]
    if result.returncode != 0 or len(lines) != 1 or not (match := _PORT_RE.match(lines[0])):
        raise EphemeralDatabaseBlocked("Test veritabanı yalnız 127.0.0.1'de yayımlanmadı.")
    return int(match.group(1))


def start_ephemeral_database() -> EphemeralDatabase:
    _preflight()
    _refuse_leftovers()
    run_id = secrets.token_hex(8)
    name = NAME_PREFIX + run_id
    password = secrets.token_urlsafe(24) + "@:/%" + secrets.token_urlsafe(8)
    env = dict(os.environ)
    env["POSTGRES_PASSWORD"] = password
    args = [
        "run", "--rm", "--detach",
        "--name", name,
        "--label", f"{ROLE_LABEL}={ROLE}",
        "--label", f"{RUN_LABEL}={run_id}",
        "--publish", "127.0.0.1::5432",
        "--tmpfs", "/var/lib/postgresql/data:rw,size=256m",
        "--memory", "512m", "--cpus", "1",
        "--env", f"POSTGRES_DB={TEST_DB_NAME}",
        "--env", f"POSTGRES_USER={TEST_DB_USER}",
        "--env", "POSTGRES_PASSWORD",  # value comes from the environment, not argv
        "--health-cmd",
        f"pg_isready -h 127.0.0.1 -p 5432 -U {TEST_DB_USER} -d {TEST_DB_NAME}",
        "--health-interval", "1s", "--health-timeout", "3s", "--health-retries", "90",
        IMAGE,
    ]  # fmt: skip
    started = _docker(args, env=env, timeout=300)
    container_id = started.stdout.strip().splitlines()[-1] if started.stdout.strip() else ""
    if started.returncode != 0 or not _ID_RE.match(container_id):
        raise EphemeralDatabaseBlocked("Test veritabanı container'ı başlatılamadı.")
    try:
        labels = _inspect(container_id, f'{{{{index .Config.Labels "{RUN_LABEL}"}}}}')
        if labels != run_id:
            raise EphemeralDatabaseBlocked("Başlatılan container'ın etiketi doğrulanamadı.")
        _wait_healthy(container_id)
        port = _published_port(container_id)
    except BaseException:
        _stop(container_id, run_id)
        raise
    return EphemeralDatabase(container_id, name, run_id, port, SecretStr(password))


def _stop(container_id: str, run_id: str) -> None:
    # Stop only the container this run created (label re-checked); --rm removes it.
    if _inspect(container_id, f'{{{{index .Config.Labels "{RUN_LABEL}"}}}}') != run_id:
        return
    _docker(["stop", "--time", "5", container_id], own_id=container_id, timeout=60)
    deadline = time.monotonic() + 30
    while time.monotonic() < deadline and _inspect(container_id, "{{.Id}}") is not None:
        time.sleep(0.5)


def stop_ephemeral_database(database: EphemeralDatabase) -> None:
    _stop(database.container_id, database.run_id)

"""The disposable test-DB helper can only run its own, allowlisted Docker commands.

No Docker is used here: subprocess and the preflight are replaced by fakes.
"""

from __future__ import annotations

import subprocess
from typing import Any

import pytest

from scripts import check_isolation
from tests.support import ephemeral_db as helper

pytestmark = pytest.mark.unit

OWN = "a" * 64
OTHER = "b" * 64


@pytest.mark.parametrize(
    "args",
    [
        ["rm", "-f", OWN],
        ["volume", "prune", "-f"],
        ["system", "prune"],
        ["stop", "--time", "5", OTHER],
        ["container", "inspect", "--format", "{{.Id}}", OTHER],
        ["port", OTHER, "5432/tcp"],
        ["run", "--detach", "postgres:16"],  # no --rm / not the pinned image
        ["compose", "down", "-v"],
        ["exec", OWN, "psql"],
    ],
)
def test_disallowed_docker_commands_are_rejected(args: list[str]) -> None:
    with pytest.raises(AssertionError):
        helper._ensure_allowed(args, OWN)


def test_own_container_commands_are_allowed() -> None:
    helper._ensure_allowed(["stop", "--time", "5", OWN], OWN)
    helper._ensure_allowed(["port", OWN, "5432/tcp"], OWN)
    helper._ensure_allowed(["container", "inspect", "--format", "{{.Id}}", OWN], OWN)
    helper._ensure_allowed(["run", "--rm", "--detach", "--name", "x", helper.IMAGE], None)


class _Report:
    def __init__(self, result: check_isolation.Status) -> None:
        self.result = result

    def as_dict(self) -> dict[str, Any]:
        return {"checks": [{"code": "PRE-09", "status": "FAIL"}]}


def test_nothing_starts_without_a_preflight_pass(monkeypatch: pytest.MonkeyPatch) -> None:
    calls: list[list[str]] = []
    monkeypatch.setattr(check_isolation, "build_context", lambda: object())
    monkeypatch.setattr(
        check_isolation, "run_preflight", lambda _ctx: _Report(check_isolation.Status.FAIL)
    )
    monkeypatch.setattr(helper, "_docker", lambda args, **_: calls.append(args))
    with pytest.raises(helper.EphemeralDatabaseBlocked) as excinfo:
        helper.start_ephemeral_database()
    assert "PRE-09" in str(excinfo.value)
    assert calls == []


def test_leftover_test_container_blocks_and_is_not_touched(monkeypatch: pytest.MonkeyPatch) -> None:
    calls: list[list[str]] = []

    def fake_docker(args: list[str], **_: Any) -> subprocess.CompletedProcess[str]:
        calls.append(args)
        return subprocess.CompletedProcess(args, 0, "gitpulse-testdb-0011223344556677\n", "")

    monkeypatch.setattr(helper, "_preflight", lambda: None)
    monkeypatch.setattr(helper, "_docker", fake_docker)
    with pytest.raises(helper.EphemeralDatabaseBlocked) as excinfo:
        helper.start_ephemeral_database()
    assert "gitpulse-testdb-0011223344556677" in str(excinfo.value)
    assert [c[0] for c in calls] == ["ps"]  # only the read-only listing ran


def test_password_is_passed_through_the_environment_not_argv(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    seen: dict[str, Any] = {}

    def fake_docker(args: list[str], **kwargs: Any) -> subprocess.CompletedProcess[str]:
        if args[0] == "ps":
            return subprocess.CompletedProcess(args, 0, "", "")
        seen["args"], seen["env"] = args, kwargs.get("env")
        return subprocess.CompletedProcess(args, 1, "", "refused by fake")

    monkeypatch.setattr(helper, "_preflight", lambda: None)
    monkeypatch.setattr(helper, "_docker", fake_docker)
    with pytest.raises(helper.EphemeralDatabaseBlocked):
        helper.start_ephemeral_database()
    password = seen["env"]["POSTGRES_PASSWORD"]
    assert len(password) >= 24 and all(ch in password for ch in "@:/%")
    assert not any(password in arg for arg in seen["args"])
    assert "POSTGRES_PASSWORD" in seen["args"]
    args = seen["args"]
    assert args[:3] == ["run", "--rm", "--detach"]
    assert "127.0.0.1::5432" in args
    assert args[args.index("--name") + 1].startswith("gitpulse-testdb-")
    assert not args[args.index("--name") + 1].startswith("gitpulse-ai")
    assert any(a.startswith("/var/lib/postgresql/data") for a in args)  # tmpfs, no volume
    assert "--volume" not in args and "-v" not in args
    assert args[-1] == check_isolation.DB_IMAGE

"""Repository API contract without a database (WP-06; API_CONTRACT §3, TEST_PLAN API 02-04).

GitHub is the network-free fake; the database step of ``POST`` is replaced by an
in-memory stand-in so status codes, bodies and error mapping can be checked here. The
same flows against a real (disposable) PostgreSQL live in
``tests/integration/test_repositories_db.py``.
"""

from __future__ import annotations

import socket
from collections.abc import Iterator
from datetime import UTC, datetime
from typing import Any, ClassVar, cast

import httpx2
import pytest
from fastapi import Request
from fastapi.testclient import TestClient
from pydantic import SecretStr

from app.api.repositories import get_repository_service
from app.core.config import Settings
from app.db.session import Database
from app.db.target import ephemeral_test_target
from app.integrations.github_models import GitHubRepository
from app.main import create_app
from app.schemas.common import Caps
from app.schemas.repositories import RepositoryResponse
from app.services.repository_service import RepositoryService
from app.services.system_status import UnconfiguredDatabaseProbe
from tests.conftest import FAKE_GITHUB_TOKEN, assert_no_secret
from tests.support.fake_github import (
    REPO_ID,
    FakeGitHub,
    json_response,
    make_client,
    repo_payload,
)

pytestmark = pytest.mark.api

BASE = "http://127.0.0.1:8001"
REPO_PATH = "/repos/octo-org/hello-world"
CAPS = Caps(commits=1000, pull_requests=500, issues=500)
ADDED = datetime(2026, 11, 20, 16, 40, 0, 123456, tzinfo=UTC)
RESPONSE_KEYS = {
    "id", "github_id", "full_name", "owner", "name", "default_branch", "html_url",
    "added_at", "last_successful_sync_at", "sync_status", "data_partial",
}  # fmt: skip


class InMemoryStore(RepositoryService):
    """Replaces only the database step; parsing and GitHub verification stay real."""

    saved: ClassVar[dict[int, RepositoryResponse]] = {}

    def _store(self, repo: GitHubRepository) -> tuple[RepositoryResponse, bool]:
        created = repo.github_id not in self.saved
        dto = RepositoryResponse(
            id=self.saved[repo.github_id].id if not created else len(self.saved) + 1,
            github_id=repo.github_id,
            full_name=repo.full_name,
            owner=repo.owner,
            name=repo.name,
            default_branch=repo.default_branch,
            html_url=repo.html_url,
            added_at=ADDED,
            last_successful_sync_at=None,
            sync_status="never_synced",
            data_partial=False,
        )
        self.saved[repo.github_id] = dto
        return dto, created


@pytest.fixture
def fake() -> FakeGitHub:
    return FakeGitHub()


@pytest.fixture
def api(fake: FakeGitHub, secret_settings: Settings) -> Iterator[TestClient]:
    InMemoryStore.saved = {}
    app = create_app(
        settings=secret_settings,
        database_probe=UnconfiguredDatabaseProbe(),
        github_client=make_client(fake, token=FAKE_GITHUB_TOKEN),
    )

    def service(request: Request) -> RepositoryService:
        return InMemoryStore(
            database=cast(Database, object()),
            github=request.app.state.github_client,
            caps=CAPS,
        )

    app.dependency_overrides[get_repository_service] = service
    with TestClient(app, base_url=BASE) as client:
        yield client


def _assert_error(response: Any, status: int, code: str) -> dict[str, Any]:
    assert response.status_code == status, response.text
    body = response.json()
    assert set(body) == {"code", "message", "retryable", "details"}
    assert body["code"] == code
    assert_no_secret(response.text)
    return cast(dict[str, Any], body)


# ------------------------------------------------------------------ POST success / idempotency


def test_add_public_repository_then_add_again(api: TestClient, fake: FakeGitHub) -> None:
    fake.add(REPO_PATH, json_response(repo_payload()))
    first = api.post("/api/repositories", json={"repository": "octo-org/hello-world"})
    assert first.status_code == 201, first.text
    body = first.json()
    assert set(body) == RESPONSE_KEYS
    assert body["github_id"] == REPO_ID and isinstance(body["github_id"], int)
    assert body["added_at"] == "2026-11-20T16:40:00Z"
    assert (body["sync_status"], body["data_partial"]) == ("never_synced", False)

    again = api.post(
        "/api/repositories", json={"repository": "https://github.com/octo-org/hello-world.git"}
    )
    assert again.status_code == 200
    assert again.json()["id"] == body["id"]
    # The user's text was only parsed: every request went to the fixed GitHub API path.
    assert [str(r.url) for r in fake.requests] == [f"https://api.github.com{REPO_PATH}"] * 2


# ------------------------------------------------------------------ input validation


@pytest.mark.parametrize(
    "payload",
    [
        {},
        {"repository": "octo-org/hello-world", "extra": 1},
        {"repo": "octo-org/hello-world"},
        {"repository": 123},
        {"repository": None},
        {"repository": ["octo-org/hello-world"]},
        {"repository": "o/" + "r" * 299},
    ],
)
def test_malformed_body_is_a_validation_error(
    api: TestClient, fake: FakeGitHub, payload: dict[str, Any]
) -> None:
    body = _assert_error(api.post("/api/repositories", json=payload), 422, "VALIDATION_ERROR")
    assert "octo-org" not in str(body["details"])  # submitted values are never echoed
    assert fake.requests == []


def test_non_json_body_is_a_validation_error(api: TestClient, fake: FakeGitHub) -> None:
    response = api.post(
        "/api/repositories", content=b"octo-org/hello-world", headers={"content-type": "text/plain"}
    )
    _assert_error(response, 422, "VALIDATION_ERROR")
    assert fake.requests == []


@pytest.mark.parametrize(
    ("raw", "reason"),
    [
        ("", "empty"),
        ("https://evil.example/octo-org/hello-world", "unsupported_host"),
        ("http://github.com/octo-org/hello-world", "unsupported_scheme"),
        ("https://github.com/octo-org/hello-world/tree/main", "extra_path"),
        ("https://github.com/octo-org/hello-world?x=1", "query_or_fragment"),
        ("http://169.254.169.254/latest/meta-data", "unsupported_scheme"),
        ("octo-org/..", "invalid_name"),
    ],
)
def test_invalid_repository_identifier_is_400_without_any_request(
    api: TestClient, fake: FakeGitHub, raw: str, reason: str
) -> None:
    body = _assert_error(
        api.post("/api/repositories", json={"repository": raw}), 400, "INVALID_REPOSITORY_INPUT"
    )
    assert body["details"] == {"field": "repository", "reason": reason}
    assert body["retryable"] is False
    assert fake.requests == []


# ------------------------------------------------------------------ GitHub outcomes


@pytest.mark.parametrize(
    ("reply", "status", "code", "retryable"),
    [
        (json_response(repo_payload(private=True)), 404, "GITHUB_REPOSITORY_UNAVAILABLE", False),
        (json_response({"message": "Not Found"}, 404), 404, "GITHUB_REPOSITORY_UNAVAILABLE", False),
        (json_response({"message": "Bad credentials"}, 401), 502, "GITHUB_AUTH_FAILED", False),
        (json_response({"message": "x"}, 422), 502, "GITHUB_UPSTREAM_ERROR", False),
        (httpx2.Response(200, content=b"not json"), 502, "GITHUB_UPSTREAM_ERROR", False),
    ],
)
def test_github_failures_map_to_contract_errors(
    api: TestClient,
    fake: FakeGitHub,
    reply: httpx2.Response,
    status: int,
    code: str,
    retryable: bool,
) -> None:
    fake.add(REPO_PATH, reply)
    body = _assert_error(
        api.post("/api/repositories", json={"repository": "octo-org/hello-world"}), status, code
    )
    assert body["retryable"] is retryable
    assert InMemoryStore.saved == {}  # nothing invented or stored


def test_github_rate_limit_is_429_with_retry_after(api: TestClient, fake: FakeGitHub) -> None:
    reset = int(datetime(2026, 11, 20, 12, 10, tzinfo=UTC).timestamp())
    fake.add(
        REPO_PATH,
        json_response(
            {"message": "API rate limit exceeded"},
            403,
            {"x-ratelimit-remaining": "0", "x-ratelimit-reset": str(reset)},
        ),
    )
    response = api.post("/api/repositories", json={"repository": "octo-org/hello-world"})
    body = _assert_error(response, 429, "GITHUB_RATE_LIMITED")
    assert body["retryable"] is True
    assert body["details"]["reset_at"] == "2026-11-20T12:10:00Z"
    assert response.headers["retry-after"] == "600"


@pytest.mark.parametrize(
    ("error", "status", "code"),
    [
        (httpx2.ReadTimeout("slow"), 504, "UPSTREAM_TIMEOUT"),
        (httpx2.ConnectError("down"), 502, "GITHUB_UPSTREAM_ERROR"),
    ],
)
def test_github_down_or_slow(
    api: TestClient, fake: FakeGitHub, error: Exception, status: int, code: str
) -> None:
    fake.add(REPO_PATH, error)
    body = _assert_error(
        api.post("/api/repositories", json={"repository": "octo-org/hello-world"}), status, code
    )
    assert body["retryable"] is True


def test_huge_github_id_is_refused(api: TestClient, fake: FakeGitHub) -> None:
    fake.add(REPO_PATH, json_response(repo_payload(id=2**53)))
    body = _assert_error(
        api.post("/api/repositories", json={"repository": "octo-org/hello-world"}),
        502,
        "GITHUB_UPSTREAM_ERROR",
    )
    assert body["details"]["field"] == "github_id_out_of_range"


# ------------------------------------------------------------------ same-origin guard


def test_cross_origin_post_is_refused_before_anything_happens(
    api: TestClient, fake: FakeGitHub
) -> None:
    response = api.post(
        "/api/repositories",
        json={"repository": "octo-org/hello-world"},
        headers={"origin": "https://evil.example"},
    )
    body = _assert_error(response, 403, "ORIGIN_NOT_ALLOWED")
    assert body["details"] == {"reason": "origin_mismatch"}
    assert fake.requests == []


def test_same_origin_post_is_accepted(api: TestClient, fake: FakeGitHub) -> None:
    fake.add(REPO_PATH, json_response(repo_payload()))
    response = api.post(
        "/api/repositories",
        json={"repository": "octo-org/hello-world"},
        headers={"origin": BASE, "sec-fetch-site": "same-origin"},
    )
    assert response.status_code == 201


def test_cross_origin_get_is_not_blocked_by_the_guard(api: TestClient) -> None:
    response = api.get("/api/health", headers={"origin": "https://evil.example"})
    assert response.status_code == 503  # the usual health answer, not 403


# ------------------------------------------------------------------ parameters


@pytest.mark.parametrize(
    "path",
    [
        "/api/repositories?page=0",
        "/api/repositories?page=100001",
        "/api/repositories?per_page=0",
        "/api/repositories?per_page=101",
        "/api/repositories?q=" + "x" * 101,
        "/api/repositories/0",
        "/api/repositories/-1",
        "/api/repositories/abc",
        "/api/repositories/9223372036854775808",
    ],
)
def test_invalid_parameters_are_validation_errors(api: TestClient, path: str) -> None:
    _assert_error(api.get(path), 422, "VALIDATION_ERROR")


# ------------------------------------------------------------------ no database configured


def test_without_database_every_endpoint_is_503_and_github_is_not_called(
    fake: FakeGitHub, make_settings: Any
) -> None:
    app = create_app(
        settings=make_settings(),
        database_probe=UnconfiguredDatabaseProbe(),
        github_client=make_client(fake),
    )
    with TestClient(app, base_url=BASE) as client:
        for response in (
            client.post("/api/repositories", json={"repository": "octo-org/hello-world"}),
            client.get("/api/repositories"),
            client.get("/api/repositories/1"),
        ):
            body = _assert_error(response, 503, "DATABASE_UNAVAILABLE")
            assert body["details"] == {"reason": "not_configured"}
    assert fake.requests == []


def test_unreachable_database_is_503_unreachable(
    fake: FakeGitHub, secret_settings: Settings
) -> None:
    """A closed localhost port stands in for a stopped database (no Docker needed)."""
    with socket.socket() as probe:
        probe.bind(("127.0.0.1", 0))
        port = probe.getsockname()[1]
    database = Database.connect_to(ephemeral_test_target(port, SecretStr("p" * 32)))
    fake.add(REPO_PATH, json_response(repo_payload()))
    app = create_app(settings=secret_settings, database=database, github_client=make_client(fake))
    with TestClient(app, base_url=BASE) as client:
        for response in (
            client.get("/api/repositories"),
            client.get("/api/repositories/1"),
            client.post("/api/repositories", json={"repository": "octo-org/hello-world"}),
        ):
            body = _assert_error(response, 503, "DATABASE_UNAVAILABLE")
            assert body["details"] == {"reason": "unreachable"}
            assert "p" * 32 not in response.text


def test_openapi_lists_the_three_repository_operations(api: TestClient) -> None:
    paths = api.get("/openapi.json").json()["paths"]
    assert set(paths["/api/repositories"]) == {"get", "post"}
    assert set(paths["/api/repositories/{id}"]) == {"get"}

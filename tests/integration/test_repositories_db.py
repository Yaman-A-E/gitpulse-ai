"""Repository API and data access on the disposable test PostgreSQL (``pytest --gitpulse-db``).

WP-06; TEST_PLAN API 02-04, GH-F01, AT-01, FR-001-FR-007. GitHub is the network-free fake;
the database is the real, migrated, disposable test server. Every test starts and ends
with empty ``repositories``/``sync_runs`` tables.
"""

from __future__ import annotations

import threading
from collections.abc import Iterator
from datetime import UTC, datetime, timedelta
from typing import Any

import pytest
from alembic import command
from alembic.config import Config
from fastapi.testclient import TestClient
from psycopg.types.json import Jsonb
from sqlalchemy import text

from app.core.config import Settings
from app.db.repositories import repository_store as store
from app.db.session import Database
from app.integrations.github_models import GitHubRepository
from app.main import create_app
from tests.conftest import REPO_ROOT
from tests.support.ephemeral_db import EphemeralDatabase
from tests.support.fake_github import FakeGitHub, json_response, make_client, repo_payload

pytestmark = pytest.mark.integration

BASE = "http://127.0.0.1:8001"


@pytest.fixture(scope="module")
def repo_db(ephemeral_db: EphemeralDatabase) -> Iterator[Database]:
    cfg = Config(str(REPO_ROOT / "alembic.ini"))
    cfg.attributes["gitpulse_target"] = ephemeral_db.target
    command.upgrade(cfg, "head")
    database = Database.connect_to(ephemeral_db.target)
    try:
        yield database
    finally:
        database.dispose()


def _wipe(database: Database) -> None:
    with database.session_scope() as session:
        session.execute(text("DELETE FROM sync_runs"))
        session.execute(text("DELETE FROM repositories"))


@pytest.fixture(autouse=True)
def clean(repo_db: Database) -> Iterator[None]:
    _wipe(repo_db)
    yield
    _wipe(repo_db)


@pytest.fixture
def fake() -> FakeGitHub:
    return FakeGitHub()


@pytest.fixture
def api(repo_db: Database, fake: FakeGitHub, secret_settings: Settings) -> Iterator[TestClient]:
    app = create_app(settings=secret_settings, database=repo_db, github_client=make_client(fake))
    with TestClient(app, base_url=BASE) as client:
        yield client


def _github(github_id: int, owner: str, name: str, branch: str = "main") -> dict[str, Any]:
    return repo_payload(
        id=github_id,
        name=name,
        full_name=f"{owner}/{name}",
        owner={"login": owner, "id": 1},
        html_url=f"https://github.com/{owner}/{name}",
        default_branch=branch,
    )


def _dto(github_id: int, owner: str, name: str) -> GitHubRepository:
    return GitHubRepository(
        github_id=github_id,
        owner=owner,
        name=name,
        full_name=f"{owner}/{name}",
        default_branch="main",
        html_url=f"https://github.com/{owner}/{name}",
        is_private=False,
    )


def _count(database: Database) -> int:
    with database.session_scope() as session:
        return int(session.execute(text("SELECT count(*) FROM repositories")).scalar_one())


# ------------------------------------------------------------------ AT-01 / API 02-04


def test_two_repositories_are_added_listed_and_opened_separately(
    api: TestClient, fake: FakeGitHub, repo_db: Database
) -> None:
    fake.add(
        "/repos/octo-org/hello-world", json_response(_github(1296269, "octo-org", "hello-world"))
    )
    fake.add("/repos/other/second", json_response(_github(42, "other", "second")))
    first = api.post("/api/repositories", json={"repository": "octo-org/hello-world"})
    second = api.post("/api/repositories", json={"repository": "https://github.com/other/second"})
    assert (first.status_code, second.status_code) == (201, 201)
    a, b = first.json(), second.json()
    assert a["id"] != b["id"] and _count(repo_db) == 2

    listing = api.get("/api/repositories").json()
    assert [item["full_name"] for item in listing["items"]] == [
        "other/second",
        "octo-org/hello-world",
    ]
    assert listing["pagination"] == {"page": 1, "per_page": 20, "total_items": 2, "total_pages": 1}

    for created in (a, b):
        detail = api.get(f"/api/repositories/{created['id']}")
        assert detail.status_code == 200
        body = detail.json()
        assert (body["id"], body["github_id"]) == (created["id"], created["github_id"])
        assert body["latest_sync_run"] is None
        coverage = body["coverage"]
        assert coverage["sync_status"] == "never_synced"
        assert coverage["data_cutoff_at"] is None and coverage["window_from"] is None
        assert coverage["caps"] == {"commits": 1000, "pull_requests": 500, "issues": 500}
        assert coverage["default_branch_only"] is True

    missing = api.get(f"/api/repositories/{max(a['id'], b['id']) + 1000}")
    assert missing.status_code == 404 and missing.json()["code"] == "REPOSITORY_NOT_FOUND"


def test_url_variants_of_one_repository_create_one_row(
    api: TestClient, fake: FakeGitHub, repo_db: Database
) -> None:
    """GH-F01: different spellings, one GitHub id, one row, same local id."""
    fake.add(
        "/repos/octo-org/hello-world", json_response(_github(1296269, "octo-org", "hello-world"))
    )
    fake.add(
        "/repos/Octo-Org/Hello-World", json_response(_github(1296269, "octo-org", "hello-world"))
    )
    variants = [
        "octo-org/hello-world",
        "https://github.com/octo-org/hello-world.git",
        "github.com/Octo-Org/Hello-World/",
        "https://www.github.com/octo-org/hello-world",
    ]
    responses = [api.post("/api/repositories", json={"repository": v}) for v in variants]
    assert [r.status_code for r in responses] == [201, 200, 200, 200]
    assert len({r.json()["id"] for r in responses}) == 1
    assert _count(repo_db) == 1


def test_readding_refreshes_github_metadata_but_keeps_local_identity(
    api: TestClient, fake: FakeGitHub, repo_db: Database
) -> None:
    fake.add(
        "/repos/octo-org/hello-world", json_response(_github(1296269, "octo-org", "hello-world"))
    )
    first = api.post("/api/repositories", json={"repository": "octo-org/hello-world"}).json()
    # Renamed on GitHub and default branch changed: same permanent GitHub id.
    fake.add(
        "/repos/octo-org/renamed", json_response(_github(1296269, "octo-org", "renamed", "trunk"))
    )
    again = api.post("/api/repositories", json={"repository": "octo-org/renamed"})
    assert again.status_code == 200
    body = again.json()
    assert (body["id"], body["added_at"]) == (first["id"], first["added_at"])
    assert (body["full_name"], body["default_branch"]) == ("octo-org/renamed", "trunk")
    assert body["html_url"] == "https://github.com/octo-org/renamed"
    assert _count(repo_db) == 1


def test_failed_github_check_stores_nothing(
    api: TestClient, fake: FakeGitHub, repo_db: Database
) -> None:
    fake.add(
        "/repos/octo-org/secret",
        json_response(_github(7, "octo-org", "secret") | {"private": True}),
    )
    fake.add("/repos/octo-org/missing", json_response({"message": "Not Found"}, 404))
    for name in ("secret", "missing"):
        response = api.post("/api/repositories", json={"repository": f"octo-org/{name}"})
        assert response.status_code == 404
        assert response.json()["code"] == "GITHUB_REPOSITORY_UNAVAILABLE"
    assert _count(repo_db) == 0


# ------------------------------------------------------------------ list: order, pages, search


def test_pagination_and_literal_search(api: TestClient, repo_db: Database) -> None:
    with repo_db.session_scope() as session:
        for github_id, name in ((1, "a_b"), (2, "axb"), (3, "c"), (4, "100%")):
            store.upsert_repository(session, _dto(github_id, "o", name.replace("%", "pct")))
    page1 = api.get("/api/repositories?per_page=2").json()
    page2 = api.get("/api/repositories?per_page=2&page=2").json()
    page3 = api.get("/api/repositories?per_page=2&page=3").json()
    assert page1["pagination"] == {"page": 1, "per_page": 2, "total_items": 4, "total_pages": 2}
    ids = [i["id"] for i in page1["items"] + page2["items"]]
    assert ids == sorted(ids, reverse=True)  # same transaction: same created_at, id DESC
    assert page3["items"] == [] and page3["pagination"]["total_items"] == 4

    underscore = api.get("/api/repositories", params={"q": "a_b"}).json()
    assert [i["name"] for i in underscore["items"]] == ["a_b"]  # "_" is not a wildcard
    assert api.get("/api/repositories", params={"q": "%"}).json()["items"] == []
    assert api.get("/api/repositories", params={"q": "  "}).json()["pagination"]["total_items"] == 4
    assert (
        api.get("/api/repositories", params={"q": "O/A"}).json()["pagination"]["total_items"] == 2
    )


def test_empty_list(api: TestClient) -> None:
    body = api.get("/api/repositories").json()
    assert body == {
        "items": [],
        "pagination": {"page": 1, "per_page": 20, "total_items": 0, "total_pages": 0},
    }


# ------------------------------------------------------------------ sync status / coverage (FR-007)


def _run(
    database: Database, repository_id: int, status: str, created: datetime, **extra: Any
) -> int:
    values: dict[str, Any] = {
        "repository_id": repository_id,
        "status": status,
        "created_at": created,
    }
    if status not in ("queued", "running"):
        values["finished_at"] = created + timedelta(minutes=1)
    values.update(extra)
    cols = ", ".join(values)
    params = ", ".join(f":{k}" for k in values)
    with database.session_scope() as session:
        sql = f"INSERT INTO sync_runs ({cols}) VALUES ({params}) RETURNING id"  # noqa: S608
        return int(session.execute(text(sql), values).scalar_one())


def test_sync_status_and_coverage_come_from_stored_runs(api: TestClient, repo_db: Database) -> None:
    with repo_db.session_scope() as session:
        repo_id = store.upsert_repository(session, _dto(5, "o", "synced")).repository.id
        other_id = store.upsert_repository(session, _dto(6, "o", "never")).repository.id
        session.execute(
            text(
                "UPDATE repositories SET last_successful_sync_at = :t, sync_completeness = :c "
                "WHERE id = :id"
            ),
            {
                "t": datetime(2026, 11, 20, 16, 30, tzinfo=UTC),
                "c": Jsonb(
                    {
                        "window_from": "2026-08-22T00:00:00Z",
                        "window_to": "2026-11-20T16:30:00Z",
                        "missing_sections": ["issues", "unknown_section"],
                        "caps": {"commits": 900, "pull_requests": 400, "issues": 300},
                        "notes": ["requested_period_outside_sync_window", 5],
                    }
                ),
                "id": repo_id,
            },
        )
    t0 = datetime(2026, 11, 20, 16, 0, tzinfo=UTC)
    cutoff = datetime(2026, 11, 20, 16, 30, tzinfo=UTC)
    _run(repo_db, repo_id, "success", t0, data_cutoff_at=cutoff)
    failed_id = _run(
        repo_db, repo_id, "failed", t0 + timedelta(hours=1), error_code="GITHUB_UPSTREAM_ERROR"
    )

    items = {i["id"]: i for i in api.get("/api/repositories").json()["items"]}
    assert (items[repo_id]["sync_status"], items[repo_id]["data_partial"]) == ("failed", False)
    assert items[other_id]["sync_status"] == "never_synced"

    detail = api.get(f"/api/repositories/{repo_id}").json()
    assert detail["latest_sync_run"]["id"] == failed_id
    assert detail["latest_sync_run"]["status"] == "failed"
    coverage = detail["coverage"]
    assert coverage["data_cutoff_at"] == "2026-11-20T16:30:00Z"  # from the last usable run
    assert coverage["last_successful_sync_at"] == "2026-11-20T16:30:00Z"
    assert (coverage["window_from"], coverage["window_to"]) == (
        "2026-08-22T00:00:00Z",
        "2026-11-20T16:30:00Z",
    )
    assert coverage["missing_sections"] == ["issues"]
    assert coverage["caps"] == {"commits": 900, "pull_requests": 400, "issues": 300}
    assert coverage["notes"] == ["requested_period_outside_sync_window"]

    _run(
        repo_db, repo_id, "partial", t0 + timedelta(hours=2), is_partial=True, data_cutoff_at=cutoff
    )
    detail = api.get(f"/api/repositories/{repo_id}").json()
    assert (detail["sync_status"], detail["data_partial"]) == ("partial", True)
    assert detail["coverage"]["data_partial"] is True

    _run(repo_db, repo_id, "running", t0 + timedelta(hours=3))
    assert api.get(f"/api/repositories/{repo_id}").json()["sync_status"] == "running"


# ------------------------------------------------------------------ concurrency (DB-14 style)


def test_concurrent_add_of_the_same_repository_leaves_one_row(repo_db: Database) -> None:
    results: list[bool] = []
    errors: list[BaseException] = []
    barrier = threading.Barrier(4)

    def worker() -> None:
        try:
            barrier.wait()
            with repo_db.session_scope() as session:
                results.append(store.upsert_repository(session, _dto(77, "o", "race")).created)
        except BaseException as exc:  # pragma: no cover - reported below
            errors.append(exc)

    threads = [threading.Thread(target=worker) for _ in range(4)]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join()
    assert errors == []
    assert sorted(results) == [False, False, False, True]
    assert _count(repo_db) == 1

"""Timeline and compare on the disposable test PostgreSQL (``pytest --gitpulse-db``).

WP-15; FR-033, FR-034, FR-038, FR-039, TEST_PLAN UNIT-AN-06, API 08/10, AT-06.
"""

from __future__ import annotations

import time
from collections.abc import Iterator
from datetime import UTC, datetime, timedelta
from typing import Any

import pytest
from alembic import command
from alembic.config import Config
from fastapi.testclient import TestClient
from sqlalchemy import text

from app.db.repositories import relation_store
from app.db.session import Database
from app.domain.enums import SyncStatus
from app.main import create_app
from tests.conftest import REPO_ROOT, SettingsFactory
from tests.integration.test_analytics_db import OTHER, REPO, _commit, _issue, _pr, _seed
from tests.support.ephemeral_db import EphemeralDatabase
from tests.support.fake_github import FakeGitHub, issue_payload, make_client, pr_payload, sha

pytestmark = pytest.mark.integration

PERIOD = {"date_from": "2026-11-02", "date_to": "2026-11-15"}  # previous: 10-19 .. 11-01


@pytest.fixture(scope="module")
def tl_db(ephemeral_db: EphemeralDatabase) -> Iterator[Database]:
    cfg = Config(str(REPO_ROOT / "alembic.ini"))
    cfg.attributes["gitpulse_target"] = ephemeral_db.target
    command.upgrade(cfg, "head")
    database = Database.connect_to(ephemeral_db.target)
    try:
        yield database
    finally:
        database.dispose()


_TABLES = ("issue_pr_links", "pr_commit_links", "issues", "pull_requests", "commits",
           "sync_runs", "repositories")  # fmt: skip


def _wipe(database: Database) -> None:
    with database.session_scope() as session:
        for table in _TABLES:
            session.execute(text(f"DELETE FROM {table}"))  # noqa: S608 - fixed table names


@pytest.fixture(autouse=True)
def clean(tl_db: Database) -> Iterator[None]:
    _wipe(tl_db)
    yield
    _wipe(tl_db)


@pytest.fixture
def api(tl_db: Database, make_settings: SettingsFactory) -> Iterator[TestClient]:
    client = make_client(FakeGitHub())
    app = create_app(settings=make_settings(), database=tl_db, github_client=client)
    with TestClient(app) as test_client:
        yield test_client


def _get(api: TestClient, repo_id: int, endpoint: str, **params: Any) -> dict[str, Any]:
    response = api.get(f"/api/repositories/{repo_id}/{endpoint}", params={**PERIOD, **params})
    assert response.status_code == 200, response.text
    body: dict[str, Any] = response.json()
    return body


def _ids(body: dict[str, Any]) -> list[str]:
    return [item["event_id"] for item in body["items"]]


def _story(database: Database) -> int:
    commits = [
        _commit(1, "2026-11-01T23:59:59Z"),  # before the period
        _commit(2, "2026-11-02T00:00:00Z"),  # first instant
        _commit(3, "2026-11-15T23:59:59Z"),  # last second
        _commit(4, "2026-11-16T00:00:00Z"),  # after the period
    ]
    commits[1]["commit"]["message"] = "Fix login\n\n<!-- t -->Token   expired."
    prs = [
        _pr(1, created="2026-11-03T00:00:00Z", merged="2026-11-05T00:00:00Z", state="closed"),
        _pr(2, created="2026-11-04T00:00:00Z", closed="2026-11-06T00:00:00Z", state="closed"),
        _pr(3, created="2026-10-01T00:00:00Z"),  # opened before the period
    ]
    issues = [
        _issue(10, created="2026-10-20T00:00:00Z", closed="2026-11-07T00:00:00Z"),
        _issue(11, created="2026-11-08T00:00:00Z"),
    ]
    return _seed(database, REPO, commits=commits, prs=prs, issues=issues)


# ------------------------------------------------------------------ FR-033 events


def test_recorded_events_newest_first_inside_the_utc_period(
    tl_db: Database, api: TestClient
) -> None:
    repo_id = _story(tl_db)
    body = _get(api, repo_id, "timeline")
    assert _ids(body) == [
        f"commit:{sha(3)}:committed",
        "issue:11:opened",
        "issue:10:closed",
        "pr:2:closed",
        "pr:1:merged",  # merged only: no additional pr:1:closed
        "pr:2:opened",
        "pr:1:opened",
        f"commit:{sha(2)}:committed",
    ]
    assert body["pagination"] == {"page": 1, "per_page": 20, "total_items": 8, "total_pages": 1}
    assert body["period"] == {**PERIOD, "timezone": "UTC"}
    merged = body["items"][4]
    assert merged == {
        "event_id": "pr:1:merged", "type": "pull_request", "event_kind": "merged",
        "event_at": "2026-11-05T00:00:00Z", "title": "PR 1", "summary": merged["summary"],
        "evidence_id": "pr:1", "html_url": "https://github.com/octo-org/hello-world/pull/1",
        "relations": [],
    }  # fmt: skip
    first_commit = body["items"][-1]
    assert (first_commit["title"], first_commit["summary"]) == ("Fix login", "Token expired.")
    assert len(set(_ids(body))) == 8


@pytest.mark.parametrize(
    ("kind", "count"), [("commit", 2), ("pull_request", 4), ("issue", 2), ("all", 8)]
)
def test_type_filter(tl_db: Database, api: TestClient, kind: str, count: int) -> None:
    body = _get(api, _story(tl_db), "timeline", type=kind)
    assert body["pagination"]["total_items"] == len(body["items"]) == count
    assert kind == "all" or {item["type"] for item in body["items"]} == {kind}


def test_pages_are_stable_when_many_events_share_one_instant(
    tl_db: Database, api: TestClient
) -> None:
    same = "2026-11-10T12:00:00Z"
    repo_id = _seed(
        tl_db, REPO,
        commits=[_commit(n, same) for n in range(1, 8)],
        prs=[_pr(n, created=same, merged=same, state="closed") for n in range(1, 5)],
        issues=[_issue(n, created=same, closed=same) for n in range(20, 23)],
    )  # fmt: skip
    everything = _ids(_get(api, repo_id, "timeline", per_page=100))
    assert len(everything) == len(set(everything)) == 7 + 8 + 6
    paged: list[str] = []
    for page in range(1, 6):
        paged += _ids(_get(api, repo_id, "timeline", per_page=5, page=page))
    assert paged == everything
    assert everything.index("pr:1:merged") < everything.index("pr:1:opened")
    beyond = _get(api, repo_id, "timeline", per_page=5, page=6)
    assert beyond["items"] == [] and beyond["pagination"]["total_pages"] == 5


def test_storing_the_same_data_again_adds_no_event(tl_db: Database, api: TestClient) -> None:
    repo_id = _story(tl_db)
    first = _get(api, repo_id, "timeline")["items"]
    _story(tl_db)
    assert _get(api, repo_id, "timeline")["items"] == first


# ------------------------------------------------------------------ FR-034 relations


def test_relations_keep_their_grade_in_both_directions(tl_db: Database, api: TestClient) -> None:
    repo_id = _story(tl_db)
    with tl_db.session_scope() as session:
        # sha(99) is not stored as a default-branch commit: still a valid reference
        relation_store.replace_pr_commit_links(
            session, repo_id, 1, [sha(2), sha(99)], complete=True
        )
        relation_store.replace_text_links(session, repo_id, {(10, 1), (11, 2)})
        relation_store.replace_verified_links(session, repo_id, 10, {1})
    items = {item["event_id"]: item for item in _get(api, repo_id, "timeline")["items"]}

    def relations(event: str) -> list[tuple[str, str, str]]:
        return [
            (r["target_evidence_id"], r["relation_type"], r["confidence"])
            for r in items[event]["relations"]
        ]

    expected = [
        ("issue:10", "issue_pr_verified_reference", "verified"),
        (f"commit:{sha(2)}", "pr_contains_commit", "verified"),
        (f"commit:{sha(99)}", "pr_contains_commit", "verified"),
        ("issue:10", "issue_pr_reference", "reference_only"),
    ]
    assert relations("pr:1:merged") == relations("pr:1:opened") == expected
    assert relations(f"commit:{sha(2)}:committed") == [("pr:1", "pr_contains_commit", "verified")]
    assert relations("issue:10:closed") == [
        ("pr:1", "issue_pr_verified_reference", "verified"),
        ("pr:1", "issue_pr_reference", "reference_only"),
    ]
    assert relations("pr:2:closed") == [("issue:11", "issue_pr_reference", "reference_only")]
    assert relations(f"commit:{sha(3)}:committed") == []  # unrelated stays unrelated


def test_long_relation_lists_are_cut_with_a_note(tl_db: Database, api: TestClient) -> None:
    repo_id = _story(tl_db)
    with tl_db.session_scope() as session:
        shas = [sha(n) for n in range(1000, 1101)]
        relation_store.replace_pr_commit_links(session, repo_id, 1, shas, complete=True)
    body = _get(api, repo_id, "timeline", type="pull_request")
    merged = next(item for item in body["items"] if item["event_id"] == "pr:1:merged")
    assert len(merged["relations"]) == 100
    assert "timeline_relations_truncated" in body["coverage"]["notes"]


def _other_repository(database: Database) -> int:
    url = OTHER.html_url
    when = "2026-11-05T00:00:00Z"
    pr = pr_payload(1, html_url=f"{url}/pull/1", id=99_001, state="closed", created_at=when,
                    updated_at=when, closed_at=when, merged_at=when)  # fmt: skip
    issue = issue_payload(10, html_url=f"{url}/issues/10", id=99_010, created_at=when)
    other_id = _seed(
        database, OTHER, commits=[_commit(2, when, OTHER)], prs=[pr], issues=[issue]
    )  # fmt: skip
    with database.session_scope() as session:
        relation_store.replace_pr_commit_links(session, other_id, 1, [sha(2)], complete=True)
        relation_store.replace_text_links(session, other_id, {(10, 1)})
    return other_id


def test_another_repository_never_leaks_in(tl_db: Database, api: TestClient) -> None:
    repo_id = _story(tl_db)
    before = (_get(api, repo_id, "timeline"), _get(api, repo_id, "compare"))
    other_id = _other_repository(tl_db)  # same numbers and SHA, with relations
    assert (_get(api, repo_id, "timeline"), _get(api, repo_id, "compare")) == before
    assert all(OTHER.html_url in i["html_url"] for i in _get(api, other_id, "timeline")["items"])


# ------------------------------------------------------------------ FR-038 compare


def test_compare_uses_the_previous_period_of_equal_length(tl_db: Database, api: TestClient) -> None:
    commits = [_commit(n, "2026-11-05T00:00:00Z") for n in range(1, 5)]
    commits += [
        _commit(10, "2026-10-18T23:59:59Z"),  # before the previous period
        _commit(11, "2026-10-19T00:00:00Z"),
        _commit(12, "2026-10-25T00:00:00Z"),
        _commit(13, "2026-10-30T00:00:00Z"),
        _commit(14, "2026-10-31T00:00:00Z"),
        _commit(15, "2026-11-01T23:59:59Z"),  # last second of the previous period
    ]
    prs = [_pr(1, created="2026-11-03T00:00:00Z", merged="2026-11-05T00:00:00Z", state="closed")]
    repo_id = _seed(tl_db, REPO, commits=commits, prs=prs, issues=[])
    body = _get(api, repo_id, "compare")
    assert body["current_period"] == {**PERIOD, "timezone": "UTC"}
    assert body["previous_period"] == {
        "date_from": "2026-10-19", "date_to": "2026-11-01", "timezone": "UTC",
    }  # fmt: skip
    assert body["metrics"] == [
        {"key": "commit_count", "current": 4, "previous": 5, "absolute_change": -1,
         "percentage_change": -20.0},
        {"key": "merged_pr_count", "current": 1, "previous": 0, "absolute_change": 1,
         "percentage_change": None},
        {"key": "closed_issue_count", "current": 0, "previous": 0, "absolute_change": 0,
         "percentage_change": None},
    ]  # fmt: skip
    assert body["coverage"]["data_partial"] is False
    metrics = _get(api, repo_id, "overview")["metrics"]  # same definitions as the overview
    for change in body["metrics"]:
        assert metrics[change["key"]] == change["current"]


def test_previous_period_outside_the_window_is_partial(tl_db: Database, api: TestClient) -> None:
    repo_id = _story(tl_db)  # synced window starts 2026-08-23
    body = _get(api, repo_id, "compare", date_from="2026-08-25", date_to="2026-09-10")
    assert body["coverage"]["data_partial"] is True
    assert body["coverage"]["notes"] == ["previous_period_outside_sync_window"]
    body = _get(api, repo_id, "compare", date_from="2026-08-01", date_to="2026-09-10")
    assert body["coverage"]["notes"] == [
        "requested_period_outside_sync_window", "previous_period_outside_sync_window",
    ]  # fmt: skip


# ------------------------------------------------------------------ FR-039 and errors


@pytest.mark.parametrize("endpoint", ["timeline", "compare"])
def test_partial_sync_no_data_and_unknown_repository(
    tl_db: Database, api: TestClient, endpoint: str
) -> None:
    empty: dict[str, Any] = {"commits": [], "prs": [], "issues": []}
    repo_id = _seed(tl_db, REPO, **empty, status=None)
    response = api.get(f"/api/repositories/{repo_id}/{endpoint}", params=PERIOD)
    assert (response.status_code, response.json()["code"]) == (409, "NO_SYNC_DATA")
    response = api.get(f"/api/repositories/{repo_id + 99}/{endpoint}", params=PERIOD)
    assert (response.status_code, response.json()["code"]) == (404, "REPOSITORY_NOT_FOUND")
    _seed(tl_db, REPO, **empty, status=SyncStatus.PARTIAL)
    coverage = _get(api, repo_id, endpoint)["coverage"]
    assert coverage["data_partial"] is True
    assert coverage["missing_sections"] == ["pull_requests"]


# ------------------------------------------------------------------ performance budget


def test_full_sync_budget_is_answered_quickly(tl_db: Database, api: TestClient) -> None:
    """TEST_PLAN §12: 1,000 commits, 500 PRs, 500 issues; p95 target below 2 s."""
    start = datetime(2026, 11, 2, tzinfo=UTC)

    def at(index: int) -> str:
        return (start + timedelta(minutes=15 * index)).isoformat().replace("+00:00", "Z")

    repo_id = _seed(
        tl_db, REPO,
        commits=[_commit(n, at(n)) for n in range(1, 1001)],
        prs=[_pr(n, created=at(n), merged=at(n + 4), state="closed") for n in range(1, 501)],
        issues=[_issue(n, created=at(n), closed=at(n + 8)) for n in range(1001, 1501)],
    )  # fmt: skip
    with tl_db.session_scope() as session:
        for number in range(1, 501):
            relation_store.replace_pr_commit_links(
                session, repo_id, number, [sha(number), sha(number + 500)], complete=True
            )
        relation_store.replace_text_links(session, repo_id, {(n + 1000, n) for n in range(1, 501)})
    durations: list[float] = []
    for page in range(1, 11):
        for endpoint in ("timeline", "compare"):
            begin = time.perf_counter()
            params: dict[str, Any] = (
                {"per_page": 100, "page": page} if endpoint == "timeline" else {}
            )
            _get(api, repo_id, endpoint, **params)
            durations.append(time.perf_counter() - begin)
    p95 = sorted(durations)[int(len(durations) * 0.95) - 1]
    print(f"timeline/compare p95: {p95 * 1000:.0f} ms over {len(durations)} requests")
    assert p95 < 2.0

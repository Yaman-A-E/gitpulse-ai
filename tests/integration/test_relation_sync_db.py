"""PR-commit and issue-PR relations on the disposable test PostgreSQL (``--gitpulse-db``).

WP-11; TEST_PLAN UNIT-REL-01..04, SYNC-11, GH-F09, DB-FK special case. GitHub is the
fake; every test starts and ends with empty tables.

Requirements also covered here: AT-03.
"""

from __future__ import annotations

import asyncio
from collections.abc import Iterator
from datetime import UTC, datetime
from typing import Any

import httpx2
import pytest
from alembic import command
from alembic.config import Config
from sqlalchemy import text

from app.db.repositories import repository_store
from app.db.repositories.issue_store import upsert_issues
from app.db.repositories.pull_request_store import upsert_pull_requests
from app.db.session import Database
from app.integrations.github_models import (
    GitHubRepository,
    normalize_issue,
    normalize_pull_request,
)
from app.services.relation_sync import RelationSyncResult, RelationSyncService
from app.services.sync_common import RepositoryMismatchError, SyncOutcome
from tests.conftest import REPO_ROOT
from tests.support.ephemeral_db import EphemeralDatabase
from tests.support.fake_github import (
    API,
    FakeGitHub,
    commit_payload,
    issue_payload,
    json_response,
    link_next,
    make_client,
    pr_payload,
    sha,
)

pytestmark = pytest.mark.integration

NOW = datetime(2026, 11, 20, 12, 0, tzinfo=UTC)  # window starts 2026-08-23T00:00Z
BASE = "/repos/octo-org/hello-world"
REPO_GITHUB_ID = 1296269


def _repo(
    github_id: int = REPO_GITHUB_ID, owner: str = "octo-org", name: str = "hello-world"
) -> GitHubRepository:
    return GitHubRepository(
        github_id=github_id, owner=owner, name=name, full_name=f"{owner}/{name}",
        default_branch="main", html_url=f"https://github.com/{owner}/{name}", is_private=False,
    )  # fmt: skip


REPO = _repo()


@pytest.fixture(scope="module")
def rel_db(ephemeral_db: EphemeralDatabase) -> Iterator[Database]:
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
def clean(rel_db: Database) -> Iterator[None]:
    _wipe(rel_db)
    yield
    _wipe(rel_db)


def _seed(
    database: Database,
    *,
    prs: list[dict[str, Any]],
    issues: list[dict[str, Any]] | None = None,
    repo: GitHubRepository = REPO,
) -> int:
    with database.session_scope() as session:
        repo_id = repository_store.upsert_repository(session, repo).repository.id
        upsert_pull_requests(
            session, repo_id, [normalize_pull_request(p, repo.full_name) for p in prs],
            synced_at=NOW,
        )  # fmt: skip
        upsert_issues(
            session,
            repo_id,
            [normalize_issue(i, repo.full_name) for i in issues or []],
            synced_at=NOW,
        )
    return repo_id


def _sync(
    database: Database, fake: FakeGitHub, repo_id: int, *, max_requests: int = 200,
    repo: GitHubRepository = REPO,
) -> RelationSyncResult:  # fmt: skip
    service = RelationSyncService(
        database=database, github=make_client(fake), sync_days=90, max_requests=max_requests,
        clock=lambda: NOW,
    )  # fmt: skip
    return asyncio.run(service.sync(repo_id, repo))


def _pr_links(database: Database, repo_id: int) -> set[tuple[int, str]]:
    with database.session_scope() as session:
        rows = session.execute(
            text("SELECT pr_number, commit_sha FROM pr_commit_links WHERE repository_id = :r"),
            {"r": repo_id},
        ).all()
    return {(r[0], r[1]) for r in rows}


def _issue_links(database: Database, repo_id: int) -> set[tuple[int, int, str, str]]:
    with database.session_scope() as session:
        rows = session.execute(
            text("SELECT issue_number, pr_number, source_kind, confidence FROM issue_pr_links "
                 "WHERE repository_id = :r"),
            {"r": repo_id},
        ).all()  # fmt: skip
    return {(r[0], r[1], r[2], r[3]) for r in rows}


def _timeline(*events: tuple[str, int] | tuple[str, int, int]) -> httpx2.Response:
    payload = []
    for event in events:
        name, number, *rest = event
        repo_id = rest[0] if rest else REPO_GITHUB_ID
        payload.append({
            "event": name, "created_at": "2026-11-01T10:00:00Z",
            "subject": {"type": "pull_request", "number": number, "repository": {"id": repo_id}},
        })  # fmt: skip
    return json_response([{"event": "labeled"}, *payload])


TEXT = "explicit_text_reference"
VERIFIED = "verified_reference"


# ------------------------------------------------------------------ PR-commit (FR-018)


def test_pr_commits_are_stored_even_when_not_on_the_default_branch(rel_db: Database) -> None:
    """UNIT-REL-01, UNIT-REL-03, SYNC-11: no commits row is needed for a verified link."""
    repo_id = _seed(rel_db, prs=[pr_payload(5)])
    fake = FakeGitHub()
    fake.add(f"{BASE}/pulls/5/commits", json_response([commit_payload(1), commit_payload(2)]))
    result = _sync(rel_db, fake, repo_id)
    assert result.outcome is SyncOutcome.COMPLETE
    assert _pr_links(rel_db, repo_id) == {(5, sha(1)), (5, sha(2))}
    with rel_db.session_scope() as session:
        assert session.execute(text("SELECT count(*) FROM commits")).scalar_one() == 0
        kinds = session.execute(text("SELECT DISTINCT source_kind FROM pr_commit_links")).all()
    assert kinds == [("verified_api",)]
    assert (result.pr_commit_links.inserted, result.requests) == (2, 1)

    again = _sync(rel_db, fake, repo_id)  # idempotent
    assert (again.pr_commit_links.inserted, again.pr_commit_links.deleted) == (0, 0)
    assert len(_pr_links(rel_db, repo_id)) == 2


def test_a_commit_no_longer_listed_is_removed_only_with_a_complete_list(
    rel_db: Database,
) -> None:
    repo_id = _seed(rel_db, prs=[pr_payload(5)])
    fake = FakeGitHub()
    fake.add(f"{BASE}/pulls/5/commits", json_response([commit_payload(1), commit_payload(2)]))
    _sync(rel_db, fake, repo_id)

    rewritten = FakeGitHub()  # force-pushed branch: commit 2 replaced by 3
    rewritten.add(f"{BASE}/pulls/5/commits", json_response([commit_payload(1), commit_payload(3)]))
    result = _sync(rel_db, rewritten, repo_id)
    assert (result.pr_commit_links.inserted, result.pr_commit_links.deleted) == (1, 1)
    assert _pr_links(rel_db, repo_id) == {(5, sha(1)), (5, sha(3))}

    partly_bad = FakeGitHub()  # a rejected item: the list is not trusted for removal
    bad = commit_payload(4, html_url="https://github.com/other/repo/commit/" + sha(4))
    partly_bad.add(f"{BASE}/pulls/5/commits", json_response([commit_payload(1), bad]))
    result = _sync(rel_db, partly_bad, repo_id)
    assert result.outcome is SyncOutcome.PARTIAL and result.incomplete_lists == 1
    assert _pr_links(rel_db, repo_id) == {(5, sha(1)), (5, sha(3))}


def test_scope_is_open_or_recent_pull_requests_newest_first(rel_db: Database) -> None:
    old_closed = pr_payload(
        1,
        state="closed",
        created_at="2025-01-01T00:00:00Z",
        updated_at="2025-02-01T00:00:00Z",
        closed_at="2025-02-01T00:00:00Z",
    )
    old_open = pr_payload(2, created_at="2025-01-01T00:00:00Z", updated_at="2025-03-01T00:00:00Z")
    recent = pr_payload(3, updated_at="2026-11-15T00:00:00Z")  # fmt: skip
    repo_id = _seed(rel_db, prs=[old_closed, old_open, recent])
    fake = FakeGitHub()
    for n in (2, 3):
        fake.add(f"{BASE}/pulls/{n}/commits", json_response([commit_payload(n)]))
    result = _sync(rel_db, fake, repo_id)
    assert [r.url.path for r in fake.requests] == [f"{BASE}/pulls/3/commits",
                                                   f"{BASE}/pulls/2/commits"]  # fmt: skip
    assert (result.pull_requests_in_scope, result.pull_requests_checked) == (2, 2)


# ------------------------------------------------------------------ issue-PR (FR-019 / GH-F09)


def test_text_references_are_reference_only_and_follow_the_text(rel_db: Database) -> None:
    """UNIT-REL-02: a mention is kept as explicit_text_reference / reference_only."""
    prs = [
        pr_payload(10, title="Fix login", body="Fixes #1, see #2 and #11 and other/repo#1"),
        pr_payload(11, body="#999 does not exist"),
    ]
    issues = [issue_payload(1), issue_payload(2, body="Duplicate of #1, fixed by #10 and #10")]
    repo_id = _seed(rel_db, prs=prs, issues=issues)
    fake = FakeGitHub()
    for n in (10, 11):
        fake.add(f"{BASE}/pulls/{n}/commits", json_response([]))
    for n in (1, 2):
        fake.add(f"{BASE}/issues/{n}/timeline", json_response([]))
    result = _sync(rel_db, fake, repo_id)
    assert result.outcome is SyncOutcome.COMPLETE
    assert _issue_links(rel_db, repo_id) == {
        (1, 10, TEXT, "reference_only"),
        (2, 10, TEXT, "reference_only"),  # mentioned both ways and twice: one link
    }

    edited = pr_payload(10, title="Fix login", body="Fixes #1", updated_at="2026-11-12T00:00:00Z")
    issue_2 = issue_payload(2, body="no mention any more", updated_at="2026-11-12T00:00:00Z")
    with rel_db.session_scope() as session:
        upsert_pull_requests(session, repo_id, [normalize_pull_request(edited, REPO.full_name)],
                             synced_at=NOW)  # fmt: skip
        upsert_issues(session, repo_id, [normalize_issue(issue_2, REPO.full_name)], synced_at=NOW)
    result = _sync(rel_db, fake, repo_id)
    assert (result.text_links.inserted, result.text_links.deleted) == (0, 1)
    assert _issue_links(rel_db, repo_id) == {(1, 10, TEXT, "reference_only")}


def test_github_links_are_verified_and_follow_disconnects(rel_db: Database) -> None:
    prs = [pr_payload(10), pr_payload(11), pr_payload(12)]
    repo_id = _seed(rel_db, prs=prs, issues=[issue_payload(1), issue_payload(2)])
    fake = FakeGitHub()
    for n in (10, 11, 12):
        fake.add(f"{BASE}/pulls/{n}/commits", json_response([]))
    fake.add(
        f"{BASE}/issues/1/timeline",
        _timeline(("connected", 10), ("connected", 11), ("disconnected", 11), ("connected", 77),
                  ("connected", 12, 42)),
    )  # fmt: skip
    fake.add(f"{BASE}/issues/2/timeline", _timeline())
    result = _sync(rel_db, fake, repo_id)
    assert result.outcome is SyncOutcome.COMPLETE
    # 11 was unlinked, 77 is not a stored pull request, 12@42 belongs to another repository
    assert _issue_links(rel_db, repo_id) == {(1, 10, VERIFIED, "verified")}

    unlinked = FakeGitHub()
    for n in (10, 11, 12):
        unlinked.add(f"{BASE}/pulls/{n}/commits", json_response([]))
    unlinked.add(f"{BASE}/issues/1/timeline", _timeline(("connected", 10), ("disconnected", 10)))
    unlinked.add(f"{BASE}/issues/2/timeline", _timeline())
    result = _sync(rel_db, unlinked, repo_id)
    assert result.verified_links.deleted == 1
    assert _issue_links(rel_db, repo_id) == set()


def test_text_and_github_link_for_the_same_pair_are_both_kept(rel_db: Database) -> None:
    repo_id = _seed(rel_db, prs=[pr_payload(10, body="Fixes #1")], issues=[issue_payload(1)])
    fake = FakeGitHub()
    fake.add(f"{BASE}/pulls/10/commits", json_response([]))
    fake.add(f"{BASE}/issues/1/timeline", _timeline(("connected", 10)))
    _sync(rel_db, fake, repo_id)
    assert _issue_links(rel_db, repo_id) == {
        (1, 10, TEXT, "reference_only"), (1, 10, VERIFIED, "verified"),
    }  # fmt: skip


def test_an_incomplete_timeline_claims_nothing(rel_db: Database) -> None:
    repo_id = _seed(rel_db, prs=[pr_payload(10)], issues=[issue_payload(1)])
    fake = FakeGitHub()
    fake.add(f"{BASE}/pulls/10/commits", json_response([]))
    broken = {"event": "connected", "subject": {"type": "pull_request", "number": 10}}
    fake.add(f"{BASE}/issues/1/timeline", json_response([broken]))
    result = _sync(rel_db, fake, repo_id)
    assert (result.outcome, result.incomplete_lists) == (SyncOutcome.PARTIAL, 1)
    assert _issue_links(rel_db, repo_id) == set()


def test_links_never_cross_repositories(rel_db: Database) -> None:
    """UNIT-REL-04: the same numbers in another repository stay unrelated."""
    other = _repo(42, "other", "fork")
    a_id = _seed(rel_db, prs=[pr_payload(10, body="Fixes #1")], issues=[issue_payload(1)])
    b_pr = pr_payload(10, html_url="https://github.com/other/fork/pull/10", id=99_010)
    b_issue = issue_payload(2, html_url="https://github.com/other/fork/issues/2", id=99_002)
    b_id = _seed(rel_db, prs=[b_pr], issues=[b_issue], repo=other)
    fake = FakeGitHub()
    fake.add(f"{BASE}/pulls/10/commits", json_response([commit_payload(1)]))
    fake.add(f"{BASE}/issues/1/timeline", _timeline(("connected", 10)))
    _sync(rel_db, fake, a_id)
    assert _pr_links(rel_db, b_id) == set() and _issue_links(rel_db, b_id) == set()
    with pytest.raises(RepositoryMismatchError):
        _sync(rel_db, fake, b_id)  # repository a's GitHub data cannot be stored under b


# ------------------------------------------------------------------ budget and errors


def test_request_budget_is_reported_as_partial(rel_db: Database) -> None:
    repo_id = _seed(rel_db, prs=[pr_payload(n) for n in (1, 2, 3)], issues=[issue_payload(9)])
    fake = FakeGitHub()
    for n in (1, 2, 3):
        fake.add(f"{BASE}/pulls/{n}/commits", json_response([commit_payload(n)]))
    result = _sync(rel_db, fake, repo_id, max_requests=2)
    assert (result.outcome, result.cap_reached, result.requests) == (SyncOutcome.PARTIAL, True, 2)
    assert (result.pull_requests_checked, result.issues_checked) == (2, 0)


def test_pages_of_one_list_count_against_the_budget(rel_db: Database) -> None:
    repo_id = _seed(rel_db, prs=[pr_payload(5)])
    fake = FakeGitHub()
    nxt = f"{API}/repositories/{REPO_GITHUB_ID}/pulls/5/commits?per_page=100&page=2"
    fake.add(
        f"{BASE}/pulls/5/commits",
        json_response([commit_payload(n) for n in range(1, 101)], headers=link_next(nxt)),
    )
    fake.add(f"/repositories/{REPO_GITHUB_ID}/pulls/5/commits",
             json_response([commit_payload(101)]), page="2")  # fmt: skip
    result = _sync(rel_db, fake, repo_id)
    assert (result.requests, len(_pr_links(rel_db, repo_id))) == (2, 101)


def test_a_missing_item_is_skipped_but_a_gone_repository_stops(rel_db: Database) -> None:
    repo_id = _seed(rel_db, prs=[pr_payload(n) for n in (1, 2, 3, 4, 5)])
    fake = FakeGitHub()
    missing = json_response({"message": "Not Found"}, 404)
    fake.add(f"{BASE}/pulls/5/commits", missing)
    for n in (4, 3, 2, 1):
        fake.add(f"{BASE}/pulls/{n}/commits", json_response([commit_payload(n)]))
    result = _sync(rel_db, fake, repo_id)
    assert (result.outcome, result.unavailable, result.error_code) == (
        SyncOutcome.PARTIAL, 1, None,
    )  # fmt: skip
    assert result.pull_requests_checked == 4

    gone = FakeGitHub()
    for n in (1, 2, 3, 4, 5):
        gone.add(f"{BASE}/pulls/{n}/commits", missing)
    result = _sync(rel_db, gone, repo_id)
    assert (result.unavailable, result.error_code) == (3, "GITHUB_REPOSITORY_UNAVAILABLE")
    assert len(gone.requests) == 3
    assert len(_pr_links(rel_db, repo_id)) == 4  # nothing removed


def test_rate_limit_stops_lookups_but_text_links_are_still_computed(rel_db: Database) -> None:
    repo_id = _seed(rel_db, prs=[pr_payload(10, body="Fixes #1")], issues=[issue_payload(1)])
    fake = FakeGitHub()
    fake.add(
        f"{BASE}/pulls/10/commits",
        json_response({"message": "rate limit"}, 403, {"x-ratelimit-remaining": "0"}),
    )
    result = _sync(rel_db, fake, repo_id)
    assert (result.outcome, result.error_code) == (SyncOutcome.PARTIAL, "GITHUB_RATE_LIMITED")
    assert result.issues_checked == 0 and len(fake.requests) == 1
    assert _issue_links(rel_db, repo_id) == {(1, 10, TEXT, "reference_only")}


def test_nothing_to_relate_is_complete(rel_db: Database) -> None:
    repo_id = _seed(rel_db, prs=[])
    result = _sync(rel_db, FakeGitHub(), repo_id)
    assert (result.outcome, result.requests, result.items_checked) == (SyncOutcome.COMPLETE, 0, 0)

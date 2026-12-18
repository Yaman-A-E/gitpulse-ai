"""Report API, immutable archive and Markdown export on the disposable test PostgreSQL.

WP-22; FR-050-FR-057, FR-064, AI_AND_EVIDENCE §9, API_CONTRACT §7, TEST_PLAN AI-019/020.
Stored reports cannot be deleted - not even by tests - so every test uses its own
repository, and this module runs after the other database modules (see conftest).
"""

from __future__ import annotations

import itertools
from collections.abc import Iterator
from typing import Any

import pytest
from alembic import command
from alembic.config import Config
from fastapi.testclient import TestClient
from sqlalchemy import text
from sqlalchemy.exc import DBAPIError

from app.db.repositories import repository_store, sync_run_store
from app.db.repositories.pull_request_store import upsert_pull_requests
from app.db.session import Database
from app.domain.enums import SyncStatus
from app.integrations.github_models import GitHubRepository, normalize_pull_request
from app.integrations.llm_client import LLMRateLimited, LLMTimeout
from app.main import create_app
from tests.conftest import REPO_ROOT, SettingsFactory
from tests.integration.test_analytics_db import NOW, _seed
from tests.integration.test_chat_service_db import FakeLLM
from tests.support.ephemeral_db import EphemeralDatabase
from tests.support.fake_github import (
    FakeGitHub,
    commit_payload,
    issue_payload,
    make_client,
    pr_payload,
)

pytestmark = pytest.mark.integration

PERIOD = {"date_from": "2026-11-02", "date_to": "2026-11-15"}
_numbers = itertools.count(1)


@pytest.fixture(scope="module")
def rp_db(ephemeral_db: EphemeralDatabase) -> Iterator[Database]:
    cfg = Config(str(REPO_ROOT / "alembic.ini"))
    cfg.attributes["gitpulse_target"] = ephemeral_db.target
    command.upgrade(cfg, "head")
    database = Database.connect_to(ephemeral_db.target)
    try:
        yield database
    finally:
        database.dispose()


def _repo() -> GitHubRepository:
    n = next(_numbers)
    return GitHubRepository(
        github_id=700_000 + n, owner="report-org", name=f"project-{n}",
        full_name=f"report-org/project-{n}", default_branch="main",
        html_url=f"https://github.com/report-org/project-{n}", is_private=False,
    )  # fmt: skip


def _world(
    database: Database, *, status: SyncStatus | None = SyncStatus.SUCCESS
) -> tuple[int, str]:
    repo = _repo()
    url, base = repo.html_url, repo.github_id * 100
    commit = commit_payload(12, html_url=f"{url}/commit/{12:040x}")
    commit["commit"]["committer"]["date"] = commit["commit"]["author"]["date"] = (
        "2026-11-05T10:00:00Z"
    )
    prs = [
        pr_payload(
            12,
            id=base + 12,
            html_url=f"{url}/pull/12",
            title="Improve [token](x) <b>flow</b>",
            state="closed",
            created_at="2026-11-03T00:00:00Z",
            updated_at="2026-11-06T00:00:00Z",
            closed_at="2026-11-06T00:00:00Z",
            merged_at="2026-11-06T00:00:00Z",
        ),
        pr_payload(
            6,
            id=base + 6,
            html_url=f"{url}/pull/6",
            created_at="2026-06-01T00:00:00Z",
            updated_at="2026-06-01T00:00:00Z",
        ),
    ]
    issues = [
        issue_payload(
            7,
            id=base + 7,
            html_url=f"{url}/issues/7",  # 10 days old: no signal
            created_at="2026-11-10T00:00:00Z",
            updated_at="2026-11-10T00:00:00Z",
        )
    ]
    repo_id = _seed(database, repo, commits=[commit], prs=prs, issues=issues, status=status)
    return repo_id, url


def _answer(**changes: Any) -> dict[str, Any]:
    answer: dict[str, Any] = {
        "summary": "Dönemde 1 commit ve 1 merge edilen PR var.",
        "highlights": [
            "Token akışı değişti ve PR merge edildi [pr:12].",
            "Yeni bir issue açıldı [issue:7].",
        ],
        "signals_commentary": "Uzun süredir açık bir PR var [pr:6].",
        "uncertainty_notes": [],
        "evidence_ids": ["pr:12", "issue:7", "pr:6"],
        "insufficient_evidence": False,
    }
    answer.update(changes)
    return answer


def _client(database: Database, settings: SettingsFactory, llm: Any) -> TestClient:
    app = create_app(settings=settings(), database=database, llm_client=llm,
                     github_client=make_client(FakeGitHub()))  # fmt: skip
    return TestClient(app)


def _count(database: Database, repo_id: int) -> int:
    with database.session_scope() as session:
        return int(session.execute(
            text("SELECT count(*) FROM reports WHERE repository_id = :r"), {"r": repo_id}
        ).scalar_one())  # fmt: skip


def _create(client: TestClient, repo_id: int, **body: Any) -> Any:
    return client.post(f"/api/repositories/{repo_id}/reports", json={**PERIOD, **body})


# ------------------------------------------------------------------ create and read


def test_ready_report_is_stored_once_and_read_back_unchanged(
    rp_db: Database, make_settings: SettingsFactory
) -> None:
    repo_id, url = _world(rp_db)
    llm = FakeLLM(_answer())
    with _client(rp_db, make_settings, llm) as client:
        created = _create(client, repo_id)
        assert created.status_code == 201, created.text
        body = created.json()
        assert created.headers["location"] == f"/api/reports/{body['id']}"
        assert set(body) == {
            "id", "repository_id", "status", "period", "generated_at", "data_cutoff_at",
            "is_partial", "model_id", "prompt_version", "metrics", "signals", "narrative",
            "sources", "notes", "immutable",
        }  # fmt: skip
        assert (body["status"], body["is_partial"], body["immutable"]) == ("ready", False, True)
        assert (body["model_id"], body["prompt_version"]) == ("fake-model", "report-v1")
        assert body["period"] == {**PERIOD, "timezone": "UTC"}
        assert body["data_cutoff_at"] == "2026-11-20T12:00:00Z"
        assert body["metrics"]["schema_version"] == "report-metrics-v1"
        assert body["metrics"]["metrics"]["commit_count"] == 1
        assert body["sources"][0] == {"evidence_id": "pr:12", "type": "pull_request",
                                      "html_url": f"{url}/pull/12"}  # fmt: skip
        assert [s["entity_evidence_id"] for s in body["signals"]] == ["pr:6"]

        detail = client.get(f"/api/reports/{body['id']}")
        assert detail.status_code == 200 and detail.json() == body
    assert _count(rp_db, repo_id) == 1
    assert len(llm.calls) == 1


def test_without_a_model_a_flagged_partial_report_is_stored(
    rp_db: Database, make_settings: SettingsFactory
) -> None:
    repo_id, _ = _world(rp_db)
    with _client(rp_db, make_settings, None) as client:
        body = _create(client, repo_id).json()
    assert (body["status"], body["narrative"], body["model_id"]) == (
        "partial_without_narrative", None, None,
    )  # fmt: skip
    assert body["is_partial"] is True
    assert body["metrics"]["ai_failure_code"] == "LLM_NOT_CONFIGURED"
    assert body["metrics"]["metrics"]["merged_pr_count"] == 1  # numbers are still there


def test_model_timeout_gives_partial_and_rate_limit_stores_nothing(
    rp_db: Database, make_settings: SettingsFactory
) -> None:
    repo_id, _ = _world(rp_db)
    with _client(rp_db, make_settings, FakeLLM(LLMTimeout())) as client:
        body = _create(client, repo_id).json()
    assert (body["status"], body["metrics"]["ai_failure_code"]) == (
        "partial_without_narrative", "UPSTREAM_TIMEOUT",
    )  # fmt: skip
    limited = FakeLLM(LLMRateLimited("local_budget", retry_after_seconds=7))
    with _client(rp_db, make_settings, limited) as client:
        response = _create(client, repo_id)
    assert (response.status_code, response.json()["code"]) == (429, "RATE_LIMITED")
    assert response.headers.get("retry-after") == "7"
    assert _count(rp_db, repo_id) == 1  # only the timeout report


@pytest.mark.parametrize(
    ("setup", "body", "status", "code"),
    [
        ("unknown", PERIOD, 404, "REPOSITORY_NOT_FOUND"),
        ("unsynced", PERIOD, 409, "NO_SYNC_DATA"),
        ("ok", {"date_from": "2026-11-02"}, 422, "DATE_RANGE_INCOMPLETE"),
        ("ok", {"date_from": "2026-11-15", "date_to": "2026-11-02"}, 422, "INVALID_DATE_RANGE"),
        ("ok", {"date_from": "2025-01-01", "date_to": "2026-11-02"}, 422, "DATE_RANGE_TOO_LARGE"),
        ("ok", {"date_from": "2026-02-30", "date_to": "2026-03-02"}, 422, "VALIDATION_ERROR"),
        ("ok", {**PERIOD, "narrative": "x"}, 422, "VALIDATION_ERROR"),
    ],
)
def test_invalid_requests_store_nothing(
    rp_db: Database, make_settings: SettingsFactory, setup: str, body: dict[str, str],
    status: int, code: str,
) -> None:  # fmt: skip
    if setup == "unknown":
        repo_id = 9_000_000
    else:
        repo_id, _ = _world(rp_db, status=None if setup == "unsynced" else SyncStatus.SUCCESS)
    llm = FakeLLM(_answer())
    with _client(rp_db, make_settings, llm) as client:
        response = client.post(f"/api/repositories/{repo_id}/reports", json=body)
    assert (response.status_code, response.json()["code"]) == (status, code)
    assert llm.calls == [] and _count(rp_db, repo_id) == 0


def test_default_period_and_empty_body(rp_db: Database, make_settings: SettingsFactory) -> None:
    repo_id, _ = _world(rp_db)
    with _client(rp_db, make_settings, None) as client:
        response = client.post(f"/api/repositories/{repo_id}/reports")
    assert response.status_code == 201, response.text
    period = response.json()["period"]
    assert (period["date_from"] <= period["date_to"]) and period["timezone"] == "UTC"


def test_cross_site_post_is_refused(rp_db: Database, make_settings: SettingsFactory) -> None:
    repo_id, _ = _world(rp_db)
    with _client(rp_db, make_settings, FakeLLM(_answer())) as client:
        response = client.post(f"/api/repositories/{repo_id}/reports", json=PERIOD,
                               headers={"Origin": "https://evil.example"})  # fmt: skip
    assert response.status_code == 403
    assert _count(rp_db, repo_id) == 0


# ------------------------------------------------------------------ immutability (FR-055)


def test_a_new_sync_does_not_change_a_stored_report_or_its_export(
    rp_db: Database, make_settings: SettingsFactory
) -> None:
    repo_id, url = _world(rp_db)
    with _client(rp_db, make_settings, FakeLLM(_answer())) as client:
        body = _create(client, repo_id).json()
        export = client.get(f"/api/reports/{body['id']}/export.md").content

        # GitHub changes: the PR is renamed, a new PR is merged, a new sync finishes.
        later = NOW.replace(hour=18)
        with rp_db.session_scope() as session:
            repo = repository_store.get_repository(session, repo_id)
            assert repo is not None
            changed = [
                pr_payload(12, id=repo.github_id * 100 + 12, html_url=f"{url}/pull/12",
                           title="Renamed", state="closed", created_at="2026-11-03T00:00:00Z",
                           updated_at="2026-11-20T15:00:00Z", closed_at="2026-11-06T00:00:00Z",
                           merged_at="2026-11-06T00:00:00Z"),
                pr_payload(13, id=repo.github_id * 100 + 13, html_url=f"{url}/pull/13",
                           state="closed", created_at="2026-11-04T00:00:00Z",
                           updated_at="2026-11-09T00:00:00Z", closed_at="2026-11-09T00:00:00Z",
                           merged_at="2026-11-09T00:00:00Z"),
            ]  # fmt: skip
            upsert_pull_requests(
                session, repo_id, [normalize_pull_request(p, repo.full_name) for p in changed],
                synced_at=later,
            )  # fmt: skip
            run = sync_run_store.create_queued(session, repo_id, now=later, checkpoint={})
            sync_run_store.mark_running(session, run.id, now=later, stage="commits", checkpoint={})
            sync_run_store.finish_run(
                session, run.id, status=SyncStatus.SUCCESS, now=later, counts={}, checkpoint={},
                is_partial=False, error_code=None, data_cutoff_at=later,
            )  # fmt: skip

        again = client.get(f"/api/reports/{body['id']}")
        assert again.json() == body
        assert client.get(f"/api/reports/{body['id']}/export.md").content == export
        fresh = _create(client, repo_id).json()  # a new report is a new id with new data
    assert fresh["id"] != body["id"]
    assert fresh["metrics"]["metrics"]["merged_pr_count"] == 2
    assert fresh["data_cutoff_at"] == "2026-11-20T18:00:00Z"


def test_the_database_rejects_changes_to_stored_reports(
    rp_db: Database, make_settings: SettingsFactory
) -> None:
    repo_id, _ = _world(rp_db)
    with _client(rp_db, make_settings, None) as client:
        report_id = _create(client, repo_id).json()["id"]
    for statement in ("UPDATE reports SET narrative = 'x' WHERE id = :i",
                      "DELETE FROM reports WHERE id = :i"):  # fmt: skip
        with pytest.raises(DBAPIError), rp_db.session_scope() as session:
            session.execute(text(statement), {"i": report_id})
    assert _count(rp_db, repo_id) == 1


# ------------------------------------------------------------------ archive (FR-056)


def test_archive_lists_only_this_repository_newest_first_with_paging(
    rp_db: Database, make_settings: SettingsFactory
) -> None:
    repo_id, _ = _world(rp_db)
    other_id, _ = _world(rp_db)
    with _client(rp_db, make_settings, FakeLLM(_answer())) as client:
        first = _create(client, repo_id).json()["id"]
        second = client.post(
            f"/api/repositories/{repo_id}/reports",
            json={"date_from": "2026-11-03", "date_to": "2026-11-15"},
        ).json()["id"]
        _create(client, other_id)
        page1 = client.get(f"/api/repositories/{repo_id}/reports", params={"per_page": 1}).json()
        page2 = client.get(f"/api/repositories/{repo_id}/reports",
                           params={"per_page": 1, "page": 2}).json()  # fmt: skip
        missing = client.get("/api/repositories/9000001/reports")
        bad = client.get(f"/api/repositories/{repo_id}/reports", params={"per_page": 101})
    assert [i["id"] for i in page1["items"]] == [second]
    assert [i["id"] for i in page2["items"]] == [first]
    assert page1["pagination"] == {"page": 1, "per_page": 1, "total_items": 2, "total_pages": 2}
    item = page1["items"][0]
    assert set(item) == {"id", "status", "period", "generated_at", "data_cutoff_at",
                         "is_partial", "summary"}  # fmt: skip
    assert item["summary"] == "Dönemde 1 commit ve 1 merge edilen PR var."
    assert (missing.status_code, missing.json()["code"]) == (404, "REPOSITORY_NOT_FOUND")
    assert bad.status_code == 422


def test_unknown_report_is_404(rp_db: Database, make_settings: SettingsFactory) -> None:
    with _client(rp_db, make_settings, None) as client:
        for path in ("/api/reports/987654321", "/api/reports/987654321/export.md"):
            response = client.get(path)
            assert (response.status_code, response.json()["code"]) == (404, "REPORT_NOT_FOUND")
        assert client.get("/api/reports/0").status_code == 422


# ------------------------------------------------------------------ export (FR-057)


def test_export_is_deterministic_escaped_and_does_not_call_the_model(
    rp_db: Database, make_settings: SettingsFactory
) -> None:
    repo_id, url = _world(rp_db)
    llm = FakeLLM(
        _answer(highlights=["Akış değişti <script>x</script> [pr:12] ve PR merge edildi."])
    )
    with _client(rp_db, make_settings, llm) as client:
        report_id = _create(client, repo_id).json()["id"]
        first = client.get(f"/api/reports/{report_id}/export.md")
        second = client.get(f"/api/reports/{report_id}/export.md")
    assert len(llm.calls) == 1  # only the creation
    assert first.status_code == 200
    assert first.headers["content-type"] == "text/markdown; charset=utf-8"
    assert first.headers["content-disposition"] == (
        f'attachment; filename="gitpulse-report-{report_id}.md"'
    )
    assert first.content == second.content  # byte-identical
    markdown = first.content.decode("utf-8")
    assert markdown.startswith("# GitPulse AI Development Report\n")
    assert f"- Report ID: {report_id}\n" in markdown
    assert "- Period (UTC): 2026-11-02 — 2026-11-15\n" in markdown
    assert "- Data cutoff: 2026-11-20T12:00:00Z\n" in markdown
    assert "- Status: ready\n" in markdown
    assert "- Commits: 1\n" in markdown
    assert "### Özet" in markdown and "## AI Narrative" in markdown
    assert f"[PR #12]({url}/pull/12)" in markdown
    assert "<script>" not in markdown and "\\<script\\>" in markdown
    assert f"- pr:12 — {url}/pull/12" in markdown

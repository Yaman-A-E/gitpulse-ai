"""Chat API and persistent history on the disposable test PostgreSQL (``--gitpulse-db``).

WP-19; FR-047, FR-048, FR-063, SEC-007, API_CONTRACT §6, AI_AND_EVIDENCE §7.2, §8. The
model is a fake that records what it was sent.
"""

from __future__ import annotations

from collections.abc import Iterator
from typing import Any

import pytest
from alembic import command
from alembic.config import Config
from fastapi.testclient import TestClient
from sqlalchemy import text
from sqlalchemy.exc import IntegrityError

from app.db.session import Database
from app.domain.enums import SyncStatus
from app.integrations.llm_client import LLMTimeout
from app.main import create_app
from tests.conftest import REPO_ROOT, SettingsFactory
from tests.integration.test_analytics_db import OTHER, REPO, _seed
from tests.integration.test_chat_service_db import FakeLLM, _answer
from tests.support.ephemeral_db import EphemeralDatabase
from tests.support.fake_github import FakeGitHub, issue_payload, make_client, pr_payload

pytestmark = pytest.mark.integration

PERIOD = {"date_from": "2026-11-01", "date_to": "2026-11-15"}


@pytest.fixture(scope="module")
def api_db(ephemeral_db: EphemeralDatabase) -> Iterator[Database]:
    cfg = Config(str(REPO_ROOT / "alembic.ini"))
    cfg.attributes["gitpulse_target"] = ephemeral_db.target
    command.upgrade(cfg, "head")
    database = Database.connect_to(ephemeral_db.target)
    try:
        yield database
    finally:
        database.dispose()


_TABLES = ("chat_messages", "chat_sessions", "issue_pr_links", "pr_commit_links", "issues",
           "pull_requests", "commits", "sync_runs", "repositories")  # fmt: skip


def _wipe(database: Database) -> None:
    with database.session_scope() as session:
        for table in _TABLES:
            session.execute(text(f"DELETE FROM {table}"))  # noqa: S608 - fixed table names


@pytest.fixture(autouse=True)
def clean(api_db: Database) -> Iterator[None]:
    _wipe(api_db)
    yield
    _wipe(api_db)


def _story(database: Database, repo: Any = REPO, **seed: Any) -> int:
    url = repo.html_url
    prs = [pr_payload(12, title="Improve auth token handling", body="Refresh the token",
                      html_url=f"{url}/pull/12", id=10_012 + repo.github_id % 1000,
                      state="closed", created_at="2026-11-02T00:00:00Z",
                      updated_at="2026-11-05T00:00:00Z", closed_at="2026-11-05T00:00:00Z",
                      merged_at="2026-11-05T00:00:00Z")]  # fmt: skip
    issues = [issue_payload(7, title="Auth token expires early", html_url=f"{url}/issues/7",
                            id=20_007 + repo.github_id % 1000, created_at="2026-11-03T00:00:00Z",
                            updated_at="2026-11-03T00:00:00Z")]  # fmt: skip
    return _seed(database, repo, commits=[], prs=prs, issues=issues, **seed)


def _client(database: Database, settings: SettingsFactory, llm: Any) -> TestClient:
    app = create_app(settings=settings(), database=database, llm_client=llm,
                     github_client=make_client(FakeGitHub()))  # fmt: skip
    return TestClient(app)


def _count(database: Database, table: str) -> int:
    with database.session_scope() as session:
        return int(session.execute(text(f"SELECT count(*) FROM {table}")).scalar_one())  # noqa: S608


def _ask(client: TestClient, repo_id: int, **body: Any) -> Any:
    payload = {"question": "auth token neden değişti?", **PERIOD, **body}
    return client.post(f"/api/repositories/{repo_id}/chat", json=payload)


# ------------------------------------------------------------------ ask and store (FR-047)


def test_question_and_verified_answer_are_stored_and_reloaded(
    api_db: Database, make_settings: SettingsFactory
) -> None:
    repo_id = _story(api_db)
    llm = FakeLLM(_answer())
    with _client(api_db, make_settings, llm) as client:
        response = _ask(client, repo_id)
        assert response.status_code == 200, response.text
        body = response.json()
        assert set(body) == {
            "session_id", "user_message_id", "assistant_message_id", "repository_id", "answer",
            "sources", "uncertainty_notes", "insufficient_evidence", "model_id", "coverage",
        }  # fmt: skip
        assert (body["repository_id"], body["model_id"], body["insufficient_evidence"]) == (
            repo_id, "fake-model", False,
        )  # fmt: skip
        assert body["sources"] == [{
            "evidence_id": "pr:12", "type": "pull_request", "title": "Improve auth token handling",
            "event_at": "2026-11-05T00:00:00Z", "confidence": "verified",
            "html_url": "https://github.com/octo-org/hello-world/pull/12",
        }]  # fmt: skip
        assert body["assistant_message_id"] > body["user_message_id"]

        sessions = client.get(f"/api/repositories/{repo_id}/chat-sessions").json()
        assert sessions["pagination"]["total_items"] == 1
        (item,) = sessions["items"]
        assert (item["id"], item["title"], item["message_count"]) == (
            body["session_id"], "auth token neden değişti?", 2,
        )  # fmt: skip

        history = client.get(f"/api/chat-sessions/{body['session_id']}/messages").json()
        assert history["session"]["repository_id"] == repo_id
        user, assistant = history["items"]
        assert (user["role"], user["content"], user["evidence"], user["model_id"]) == (
            "user", "auth token neden değişti?", [], None,
        )  # fmt: skip
        assert (assistant["role"], assistant["content"], assistant["model_id"]) == (
            "assistant", body["answer"], "fake-model",
        )  # fmt: skip
        assert assistant["evidence"] == [{
            "evidence_id": "pr:12", "type": "pull_request",
            "url": "https://github.com/octo-org/hello-world/pull/12",
        }]  # fmt: skip


def test_a_session_continues_and_its_snapshot_does_not_change(
    api_db: Database, make_settings: SettingsFactory
) -> None:
    repo_id = _story(api_db)
    with _client(api_db, make_settings, FakeLLM(_answer())) as client:
        first = _ask(client, repo_id).json()
        before = client.get(f"/api/repositories/{repo_id}/chat-sessions").json()["items"][0]
        with api_db.session_scope() as session:  # a later sync changes the stored PR
            session.execute(text("UPDATE pull_requests SET title = 'Renamed' WHERE number = 12"))
        second = _ask(
            client,
            repo_id,
            session_id=first["session_id"],
            question="auth token için issue 7 ne durumda?",
        )
        assert second.status_code == 200 and second.json()["session_id"] == first["session_id"]
        after = client.get(f"/api/repositories/{repo_id}/chat-sessions").json()["items"][0]
        assert after["message_count"] == 4 and after["updated_at"] >= before["updated_at"]
        assert after["title"] == before["title"]
        history = client.get(f"/api/chat-sessions/{first['session_id']}/messages",
                             params={"per_page": 2, "page": 1}).json()  # fmt: skip
        assert [m["role"] for m in history["items"]] == ["user", "assistant"]
        assert history["pagination"] == {
            "page": 1,
            "per_page": 2,
            "total_items": 4,
            "total_pages": 2,
        }
        assert history["items"][1]["evidence"][0]["url"].endswith("/pull/12")


# ------------------------------------------------------------------ session scope (SEC-007)


def test_a_session_cannot_move_to_another_repository(
    api_db: Database, make_settings: SettingsFactory
) -> None:
    repo_id = _story(api_db)
    other_id = _story(api_db, OTHER)
    with _client(api_db, make_settings, FakeLLM(_answer())) as client:
        session_id = _ask(client, repo_id).json()["session_id"]
        messages = _count(api_db, "chat_messages")
        response = _ask(client, other_id, session_id=session_id)
        assert (response.status_code, response.json()["code"]) == (409, "STALE_SESSION_CONTEXT")
        missing = _ask(client, repo_id, session_id=session_id + 999)
        assert (missing.status_code, missing.json()["code"]) == (404, "SESSION_NOT_FOUND")
        assert _count(api_db, "chat_messages") == messages  # nothing stored
        assert client.get(f"/api/repositories/{other_id}/chat-sessions").json()["items"] == []
        gone = client.get(f"/api/chat-sessions/{session_id + 999}/messages")
        assert (gone.status_code, gone.json()["code"]) == (404, "SESSION_NOT_FOUND")


# ------------------------------------------------------------------ failures (FR-048, §7.2)


def test_a_model_failure_keeps_the_question_but_writes_no_answer(
    api_db: Database, make_settings: SettingsFactory
) -> None:
    repo_id = _story(api_db)
    with _client(api_db, make_settings, FakeLLM(LLMTimeout())) as client:
        response = _ask(client, repo_id)
        assert (response.status_code, response.json()["code"]) == (504, "UPSTREAM_TIMEOUT")
        details = response.json()["details"]
        assert {"session_id", "user_message_id"} <= set(details)
        history = client.get(f"/api/chat-sessions/{details['session_id']}/messages").json()
        assert [m["role"] for m in history["items"]] == ["user"]


def test_without_a_model_nothing_is_stored(
    api_db: Database, make_settings: SettingsFactory
) -> None:
    repo_id = _story(api_db)
    with _client(api_db, make_settings, None) as client:
        response = _ask(client, repo_id)
        assert (response.status_code, response.json()["code"]) == (503, "LLM_NOT_CONFIGURED")
    assert (_count(api_db, "chat_sessions"), _count(api_db, "chat_messages")) == (0, 0)


@pytest.mark.parametrize(
    ("setup", "status", "code"),
    [("unknown", 404, "REPOSITORY_NOT_FOUND"), ("unsynced", 409, "NO_SYNC_DATA"),
     ("bad_period", 422, "INVALID_DATE_RANGE")],
)  # fmt: skip
def test_invalid_requests_store_nothing(
    api_db: Database, make_settings: SettingsFactory, setup: str, status: int, code: str
) -> None:
    repo_id = _story(api_db, status=None) if setup == "unsynced" else _story(api_db)
    target = repo_id + 99 if setup == "unknown" else repo_id
    extra = {"date_from": "2026-11-15", "date_to": "2026-11-01"} if setup == "bad_period" else {}
    llm = FakeLLM(_answer())
    with _client(api_db, make_settings, llm) as client:
        response = _ask(client, target, **extra)
    assert (response.status_code, response.json()["code"]) == (status, code)
    assert (_count(api_db, "chat_sessions"), _count(api_db, "chat_messages"), llm.calls) == (
        0,
        0,
        [],
    )


def test_insufficient_evidence_is_a_stored_answer_without_a_model(
    api_db: Database, make_settings: SettingsFactory
) -> None:
    repo_id = _story(api_db)
    llm = FakeLLM(_answer())
    with _client(api_db, make_settings, llm) as client:
        body = _ask(client, repo_id, question="kubernetes helm chart").json()
        assert (body["insufficient_evidence"], body["sources"], body["model_id"]) == (
            True,
            [],
            None,
        )
        history = client.get(f"/api/chat-sessions/{body['session_id']}/messages").json()
        assert history["items"][1]["model_id"] is None and llm.calls == []


def test_partial_data_is_visible(api_db: Database, make_settings: SettingsFactory) -> None:
    repo_id = _story(api_db, status=SyncStatus.PARTIAL)
    with _client(api_db, make_settings, FakeLLM(_answer())) as client:
        body = _ask(client, repo_id).json()
    assert body["coverage"]["data_partial"] is True and body["uncertainty_notes"]


# ------------------------------------------------------------------ data rules


def test_long_questions_get_a_short_title(api_db: Database, make_settings: SettingsFactory) -> None:
    repo_id = _story(api_db)
    question = "auth token " + "x" * 1980
    with _client(api_db, make_settings, FakeLLM(_answer())) as client:
        body = _ask(client, repo_id, question=question).json()
        title = client.get(f"/api/repositories/{repo_id}/chat-sessions").json()["items"][0]["title"]
        content = client.get(f"/api/chat-sessions/{body['session_id']}/messages").json()["items"][0]
    assert len(title) <= 80 and content["content"] == question


def test_only_user_and_assistant_roles_exist(
    api_db: Database, make_settings: SettingsFactory
) -> None:
    repo_id = _story(api_db)
    with _client(api_db, make_settings, FakeLLM(_answer())) as client:
        session_id = _ask(client, repo_id).json()["session_id"]
    with pytest.raises(IntegrityError), api_db.session_scope() as session:
        session.execute(
            text(
                "INSERT INTO chat_messages (session_id, role, content) VALUES (:s, 'system', 'x')"
            ),
            {"s": session_id},
        )
    assert _count(api_db, "chat_messages") == 2

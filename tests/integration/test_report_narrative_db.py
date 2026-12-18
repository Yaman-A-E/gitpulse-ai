"""Report narrative with a fake model on the disposable test PostgreSQL (``--gitpulse-db``).

WP-21; FR-050, FR-052-FR-054, AI_AND_EVIDENCE §7.2 and §9.1. The model is replaced by a
fake that returns a fixed structured answer or raises a typed provider error; the
evidence, the payload and every check run for real.
"""

from __future__ import annotations

import asyncio
from collections.abc import Iterator
from datetime import date
from typing import Any

import pytest
from alembic import command
from alembic.config import Config
from sqlalchemy import text

from app.db.repositories import relation_store
from app.db.session import Database
from app.domain.enums import ReportStatus, SyncStatus
from app.domain.prompts import SYSTEM_PROMPTS, data_message
from app.integrations.llm_client import (
    LLMBadOutput,
    LLMRateLimited,
    LLMTimeout,
    LLMUnavailable,
    estimate_tokens,
)
from app.schemas.common import Caps
from app.services.report_narrative import ReportDraft, ReportNarrator, draft_report
from app.services.report_service import ReportService
from tests.conftest import REPO_ROOT
from tests.integration.test_analytics_db import NOW, REPO, _commit, _issue, _pr, _seed
from tests.integration.test_chat_service_db import FakeLLM
from tests.support.ephemeral_db import EphemeralDatabase

pytestmark = pytest.mark.integration

CAPS = Caps(commits=1000, pull_requests=500, issues=500)
FROM, TO = date(2026, 11, 2), date(2026, 11, 15)
SHA12 = f"{12:040x}"
URL = "https://github.com/octo-org/hello-world"


@pytest.fixture(scope="module")
def rn_db(ephemeral_db: EphemeralDatabase) -> Iterator[Database]:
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
def clean(rn_db: Database) -> Iterator[None]:
    _wipe(rn_db)
    yield
    _wipe(rn_db)


def _world(database: Database, status: SyncStatus = SyncStatus.SUCCESS) -> int:
    commits = [_commit(12, "2026-11-05T10:00:00Z"), _commit(20, "2026-11-08T10:00:00Z")]
    prs = [
        _pr(12, created="2026-11-03T00:00:00Z", merged="2026-11-06T00:00:00Z", state="closed"),
        _pr(13, created="2026-11-04T00:00:00Z", closed="2026-11-07T00:00:00Z", state="closed"),
        _pr(14, created="2026-11-15T00:00:00Z"),  # 5 days before the cut-off: no signal
        _pr(6, created="2026-06-01T00:00:00Z"),  # old open PR: signal, not a period event
        # merged after the period: not an event of this period
        _pr(15, created="2026-11-14T00:00:00Z", merged="2026-11-18T00:00:00Z", state="closed"),
    ]
    issues = [
        _issue(7, created="2026-10-20T00:00:00Z", closed="2026-11-06T01:00:00Z"),
        _issue(8, created="2026-11-09T00:00:00Z"),
    ]
    repo_id = _seed(database, REPO, commits=commits, prs=prs, issues=issues, status=status)
    with database.session_scope() as session:
        relation_store.replace_pr_commit_links(session, repo_id, 12, [SHA12], complete=True)
        relation_store.replace_verified_links(session, repo_id, 7, [12])
    return repo_id


def _service(database: Database) -> ReportService:
    return ReportService(database=database, caps=CAPS, max_range_days=366, clock=lambda: NOW)


def _draft(
    database: Database,
    repo_id: int,
    llm: FakeLLM | None,
    *,
    max_input: int = 3500,
    date_from: date = FROM,
    date_to: date = TO,
) -> ReportDraft:
    narrator = ReportNarrator(llm=llm, max_input_tokens=max_input, max_output_tokens=1500)
    return asyncio.run(
        draft_report(_service(database), narrator, repo_id, date_from=date_from, date_to=date_to)
    )


def _answer(**changes: Any) -> dict[str, Any]:
    answer: dict[str, Any] = {
        "summary": "Dönemde 2 commit ve 1 merge edilen PR var.",
        "highlights": [
            "Token yenileme akışı değişti ve PR merge edildi [pr:12].",
            "Issue [issue:7] PR [pr:12] ile kapatıldı.",
        ],
        "signals_commentary": "Uzun süredir açık bir PR var [pr:6].",
        "uncertainty_notes": ["Değişikliğin nedeni kayıtlarda açıklanmamış."],
        "evidence_ids": ["pr:12", "issue:7", "pr:6"],
        "insufficient_evidence": False,
    }
    answer.update(changes)
    return answer


# ------------------------------------------------------------------ ready narrative


def test_verified_narrative_gives_a_ready_report(rn_db: Database) -> None:
    repo_id = _world(rn_db)
    llm = FakeLLM(_answer())
    draft = _draft(rn_db, repo_id, llm)

    assert draft.status is ReportStatus.READY
    assert (draft.model_id, draft.prompt_version) == ("fake-model", "report-v1")
    assert draft.is_partial is False and draft.ai_failure_code is None
    assert draft.narrative is not None
    assert draft.narrative.startswith("Özet\nDönemde 2 commit ve 1 merge edilen PR var.")
    assert "- Issue [issue:7] PR [pr:12] ile kapatıldı." in draft.narrative
    assert "Gözlenen sinyaller\nUzun süredir açık bir PR var [pr:6]." in draft.narrative
    assert [s["evidence_id"] for s in draft.sources_json()] == ["pr:12", "issue:7", "pr:6"]
    assert draft.sources_json()[0] == {
        "evidence_id": "pr:12", "type": "pull_request", "html_url": f"{URL}/pull/12"
    }  # fmt: skip
    metrics = draft.metrics_json()
    assert metrics["ai_failure_code"] is None and metrics["report_notes"] == []

    (call,) = llm.calls
    assert call["prompt_version"] == "report-v1" and call["max_output"] == 1500
    payload = call["payload"]
    assert payload["task"] == "repository_report"
    assert payload["trusted_analytics"]["metrics"] == metrics["metrics"]
    assert payload["trusted_analytics"]["signals"][0]["entity_evidence_id"] == "pr:6"
    events = {i["evidence_id"]: i["event"] for i in payload["evidence_items"]}
    assert events == {
        "pr:12": "merged", "issue:7": "closed", "pr:13": "closed_unmerged", "pr:14": "opened",
        "issue:8": "opened", "pr:15": "opened",  # opened in the period, merged after it
        f"commit:{SHA12}": "committed", f"commit:{20:040x}": "committed",
    }  # fmt: skip
    assert list(events)[:2] == ["pr:12", "issue:7"]  # merged and closed first
    assert {(r["source"], r["target"], r["confidence"]) for r in payload["relations"]} == {
        ("pr:12", f"commit:{SHA12}", "verified"), ("issue:7", "pr:12", "verified"),
    }  # fmt: skip


def test_made_up_sources_merges_and_relations_are_removed(rn_db: Database) -> None:
    repo_id = _world(rn_db)
    answer = _answer(
        highlights=[
            "Önemli bir güvenlik düzeltmesi yapıldı [pr:999].",  # not sent
            "PR [pr:13] main dalına merge edildi.",  # closed without merge
            "Issue [issue:8] PR [pr:12] tarafından çözüldü.",  # no stored relation
            "Yeni özellik eklendi [pr:14].",
            "Kaynaksız bir iddia.",  # no citation
        ],
        evidence_ids=["pr:999", "pr:14"],
    )
    draft = _draft(rn_db, repo_id, FakeLLM(answer))
    assert draft.status is ReportStatus.READY
    assert draft.narrative is not None
    for removed in ("[pr:999]", "[pr:13]", "[issue:8]", "Kaynaksız"):
        assert removed not in draft.narrative
    assert "- Yeni özellik eklendi [pr:14]." in draft.narrative
    assert {"narrative_sentences_removed", "narrative_unknown_evidence_ids",
            "narrative_uncited_highlights_removed"} <= set(draft.notes)  # fmt: skip
    assert "pr:999" not in [s.evidence_id for s in draft.sources]
    assert "doğrulanamayan bazı cümleler" in draft.narrative  # reader is told


# ------------------------------------------------------------------ failures


def test_without_a_model_the_report_is_partial_and_no_call_is_made(rn_db: Database) -> None:
    repo_id = _world(rn_db)
    draft = _draft(rn_db, repo_id, None)
    assert draft.status is ReportStatus.PARTIAL_WITHOUT_NARRATIVE
    assert (draft.narrative, draft.model_id, draft.prompt_version) == (None, None, None)
    assert draft.is_partial is True
    assert draft.metrics_json()["ai_failure_code"] == "LLM_NOT_CONFIGURED"
    assert [s.evidence_id for s in draft.sources] == ["pr:6"]  # signal sources stay
    assert draft.metrics_json()["metrics"]["commit_count"] == 2  # numbers are intact


@pytest.mark.parametrize(
    ("error", "code"),
    [
        (LLMTimeout(), "UPSTREAM_TIMEOUT"),
        (LLMBadOutput("invalid_json"), "LLM_BAD_OUTPUT"),
        (LLMUnavailable("auth"), "LLM_UNAVAILABLE"),
    ],
)
def test_provider_errors_give_a_flagged_partial_report(
    rn_db: Database, error: Exception, code: str
) -> None:
    repo_id = _world(rn_db)
    draft = _draft(rn_db, repo_id, FakeLLM(error))
    assert draft.status is ReportStatus.PARTIAL_WITHOUT_NARRATIVE
    assert draft.narrative is None and draft.is_partial is True
    assert draft.ai_failure_code == code
    assert draft.metrics_json()["ai_failure_code"] == code
    assert draft.prompt_version == "report-v1"


def test_rate_limit_is_raised_so_nothing_gets_stored(rn_db: Database) -> None:
    repo_id = _world(rn_db)
    with pytest.raises(LLMRateLimited):
        _draft(rn_db, repo_id, FakeLLM(LLMRateLimited("local_budget", retry_after_seconds=9)))


@pytest.mark.parametrize(
    "answer",
    [
        # Nothing cited although evidence was sent and not reported as insufficient.
        _answer(highlights=[], signals_commentary="", evidence_ids=[]),
        # Every sentence of the summary is unsupported.
        _answer(summary="Dönemde 999 commit var."),
    ],
)
def test_unsupported_narratives_are_not_published(rn_db: Database, answer: dict[str, Any]) -> None:
    repo_id = _world(rn_db)
    draft = _draft(rn_db, repo_id, FakeLLM(answer))
    assert draft.status is ReportStatus.PARTIAL_WITHOUT_NARRATIVE
    assert draft.narrative is None and draft.ai_failure_code == "LLM_BAD_OUTPUT"
    assert draft.model_id == "fake-model"  # the model answered; its text was rejected


# ------------------------------------------------------------------ data situations


def test_a_period_without_events_can_have_a_cautious_ready_narrative(rn_db: Database) -> None:
    repo_id = _world(rn_db)
    answer = _answer(
        summary="Bu dönemde kayıtlı bir olay görünmüyor.", highlights=[],
        signals_commentary="", evidence_ids=[], insufficient_evidence=True,
    )  # fmt: skip
    llm = FakeLLM(answer)
    draft = _draft(rn_db, repo_id, llm, date_from=date(2026, 9, 1), date_to=date(2026, 9, 10))
    assert draft.status is ReportStatus.READY
    assert llm.calls[0]["payload"]["evidence_items"] == []
    assert "no_period_events" in draft.notes


def test_partial_sync_keeps_a_ready_report_flagged_partial(rn_db: Database) -> None:
    repo_id = _world(rn_db, status=SyncStatus.PARTIAL)
    draft = _draft(rn_db, repo_id, FakeLLM(_answer()))
    assert draft.status is ReportStatus.READY
    assert draft.is_partial is True
    assert draft.narrative is not None and "Senkronize veri kısmi" in draft.narrative


def test_evidence_is_trimmed_to_the_input_budget(rn_db: Database) -> None:
    repo_id = _world(rn_db)
    full = FakeLLM(_answer())
    _draft(rn_db, repo_id, full)
    needed = estimate_tokens(SYSTEM_PROMPTS["report-v1"]) + estimate_tokens(
        data_message(full.calls[0]["payload"])
    )
    llm = FakeLLM(_answer(highlights=["Akış değişti [pr:12]."]))
    draft = _draft(rn_db, repo_id, llm, max_input=needed - 1)
    sent = llm.calls[0]["payload"]["evidence_items"]
    assert 0 < len(sent) < len(full.calls[0]["payload"]["evidence_items"])
    assert "evidence_trimmed_for_model" in draft.notes

    nothing_fits = FakeLLM(_answer())
    draft = _draft(rn_db, repo_id, nothing_fits, max_input=50)
    assert nothing_fits.calls == []
    assert draft.ai_failure_code == "LLM_INPUT_BUDGET"


def test_events_after_the_period_are_not_evidence(rn_db: Database) -> None:
    repo_id = _world(rn_db)
    llm = FakeLLM(_answer())
    _draft(rn_db, repo_id, llm, date_from=date(2026, 11, 2), date_to=date(2026, 11, 12))
    ids = [i["evidence_id"] for i in llm.calls[0]["payload"]["evidence_items"]]
    assert "pr:15" not in ids  # created 11-14, merged 11-18: outside 11-02..11-12
    assert all("2026-11-02" <= i["event_at"][:10] <= "2026-11-12"
               for i in llm.calls[0]["payload"]["evidence_items"])  # fmt: skip

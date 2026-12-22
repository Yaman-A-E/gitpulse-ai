"""retrieval-v1 query planning, ranking and the request/package contract (WP-16)."""

from __future__ import annotations

from datetime import UTC, date, datetime

import pytest

from app.domain.enums import EvidenceType
from app.domain.evidence import EvidenceId, EvidenceItem
from app.domain.periods import Period
from app.domain.retrieval import (
    MAX_TERMS,
    Candidate,
    QueryPlan,
    is_match,
    plan_query,
    relevance,
    stem,
)
from app.schemas.common import Caps, DataCoverage
from app.services.evidence_service import EvidencePackage, EvidenceRequest, EvidenceRequestError

pytestmark = pytest.mark.unit

START = datetime(2026, 11, 1, tzinfo=UTC)
END = datetime(2026, 11, 15, tzinfo=UTC)


def test_keywords_skip_stop_words_numbers_and_short_words() -> None:
    plan = plan_query("Geçen ay authentication modülünde ne değişti? 2026 ui")
    assert plan.terms == ("authentica", "modül")
    assert plan.numbers == frozenset() and plan.sha_prefixes == ()


@pytest.mark.parametrize(
    ("question", "numbers"),
    [
        ("PR #12 neden kapandı?", {12}),
        ("pr 12 and issue 7", {12, 7}),
        ("Pull request 44 ile ilgili", {44}),
        ("#0 ve #99999999999", set()),
        ("12 commit var mı", set()),
    ],
)
def test_explicit_numbers(question: str, numbers: set[int]) -> None:
    assert plan_query(question).numbers == frozenset(numbers)


def test_commit_hashes_need_letters_and_digits() -> None:
    plan = plan_query("abc1234 ve DEADBEEF1 ile deadbeef ve 1234567 commit'leri")
    assert plan.sha_prefixes == ("abc1234", "deadbeef1")
    assert "deadb" in plan.terms  # only letters: an ordinary word (stemmed), not a hash


def test_terms_are_unique_ordered_and_capped() -> None:
    plan = plan_query("alpha beta gamma delta epsilon zeta theta kappa lambda sigma alpha")
    assert plan.terms == ("alpha", "beta", "gamma", "delta", "epsil", "zeta", "theta", "kappa")
    assert len(plan.terms) == MAX_TERMS


def test_turkish_capital_i_and_suffixes() -> None:
    assert plan_query("İSTEK zamanaşımı").terms == ("istek", "zamana")
    assert stem("commit") == "commit" and stem("değişiklikleri") == "değişiklik"


@pytest.mark.parametrize(
    "question",
    [
        "reponun durumu nasil",
        "Reponun durumu nasıl?",
        "repo nasıl gidiyor",
        "Projenin genel durumu hakkında bilgi verir misin?",
        "repository'nin son durumu",
        "Give me an overview of the project status",
        "son değişiklikler neler",
        "Son iki haftada hangi PR'lar merge edildi?",
        "Which pull requests were merged?",
        "kaç issue kapandı",
    ],
)
def test_general_questions_about_the_repository_use_recent_events(question: str) -> None:
    """FR-041, FR-046: a question without a topic is answered from the most recent records
    instead of an empty package, also when typed without Turkish letters."""
    plan = plan_query(question)
    assert plan.terms == () and not plan.has_criteria


def test_stop_words_match_without_turkish_letters_but_topics_stay() -> None:
    """FR-041: diacritics only matter for stop words; topic words are still searched."""
    assert plan_query("login sayfasi nasil calisiyor").terms == ("login", "sayfa")
    assert plan_query("Login sayfası nasıl çalışıyor?").terms == ("login", "sayfa")
    assert plan_query("cache katmanının durumu").terms == ("cache", "katman")


def test_apostrophe_suffixes_are_not_keywords() -> None:
    """FR-041: "PR'daki" or "README'nin" give the word itself, not the suffix."""
    plan = plan_query("README'nin içeriği ve parser'daki hata")
    assert plan.terms == ("readme", "içeri", "parser", "hata")
    assert plan_query("don't use dir listing").terms == ("don", "use", "dir", "listi")
    assert plan_query("repository\u2019nin durumu").terms == ()  # typographic apostrophe


def test_sql_looking_text_is_only_words() -> None:
    plan = plan_query("'; DROP TABLE commits; -- 100%_done")
    assert plan.terms == ("drop", "table", "done")  # "commits" names a record type


def _candidate(**changes: object) -> Candidate:
    data: dict[str, object] = {
        "key": "pr:12", "number": 12, "sha": None, "title": "Fix login token",
        "text": "Refresh expired token", "event_at": END,
    }  # fmt: skip
    data.update(changes)
    return Candidate(**data)  # type: ignore[arg-type]


def test_reference_beats_title_beats_text_beats_recency() -> None:
    plan = QueryPlan(("token",), frozenset({12}), ())
    by_ref = relevance(_candidate(title="x", text="y"), plan, START, END)
    by_title = relevance(_candidate(number=1, text="y"), plan, START, END)
    by_text = relevance(_candidate(number=1, title="x"), plan, START, END)
    by_time = relevance(_candidate(number=1, title="x", text="y"), plan, START, END)
    assert 1.0 >= by_ref > by_title > by_text > by_time >= 0.0
    assert relevance(_candidate(), plan, START, END) == 1.0
    assert (
        relevance(_candidate(event_at=START, number=1, title="x", text="y"), plan, START, END) == 0
    )


def test_match_rules() -> None:
    plan = QueryPlan(("token",), frozenset(), ("abc1234",))
    assert is_match(_candidate(), plan)
    assert is_match(_candidate(title="x", text="y", number=None, sha="abc1234" + "0" * 33), plan)
    assert not is_match(_candidate(title="x", text="y"), plan)
    assert is_match(_candidate(title="x", text="y"), QueryPlan((), frozenset(), ()))


@pytest.mark.parametrize("question", ["", "  a ", "x" * 2001])
def test_question_length_is_checked(question: str) -> None:
    with pytest.raises(EvidenceRequestError):
        EvidenceRequest(repository_id=1, question=question)


def test_types_must_not_be_empty() -> None:
    with pytest.raises(EvidenceRequestError):
        EvidenceRequest(repository_id=1, question="token", types=frozenset())


def _item(evidence: EvidenceId) -> EvidenceItem:
    return EvidenceItem(evidence, 1, END, "t", "", "https://github.com/o/r/pull/1", "x")


def test_allowlist_resolves_only_its_own_ids() -> None:
    a, b = EvidenceId.for_pull_request(1), EvidenceId.for_issue(2)
    coverage = DataCoverage(
        data_partial=False, data_cutoff_at=None, last_successful_sync_at=None,
        sync_status="success", window_from=None, window_to=None, default_branch_only=True,
        missing_sections=[], caps=Caps(commits=1, pull_requests=1, issues=1), notes=[],
    )  # fmt: skip
    package = EvidencePackage(
        repository_id=1, period=Period(date(2026, 11, 1), date(2026, 11, 14)), coverage=coverage,
        items=(_item(a), _item(b)), mode="search", total_chars=2,
        _by_id={"pr:1": _item(a), "issue:2": _item(b)},
    )  # fmt: skip
    assert package.allowlist == frozenset({"pr:1", "issue:2"})
    resolved = package.resolve(["issue:2", "pr:999", "issue:2", "pr:1", 7])  # type: ignore[list-item]
    assert [str(i.evidence_id) for i in resolved] == ["issue:2", "pr:1"]
    assert not package.insufficient_evidence
    assert EvidenceType.PULL_REQUEST in {i.type for i in resolved}

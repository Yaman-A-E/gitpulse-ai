"""Every requirement is traced to tests and the traceability document is current
(WP-28; NFR-014, AT-15)."""

from __future__ import annotations

import pytest

from tests.support import traceability

pytestmark = pytest.mark.unit


def test_every_requirement_id_is_named_by_a_test() -> None:
    ids = traceability.requirement_ids()
    assert len(ids) >= 120  # 66 FR, 16 SAFE, 10 SEC, 14 NFR, 15 AT
    missing = [requirement for requirement, files in traceability.references().items() if not files]
    assert missing == []


def test_ranges_are_expanded() -> None:
    assert traceability.named_ids("FR-028-FR-032 and AT-01\u201303") >= {
        "FR-028", "FR-030", "FR-032", "AT-01", "AT-02", "AT-03",
    }  # fmt: skip


def test_the_traceability_document_is_current() -> None:
    written = traceability.DOCUMENT.read_text(encoding="utf-8")
    assert written == traceability.render(), (
        "docs/TRACEABILITY.md is out of date: python -m tests.support.traceability --write"
    )

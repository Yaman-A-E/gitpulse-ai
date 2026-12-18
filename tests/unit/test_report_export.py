"""Markdown export of stored reports (WP-22; FR-057, API_CONTRACT §7.4, AI_AND_EVIDENCE §9.3)."""

from __future__ import annotations

import re
from datetime import UTC, date, datetime
from typing import Any

from app.services.report_archive import summary_of
from app.services.report_export import StoredReport, escape, render_markdown

URL = "https://github.com/octo-org/hello-world"
SHA = "b" * 40


def _report(**changes: Any) -> StoredReport:
    values: dict[str, Any] = {
        "id": 30,
        "date_from": date(2026, 11, 1),
        "date_to": date(2026, 11, 14),
        "data_cutoff_at": datetime(2026, 11, 20, 16, 30, tzinfo=UTC),
        "generated_at": datetime(2026, 11, 20, 17, 5, 12, 345678, tzinfo=UTC),
        "status": "ready",
        "is_partial": False,
        "model_id": "openai/gpt-oss-20b",
        "prompt_version": "report-v1",
        "metrics_json": {
            "repository": {"id": 7, "full_name": "octo-org/hello-world"},
            "metrics": {
                "commit_count": 32,
                "merged_pr_count": 4,
                "closed_issue_count": 2,
                "open_pr_count_current": 3,
                "open_issue_count_current": 1,
                "mean_pr_merge_hours": None,
                "mean_pr_merge_sample_size": 0,
            },
            "comparison": {
                "previous_period": {"date_from": "2026-10-18", "date_to": "2026-10-31"},
                "data_partial": True,
                "metrics": [
                    {
                        "key": "commit_count",
                        "current": 32,
                        "previous": 0,
                        "absolute_change": 32,
                        "percentage_change": None,
                    },
                    {
                        "key": "merged_pr_count",
                        "current": 4,
                        "previous": 2,
                        "absolute_change": 2,
                        "percentage_change": 100.0,
                    },
                ],
            },
            "coverage": {
                "data_partial": False,
                "missing_sections": [],
                "notes": ["previous_period_outside_sync_window"],
            },
            "report_notes": ["narrative_sentences_removed"],
            "ai_failure_code": None,
        },
        "signals_json": [
            {
                "signal_id": "old_open_pr:5",
                "rule": "open_pr_older_than_threshold",
                "severity": "warning",
                "entity_evidence_id": "pr:5",
                "threshold": {"unit": "days", "value": 7},
                "observed": {"unit": "days", "value": 20},
                "message": "PR #5 20 gündür açık.",
                "html_url": f"{URL}/pull/5",
            },
        ],
        "narrative": (
            "Özet\nDönemde 32 commit var.\n\nÖnemli değişiklikler\n"
            f"- Token akışı değişti [pr:12].\n- Commit eklendi [commit:{SHA}].\n"
            "- Kötü [link](https://evil.example) <img src=x onerror=alert(1)> # başlık [pr:99]"
        ),
        "sources_json": [
            {"evidence_id": "pr:12", "type": "pull_request", "html_url": f"{URL}/pull/12"},
            {"evidence_id": f"commit:{SHA}", "type": "commit", "html_url": f"{URL}/commit/{SHA}"},
            {"evidence_id": "pr:5", "type": "pull_request", "html_url": f"{URL}/pull/5"},
            {
                "evidence_id": "issue:3",
                "type": "issue",
                "html_url": "https://evil.example/issues/3",
            },
        ],
    }
    values.update(changes)
    return StoredReport(**values)


def test_export_follows_the_contract_layout() -> None:
    markdown = render_markdown(_report())
    lines = markdown.split("\n")
    assert lines[0] == "# GitPulse AI Development Report"
    for expected in (
        "- Report ID: 30",
        "- Repository: octo-org/hello-world",
        "- Period (UTC): 2026-11-01 — 2026-11-14",
        "- Data cutoff: 2026-11-20T16:30:00Z",
        "- Generated: 2026-11-20T17:05:12Z",
        "- Status: ready",
        "- Commits: 32",
        "- Merged PRs: 4",
        "- Mean PR merge time (hours): N/A (sample: 0)",
        "| commit\\_count | 32 | 0 | +32 | N/A |",
        "| merged\\_pr\\_count | 4 | 2 | +2 | +100% |",
        "## AI Narrative",
        "### Özet",
        "### Önemli değişiklikler",
        f"- Token akışı değişti [PR #12]({URL}/pull/12).",
        f"- Commit eklendi [Commit bbbbbbb]({URL}/commit/{SHA}).",
        f"- pr:12 — {URL}/pull/12",
    ):
        assert expected in lines, expected
    assert "(partial data)" in markdown  # previous period not fully synced
    assert "previous\\_period\\_outside\\_sync\\_window" in markdown
    assert markdown.endswith("\n") and "\r" not in markdown


def test_untrusted_text_cannot_add_links_html_or_headings() -> None:
    markdown = render_markdown(_report())
    bad = next(line for line in markdown.split("\n") if "Kötü" in line)
    assert "evil.example" not in bad and "\\[link\\]\\(\\(link removed\\)" in bad
    assert re.search(r"(?<!\\)<img", bad) is None and "\\<img" in bad
    assert "\\# başlık" in bad
    assert "\\[pr:99\\]" in bad  # a citation without a stored source stays plain text
    # A stored source with a foreign URL is never linked.
    assert "https://evil.example/issues/3" not in markdown
    assert "- issue:3\n" in markdown


def test_same_report_gives_identical_bytes_and_no_export_time() -> None:
    first = render_markdown(_report()).encode("utf-8")
    assert first == render_markdown(_report()).encode("utf-8")
    assert b"Exported" not in first


def test_partial_report_without_narrative() -> None:
    metrics = dict(_report().metrics_json, ai_failure_code="LLM_NOT_CONFIGURED")
    markdown = render_markdown(
        _report(
            status="partial_without_narrative",
            is_partial=True,
            narrative=None,
            model_id=None,
            prompt_version=None,
            metrics_json=metrics,
            sources_json=[],
            signals_json=[],
        )
    )
    assert "- Status: partial\\_without\\_narrative" in markdown
    assert "- Partial: yes" in markdown
    assert "- AI narrative unavailable: LLM\\_NOT\\_CONFIGURED" in markdown
    assert "No AI narrative in this report." in markdown
    assert "No rule signal in this snapshot." in markdown and "No sources." in markdown
    assert "- Model: N/A" in markdown


def test_escape_handles_markdown_and_line_starts() -> None:
    assert escape("a*b_c`d") == "a\\*b\\_c\\`d"
    assert escape("- liste") == "\\- liste"
    assert escape("1. madde") == "1\\. madde"
    assert escape("çok   boşluk\nsatır") == "çok boşluk satır"


def test_list_summary_is_the_summary_section_without_citations() -> None:
    narrative = "Özet\nİlk cümle [pr:1]. İkinci.\n\nÖnemli değişiklikler\n- x [pr:1]"
    assert summary_of(narrative) == "İlk cümle. İkinci."
    assert summary_of(None) is None
    long = "Özet\n" + "a" * 500
    summary = summary_of(long)
    assert summary is not None and len(summary) == 200 and summary.endswith("…")

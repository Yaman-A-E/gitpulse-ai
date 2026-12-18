"""Markdown export of a stored report (WP-22; FR-057, API_CONTRACT §7.4, AI_AND_EVIDENCE §9.3).

The export reads only the stored snapshot: no analytics, GitHub or model call, and no
value of the moment (such as the export time) - the same report always gives the same
bytes. All stored text is treated as untrusted: Markdown and HTML characters are
escaped and bare URLs are removed, so a title or narrative cannot add links, images,
headings or HTML. Links are
built only from the stored, backend-verified sources and are checked against the
repository once more; inline citations like ``[pr:12]`` become those links.
"""

from __future__ import annotations

import re
from collections.abc import Mapping
from dataclasses import dataclass
from datetime import UTC, date, datetime
from typing import Any

from app.domain.report_gate import SECTION_TITLES
from app.integrations.github_models import GitHubItemRejected, HtmlKind, verified_html_url

_ESCAPE = re.compile(r"([\\`*_{}\[\]()<>|~!#&])")
_URL = re.compile(r"(?:https?://|www\.)\S+", re.IGNORECASE)
URL_REMOVED = "(link removed)"
_LINE_START = re.compile(r"^(\s*)([-+=]|\d+[.)])")
_CITATION = re.compile(r"\[(commit:[0-9a-f]{40,64}|pr:[1-9][0-9]{0,9}|issue:[1-9][0-9]{0,9})\]")
_KIND: dict[str, HtmlKind] = {"commit": "commit", "pr": "pull_request", "issue": "issue"}
_METRIC_LABELS = (
    ("commit_count", "Commits"),
    ("merged_pr_count", "Merged PRs"),
    ("closed_issue_count", "Closed issues"),
    ("open_pr_count_current", "Open PRs (at last sync)"),
    ("open_issue_count_current", "Open issues (at last sync)"),
)


@dataclass(frozen=True)
class StoredReport:
    id: int
    date_from: date
    date_to: date
    data_cutoff_at: datetime
    generated_at: datetime
    status: str
    is_partial: bool
    model_id: str | None
    prompt_version: str | None
    metrics_json: Mapping[str, Any]
    signals_json: list[Any]
    narrative: str | None
    sources_json: list[Any]


def _escape_inline(text: str) -> str:
    """Escape Markdown/HTML; URLs in stored text are removed (renderers would autolink them)."""
    return _ESCAPE.sub(r"\\\1", _URL.sub(URL_REMOVED, text))


def escape(text: str) -> str:
    """Plain text safe inside a Markdown line (whitespace runs become one space)."""
    return _LINE_START.sub(_protect_line_start, _escape_inline(" ".join(str(text).split())))


def _protect_line_start(match: re.Match[str]) -> str:
    """``- x`` -> ``\\- x`` and ``1. x`` -> ``1\\. x``: no list or heading from plain text."""
    lead, mark = match.group(1), match.group(2)
    return lead + (mark[:-1] + "\\" + mark[-1] if mark[0].isdigit() else "\\" + mark)


def _iso(moment: datetime) -> str:
    return moment.astimezone(UTC).strftime("%Y-%m-%dT%H:%M:%SZ")


def _number(value: Any) -> str:
    if isinstance(value, bool) or value is None:
        return "N/A"
    if isinstance(value, int):
        return str(value)
    if isinstance(value, float):
        return f"{value:g}"
    return escape(str(value))


def _links(full_name: str, sources: list[Any]) -> dict[str, tuple[str, str]]:
    """``evidence_id -> (label, url)`` for sources whose URL is still verifiable."""
    links: dict[str, tuple[str, str]] = {}
    for source in sources:
        if not isinstance(source, Mapping):
            continue
        evidence_id, url = source.get("evidence_id"), source.get("html_url")
        if not isinstance(evidence_id, str) or not isinstance(url, str):
            continue
        match = _CITATION.fullmatch(f"[{evidence_id}]")
        if match is None:
            continue
        prefix, key = evidence_id.split(":", 1)
        try:
            checked = verified_html_url(url, full_name, _KIND[prefix], key)
        except GitHubItemRejected:
            continue
        label = {"pr": f"PR #{key}", "issue": f"Issue #{key}", "commit": f"Commit {key[:7]}"}
        links[evidence_id] = (label[prefix], checked)
    return links


def _with_links(text: str, links: Mapping[str, tuple[str, str]]) -> str:
    """Escaped text in which stored, verified citations become links."""
    text = " ".join(text.split())
    parts: list[str] = []
    position = 0
    for match in _CITATION.finditer(text):
        parts.append(_escape_inline(text[position : match.start()]))
        link = links.get(match.group(1))
        parts.append(f"[{link[0]}]({link[1]})" if link else _escape_inline(match.group(0)))
        position = match.end()
    parts.append(_escape_inline(text[position:]))
    return _LINE_START.sub(_protect_line_start, "".join(parts))


def _narrative(narrative: str, links: Mapping[str, tuple[str, str]]) -> list[str]:
    lines: list[str] = []
    for raw in narrative.split("\n"):
        line = raw.strip()
        if not line:
            if lines and lines[-1] != "":
                lines.append("")
            continue
        if line in SECTION_TITLES:
            if lines and lines[-1] != "":
                lines.append("")
            lines += [f"### {line}", ""]
        elif line.startswith("- "):
            lines.append("- " + _with_links(line[2:], links))
        else:
            lines.append(_with_links(line, links))
    while lines and lines[-1] == "":
        lines.pop()
    return lines


def render_markdown(report: StoredReport) -> str:
    metrics_json = report.metrics_json
    repository = metrics_json.get("repository")
    full_name = repository.get("full_name", "") if isinstance(repository, Mapping) else ""
    coverage = metrics_json.get("coverage")
    coverage = coverage if isinstance(coverage, Mapping) else {}
    metrics = metrics_json.get("metrics")
    metrics = metrics if isinstance(metrics, Mapping) else {}
    links = _links(str(full_name), report.sources_json)

    out = [
        "# GitPulse AI Development Report",
        "",
        f"- Report ID: {report.id}",
        f"- Repository: {escape(str(full_name))}",
        f"- Period (UTC): {report.date_from.isoformat()} — {report.date_to.isoformat()}",
        f"- Data cutoff: {_iso(report.data_cutoff_at)}",
        f"- Generated: {_iso(report.generated_at)}",
        f"- Status: {escape(report.status)}",
        f"- Partial: {'yes' if report.is_partial else 'no'}",
        f"- Model: {escape(report.model_id) if report.model_id else 'N/A'}",
        f"- Prompt version: {escape(report.prompt_version) if report.prompt_version else 'N/A'}",
        "",
        "## Coverage",
        "",
        f"- Data partial: {'yes' if coverage.get('data_partial') else 'no'}",
        "- Missing sections: "
        + (", ".join(escape(str(s)) for s in coverage.get("missing_sections") or []) or "none"),
        "- Notes: "
        + (
            ", ".join(
                escape(str(n))
                for n in [*(coverage.get("notes") or []), *(metrics_json.get("report_notes") or [])]
            )
            or "none"
        ),
    ]
    failure = metrics_json.get("ai_failure_code")
    if failure:
        out.append(f"- AI narrative unavailable: {escape(str(failure))}")

    out += ["", "## Metrics", ""]
    out += [f"- {label}: {_number(metrics.get(key))}" for key, label in _METRIC_LABELS]
    out.append(
        f"- Mean PR merge time (hours): {_number(metrics.get('mean_pr_merge_hours'))} "
        f"(sample: {_number(metrics.get('mean_pr_merge_sample_size'))})"
    )

    comparison = metrics_json.get("comparison")
    if isinstance(comparison, Mapping):
        previous = comparison.get("previous_period")
        previous = previous if isinstance(previous, Mapping) else {}
        out += [
            "",
            "## Comparison with the previous period",
            "",
            f"Previous period (UTC): {escape(str(previous.get('date_from', '')))} — "
            f"{escape(str(previous.get('date_to', '')))}"
            + (" (partial data)" if comparison.get("data_partial") else ""),
            "",
            "| Metric | Current | Previous | Change | Change % |",
            "|---|---|---|---|---|",
        ]
        for row in comparison.get("metrics") or []:
            if not isinstance(row, Mapping):
                continue
            change = row.get("absolute_change")
            percent = row.get("percentage_change")
            out.append(
                f"| {escape(str(row.get('key', '')))} | {_number(row.get('current'))} | "
                f"{_number(row.get('previous'))} | "
                f"{f'{change:+d}' if isinstance(change, int) else 'N/A'} | "
                f"{f'{percent:+g}%' if isinstance(percent, (int, float)) else 'N/A'} |"
            )

    out += ["", "## Signals", ""]
    signals = [s for s in report.signals_json if isinstance(s, Mapping)]
    if not signals:
        out.append("No rule signal in this snapshot.")
    for signal in signals:
        observed, threshold = signal.get("observed"), signal.get("threshold")
        measure = ""
        if isinstance(observed, Mapping) and isinstance(threshold, Mapping):
            measure = (
                f" (observed {_number(observed.get('value'))} {escape(str(observed.get('unit')))}"
                f", threshold {_number(threshold.get('value'))} "
                f"{escape(str(threshold.get('unit')))})"
            )
        entity = signal.get("entity_evidence_id")
        link = links.get(entity) if isinstance(entity, str) else None
        out.append(
            f"- {escape(str(signal.get('severity', '')))} · {escape(str(signal.get('rule', '')))}: "
            f"{escape(str(signal.get('message', '')))}{measure}"
            + (f" — [{link[0]}]({link[1]})" if link else "")
        )

    out += ["", "## AI Narrative", ""]
    if report.narrative:
        out += _narrative(report.narrative, links)
    else:
        out.append("No AI narrative in this report.")

    out += ["", "## Evidence", ""]
    if not report.sources_json:
        out.append("No sources.")
    for source in report.sources_json:
        if not isinstance(source, Mapping):
            continue
        evidence_id = str(source.get("evidence_id", ""))
        link = links.get(evidence_id)
        out.append(f"- {escape(evidence_id)} — {link[1]}" if link else f"- {escape(evidence_id)}")
    return "\n".join(out) + "\n"

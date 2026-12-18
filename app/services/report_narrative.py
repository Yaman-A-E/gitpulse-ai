"""AI narrative of a report (WP-21; FR-052-FR-054, FR-050, AI_AND_EVIDENCE §9.1 steps 5-7).

Input: the deterministic :class:`~app.services.report_service.ReportBasis` and the
evidence of the period's events, both read in the same transaction. Steps:

1. Without a configured model nothing is sent: the outcome carries
   ``LLM_NOT_CONFIGURED`` and the report is stored without a narrative.
2. The payload holds the precomputed analytics as ``trusted_analytics`` (the model must
   not recompute them), the evidence items with their event in the period and the stored
   relations between them. It is fitted to ``GITPULSE_LLM_MAX_INPUT_TOKENS`` by leaving
   out the lowest-ranked items; only items that were really sent may be cited.
3. One structured call (``report-v1``) with the report output limit.
4. Every part of the answer passes :mod:`app.domain.report_gate`. Highlights without a
   valid citation are dropped; an empty summary, or a narrative that cites nothing
   although evidence was sent and the model did not report insufficient evidence, is a
   bad output.
5. Provider errors and bad outputs become a failure code - the report is then stored as
   ``partial_without_narrative`` and the code is kept in its snapshot. A rate limit is
   different: nothing is stored and the caller gets ``429`` to try again later.

Sources are built by the backend: the evidence items and signal entities cited in the
kept text, with URLs verified earlier. The model's own list of ids is only compared.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import UTC, date, datetime
from typing import Any

from starlette.concurrency import run_in_threadpool

from app.domain.answer_gate import allowed_tokens
from app.domain.enums import ReportStatus
from app.domain.evidence import EvidenceItem
from app.domain.prompts import REPORT_PROMPT_VERSION, SYSTEM_PROMPTS, data_message
from app.domain.report_gate import (
    GateTally,
    citations_in,
    clean,
    compose_narrative,
    facts_for,
    gate_report_text,
)
from app.integrations.llm_client import (
    LLMClient,
    LLMError,
    LLMRateLimited,
    estimate_tokens,
)
from app.schemas.llm import MAX_NOTE_CHARS, ReportNarrativeAnswer
from app.schemas.reports import ReportSource
from app.services.evidence_service import ReportEvidence
from app.services.report_service import ReportBasis, ReportService

MODEL_EXCERPT_CHARS = 300
MAX_PAYLOAD_SIGNALS = 20
MAX_NARRATIVE_NOTES = 8

NOTE_TRIMMED = "evidence_trimmed_for_model"
NOTE_SENTENCES = "narrative_sentences_removed"
NOTE_UNKNOWN_IDS = "narrative_unknown_evidence_ids"
NOTE_UNCITED = "narrative_uncited_highlights_removed"
NOTE_URLS = "narrative_urls_removed"
NOTE_NO_EVIDENCE = "no_period_events"

_READER_NOTES = {
    "partial": "Senkronize veri kısmi; bazı kayıtlar eksik olabilir.",
    "requested_period_outside_sync_window": (
        "Seçilen dönemin bir kısmı senkronize edilen aralığın dışında; o günler eksik olabilir."
    ),
    NOTE_TRIMMED: "Dönemin bazı kayıtları model bütçesine sığmadığı için anlatıya dahil edilmedi.",
    NOTE_SENTENCES: (
        "Kayıtlarla doğrulanamayan bazı cümleler (sayı, kaynak, birleştirme veya ilişki "
        "iddiası) anlatıdan çıkarıldı."
    ),
}


@dataclass(frozen=True)
class NarrativeOutcome:
    narrative: str | None
    sources: tuple[ReportSource, ...]
    model_id: str | None
    prompt_version: str | None
    failure_code: str | None
    notes: tuple[str, ...]


def _iso(moment: datetime) -> str:
    return moment.astimezone(UTC).isoformat(timespec="seconds").replace("+00:00", "Z")


def _cut(text: str, limit: int) -> str:
    return text if len(text) <= limit else text[: limit - 1].rstrip() + "…"


def _unique(values: list[str]) -> tuple[str, ...]:
    return tuple(dict.fromkeys(v for v in values if v))


class ReportNarrator:
    def __init__(
        self, *, llm: LLMClient | None, max_input_tokens: int, max_output_tokens: int
    ) -> None:
        self._llm = llm
        self._max_input_tokens = max_input_tokens
        self._max_output_tokens = max_output_tokens

    async def narrate(self, basis: ReportBasis, evidence: ReportEvidence) -> NarrativeOutcome:
        if self._llm is None:
            return self._failed("LLM_NOT_CONFIGURED", (), prompt_version=None)
        payload, sent = self._fit(basis, evidence)
        notes = list(evidence.package.notes)
        if payload is None:
            return self._failed("LLM_INPUT_BUDGET", notes)
        if len(sent) < len(evidence.package.items):
            notes.append(NOTE_TRIMMED)
        if not sent:
            notes.append(NOTE_NO_EVIDENCE)
        try:
            result = await self._llm.generate_structured(
                prompt_version=REPORT_PROMPT_VERSION,
                payload=payload,
                output=ReportNarrativeAnswer,
                max_output_tokens=self._max_output_tokens,
            )
        except LLMRateLimited:
            raise  # nothing is stored; the user tries again later
        except LLMError as exc:
            return self._failed(exc.code, notes)
        return self._verified(result.value, result.model_id, basis, evidence, payload, sent, notes)

    # ------------------------------------------------------------------ model input
    def _fit(
        self, basis: ReportBasis, evidence: ReportEvidence
    ) -> tuple[dict[str, Any] | None, list[EvidenceItem]]:
        sent = list(evidence.package.items)  # already in report priority order
        snapshot = basis.snapshot
        coverage = snapshot.coverage
        signals = [
            {
                "signal_id": s.signal_id,
                "rule": s.rule,
                "severity": s.severity,
                "entity_evidence_id": s.entity_evidence_id,
                "observed": s.observed.model_dump(mode="json"),
                "threshold": s.threshold.model_dump(mode="json"),
            }
            for s in basis.signals[:MAX_PAYLOAD_SIGNALS]
        ]
        analytics = {
            "metrics": snapshot.metrics.model_dump(mode="json"),
            "comparison": snapshot.comparison.model_dump(mode="json"),
            "signals": signals,
            "signals_total": len(basis.signals),
        }

        def build() -> dict[str, Any]:
            ids = {str(item.evidence_id) for item in sent}
            return {
                "task": "repository_report",
                "repository_full_name": basis.repository_full_name,
                "period": snapshot.period.model_dump(mode="json"),
                "coverage": {
                    "data_partial": coverage.data_partial,
                    "data_cutoff_at": _iso(basis.data_cutoff_at),
                    "default_branch_only": coverage.default_branch_only,
                    "missing_sections": list(coverage.missing_sections),
                    "notes": list(coverage.notes),
                },
                "trusted_analytics": analytics,
                "evidence_items": [
                    {
                        "evidence_id": str(item.evidence_id),
                        "type": item.type.value,
                        "event": evidence.events.get(str(item.evidence_id)),
                        "title": item.title,
                        "event_at": _iso(item.event_at),
                        "excerpt": _cut(item.excerpt, MODEL_EXCERPT_CHARS),
                    }
                    for item in sent
                ],
                "relations": [
                    {
                        "source": r.source_id,
                        "target": r.target_id,
                        "type": r.relation_type,
                        "confidence": r.confidence,
                    }
                    for r in evidence.relations
                    if r.source_id in ids and r.target_id in ids
                ],
            }

        system = estimate_tokens(SYSTEM_PROMPTS[REPORT_PROMPT_VERSION])
        payload = build()
        while system + estimate_tokens(data_message(payload)) > self._max_input_tokens:
            if not sent:
                return None, []
            sent.pop()
            payload = build()
        return payload, sent

    # ------------------------------------------------------------------ gates
    def _verified(
        self,
        answer: ReportNarrativeAnswer,
        model_id: str,
        basis: ReportBasis,
        evidence: ReportEvidence,
        payload: dict[str, Any],
        sent: list[EvidenceItem],
        notes: list[str],
    ) -> NarrativeOutcome:
        by_id = {str(item.evidence_id): item for item in sent}
        signal_sources = {source.evidence_id: source for source in basis.sources}
        allowed = set(by_id) | set(signal_sources)
        numbers, hashes = allowed_tokens([data_message(payload)])
        facts = facts_for(
            allowed_ids=allowed,
            events={k: v for k, v in evidence.events.items() if k in by_id},
            relations=[
                (r.source_id, r.target_id)
                for r in evidence.relations
                if r.source_id in by_id and r.target_id in by_id
            ],
            numbers=numbers,
            hashes=hashes,
        )
        if any(evidence_id not in allowed for evidence_id in answer.evidence_ids):
            notes.append(NOTE_UNKNOWN_IDS)

        tally = GateTally()
        summary = gate_report_text(answer.summary, facts, tally)
        highlights: list[str] = []
        for raw in answer.highlights:
            kept = gate_report_text(raw, facts, tally)
            if kept and citations_in(kept):
                highlights.append(kept)
            elif kept:
                notes.append(NOTE_UNCITED)
        commentary = gate_report_text(answer.signals_commentary, facts, tally)
        model_notes = [
            _cut(text, MAX_NOTE_CHARS)
            for note in answer.uncertainty_notes
            if (text := gate_report_text(note, facts, tally))
        ]
        if tally.removed:
            notes.append(NOTE_SENTENCES)
        if tally.urls:
            notes.append(NOTE_URLS)

        if not summary:
            return self._failed("LLM_BAD_OUTPUT", notes, model_id=model_id)
        cited = [c for c in tally.cited if c in allowed]
        if sent and not answer.insufficient_evidence and not cited:
            return self._failed("LLM_BAD_OUTPUT", notes, model_id=model_id)

        reader_notes = self._reader_notes(basis, notes)
        narrative = compose_narrative(
            clean(summary),
            highlights,
            commentary,
            list(_unique([*model_notes, *reader_notes]))[:MAX_NARRATIVE_NOTES],
        )
        sources = [
            ReportSource(
                evidence_id=evidence_id,
                type=by_id[evidence_id].type.value,
                html_url=by_id[evidence_id].html_url,
            )
            if evidence_id in by_id
            else signal_sources[evidence_id]
            for evidence_id in cited
        ]
        return NarrativeOutcome(
            narrative=narrative,
            sources=tuple(sources),
            model_id=model_id,
            prompt_version=REPORT_PROMPT_VERSION,
            failure_code=None,
            notes=_unique(notes),
        )

    @staticmethod
    def _reader_notes(basis: ReportBasis, notes: list[str]) -> list[str]:
        result: list[str] = []
        if basis.coverage.data_partial:
            result.append(_READER_NOTES["partial"])
        for code in [*basis.coverage.notes, *notes]:
            if code in _READER_NOTES:
                result.append(_READER_NOTES[code])
        return result

    @staticmethod
    def _failed(
        code: str,
        notes: list[str] | tuple[str, ...],
        *,
        model_id: str | None = None,
        prompt_version: str | None = REPORT_PROMPT_VERSION,
    ) -> NarrativeOutcome:
        return NarrativeOutcome(
            narrative=None,
            sources=(),
            model_id=model_id,
            prompt_version=prompt_version,
            failure_code=code,
            notes=_unique(list(notes)),
        )


@dataclass(frozen=True)
class ReportDraft:
    """A complete report, ready for its single INSERT (WP-22). Nothing is stored here."""

    basis: ReportBasis
    status: ReportStatus
    narrative: str | None
    model_id: str | None
    prompt_version: str | None
    is_partial: bool
    ai_failure_code: str | None
    notes: tuple[str, ...]
    sources: tuple[ReportSource, ...]

    def metrics_json(self) -> dict[str, Any]:
        return self.basis.metrics_json(
            ai_failure_code=self.ai_failure_code, report_notes=self.notes
        )

    def signals_json(self) -> list[dict[str, Any]]:
        return self.basis.signals_json()

    def sources_json(self) -> list[dict[str, Any]]:
        return [source.model_dump(mode="json") for source in self.sources]


def combine(basis: ReportBasis, outcome: NarrativeOutcome) -> ReportDraft:
    """``ready`` only with a verified narrative; otherwise a flagged partial report."""
    sources: dict[str, ReportSource] = {}
    for source in (*outcome.sources, *basis.sources):
        sources.setdefault(source.evidence_id, source)
    ready = outcome.narrative is not None and outcome.model_id is not None
    return ReportDraft(
        basis=basis,
        status=ReportStatus.READY if ready else ReportStatus.PARTIAL_WITHOUT_NARRATIVE,
        narrative=outcome.narrative if ready else None,
        model_id=outcome.model_id,
        prompt_version=outcome.prompt_version,
        is_partial=basis.is_partial or not ready,
        ai_failure_code=None if ready else (outcome.failure_code or "LLM_BAD_OUTPUT"),
        notes=outcome.notes,
        sources=tuple(sources.values()),
    )


async def draft_report(
    service: ReportService,
    narrator: ReportNarrator,
    repository_id: int,
    *,
    date_from: date | None,
    date_to: date | None,
) -> ReportDraft:
    """Basis and evidence (one transaction, in a worker thread), then the narrative."""
    basis, evidence = await run_in_threadpool(
        service.prepare, repository_id, date_from=date_from, date_to=date_to
    )
    return combine(basis, await narrator.narrate(basis, evidence))

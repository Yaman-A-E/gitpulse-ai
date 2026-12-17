"""Evidence-grounded answers to repository questions (WP-18; FR-040-FR-046, FR-048, FR-049).

Flow for one question (AI_AND_EVIDENCE §7-§8):

1. **Configuration first** - without a configured model the answer is
   ``503 LLM_NOT_CONFIGURED`` before anything else happens (§6.1, preferred policy).
2. **Evidence** - :class:`~app.services.evidence_service.EvidenceService` builds the
   package for the selected repository and period (``404`` / ``409`` / ``422``).
   Without evidence the model is not called: a fixed, cautious answer says so
   (``insufficient_evidence=true``, no sources).
3. **Model input** - the package is fitted to ``GITPULSE_LLM_MAX_INPUT_TOKENS``: excerpts
   and patches are shortened, then the lowest-ranked items are left out. Only the items
   that were really sent form the allowlist of this answer.
4. **Model** - one structured call (``chat-v1``); provider errors stay typed and no
   assistant answer is made up.
5. **Gates** - evidence ids outside the allowlist never become sources; free URLs are
   removed from the text; sentences with numbers or hashes that do not occur in the
   given data are not published; a factual answer without any valid source is rejected
   (``LLM_BAD_OUTPUT``). Sources are built by the backend from the allowlist only.

Persistence and the HTTP endpoint follow in WP-19; this service has no side effects.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import UTC, date, datetime
from typing import Any

from app.domain.answer_gate import allowed_tokens, gate_answer
from app.domain.enums import EvidenceType
from app.domain.evidence import EvidenceItem
from app.domain.prompts import CHAT_PROMPT_VERSION, SYSTEM_PROMPTS, data_message
from app.integrations.llm_client import LLMBadOutput, LLMClient, LLMNotConfigured, estimate_tokens
from app.schemas.common import DataCoverage
from app.schemas.llm import MAX_NOTE_CHARS, ChatAnswer
from app.services.evidence_service import (
    DiffFile,
    EvidencePackage,
    EvidenceRequest,
    EvidenceService,
)

MODEL_EXCERPT_CHARS = 300
MODEL_PATCH_CHARS = 1500
MAX_NOTES = 12

NO_EVIDENCE_ANSWER = (
    "Seçilen repository ve dönemde bu soruyla ilgili kayıt bulunamadı; bu nedenle kesin bir "
    "cevap verilemiyor. Dönemi genişletmeyi veya soruyu PR, issue ya da commit "
    "başlıklarında geçen sözcüklerle sormayı deneyebilirsiniz."
)

_PACKAGE_NOTES = {
    "evidence_recent_events_only": (
        "Soruda belirgin bir anahtar sözcük olmadığı için dönemin en yeni kayıtları kullanıldı."
    ),
    "evidence_budget_reached": "Kanıt sınırı doldu; daha az ilgili kayıtlar dahil edilmedi.",
    "diff_unavailable": "İstenen değişiklik ayrıntısı (diff) alınamadı.",
    "diff_partly_skipped": ("Bazı dosya değişiklikleri boyut veya bütçe nedeniyle dahil edilmedi."),
}
_COVERAGE_NOTES = {
    "requested_period_outside_sync_window": (
        "Seçilen dönemin bir kısmı senkronize edilen aralığın dışında; o günler eksik olabilir."
    ),
}
PARTIAL_NOTE = "Senkronize veri kısmi; bazı kayıtlar eksik olabilir."
TRIMMED_NOTE = "Kanıtların bir kısmı model bütçesine sığmadığı için kullanılmadı."
UNKNOWN_ID_NOTE = "Model geçersiz bir kaynak kimliği verdi; bu kaynak gösterilmedi."
URL_NOTE = "Cevaptaki doğrulanmamış bağlantılar kaldırıldı."
SENTENCE_NOTE = "Verilen kayıtlarda geçmeyen sayı veya kimlik içeren cümleler cevaptan çıkarıldı."


@dataclass(frozen=True)
class ChatQuestion:
    repository_id: int
    question: str
    date_from: date | None = None
    date_to: date | None = None
    types: frozenset[EvidenceType] = frozenset(EvidenceType)
    include_diff: bool = False


@dataclass(frozen=True)
class ChatSource:
    """A source built by the backend from the allowlist (never from model text)."""

    evidence_id: str
    type: str
    title: str
    event_at: datetime
    html_url: str
    confidence: str = "verified"


@dataclass(frozen=True)
class ChatResult:
    answer: str
    sources: tuple[ChatSource, ...]
    uncertainty_notes: tuple[str, ...]
    insufficient_evidence: bool
    model_id: str | None
    prompt_version: str | None
    coverage: DataCoverage
    evidence_ids_sent: tuple[str, ...]


def _iso(moment: datetime) -> str:
    return moment.astimezone(UTC).isoformat(timespec="seconds").replace("+00:00", "Z")


def _cut(text: str, limit: int) -> str:
    return text if len(text) <= limit else text[: limit - 1].rstrip() + "…"


def _evidence_entry(item: EvidenceItem) -> dict[str, Any]:
    return {
        "evidence_id": str(item.evidence_id),
        "type": item.type.value,
        "title": item.title,
        "event_at": _iso(item.event_at),
        "excerpt": _cut(item.excerpt, MODEL_EXCERPT_CHARS),
        "source_kind": item.source_kind,
    }


def _diff_file(changed: DiffFile) -> dict[str, Any]:
    return {
        "filename": changed.filename,
        "status": changed.status,
        "additions": changed.additions,
        "deletions": changed.deletions,
        "patch": _cut(changed.patch, MODEL_PATCH_CHARS) if changed.patch else None,
    }


def _source(item: EvidenceItem) -> ChatSource:
    return ChatSource(
        evidence_id=str(item.evidence_id),
        type=item.type.value,
        title=item.title,
        event_at=item.event_at,
        html_url=item.html_url,
    )


def _backend_notes(package: EvidencePackage) -> list[str]:
    notes: list[str] = []
    if package.coverage.data_partial:
        notes.append(PARTIAL_NOTE)
    notes += [_COVERAGE_NOTES[n] for n in package.coverage.notes if n in _COVERAGE_NOTES]
    notes += [_PACKAGE_NOTES[n] for n in package.notes if n in _PACKAGE_NOTES]
    return notes


def _unique(notes: list[str]) -> tuple[str, ...]:
    return tuple(dict.fromkeys(n for n in notes if n.strip()))[:MAX_NOTES]


class ChatService:
    def __init__(
        self, *, evidence: EvidenceService, llm: LLMClient | None, max_input_tokens: int
    ) -> None:
        self._evidence = evidence
        self._llm = llm
        self._max_input_tokens = max_input_tokens

    async def ask(self, question: ChatQuestion) -> ChatResult:
        if self._llm is None:
            raise LLMNotConfigured()
        request = EvidenceRequest(
            repository_id=question.repository_id,
            question=question.question.strip(),
            date_from=question.date_from,
            date_to=question.date_to,
            types=question.types,
            include_diff=question.include_diff,
        )
        package = await self._evidence.collect(request)
        notes = _backend_notes(package)
        if package.insufficient_evidence:
            return self._without_evidence(package, notes)
        payload, sent = self._fit(request.question, package)
        if not sent:
            return self._without_evidence(package, [*notes, TRIMMED_NOTE])
        if len(sent) < len(package.items):
            notes.append(TRIMMED_NOTE)
        result = await self._llm.generate_structured(
            prompt_version=CHAT_PROMPT_VERSION, payload=payload, output=ChatAnswer
        )
        return self._verified(result.value, result.model_id, package, payload, sent, notes)

    # ------------------------------------------------------------------ model input
    def _fit(
        self, question: str, package: EvidencePackage
    ) -> tuple[dict[str, Any], list[EvidenceItem]]:
        """The payload and the items it carries, within the model input budget."""
        coverage = package.coverage
        sent = list(package.items)  # already ranked, best first
        diffs = [
            {"evidence_id": str(diff.evidence_id), "files": [_diff_file(f) for f in diff.files]}
            for diff in package.diffs
        ]

        def build() -> dict[str, Any]:
            ids = {str(item.evidence_id) for item in sent}
            return {
                "task": "repository_chat",
                "repository_full_name": package.repository_full_name,
                "question": question,
                "period": {
                    "date_from": package.period.date_from.isoformat(),
                    "date_to": package.period.date_to.isoformat(),
                    "timezone": "UTC",
                },
                "coverage": {
                    "data_partial": coverage.data_partial,
                    "data_cutoff_at": _iso(coverage.data_cutoff_at)
                    if coverage.data_cutoff_at
                    else None,
                    "default_branch_only": coverage.default_branch_only,
                    "missing_sections": list(coverage.missing_sections),
                },
                "trusted_analytics": None,
                "evidence_items": [_evidence_entry(item) for item in sent],
                "commit_diffs": [d for d in diffs if d["evidence_id"] in ids],
            }

        system = estimate_tokens(SYSTEM_PROMPTS[CHAT_PROMPT_VERSION])
        payload = build()
        while system + estimate_tokens(data_message(payload)) > self._max_input_tokens:
            if diffs:
                diffs.pop()
            elif sent:
                sent.pop()
            else:
                break
            payload = build()
        if system + estimate_tokens(data_message(payload)) > self._max_input_tokens:
            return payload, []
        return payload, sent

    # ------------------------------------------------------------------ gates
    def _verified(
        self,
        answer: ChatAnswer,
        model_id: str,
        package: EvidencePackage,
        payload: dict[str, Any],
        sent: list[EvidenceItem],
        notes: list[str],
    ) -> ChatResult:
        by_id = {str(item.evidence_id): item for item in sent}
        valid = [evidence_id for evidence_id in answer.evidence_ids if evidence_id in by_id]
        if len(valid) < len(answer.evidence_ids):
            notes.append(UNKNOWN_ID_NOTE)
        if not answer.insufficient_evidence and not valid:
            raise LLMBadOutput("unsupported_answer")
        numbers, hashes = allowed_tokens([data_message(payload)])
        references = frozenset(
            number for item in sent if (number := item.evidence_id.number) is not None
        )
        gated = gate_answer(
            answer.answer,
            numbers,
            hashes,
            extra_numbers=(len(sent), len(valid)),
            references=references,
        )
        if not gated.text:
            raise LLMBadOutput("unsupported_answer")
        if gated.removed_urls:
            notes.append(URL_NOTE)
        if gated.removed_sentences:
            notes.append(SENTENCE_NOTE)
        model_notes = [
            _cut(gate_answer(note, numbers, hashes, references=references).text, MAX_NOTE_CHARS)
            for note in answer.uncertainty_notes
        ]
        return ChatResult(
            answer=gated.text,
            sources=tuple(_source(by_id[evidence_id]) for evidence_id in valid),
            uncertainty_notes=_unique([*model_notes, *notes]),
            insufficient_evidence=answer.insufficient_evidence,
            model_id=model_id,
            prompt_version=CHAT_PROMPT_VERSION,
            coverage=package.coverage,
            evidence_ids_sent=tuple(by_id),
        )

    @staticmethod
    def _without_evidence(package: EvidencePackage, notes: list[str]) -> ChatResult:
        return ChatResult(
            answer=NO_EVIDENCE_ANSWER,
            sources=(),
            uncertainty_notes=_unique(notes),
            insufficient_evidence=True,
            model_id=None,
            prompt_version=None,
            coverage=package.coverage,
            evidence_ids_sent=(),
        )

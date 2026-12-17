"""Opt-in live smoke test of the configured language model provider (WP-17).

Runs only with ``pytest -m live`` and only when AI is configured (a real key in the
GitPulse configuration); otherwise it is skipped and reported as BLOCKED. One short
structured call is made; no repository data is sent. It verifies that the configured
provider, model and strict JSON schema work together (AI_AND_EVIDENCE §5.2).
"""

from __future__ import annotations

import asyncio

import pytest

from app.core.config import load_settings
from app.domain.prompts import CHAT_PROMPT_VERSION
from app.integrations.llm_client import llm_client_from_settings
from app.schemas.llm import ChatAnswer

pytestmark = pytest.mark.live


def test_configured_provider_returns_a_valid_structured_answer() -> None:
    settings = load_settings()
    llm = llm_client_from_settings(settings)
    if llm is None:
        pytest.skip("BLOCKED: no AI key configured (GROQ_API_KEY for the default provider)")

    async def scenario() -> None:
        try:
            result = await llm.generate_structured(
                prompt_version=CHAT_PROMPT_VERSION,
                payload={
                    "task": "repository_chat",
                    "question": "Bu kanıtta ne değişmiş?",
                    "evidence_items": [
                        {
                            "evidence_id": "pr:1",
                            "type": "pull_request",
                            "title": "Add README",
                            "excerpt": "Adds a project README.",
                        }
                    ],
                },
                output=ChatAnswer,
            )
        finally:
            await llm.aclose()
        assert result.value.answer.strip()
        assert set(result.value.evidence_ids) <= {"pr:1"}
        assert result.model_id

    asyncio.run(scenario())

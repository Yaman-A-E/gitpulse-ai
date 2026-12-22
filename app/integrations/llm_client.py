"""Server-side language model adapter (WP-17; AI_AND_EVIDENCE §5, SEC-003/004/005/010).

One OpenAI-compatible ``POST {base}/chat/completions`` call with a strict JSON schema:

* **Provider** - GroqCloud by default (``openai/gpt-oss-20b``); OpenAI only when
  ``LLM_PROVIDER=openai`` is set explicitly. The base URL comes from the allowlist of the
  selected provider and only that provider's key is sent there. No proxy settings from
  the environment, no redirects, no fallback to another provider or model.
* **Output** - the reply must finish normally (``finish_reason == "stop"``), must not be a
  refusal, must be JSON and must validate against the Pydantic model; otherwise
  ``LLM_BAD_OUTPUT``. An invalid answer is never turned into a success.
* **Limits** - one call at a time by default (``GITPULSE_LLM_CONCURRENCY``); requests
  above ``GITPULSE_LLM_MAX_INPUT_TOKENS`` (estimate) are refused before sending; a soft
  per-minute token budget (``GITPULSE_LLM_SOFT_TPM_BUDGET``) answers ``RATE_LIMITED``
  locally instead of waiting; at most ``GITPULSE_AI_MAX_RETRY`` retries, only for
  temporary failures (429 with a short ``Retry-After``, 5xx, connection errors, and a
  single generation the provider rejected against the schema: ``json_validate_failed``).
* **Secrets** - the key is only in the ``Authorization`` header; prompts, answers and keys
  are never logged (only provider, model, status, tokens and timing).
"""

from __future__ import annotations

import asyncio
import json
import logging
import math
import time
from collections import deque
from collections.abc import Awaitable, Callable
from dataclasses import dataclass
from typing import Any, Protocol, TypeVar

import httpx2
from pydantic import BaseModel, SecretStr, ValidationError

from app import __version__
from app.core.config import LLM_BASE_URL_ALLOWLIST, LLMProvider, Settings
from app.core.errors import AppError
from app.domain.prompts import SYSTEM_PROMPTS, data_message
from app.schemas.llm import strict_json_schema

logger = logging.getLogger("gitpulse.llm")

ModelT = TypeVar("ModelT", bound=BaseModel)

CHARS_PER_TOKEN = 3  # conservative estimate for mixed Turkish/English/JSON text
MAX_RETRY_AFTER_SECONDS = 10  # longer waits are answered as RATE_LIMITED instead
MAX_RESPONSE_BYTES = 256 * 1024
MAX_OUTPUT_TOKENS_LIMIT = 8192
TPM_WINDOW_SECONDS = 60.0
TEMPERATURE = 0
# Groq's gpt-oss models reason before answering; a low effort keeps the reasoning within
# the output budget. Sent only to Groq for these models.
GROQ_REASONING_EFFORT = "low"


# ---------------------------------------------------------------- errors


class LLMError(AppError):
    """Base class: uniform API error body; ``reason`` is a short, secret-free code."""

    def __init__(
        self,
        *,
        status_code: int,
        code: str,
        message: str,
        reason: str,
        retryable: bool,
        details: dict[str, Any] | None = None,
        headers: dict[str, str] | None = None,
    ) -> None:
        super().__init__(
            status_code=status_code,
            code=code,
            message=message,
            retryable=retryable,
            details={"reason": reason, **(details or {})},
            headers=headers,
        )
        self.reason = reason


class LLMNotConfigured(LLMError):
    def __init__(self, reason: str = "missing_key_or_model") -> None:
        super().__init__(
            status_code=503,
            code="LLM_NOT_CONFIGURED",
            message="Yapay zekâ yapılandırılmamış; analiz ekranları çalışmaya devam eder.",
            reason=reason,
            retryable=False,
        )


class LLMUnavailable(LLMError):
    """Credentials or model refused, or the service says it is unavailable."""

    def __init__(self, reason: str) -> None:
        super().__init__(
            status_code=503,
            code="LLM_UNAVAILABLE",
            message="Yapay zekâ servisi şu anda kullanılamıyor.",
            reason=reason,
            retryable=reason == "service_unavailable",
        )


class LLMUpstreamError(LLMError):
    def __init__(self, reason: str, *, status: int | None = None) -> None:
        super().__init__(
            status_code=502,
            code="LLM_UPSTREAM_ERROR",
            message="Yapay zekâ servisinden geçerli bir yanıt alınamadı.",
            reason=reason,
            retryable=True,
            details={"status": status} if status is not None else None,
        )


class LLMRateLimited(LLMError):
    def __init__(self, reason: str, *, retry_after_seconds: int | None = None) -> None:
        super().__init__(
            status_code=429,
            code="RATE_LIMITED",
            message="Yapay zekâ istek sınırına ulaşıldı; biraz sonra yeniden deneyin.",
            reason=reason,
            retryable=True,
            details={"retry_after_seconds": retry_after_seconds},
            headers=(
                {"Retry-After": str(retry_after_seconds)}
                if retry_after_seconds is not None
                else None
            ),
        )
        self.retry_after_seconds = retry_after_seconds


class LLMTimeout(LLMError):
    def __init__(self) -> None:
        super().__init__(
            status_code=504,
            code="UPSTREAM_TIMEOUT",
            message="Yapay zekâ servisi zamanında yanıt vermedi.",
            reason="timeout",
            retryable=True,
        )


class LLMBadOutput(LLMError):
    """The reply was cut, refused, not JSON or not valid for the schema."""

    def __init__(self, reason: str) -> None:
        super().__init__(
            status_code=502,
            code="LLM_BAD_OUTPUT",
            message="Yapay zekâ yanıtı doğrulanamadı; cevap gösterilmedi.",
            reason=reason,
            retryable=False,
        )


# ---------------------------------------------------------------- interface


@dataclass(frozen=True)
class LLMUsage:
    prompt_tokens: int | None
    completion_tokens: int | None
    total_tokens: int | None


@dataclass(frozen=True)
class StructuredResult[ModelT: BaseModel]:
    value: ModelT
    model_id: str
    prompt_version: str
    usage: LLMUsage


class LLMClient(Protocol):
    """What application services depend on; no provider SDK type leaks out."""

    async def generate_structured(
        self,
        *,
        prompt_version: str,
        payload: dict[str, Any],
        output: type[ModelT],
        max_output_tokens: int | None = None,
    ) -> StructuredResult[ModelT]: ...

    async def aclose(self) -> None: ...


def estimate_tokens(text: str) -> int:
    """Conservative token estimate used for budgets (never smaller than the real count
    for ordinary text)."""
    return math.ceil(len(text) / CHARS_PER_TOKEN)


@dataclass(frozen=True)
class LLMConfig:
    provider: LLMProvider
    base_url: str
    model: str
    api_key: SecretStr
    timeout_seconds: float
    max_input_tokens: int
    max_output_tokens: int
    soft_tpm_budget: int
    concurrency: int
    max_retry: int

    @classmethod
    def from_settings(cls, settings: Settings) -> LLMConfig:
        key = settings.llm_api_key
        if not settings.ai_configured or key is None:
            raise LLMNotConfigured()
        allowed = LLM_BASE_URL_ALLOWLIST[settings.LLM_PROVIDER]
        if settings.LLM_BASE_URL.rstrip("/") != allowed:  # also checked by Settings
            raise LLMNotConfigured("base_url_not_allowed")
        return cls(
            provider=settings.LLM_PROVIDER,
            base_url=allowed,
            model=settings.LLM_MODEL.strip(),
            api_key=key,
            timeout_seconds=float(settings.GITPULSE_LLM_TIMEOUT_SECONDS),
            max_input_tokens=settings.GITPULSE_LLM_MAX_INPUT_TOKENS,
            max_output_tokens=settings.GITPULSE_LLM_MAX_OUTPUT_TOKENS,
            soft_tpm_budget=settings.GITPULSE_LLM_SOFT_TPM_BUDGET,
            concurrency=settings.GITPULSE_LLM_CONCURRENCY,
            max_retry=settings.GITPULSE_AI_MAX_RETRY,
        )


class _TokenBudget:
    """Soft tokens-per-minute budget inside this process (not the provider's limit)."""

    def __init__(self, limit: int, clock: Callable[[], float]) -> None:
        self._limit = limit
        self._clock = clock
        self._spent: deque[list[float]] = deque()  # [time, tokens] per call

    def _trim(self, now: float) -> None:
        while self._spent and now - self._spent[0][0] >= TPM_WINDOW_SECONDS:
            self._spent.popleft()

    def reserve(self, tokens: int) -> list[float]:
        """Book ``tokens`` or raise ``RATE_LIMITED`` with the seconds until room frees."""
        now = self._clock()
        self._trim(now)
        used = sum(entry[1] for entry in self._spent)
        if used + tokens > self._limit:
            wait = (
                TPM_WINDOW_SECONDS - (now - self._spent[0][0])
                if self._spent
                else TPM_WINDOW_SECONDS
            )
            raise LLMRateLimited("local_budget", retry_after_seconds=max(1, math.ceil(wait)))
        entry = [now, float(tokens)]
        self._spent.append(entry)
        return entry

    @staticmethod
    def settle(entry: list[float], actual: int | None) -> None:
        """Replace this call's estimate with the provider's reported total, when known."""
        if actual is not None:
            entry[1] = float(actual)


def _retry_after(headers: httpx2.Headers) -> int | None:
    raw = headers.get("retry-after")
    if raw is None:
        return None
    try:
        value = float(raw)
    except ValueError:
        return None
    return max(0, math.ceil(value)) if math.isfinite(value) else None


def _error_code(response: httpx2.Response) -> str | None:
    """The provider's own short error code (e.g. ``json_validate_failed``), if any."""
    try:
        body = response.json()
    except ValueError:
        return None
    error = body.get("error") if isinstance(body, dict) else None
    code = error.get("code") if isinstance(error, dict) else None
    return code if isinstance(code, str) and code.replace("_", "").isalnum() else None


def _ran_out_of_tokens(response: httpx2.Response) -> bool:
    """Whether a ``json_validate_failed`` only means the output limit ended the document.

    The provider then reports it in ``failed_generation``; the same limit would end a new
    generation the same way, so this is a truncated answer, not a retryable one.
    """
    try:
        body = response.json()
    except ValueError:
        return False
    error = body.get("error") if isinstance(body, dict) else None
    failed = error.get("failed_generation") if isinstance(error, dict) else None
    return isinstance(failed, str) and "max completion tokens" in failed.lower()


class ChatCompletionsClient:
    """OpenAI-compatible chat completions over ``httpx2`` (Groq by default)."""

    def __init__(
        self,
        config: LLMConfig,
        *,
        transport: httpx2.AsyncBaseTransport | None = None,
        sleep: Callable[[float], Awaitable[None]] = asyncio.sleep,
        monotonic: Callable[[], float] = time.monotonic,
    ) -> None:
        self._config = config
        self._sleep = sleep
        self._monotonic = monotonic
        self._slots = asyncio.Semaphore(config.concurrency)
        self._budget = _TokenBudget(config.soft_tpm_budget, monotonic)
        self._http = httpx2.AsyncClient(
            base_url=config.base_url,
            timeout=httpx2.Timeout(config.timeout_seconds),
            follow_redirects=False,
            trust_env=False,
            transport=transport,
            headers={
                "Accept": "application/json",
                "Content-Type": "application/json",
                "User-Agent": f"GitPulse-AI/{__version__}",
            },
        )

    @classmethod
    def from_settings(cls, settings: Settings) -> ChatCompletionsClient:
        return cls(LLMConfig.from_settings(settings))

    @property
    def model_id(self) -> str:
        return self._config.model

    async def aclose(self) -> None:
        await self._http.aclose()

    # ------------------------------------------------------------------ public
    async def generate_structured(
        self,
        *,
        prompt_version: str,
        payload: dict[str, Any],
        output: type[ModelT],
        max_output_tokens: int | None = None,
    ) -> StructuredResult[ModelT]:
        """One structured call. ``max_output_tokens`` overrides the default output limit
        (reports write longer texts); it is booked in the token budget like the default."""
        output_tokens = self._config.max_output_tokens
        if max_output_tokens is not None:
            if not 1 <= max_output_tokens <= MAX_OUTPUT_TOKENS_LIMIT:
                raise ValueError("max_output_tokens out of range")
            output_tokens = max_output_tokens
        system_text = SYSTEM_PROMPTS.get(prompt_version)
        if system_text is None:
            raise ValueError(f"unknown prompt version: {prompt_version}")
        user_text = data_message(payload)
        input_tokens = estimate_tokens(system_text) + estimate_tokens(user_text)
        if input_tokens > self._config.max_input_tokens:
            raise ValueError(
                "LLM input above GITPULSE_LLM_MAX_INPUT_TOKENS; trim the evidence first"
            )
        body = self._request_body(system_text, user_text, output, output_tokens)
        booked = self._budget.reserve(input_tokens + output_tokens)
        try:
            async with asyncio.timeout(self._config.timeout_seconds):
                await self._slots.acquire()
        except TimeoutError:
            raise LLMRateLimited("busy", retry_after_seconds=1) from None
        started = self._monotonic()
        try:
            data = await self._post_with_retry(body)
        finally:
            self._slots.release()
        value, usage, model_id = self._parse(data, output)
        self._budget.settle(booked, usage.total_tokens)
        logger.info(
            "llm_call_finished",
            extra={
                "provider": self._config.provider.value,
                "model": model_id,
                "prompt_version": prompt_version,
                "prompt_tokens": usage.prompt_tokens,
                "completion_tokens": usage.completion_tokens,
                "duration_ms": round((self._monotonic() - started) * 1000),
            },
        )
        return StructuredResult(value, model_id, prompt_version, usage)

    # ------------------------------------------------------------------ request
    def _request_body(
        self, system_text: str, user_text: str, output: type[BaseModel], output_tokens: int
    ) -> dict[str, Any]:
        body: dict[str, Any] = {
            "model": self._config.model,
            "messages": [
                {"role": "system", "content": system_text},
                {"role": "user", "content": user_text},
            ],
            "temperature": TEMPERATURE,
            "max_completion_tokens": output_tokens,
            "response_format": {
                "type": "json_schema",
                "json_schema": {
                    "name": output.__name__,
                    "strict": True,
                    "schema": strict_json_schema(output),
                },
            },
        }
        if self._config.provider is LLMProvider.GROQ and self._config.model.startswith(
            "openai/gpt-oss"
        ):
            body["reasoning_effort"] = GROQ_REASONING_EFFORT
        return body

    def _headers(self) -> dict[str, str]:
        return {"Authorization": f"Bearer {self._config.api_key.get_secret_value()}"}

    async def _post_with_retry(self, body: dict[str, Any]) -> dict[str, Any]:
        attempts = self._config.max_retry + 1
        for attempt in range(1, attempts + 1):
            last = attempt == attempts
            try:
                response = await self._http.post(
                    "/chat/completions", json=body, headers=self._headers()
                )
            except httpx2.TimeoutException:
                raise LLMTimeout() from None
            except httpx2.TransportError:
                if last:
                    raise LLMUnavailable("connection_failed") from None
                await self._sleep(1.0)
                continue
            status = response.status_code
            if status == 200:
                return self._json(response)
            if status == 429:
                wait = _retry_after(response.headers)
                if last or wait is None or wait > MAX_RETRY_AFTER_SECONDS:
                    raise LLMRateLimited("provider", retry_after_seconds=wait)
                await self._sleep(float(wait))
                continue
            if status >= 500:
                if last:
                    if status == 503:
                        raise LLMUnavailable("service_unavailable")
                    raise LLMUpstreamError("server_error", status=status)
                await self._sleep(1.0)
                continue
            if (
                status == 400
                and not last
                and _error_code(response) == "json_validate_failed"
                and not _ran_out_of_tokens(response)
            ):
                # The provider rejected one generation against the schema. That is a property
                # of that single generation, not of the request: a new one usually passes.
                continue
            raise self._client_error(response)
        raise LLMUpstreamError("retries_exhausted")  # pragma: no cover - loop always returns

    @staticmethod
    def _client_error(response: httpx2.Response) -> LLMError:
        status = response.status_code
        if status in (401, 403):
            return LLMUnavailable("auth_failed")
        if status == 404:
            return LLMUnavailable("model_or_endpoint_not_found")
        if 300 <= status < 400:
            return LLMUpstreamError("redirect_refused", status=status)
        if status == 400 and _error_code(response) == "json_validate_failed":
            if _ran_out_of_tokens(response):
                return LLMBadOutput("truncated")
            return LLMBadOutput("schema_validation_failed")
        return LLMUpstreamError("request_rejected", status=status)

    @staticmethod
    def _json(response: httpx2.Response) -> dict[str, Any]:
        if len(response.content) > MAX_RESPONSE_BYTES:
            raise LLMUpstreamError("response_too_large")
        try:
            data = response.json()
        except ValueError:
            raise LLMUpstreamError("invalid_json_envelope") from None
        if not isinstance(data, dict):
            raise LLMUpstreamError("invalid_json_envelope")
        return data

    # ------------------------------------------------------------------ response
    def _parse(self, data: dict[str, Any], output: type[ModelT]) -> tuple[ModelT, LLMUsage, str]:
        choices = data.get("choices")
        if not isinstance(choices, list) or len(choices) != 1 or not isinstance(choices[0], dict):
            raise LLMBadOutput("missing_choice")
        choice = choices[0]
        message = choice.get("message")
        if not isinstance(message, dict):
            raise LLMBadOutput("missing_message")
        if message.get("refusal"):
            raise LLMBadOutput("refused")
        if message.get("tool_calls"):
            raise LLMBadOutput("unexpected_tool_call")
        finish = choice.get("finish_reason")
        if finish != "stop":
            raise LLMBadOutput("truncated" if finish == "length" else "unexpected_finish")
        content = message.get("content")
        if not isinstance(content, str) or not content.strip():
            raise LLMBadOutput("empty_content")
        try:
            value = output.model_validate(json.loads(content))
        except (ValueError, ValidationError):
            raise LLMBadOutput("schema_validation_failed") from None
        raw = data.get("usage")
        usage_raw: dict[str, Any] = raw if isinstance(raw, dict) else {}
        usage = LLMUsage(
            prompt_tokens=_count(usage_raw.get("prompt_tokens")),
            completion_tokens=_count(usage_raw.get("completion_tokens")),
            total_tokens=_count(usage_raw.get("total_tokens")),
        )
        model_id = data.get("model")
        return value, usage, model_id if isinstance(model_id, str) and model_id else self.model_id


def _count(value: Any) -> int | None:
    return value if isinstance(value, int) and not isinstance(value, bool) and value >= 0 else None


def llm_client_from_settings(settings: Settings) -> ChatCompletionsClient | None:
    """The configured client, or ``None`` when AI is not configured (non-AI parts run)."""
    if not settings.ai_configured:
        return None
    return ChatCompletionsClient.from_settings(settings)

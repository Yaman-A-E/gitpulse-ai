"""Application settings.

Only GitPulse-owned variables are read: ``GITPULSE_*``, ``GITHUB_TOKEN``,
``GITHUB_API_VERSION``, ``LLM_PROVIDER``, ``GROQ_API_KEY``, ``OPENAI_API_KEY``,
``LLM_BASE_URL`` and ``LLM_MODEL``. A global ``DATABASE_URL`` is never used; when it
is present the application refuses to start (fail-closed), because it may point to
another project's PostgreSQL server. The same applies to the libpq ``PG*`` variables
(``PGHOST``, ``PGHOSTADDR``, ``PGSERVICE`` …): the PostgreSQL client library reads them
from the environment by itself and could silently redirect a connection.
"""

from __future__ import annotations

import os
import re
from collections.abc import Mapping
from enum import StrEnum
from pathlib import Path
from typing import Annotated, Any

from dotenv import dotenv_values
from pydantic import Field, SecretStr, ValidationError, field_validator, model_validator
from pydantic_settings import BaseSettings, PydanticBaseSettingsSource, SettingsConfigDict

from app.core.errors import ConfigurationError

DEFAULT_ENV_FILE = Path(".env")

# Fixed GitPulse database identity (ARCHITECTURE.md §14.2, DEPLOYMENT.md §4.3).
EXPECTED_DB_HOST = "db"
EXPECTED_DB_PORT = 5432
EXPECTED_DB_NAME = "gitpulse_db"
EXPECTED_DB_USER = "gitpulse_user"

# Environment variables that must never steer GitPulse to a foreign database. The PG*
# names are read by libpq itself (e.g. PGHOSTADDR overrides the resolved address of
# host "db"); the list matches the PRE-14 rule of scripts/check_isolation.py.
FORBIDDEN_ENV_VARS: tuple[str, ...] = (
    "DATABASE_URL",
    "PGHOST",
    "PGHOSTADDR",
    "PGPORT",
    "PGDATABASE",
    "PGUSER",
    "PGPASSWORD",
    "PGSERVICE",
    "PGSERVICEFILE",
    "PGPASSFILE",
)

PLACEHOLDER_SECRETS = frozenset({"", "REPLACE_WITH_UNIQUE_SECRET", "CHANGE_ME_UNIQUE_PASSWORD"})

# Variables in .env that only Docker Compose and scripts/check_isolation.py use. The
# application ignores them (unknown keys are ignored by Settings).
COMPOSE_ONLY_ENV_VARS: tuple[str, ...] = ("GITPULSE_INSTANCE_ID", "GITPULSE_HOST_PORT")


class LLMProvider(StrEnum):
    GROQ = "groq"
    OPENAI = "openai"


# Exact base URL allowlist per provider (no arbitrary hosts, paths, queries or redirects).
LLM_BASE_URL_ALLOWLIST: dict[LLMProvider, str] = {
    LLMProvider.GROQ: "https://api.groq.com/openai/v1",
    LLMProvider.OPENAI: "https://api.openai.com/v1",
}

DEFAULT_LLM_MODEL = "openai/gpt-oss-20b"


class GitHubApiVersion(StrEnum):
    """REST API versions GitHub officially supports (``GET /versions``, checked 2026-12-04).

    Only these values are accepted; ``2026-03-10`` is the default and the tested one.
    scripts/check_isolation.py keeps the same list (a test checks they stay equal).
    """

    V2026_03_10 = "2026-03-10"
    V2022_11_28 = "2022-11-28"


DEFAULT_GITHUB_API_VERSION = GitHubApiVersion.V2026_03_10
# Printable ASCII without spaces: a token can never inject header lines.
_GITHUB_TOKEN_RE = re.compile(r"^[\x21-\x7e]{1,255}$")

PositiveInt = Annotated[int, Field(gt=0)]


class Settings(BaseSettings):
    """Validated GitPulse configuration. Secrets are kept as ``SecretStr``."""

    model_config = SettingsConfigDict(
        env_file=None,
        env_file_encoding="utf-8",
        case_sensitive=True,
        extra="ignore",
        frozen=True,
    )

    # --- GitPulse PostgreSQL (connection layer: app/db; identity is fixed, see below) ---
    GITPULSE_DB_HOST: str = EXPECTED_DB_HOST
    GITPULSE_DB_PORT: int = EXPECTED_DB_PORT
    GITPULSE_DB_NAME: str = EXPECTED_DB_NAME
    GITPULSE_DB_USER: str = EXPECTED_DB_USER
    GITPULSE_DB_PASSWORD: SecretStr | None = None

    # --- GitHub (read-only REST client: app/integrations/github_client.py) ---
    GITHUB_TOKEN: SecretStr | None = None
    GITHUB_API_VERSION: GitHubApiVersion = DEFAULT_GITHUB_API_VERSION

    # --- LLM provider (adapter arrives in WP-17) ---
    LLM_PROVIDER: LLMProvider = LLMProvider.GROQ
    GROQ_API_KEY: SecretStr | None = None
    OPENAI_API_KEY: SecretStr | None = None
    LLM_BASE_URL: str = LLM_BASE_URL_ALLOWLIST[LLMProvider.GROQ]
    LLM_MODEL: str = DEFAULT_LLM_MODEL
    GITPULSE_LLM_TIMEOUT_SECONDS: Annotated[int, Field(gt=0, le=300)] = 30
    GITPULSE_LLM_MAX_INPUT_TOKENS: PositiveInt = 3500
    GITPULSE_LLM_MAX_OUTPUT_TOKENS: PositiveInt = 2048
    GITPULSE_LLM_REPORT_MAX_OUTPUT_TOKENS: Annotated[int, Field(ge=256, le=8192)] = 1500
    GITPULSE_LLM_SOFT_TPM_BUDGET: PositiveInt = 6000
    GITPULSE_LLM_CONCURRENCY: Annotated[int, Field(ge=1, le=4)] = 1
    GITPULSE_AI_MAX_RETRY: Annotated[int, Field(ge=0, le=3)] = 1

    # --- Sync and evidence budgets (application caps, not GitHub limits) ---
    GITPULSE_SYNC_DAYS: Annotated[int, Field(gt=0, le=366)] = 90
    GITPULSE_MAX_COMMITS: PositiveInt = 1000
    GITPULSE_MAX_PRS: PositiveInt = 500
    GITPULSE_MAX_ISSUES: PositiveInt = 500
    GITPULSE_MAX_EVIDENCE: Annotated[int, Field(gt=0, le=100)] = 25
    GITPULSE_MAX_EVIDENCE_CHARS: PositiveInt = 30000
    GITPULSE_MAX_DIFF_COMMITS: Annotated[int, Field(ge=0, le=10)] = 3
    GITPULSE_MAX_DATE_RANGE_DAYS: Annotated[int, Field(gt=0, le=3660)] = 366

    # --- Operations ---
    GITPULSE_LOG_LEVEL: str = "INFO"

    @classmethod
    def settings_customise_sources(
        cls,
        settings_cls: type[BaseSettings],
        init_settings: PydanticBaseSettingsSource,
        env_settings: PydanticBaseSettingsSource,
        dotenv_settings: PydanticBaseSettingsSource,
        file_secret_settings: PydanticBaseSettingsSource,
    ) -> tuple[PydanticBaseSettingsSource, ...]:
        # Values come only from load_settings(), which filters the environment and the
        # GitPulse .env file explicitly. No implicit environment/secret-dir reading.
        return (init_settings,)

    @field_validator("GITPULSE_LOG_LEVEL")
    @classmethod
    def _normalise_log_level(cls, value: str) -> str:
        level = value.strip().upper()
        if level not in {"DEBUG", "INFO", "WARNING", "ERROR", "CRITICAL"}:
            raise ValueError("unsupported log level")
        return level

    @field_validator("GITHUB_TOKEN")
    @classmethod
    def _check_github_token(cls, value: SecretStr | None) -> SecretStr | None:
        if value is None:
            return None
        raw = value.get_secret_value().strip()
        if raw in PLACEHOLDER_SECRETS:
            return None
        if not _GITHUB_TOKEN_RE.fullmatch(raw):
            # The value itself is never part of the message.
            raise ValueError("GITHUB_TOKEN contains characters that are not allowed")
        return SecretStr(raw)

    @model_validator(mode="after")
    def _check_fixed_database_identity(self) -> Settings:
        mismatched = [
            name
            for name, actual, expected in (
                ("GITPULSE_DB_HOST", self.GITPULSE_DB_HOST, EXPECTED_DB_HOST),
                ("GITPULSE_DB_PORT", self.GITPULSE_DB_PORT, EXPECTED_DB_PORT),
                ("GITPULSE_DB_NAME", self.GITPULSE_DB_NAME, EXPECTED_DB_NAME),
                ("GITPULSE_DB_USER", self.GITPULSE_DB_USER, EXPECTED_DB_USER),
            )
            if actual != expected
        ]
        if mismatched:
            raise ValueError(
                "GitPulse database identity must be db:5432/gitpulse_db/gitpulse_user; "
                f"unexpected value in: {', '.join(mismatched)}"
            )
        return self

    @model_validator(mode="after")
    def _check_llm_base_url(self) -> Settings:
        allowed = LLM_BASE_URL_ALLOWLIST[self.LLM_PROVIDER]
        if self.LLM_BASE_URL.rstrip("/") != allowed:
            raise ValueError(
                f"LLM_BASE_URL is not the allowed endpoint for provider '{self.LLM_PROVIDER}'"
            )
        return self

    # ------------------------------------------------------------------ helpers
    @property
    def database_password_configured(self) -> bool:
        return _secret_is_set(self.GITPULSE_DB_PASSWORD)

    @property
    def github_token(self) -> SecretStr | None:
        """The GitHub token, or ``None`` for anonymous (lower rate limit) public reads."""
        return self.GITHUB_TOKEN if _secret_is_set(self.GITHUB_TOKEN) else None

    @property
    def github_token_configured(self) -> bool:
        return self.github_token is not None

    @property
    def llm_api_key(self) -> SecretStr | None:
        """The key of the *selected* provider only; never the other provider's key."""
        if self.LLM_PROVIDER is LLMProvider.GROQ:
            return self.GROQ_API_KEY
        return self.OPENAI_API_KEY

    @property
    def ai_configured(self) -> bool:
        """AI features are available only with the selected provider's key and a model id."""
        return _secret_is_set(self.llm_api_key) and bool(self.LLM_MODEL.strip())

    def secret_values(self) -> list[str]:
        """Plain secret values, used only by the log redaction filter."""
        secrets: list[str] = []
        for secret in (
            self.GITPULSE_DB_PASSWORD,
            self.GITHUB_TOKEN,
            self.GROQ_API_KEY,
            self.OPENAI_API_KEY,
        ):
            if secret is not None:
                value = secret.get_secret_value()
                if value and value not in PLACEHOLDER_SECRETS:
                    secrets.append(value)
        return secrets


def _secret_is_set(secret: SecretStr | None) -> bool:
    return secret is not None and secret.get_secret_value().strip() not in PLACEHOLDER_SECRETS


def forbidden_environment_variables(environ: Mapping[str, str]) -> list[str]:
    """Names of forbidden database-steering variables present in ``environ``.

    Only key names are inspected; values are never read into messages or logs.
    """
    return [name for name in FORBIDDEN_ENV_VARS if name in environ]


def _forbidden_env_present(environ: Mapping[str, str], env_file: Path | None) -> list[str]:
    """Return names of forbidden variables found in the process env or GitPulse .env."""
    found = forbidden_environment_variables(environ)
    if env_file is not None and env_file.is_file():
        file_keys = set(dotenv_values(env_file).keys())
        found.extend(name for name in FORBIDDEN_ENV_VARS if name in file_keys and name not in found)
    return found


def forbidden_env_message(names: list[str]) -> str:
    """Secret-free explanation (Turkish) of how to remove the listed variables."""
    joined = ", ".join(names)
    powershell = "; ".join(f"Remove-Item Env:{name}" for name in names)
    posix = "unset " + " ".join(names)
    return (
        f"Güvenlik nedeniyle GitPulse başlatılmadı: ortamda {joined} tanımlı. "
        "GitPulse başka bir projenin veritabanına bağlanmamak için bu değişkenleri asla "
        "kullanmaz; veritabanı ayarları yalnız GITPULSE_DB_* değişkenlerinden okunur. "
        "Çözüm: GitPulse'ı başlattığınız terminalde değişkenleri kaldırın "
        f"(Windows PowerShell: {powershell} — macOS/Linux: {posix}). "
        "Değişken kalıcı tanımlıysa yalnız GitPulse'ı çalıştıracağınız oturumdan kaldırın; "
        "başka projelerin ayarlarını değiştirmeyin. GitPulse .env dosyasında varsa o satırı silin."
    )


def load_settings(
    environ: Mapping[str, str] | None = None,
    env_file: Path | None = DEFAULT_ENV_FILE,
) -> Settings:
    """Load and validate settings or raise :class:`ConfigurationError`.

    ``environ`` defaults to the real process environment. Tests pass an explicit
    mapping and ``env_file=None`` so no developer machine state leaks in.
    """
    env: Mapping[str, str] = os.environ if environ is None else environ

    forbidden = _forbidden_env_present(env, env_file)
    if forbidden:
        raise ConfigurationError(
            code="FORBIDDEN_ENVIRONMENT_VARIABLE",
            message=forbidden_env_message(forbidden),
            details={"variables": forbidden},
        )

    values: dict[str, Any] = {}
    if env_file is not None and env_file.is_file():
        values.update({k: v for k, v in dotenv_values(env_file).items() if v is not None})
    # Process environment wins over the .env file (standard precedence).
    values.update({k: v for k, v in env.items() if k in Settings.model_fields})
    known = {k: v for k, v in values.items() if k in Settings.model_fields}

    try:
        return Settings(**known)
    except ValidationError as exc:
        # Only field names and our own validator messages are reported; input values
        # (which may be secrets) are never included.
        errors = exc.errors(include_input=False, include_url=False)
        fields = sorted({str(err["loc"][0]) for err in errors if err.get("loc")})
        rules = [
            str(err["msg"]).removeprefix("Value error, ") for err in errors if not err.get("loc")
        ]
        parts = []
        if fields:
            parts.append("hatalı alanlar: " + ", ".join(fields))
        parts.extend(rules)
        raise ConfigurationError(
            code="INVALID_CONFIGURATION",
            message=(
                "GitPulse yapılandırması geçersiz ("
                + ("; ".join(parts) if parts else "ayrıntı yok")
                + "). .env.example dosyasındaki açıklamalara göre düzeltin."
            ),
            details={"fields": fields},
        ) from None

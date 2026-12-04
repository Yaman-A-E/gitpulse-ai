"""Settings tests: UNIT-CFG-01, UNIT-CFG-03, UNIT-CFG-05 (TEST_PLAN.md §4.1), SAFE-015."""

from __future__ import annotations

from pathlib import Path

import pytest

from app.core.config import (
    COMPOSE_ONLY_ENV_VARS,
    DEFAULT_LLM_MODEL,
    FORBIDDEN_ENV_VARS,
    LLM_BASE_URL_ALLOWLIST,
    LLMProvider,
    Settings,
    load_settings,
)
from app.core.errors import ConfigurationError
from tests.conftest import (
    FAKE_DB_PASSWORD,
    FAKE_GROQ_KEY,
    FAKE_OPENAI_KEY,
    REPO_ROOT,
    SettingsFactory,
    assert_no_secret,
)

pytestmark = pytest.mark.unit


# ---------------------------------------------------------------- UNIT-CFG-01
def test_defaults_match_documented_contract(make_settings: SettingsFactory) -> None:
    """UNIT-CFG-01: defaults equal the documented GitPulse values."""
    s = make_settings()
    assert (s.GITPULSE_DB_HOST, s.GITPULSE_DB_PORT) == ("db", 5432)
    assert (s.GITPULSE_DB_NAME, s.GITPULSE_DB_USER) == ("gitpulse_db", "gitpulse_user")
    assert s.LLM_PROVIDER is LLMProvider.GROQ
    assert s.LLM_BASE_URL == "https://api.groq.com/openai/v1"
    assert s.LLM_MODEL == DEFAULT_LLM_MODEL == "openai/gpt-oss-20b"
    assert (s.GITPULSE_SYNC_DAYS, s.GITPULSE_MAX_COMMITS) == (90, 1000)
    assert (s.GITPULSE_MAX_PRS, s.GITPULSE_MAX_ISSUES, s.GITPULSE_MAX_EVIDENCE) == (500, 500, 25)
    assert s.GITPULSE_LLM_CONCURRENCY == 1


def test_foreign_variables_are_ignored(make_settings: SettingsFactory) -> None:
    """UNIT-CFG-01: only GitPulse-owned keys are read; other projects' keys have no effect."""
    s = make_settings(POSTGRES_PASSWORD="other-project", OTHER_APP_KEY="x")
    assert s.GITPULSE_DB_HOST == "db"
    assert not s.database_password_configured


@pytest.mark.parametrize(
    "name",
    [
        "PGHOST",
        "PGHOSTADDR",
        "PGPORT",
        "PGDATABASE",
        "PGUSER",
        "PGPASSWORD",
        "PGSERVICE",
        "PGSERVICEFILE",
        "PGPASSFILE",
    ],
)
def test_libpq_steering_variables_are_refused(name: str) -> None:
    """SAFE-008 / DB-05/06: libpq reads PG* by itself (PGHOSTADDR would redirect host "db").

    Startup stops like for DATABASE_URL; the value is never echoed.
    """
    value = "10.0.0.5-foreign-secret-value"
    with pytest.raises(ConfigurationError) as excinfo:
        load_settings(environ={name: value}, env_file=None)
    err = excinfo.value
    assert err.code == "FORBIDDEN_ENVIRONMENT_VARIABLE"
    assert err.details == {"variables": [name]}
    assert value not in err.message
    assert f"Remove-Item Env:{name}" in err.message
    assert f"unset {name}" in err.message


def test_forbidden_variables_list_matches_preflight_rule() -> None:
    """The application refuses exactly what the Docker preflight refuses (PRE-14)."""
    from scripts import check_isolation

    preflight = {k for k, code in check_isolation.ENV_RULES.items() if code == "PRE-14"}
    assert set(FORBIDDEN_ENV_VARS) == preflight - {"COMPOSE_REMOVE_ORPHANS"}


def test_database_url_in_environment_is_refused() -> None:
    """UNIT-CFG-01 / DB-06: a global DATABASE_URL stops startup; its value is never echoed."""
    leaked = "postgresql://other_user:other-secret@localhost:5432/other_db"
    with pytest.raises(ConfigurationError) as excinfo:
        load_settings(environ={"DATABASE_URL": leaked}, env_file=None)
    err = excinfo.value
    assert err.code == "FORBIDDEN_ENVIRONMENT_VARIABLE"
    assert err.details == {"variables": ["DATABASE_URL"]}
    assert "other-secret" not in err.message and leaked not in err.message
    # The message explains how to fix it on both platforms.
    assert "Remove-Item Env:DATABASE_URL" in err.message
    assert "unset DATABASE_URL" in err.message


def test_database_url_in_gitpulse_env_file_is_refused(tmp_path: Path) -> None:
    env_file = tmp_path / ".env"
    env_file.write_text("DATABASE_URL=postgresql://u:hidden-pw@host/db\n", encoding="utf-8")
    with pytest.raises(ConfigurationError) as excinfo:
        load_settings(environ={}, env_file=env_file)
    assert excinfo.value.code == "FORBIDDEN_ENVIRONMENT_VARIABLE"
    assert "hidden-pw" not in excinfo.value.message


def test_process_environment_overrides_env_file(tmp_path: Path) -> None:
    env_file = tmp_path / ".env"
    env_file.write_text("GITPULSE_SYNC_DAYS=30\nGITPULSE_MAX_PRS=10\n", encoding="utf-8")
    s = load_settings(environ={"GITPULSE_SYNC_DAYS": "45"}, env_file=env_file)
    assert s.GITPULSE_SYNC_DAYS == 45
    assert s.GITPULSE_MAX_PRS == 10


def test_env_example_is_complete_and_valid() -> None:
    """.env.example only lists known settings and loads without errors."""
    example = REPO_ROOT / ".env.example"
    keys = {
        line.split("=", 1)[0].strip()
        for line in example.read_text(encoding="utf-8").splitlines()
        if line.strip() and not line.lstrip().startswith("#")
    }
    known = set(Settings.model_fields) | set(COMPOSE_ONLY_ENV_VARS)
    assert keys <= known, keys - known
    assert known <= keys, known - keys
    s = load_settings(environ={}, env_file=example)
    assert not s.database_password_configured  # placeholder is not a real secret
    assert not s.ai_configured


# ---------------------------------------------------------------- UNIT-CFG-03
@pytest.mark.parametrize(
    ("field", "value"),
    [
        ("GITPULSE_DB_HOST", "localhost"),
        ("GITPULSE_DB_HOST", "127.0.0.1"),
        ("GITPULSE_DB_HOST", "host.docker.internal"),
        ("GITPULSE_DB_PORT", "5433"),
        ("GITPULSE_DB_NAME", "postgres"),
        ("GITPULSE_DB_USER", "postgres"),
    ],
)
def test_unexpected_database_identity_fails_fast(
    make_settings: SettingsFactory, field: str, value: str
) -> None:
    """UNIT-CFG-03: anything other than db:5432/gitpulse_db/gitpulse_user is rejected."""
    with pytest.raises(ConfigurationError) as excinfo:
        make_settings(**{field: value})
    assert excinfo.value.code == "INVALID_CONFIGURATION"
    assert field in excinfo.value.message


# ---------------------------------------------------------------- LLM provider policy
def test_groq_is_default_and_uses_only_groq_key(make_settings: SettingsFactory) -> None:
    s = make_settings(GROQ_API_KEY=FAKE_GROQ_KEY, OPENAI_API_KEY=FAKE_OPENAI_KEY)
    key = s.llm_api_key
    assert key is not None and key.get_secret_value() == FAKE_GROQ_KEY
    assert s.ai_configured


def test_explicit_openai_selection_uses_only_openai_key(make_settings: SettingsFactory) -> None:
    s = make_settings(
        LLM_PROVIDER="openai",
        LLM_BASE_URL="https://api.openai.com/v1",
        LLM_MODEL="explicit-openai-model",
        GROQ_API_KEY=FAKE_GROQ_KEY,
        OPENAI_API_KEY=FAKE_OPENAI_KEY,
    )
    key = s.llm_api_key
    assert key is not None and key.get_secret_value() == FAKE_OPENAI_KEY


def test_missing_key_only_disables_ai(make_settings: SettingsFactory) -> None:
    """Missing provider key never blocks startup; AI is just unavailable (FR-048)."""
    assert not make_settings().ai_configured
    assert not make_settings(OPENAI_API_KEY=FAKE_OPENAI_KEY).ai_configured  # wrong provider key


@pytest.mark.parametrize(
    ("provider", "base_url"),
    [
        ("groq", "https://api.openai.com/v1"),
        ("openai", "https://api.groq.com/openai/v1"),
        ("groq", "https://evil.example/openai/v1"),
        ("groq", "http://api.groq.com/openai/v1"),
        ("groq", "https://api.groq.com/openai/v1?redirect=x"),
    ],
)
def test_llm_base_url_must_match_provider_allowlist(
    make_settings: SettingsFactory, provider: str, base_url: str
) -> None:
    with pytest.raises(ConfigurationError) as excinfo:
        make_settings(LLM_PROVIDER=provider, LLM_BASE_URL=base_url)
    assert excinfo.value.code == "INVALID_CONFIGURATION"


def test_trailing_slash_on_allowed_base_url_is_accepted(make_settings: SettingsFactory) -> None:
    s = make_settings(LLM_BASE_URL=LLM_BASE_URL_ALLOWLIST[LLMProvider.GROQ] + "/")
    assert s.LLM_PROVIDER is LLMProvider.GROQ


def test_unknown_provider_is_rejected(make_settings: SettingsFactory) -> None:
    with pytest.raises(ConfigurationError):
        make_settings(LLM_PROVIDER="local-ollama")


@pytest.mark.parametrize(
    ("field", "value"),
    [
        ("GITPULSE_LLM_CONCURRENCY", "0"),
        ("GITPULSE_AI_MAX_RETRY", "9"),
        ("GITPULSE_MAX_EVIDENCE", "0"),
        ("GITPULSE_SYNC_DAYS", "abc"),
        ("GITPULSE_LOG_LEVEL", "LOUD"),
    ],
)
def test_out_of_range_budgets_are_rejected(
    make_settings: SettingsFactory, field: str, value: str
) -> None:
    with pytest.raises(ConfigurationError) as excinfo:
        make_settings(**{field: value})
    assert field in excinfo.value.message


# ---------------------------------------------------------------- UNIT-CFG-05
def test_secrets_are_not_exposed_by_settings(secret_settings: Settings) -> None:
    """UNIT-CFG-05 / SAFE-015: repr/str/dump never reveal secret values."""
    for rendered in (
        repr(secret_settings),
        str(secret_settings),
        secret_settings.model_dump_json(),
    ):
        assert_no_secret(rendered)
    assert secret_settings.database_password_configured
    assert FAKE_DB_PASSWORD in secret_settings.secret_values()


def test_invalid_value_is_not_echoed_in_configuration_error(make_settings: SettingsFactory) -> None:
    """UNIT-CFG-05: a secret accidentally put into a typed field is not echoed back."""
    with pytest.raises(ConfigurationError) as excinfo:
        make_settings(GITPULSE_DB_PORT=FAKE_DB_PASSWORD)
    assert_no_secret(excinfo.value.message)
    assert_no_secret(str(excinfo.value.details))


@pytest.mark.parametrize(
    "placeholder", ["", "REPLACE_WITH_UNIQUE_SECRET", "CHANGE_ME_UNIQUE_PASSWORD"]
)
def test_placeholder_password_is_not_treated_as_configured(
    make_settings: SettingsFactory, placeholder: str
) -> None:
    assert not make_settings(GITPULSE_DB_PASSWORD=placeholder).database_password_configured

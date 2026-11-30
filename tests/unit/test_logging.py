"""Log redaction tests: SAFE-015, NFR-013, UNIT-CFG-05."""

from __future__ import annotations

import io
import json
import logging

import pytest

from app.core.logging import REDACTED, JsonFormatter, SecretRedactionFilter
from tests.conftest import (
    ALL_FAKE_SECRETS,
    FAKE_DB_PASSWORD,
    FAKE_GITHUB_TOKEN,
    FAKE_GROQ_KEY,
    assert_no_secret,
)

pytestmark = pytest.mark.unit


@pytest.fixture
def capture() -> tuple[logging.Logger, io.StringIO]:
    stream = io.StringIO()
    handler = logging.StreamHandler(stream)
    handler.setFormatter(JsonFormatter())
    handler.addFilter(SecretRedactionFilter(ALL_FAKE_SECRETS))
    log = logging.getLogger("gitpulse.test.redaction")
    log.handlers = [handler]
    log.propagate = False
    log.setLevel(logging.DEBUG)
    return log, stream


def _records(stream: io.StringIO) -> list[dict[str, object]]:
    return [json.loads(line) for line in stream.getvalue().splitlines() if line]


def test_configured_secrets_are_masked_in_message_args_and_extra(
    capture: tuple[logging.Logger, io.StringIO],
) -> None:
    log, stream = capture
    log.info("db password %s", FAKE_DB_PASSWORD)
    log.info("call", extra={"token": FAKE_GITHUB_TOKEN, "nested": {"key": [FAKE_GROQ_KEY]}})
    output = stream.getvalue()
    assert_no_secret(output)
    assert REDACTED in output


# Token-shaped fakes are assembled at runtime so no credential-like literal is stored
# in the repository (keeps secret scanners quiet; these values are not real).
FAKE_GH_SHAPED = "ghp" + "_" + "X" * 36
FAKE_GSK_SHAPED = "gsk" + "_" + "Y" * 32


@pytest.mark.parametrize(
    "line",
    [
        "Authorization: Bearer abcdefghijklmnop1234",
        f"token {FAKE_GH_SHAPED}",
        f"key {FAKE_GSK_SHAPED}",
        "dsn postgresql+psycopg://gitpulse_user:s3cr3t-value@db:5432/gitpulse_db",
        "password=s3cr3t-value",
        "api_key: s3cr3t-value",
    ],
)
def test_credential_shapes_are_masked_even_if_not_configured(
    capture: tuple[logging.Logger, io.StringIO], line: str
) -> None:
    log, stream = capture
    log.warning(line)
    event = str(_records(stream)[0]["event"])
    for fragment in ("abcdefghijklmnop1234", FAKE_GH_SHAPED, FAKE_GSK_SHAPED, "s3cr3t-value"):
        assert fragment not in event
    assert REDACTED in event


def test_tracebacks_are_not_written(capture: tuple[logging.Logger, io.StringIO]) -> None:
    log, stream = capture
    try:
        raise RuntimeError(f"failed with {FAKE_DB_PASSWORD}")
    except RuntimeError:
        log.exception("operation_failed")
    record = _records(stream)[0]
    assert record["exception"] == "RuntimeError (traceback redacted)"
    assert_no_secret(stream.getvalue())


def test_json_output_shape(capture: tuple[logging.Logger, io.StringIO]) -> None:
    log, stream = capture
    log.info("sync_started", extra={"sync_run_id": 42})
    record = _records(stream)[0]
    assert record["event"] == "sync_started"
    assert record["sync_run_id"] == 42
    assert record["level"] == "INFO"
    assert str(record["ts"]).endswith("Z")

"""Documents match the running application (WP-28; NFR-014, AT-15).

The API contract's endpoint table must name exactly the routes the application serves,
``.env.example`` may only contain settings the application reads, and the links of the
README must point to files that exist.
"""

from __future__ import annotations

import re

import pytest

from app.core.config import PLACEHOLDER_SECRETS, Settings
from app.main import create_app
from tests.conftest import REPO_ROOT, SettingsFactory

pytestmark = pytest.mark.unit

# Read by Docker Compose only (host port, instance label), not by the application.
COMPOSE_ONLY = {"GITPULSE_HOST_PORT", "GITPULSE_INSTANCE_ID"}


def test_contract_endpoint_table_equals_the_served_routes(make_settings: SettingsFactory) -> None:
    contract = (REPO_ROOT / "docs" / "API_CONTRACT.md").read_text(encoding="utf-8")
    documented = set(re.findall(r"^\| \d{2} \| `(GET|POST)` \| `(/api/[^`]+)` \|", contract, re.M))
    assert len(documented) == 17
    paths = create_app(settings=make_settings()).openapi()["paths"]
    served = {
        (method.upper(), path)
        for path, operations in paths.items()
        if path.startswith("/api/")
        for method in operations
    }
    assert served == documented


def test_env_example_lists_only_real_settings() -> None:
    text = (REPO_ROOT / ".env.example").read_text(encoding="utf-8")
    keys = set(re.findall(r"^\s*#?\s*([A-Z][A-Z0-9_]+)=", text, re.M))
    unknown = keys - set(Settings.model_fields) - COMPOSE_ONLY
    assert unknown == set()
    assert {"GITPULSE_DB_PASSWORD", "GROQ_API_KEY", "LLM_MODEL", "GITHUB_API_VERSION"} <= keys
    assert not re.search(r"^GROQ_API_KEY=\S", text, re.M)  # no real-looking key in the template
    password = re.search(r"^GITPULSE_DB_PASSWORD=(.*)$", text, re.M)
    assert password is not None and password.group(1).strip() in PLACEHOLDER_SECRETS


def test_readme_links_point_to_existing_files() -> None:
    readme = (REPO_ROOT / "README.md").read_text(encoding="utf-8")
    links = re.findall(r"\]\(((?!https?://|#)[^)#]+)(?:#[^)]*)?\)", readme)
    assert links
    for link in links:
        assert (REPO_ROOT / link).exists(), link
    for path in ("scripts/check_isolation.py", "compose.yaml", "Dockerfile", ".env.example",
                 "requirements.lock", "requirements-dev.lock", "alembic.ini"):  # fmt: skip
        assert path in readme or (REPO_ROOT / path).exists()
        assert (REPO_ROOT / path).exists(), path

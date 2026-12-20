"""Static checks of the modular monolith and its safety limits (WP-28; NFR-001, NFR-009,
NFR-010, NFR-011, SAFE-014, SEC-001, AT-15).

These read the source tree only. They keep module boundaries honest (routes contain no
SQL and no prompts, the domain does not depend on frameworks, integrations do not reach
into the database), dependency pins exact and hashed, and host-wide Docker cleanup
commands absent from every file that could run them.
"""

from __future__ import annotations

import ast
import re
import tomllib
from pathlib import Path

import pytest

from tests.conftest import REPO_ROOT

pytestmark = pytest.mark.unit

APP = REPO_ROOT / "app"


def _imports(path: Path) -> set[str]:
    tree = ast.parse(path.read_text(encoding="utf-8"))
    found: set[str] = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            found.update(alias.name for alias in node.names)
        elif isinstance(node, ast.ImportFrom) and node.module:
            found.add(node.module)
    return found


def _modules(package: str) -> list[Path]:
    return sorted((APP / package).rglob("*.py"))


def test_layers_exist_as_in_the_architecture() -> None:
    """NFR-001/NFR-009: one FastAPI application with fixed module boundaries."""
    for package in ("api", "core", "domain", "db", "services", "integrations", "web", "schemas"):
        assert (APP / package / "__init__.py").is_file(), package
    project = tomllib.loads((REPO_ROOT / "pyproject.toml").read_text(encoding="utf-8"))
    assert project["project"]["requires-python"].startswith(">=3.12")
    names = {re.split(r"[=<>\[]", dep)[0].lower() for dep in project["project"]["dependencies"]}
    assert {"fastapi", "sqlalchemy", "alembic", "psycopg"} <= names


@pytest.mark.parametrize("path", _modules("api"), ids=lambda p: p.name)
def test_routes_contain_no_sql_and_no_prompts(path: Path) -> None:
    """NFR-009: HTTP routes translate to services only."""
    imports = _imports(path)
    assert not any(name.startswith(("sqlalchemy", "app.db", "psycopg")) for name in imports), (
        imports
    )
    assert not any(name.startswith(("app.integrations", "app.domain.prompts")) for name in imports)
    source = path.read_text(encoding="utf-8")
    assert re.search(r"\b(select|insert|update|delete)\s*\(", source) is None
    assert "SELECT " not in source.upper().replace("SELECTED", "")


@pytest.mark.parametrize("path", _modules("domain"), ids=lambda p: p.name)
def test_domain_depends_on_no_framework(path: Path) -> None:
    """NFR-009: domain rules are plain Python (testable without a server or database)."""
    forbidden = (
        "fastapi", "starlette", "sqlalchemy", "psycopg", "httpx", "httpx2", "pydantic",
        "app.db", "app.services", "app.api", "app.integrations",
    )  # fmt: skip
    assert not any(
        name == f or name.startswith(f"{f}.") for name in _imports(path) for f in forbidden
    )


@pytest.mark.parametrize("path", _modules("integrations"), ids=lambda p: p.name)
def test_integrations_do_not_reach_into_storage(path: Path) -> None:
    """NFR-011: external services sit behind adapters that know nothing of the database."""
    assert not any(
        name.startswith(("app.db", "app.services", "app.api")) for name in _imports(path)
    )


def test_github_client_only_reads_from_the_fixed_host() -> None:
    """SEC-001: GitHub is read with GET on https://api.github.com only."""
    source = (APP / "integrations" / "github_client.py").read_text(encoding="utf-8")
    assert 'API_ROOT = "https://api.github.com"' in source or "https://api.github.com" in source
    for verb in ("post", "put", "patch", "delete"):
        assert re.search(rf"\.{verb}\(", source) is None, verb
    assert re.search(r"method\s*=\s*['\"](POST|PUT|PATCH|DELETE)", source) is None


def test_dependencies_are_pinned_and_hashed() -> None:
    """NFR-010: exact versions in pyproject; every locked requirement has a hash."""
    project = tomllib.loads((REPO_ROOT / "pyproject.toml").read_text(encoding="utf-8"))
    for dependency in project["project"]["dependencies"]:
        assert "==" in dependency, dependency
    for lock in ("requirements.lock", "requirements-dev.lock"):
        text = (REPO_ROOT / lock).read_text(encoding="utf-8")
        requirements = re.findall(r"^([A-Za-z0-9_.-]+)==([^\s\\]+)", text, re.M)
        assert requirements, lock
        blocks = re.split(r"\n(?=[A-Za-z0-9_.-]+==)", text)
        for block in blocks:
            if re.match(r"[A-Za-z0-9_.-]+==", block):
                assert "--hash=sha256:" in block, f"{lock}: {block.splitlines()[0]}"


FORBIDDEN_DOCKER = (
    r"\bprune\b", r"\bdown\s+(-v|--volumes)\b", r"['\"]down['\"]", r"--volumes\b",
    r"--remove-orphans", r"['\"]kill['\"]", r"\$\(docker\s+ps", r"docker\s+system",
)  # fmt: skip


@pytest.mark.parametrize(
    "path",
    sorted(
        [
            *APP.rglob("*.py"),
            *(REPO_ROOT / "scripts").rglob("*.py"),
            *(REPO_ROOT / "tests" / "support").rglob("*.py"),
            REPO_ROOT / "compose.yaml",
            REPO_ROOT / "Dockerfile",
        ]
    ),
    ids=lambda p: p.relative_to(REPO_ROOT).as_posix(),
)
def test_no_host_wide_docker_cleanup_anywhere(path: Path) -> None:
    """SAFE-014: no prune, no down -v, no bulk stop/kill of other containers."""
    source = path.read_text(encoding="utf-8")
    for pattern in FORBIDDEN_DOCKER:
        assert re.search(pattern, source) is None, f"{path.name}: {pattern}"

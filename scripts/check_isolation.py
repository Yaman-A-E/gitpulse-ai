#!/usr/bin/env python3
"""GitPulse AI — read-only Docker isolation preflight (fail-closed).

Run from the GitPulse repository root *before every* Docker build/up/run/stop/start,
migration or live database test::

    python scripts/check_isolation.py                      # human-readable report
    python scripts/check_isolation.py --json               # machine-readable report
    python scripts/check_isolation.py --foreign-inventory  # fingerprint of non-GitPulse resources

Exit codes: ``0`` = PASS, ``1`` = FAIL, ``2`` = BLOCKED.

Guarantees (docs/DEPLOYMENT.md §3, docs/DEVELOPMENT_RULES.md §2.3):

* The script only reads. It never starts, stops, removes, renames or creates a Docker
  resource, never connects to a database and never edits a file. Every external command
  is checked against a read-only allowlist *before* it is executed.
* ``docker compose config`` output can contain resolved secrets. It is analysed in memory
  only; the report contains check codes and secret-free messages, never values.
* Other projects' containers are inspected for name, labels and state only — never their
  environment, files or data.
* Ownership is never inferred from a name alone: Compose labels, the project directory,
  the compose file path and the per-installation ``GITPULSE_INSTANCE_ID`` label must match.

Standard library only, so it runs before any dependency is installed (Python 3.11+).
"""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import re
import shutil
import socket
import subprocess
import sys
import tomllib
from collections.abc import Callable, Iterable, Mapping, Sequence
from dataclasses import dataclass, field
from enum import StrEnum
from pathlib import Path
from typing import Any, Protocol

# ----------------------------------------------------------------------------- identity
PROJECT = "gitpulse-ai"
COMPOSE_FILE = "compose.yaml"
SERVICES = frozenset({"backend", "db"})
VOLUME_KEY = "gitpulse_pgdata"
VOLUME_NAME = f"{PROJECT}_{VOLUME_KEY}"
NETWORK_KEY = "default"
NETWORK_NAME = f"{PROJECT}_{NETWORK_KEY}"
BACKEND_IMAGE = "gitpulse-ai-backend:local"
DB_IMAGE = (
    "postgres:16.16-trixie@sha256:ce81150802644ddfac1db4da9e63be6f2a3818aa6ee98a7a28838aeea65dc37a"
)
PGDATA_TARGET = "/var/lib/postgresql/data"
BACKEND_CONTAINER_PORT = 8000
DEFAULT_HOST_PORT = 8001
MIN_HOST_PORT = 1024
MAX_HOST_PORT = 65535

# Fixed database identity (must equal app/core/config.py; enforced by a unit test).
DB_HOST = "db"
DB_PORT = 5432
DB_NAME = "gitpulse_db"
DB_USER = "gitpulse_user"
PLACEHOLDER_SECRETS = frozenset({"", "REPLACE_WITH_UNIQUE_SECRET", "CHANGE_ME_UNIQUE_PASSWORD"})

# Docker / Compose labels.
LABEL_PROJECT = "com.docker.compose.project"
LABEL_SERVICE = "com.docker.compose.service"
LABEL_WORKDIR = "com.docker.compose.project.working_dir"
LABEL_CONFIG_FILES = "com.docker.compose.project.config_files"
LABEL_VOLUME = "com.docker.compose.volume"
LABEL_NETWORK = "com.docker.compose.network"
GP_LABEL_PROJECT = "ai.gitpulse.project"
GP_LABEL_INSTANCE = "ai.gitpulse.instance"
INSTANCE_ID_RE = re.compile(r"^[0-9a-f]{32}$")
# GitHub REST API versions GitHub officially supports; equal to app.core.config.GitHubApiVersion.
SUPPORTED_GITHUB_API_VERSIONS: tuple[str, ...] = ("2026-03-10", "2022-11-28")

# Resource budgets (SAFE-016): per service (max CPUs, max memory bytes); log rotation.
MIB = 1024 * 1024
RESOURCE_LIMITS: dict[str, tuple[float, int]] = {
    "backend": (1.0, 512 * MIB),
    "db": (1.0, 1024 * MIB),
}
LOG_MAX_SIZE_BYTES = 10 * MIB
LOG_MAX_FILES = 3

# Only local Docker Desktop connections are trusted (user decision, WP-02).
ALLOWED_CONTEXTS = frozenset({"default", "desktop-linux"})
DOCKER_DESKTOP_OS = "Docker Desktop"

# Compose files that docker compose could pick up implicitly; only compose.yaml may exist.
OTHER_COMPOSE_FILES = (
    "compose.yml",
    "compose.override.yaml",
    "compose.override.yml",
    "docker-compose.yaml",
    "docker-compose.yml",
    "docker-compose.override.yaml",
    "docker-compose.override.yml",
)
REQUIRED_FILES = (COMPOSE_FILE, "Dockerfile", ".dockerignore", "pyproject.toml")

# Inherited settings that could redirect Docker/Compose or the database (PRE-02/03/04/14).
ENV_RULES: dict[str, str] = {
    "COMPOSE_PROJECT_NAME": "PRE-02",
    "DOCKER_HOST": "PRE-03",
    "DOCKER_CONTEXT": "PRE-03",
    "DOCKER_CONFIG": "PRE-03",
    "DOCKER_TLS_VERIFY": "PRE-03",
    "DOCKER_CERT_PATH": "PRE-03",
    "COMPOSE_FILE": "PRE-04",
    "COMPOSE_PATH_SEPARATOR": "PRE-04",
    "COMPOSE_ENV_FILES": "PRE-04",
    "COMPOSE_PROFILES": "PRE-04",
    "COMPOSE_REMOVE_ORPHANS": "PRE-14",
    "DATABASE_URL": "PRE-14",
    "PGHOST": "PRE-14",
    "PGHOSTADDR": "PRE-14",
    "PGPORT": "PRE-14",
    "PGDATABASE": "PRE-14",
    "PGUSER": "PRE-14",
    "PGPASSWORD": "PRE-14",
    "PGSERVICE": "PRE-14",
    "PGSERVICEFILE": "PRE-14",
    "PGPASSFILE": "PRE-14",
}
DOCKER_STEERING_ENV = frozenset(k for k, code in ENV_RULES.items() if code == "PRE-03")

# Raw compose.yaml keys that are never allowed (defence in depth before Compose merges).
RAW_FORBIDDEN_KEYS: dict[str, str] = {
    "include": "PRE-04",
    "extends": "PRE-04",
    "env_file": "PRE-14",
    "external": "PRE-11",
    "container_name": "PRE-11",
    "privileged": "PRE-11",
    "network_mode": "PRE-11",
    "pid": "PRE-11",
    "ipc": "PRE-11",
    "userns_mode": "PRE-11",
    "cap_add": "PRE-11",
    "devices": "PRE-11",
    "secrets": "PRE-12",
    "configs": "PRE-12",
    "driver_opts": "PRE-12",
}
_RAW_KEY_RE = re.compile(r"^\s*(?:-\s*)?([A-Za-z_][A-Za-z0-9_]*)\s*:")

# ------------------------------------------------------------------ read-only allowlist
COMPOSE_BASE = ("docker", "compose", "-p", PROJECT, "-f", COMPOSE_FILE, "--project-directory", ".")
FMT_ENDPOINT = "{{json .Endpoints.docker.Host}}"
FMT_OS = "{{json .OperatingSystem}}"
FMT_CONTAINER = "{{json .Name}}\t{{json .Config.Labels}}\t{{json .State.Status}}"
FMT_LABELS = "{{json .Labels}}"
FMT_IMAGE_LABELS = "{{json .Config.Labels}}"
FMT_ID = "{{.ID}}"
FMT_NAME = "{{.Name}}"
FMT_INV_CONTAINERS = '{{.ID}}\t{{.Names}}\t{{.State}}\t{{.Label "com.docker.compose.project"}}'
FMT_INV_VOLUMES = '{{.Name}}\t{{.Label "com.docker.compose.project"}}'
FMT_INV_NETWORKS = '{{.ID}}\t{{.Name}}\t{{.Label "com.docker.compose.project"}}'
FMT_INV_IMAGES = "{{.ID}}\t{{.Repository}}:{{.Tag}}"

# Every command the preflight may run is described here; anything else is refused before
# execution. All of them only read state.
_EXACT_COMMANDS: frozenset[tuple[str, ...]] = frozenset(
    {
        ("git", "rev-parse", "--show-toplevel"),
        ("docker", "context", "show"),
        ("docker", "info", "--format", FMT_OS),
        (*COMPOSE_BASE, "config", "--format", "json"),
        ("docker", "compose", "ls", "-a", "--format", "json"),
    }
)
# Listing commands accept only these options (each --filter/--format takes one value).
_LISTING_PREFIXES: tuple[tuple[str, ...], ...] = (
    ("docker", "ps"),
    ("docker", "volume", "ls"),
    ("docker", "network", "ls"),
    ("docker", "image", "ls"),
)
_LISTING_FLAGS = frozenset({"-a", "--no-trunc"})
_LISTING_VALUE_OPTIONS = frozenset({"--filter", "--format"})
# Inspect commands must use a fixed format string, so a container's environment
# (which can hold secrets) is never read.
_INSPECT_FORMATS: dict[tuple[str, str], str] = {
    ("container", "inspect"): FMT_CONTAINER,
    ("volume", "inspect"): FMT_LABELS,
    ("network", "inspect"): FMT_LABELS,
    ("image", "inspect"): FMT_IMAGE_LABELS,
}


class UnsafeCommandError(RuntimeError):
    """Raised when a command outside the read-only allowlist is about to run."""


def ensure_read_only(argv: Sequence[str]) -> None:
    """Refuse anything that is not an allowlisted, read-only command shape."""
    args = tuple(argv)
    if args in _EXACT_COMMANDS:
        return
    if (
        len(args) == 6
        and args[:3] == ("docker", "context", "inspect")
        and not args[3].startswith("-")
        and args[4:] == ("--format", FMT_ENDPOINT)
    ):
        return
    if len(args) >= 6 and args[0] == "docker" and (args[1], args[2]) in _INSPECT_FORMATS:
        if args[3:5] == ("--format", _INSPECT_FORMATS[(args[1], args[2])]) and not any(
            a.startswith("-") for a in args[5:]
        ):
            return
        raise UnsafeCommandError("inspect without the allowlisted format")
    for prefix in _LISTING_PREFIXES:
        if args[: len(prefix)] == prefix:
            rest = list(args[len(prefix) :])
            while rest:
                token = rest.pop(0)
                if token in _LISTING_FLAGS:
                    continue
                if token in _LISTING_VALUE_OPTIONS and rest:
                    rest.pop(0)
                    continue
                raise UnsafeCommandError("unexpected argument in listing command")
            return
    raise UnsafeCommandError("command is not in the read-only allowlist")


# ----------------------------------------------------------------------------- runtime
@dataclass(frozen=True)
class CommandResult:
    returncode: int
    stdout: str
    stderr: str = ""


class ToolMissingError(RuntimeError):
    """The external tool (docker/git) is not installed or not on PATH."""


class ToolTimeoutError(RuntimeError):
    """The external tool did not answer in time."""


class Runner(Protocol):
    def __call__(self, argv: Sequence[str]) -> CommandResult: ...


class SubprocessRunner:
    """Runs allowlisted commands in the repository root and captures their output."""

    def __init__(self, cwd: Path, timeout: float = 60.0) -> None:
        self._cwd = cwd
        self._timeout = timeout

    def __call__(self, argv: Sequence[str]) -> CommandResult:
        executable = shutil.which(argv[0])
        if executable is None:
            raise ToolMissingError(argv[0])
        try:
            completed = subprocess.run(  # noqa: S603 - argv is allowlisted, no shell
                [executable, *argv[1:]],
                cwd=self._cwd,
                capture_output=True,
                text=True,
                encoding="utf-8",
                errors="replace",
                timeout=self._timeout,
                check=False,
            )
        except subprocess.TimeoutExpired as exc:
            raise ToolTimeoutError(argv[0]) from exc
        except OSError as exc:
            raise ToolMissingError(argv[0]) from exc
        return CommandResult(completed.returncode, completed.stdout, completed.stderr)


def port_is_free(port: int) -> bool:
    """True when nothing is bound to 127.0.0.1:<port>.

    Binds momentarily without listening and closes immediately; no connection is made to
    any other program. On Windows ``SO_EXCLUSIVEADDRUSE`` makes the probe fail when the
    port is already taken, including wildcard binds.
    """
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as sock:
        exclusive = getattr(socket, "SO_EXCLUSIVEADDRUSE", None)
        if exclusive is not None:
            sock.setsockopt(socket.SOL_SOCKET, exclusive, 1)
        try:
            sock.bind(("127.0.0.1", port))
        except OSError:
            return False
    return True


@dataclass
class Context:
    root: Path
    cwd: Path
    environ: Mapping[str, str]
    runner: Runner
    port_probe: Callable[[int], bool] = port_is_free
    home: Path = field(default_factory=Path.home)
    calls: list[tuple[str, ...]] = field(default_factory=list)

    @property
    def env_file(self) -> Path:
        return self.root / ".env"

    def run(self, argv: Sequence[str]) -> CommandResult:
        ensure_read_only(argv)
        self.calls.append(tuple(argv))
        return self.runner(argv)


# ----------------------------------------------------------------------------- report
class Status(StrEnum):
    PASS = "PASS"  # noqa: S105 - a check status, not a password
    FAIL = "FAIL"
    BLOCKED = "BLOCKED"
    NOT_RUN = "NOT_RUN"


CHECK_TITLES: dict[str, str] = {
    "PRE-01": "Çalışma dizini GitPulse repo kökü",
    "PRE-02": "Compose proje adı tam olarak gitpulse-ai",
    "PRE-03": "Docker bağlantısı yerel Docker Desktop",
    "PRE-04": "Tek etkin Compose dosyası compose.yaml",
    "PRE-05": "Yalnız backend ve db servisleri",
    "PRE-06": "Mevcut gitpulse-ai kaynakları GitPulse'a ait (etiket + dizin + kurulum kimliği)",
    "PRE-07": "Veri volume'ü GitPulse'a ait ve Compose kapsamında",
    "PRE-08": "Ağ GitPulse'a ait ve Compose kapsamında",
    "PRE-09": "Backend yalnız 127.0.0.1 üzerinde ve port kullanılabilir",
    "PRE-10": "PostgreSQL host'a port açmıyor",
    "PRE-11": "external / container_name / privileged / host ağı / Docker soketi yok",
    "PRE-12": "Bind mount veya dış dosya bağlantısı yok",
    "PRE-13": "Veritabanı hedefi yalnız db:5432 / gitpulse_db / gitpulse_user",
    "PRE-14": "DATABASE_URL, dış PostgreSQL ve dış .env etkisi yok",
    "PRE-15": "compose config doğrulandı; sırlar yazdırılmadı; .env imaja girmez",
    "PRE-16": "Kaynak sınırları ve GitPulse'a ait imaj etiketi",
}
CHECK_CODES = tuple(CHECK_TITLES)


@dataclass(frozen=True)
class Finding:
    code: str
    status: Status
    message: str


@dataclass
class Report:
    findings: list[Finding] = field(default_factory=list)
    ran: set[str] = field(default_factory=set)
    skipped: dict[str, str] = field(default_factory=dict)
    # Codes whose static part ran but whose live part could not (never reported as PASS).
    incomplete: dict[str, str] = field(default_factory=dict)

    def fail(self, code: str, message: str) -> None:
        self.findings.append(Finding(code, Status.FAIL, message))
        self.ran.add(code)

    def block(self, code: str, message: str) -> None:
        self.findings.append(Finding(code, Status.BLOCKED, message))
        self.ran.add(code)

    def mark_ran(self, *codes: str) -> None:
        self.ran.update(codes)

    def skip(self, codes: Iterable[str], reason: str) -> None:
        for code in codes:
            if code not in self.ran:
                self.skipped.setdefault(code, reason)

    def mark_incomplete(self, codes: Iterable[str], reason: str) -> None:
        for code in codes:
            self.incomplete.setdefault(code, reason)

    def status_of(self, code: str) -> Status:
        statuses = {f.status for f in self.findings if f.code == code}
        if Status.FAIL in statuses:
            return Status.FAIL
        if Status.BLOCKED in statuses:
            return Status.BLOCKED
        if code in self.ran and code not in self.incomplete:
            return Status.PASS
        return Status.NOT_RUN

    @property
    def result(self) -> Status:
        statuses = [self.status_of(code) for code in CHECK_CODES]
        if Status.FAIL in statuses:
            return Status.FAIL
        if Status.BLOCKED in statuses or Status.NOT_RUN in statuses:
            return Status.BLOCKED
        return Status.PASS

    @property
    def exit_code(self) -> int:
        return {Status.PASS: 0, Status.FAIL: 1}.get(self.result, 2)

    def as_dict(self) -> dict[str, Any]:
        checks = []
        for code in CHECK_CODES:
            status = self.status_of(code)
            messages = [f.message for f in self.findings if f.code == code]
            if status is Status.NOT_RUN:
                reason = self.incomplete.get(code) or self.skipped.get(code)
                messages = [reason] if reason else messages
            checks.append(
                {"code": code, "title": CHECK_TITLES[code], "status": status.value,
                 "messages": messages}
            )  # fmt: skip
        return {"result": self.result.value, "checks": checks}


# ----------------------------------------------------------------------------- helpers
def _norm(path: str | Path) -> str:
    return os.path.normcase(str(Path(path).resolve()))


def _as_dict(value: Any) -> dict[str, Any]:
    return value if isinstance(value, dict) else {}


def _as_list(value: Any) -> list[Any]:
    return value if isinstance(value, list) else []


def parse_bytes(value: Any) -> int | None:
    """Parse Compose/Docker sizes: ints, ``"536870912"``, ``"512M"``, ``"10m"``, ``"1g"``."""
    if isinstance(value, bool):
        return None
    if isinstance(value, int):
        return value
    if isinstance(value, float):
        return int(value)
    if isinstance(value, str):
        match = re.fullmatch(r"\s*(\d+(?:\.\d+)?)\s*([kmgt]?)i?b?\s*", value, re.IGNORECASE)
        if match:
            power = "_kmgt".index(match.group(2).lower() or "_")
            return int(float(match.group(1)) * 1024**power)
    return None


def _parse_float(value: Any) -> float | None:
    if isinstance(value, bool):
        return None
    try:
        return float(str(value))
    except ValueError:
        return None


def read_env_file(path: Path) -> dict[str, str]:
    """Minimal dotenv reader (keys and plain values; no interpolation, never printed)."""
    values: dict[str, str] = {}
    for raw in path.read_text(encoding="utf-8-sig").splitlines():
        line = raw.strip()
        if not line or line.startswith("#"):
            continue
        if line.startswith("export "):
            line = line[len("export ") :].lstrip()
        key, sep, value = line.partition("=")
        if not sep:
            continue
        value = value.strip()
        if len(value) >= 2 and value[0] == value[-1] and value[0] in "\"'":
            value = value[1:-1]
        elif " #" in value:
            value = value.split(" #", 1)[0].rstrip()
        values[key.strip()] = value
    return values


def _json_lines(text: str) -> list[Any]:
    items: list[Any] = []
    for line in text.splitlines():
        line = line.strip()
        if line:
            items.append(json.loads(line))
    return items


# ----------------------------------------------------------------------------- checks
def check_repository(ctx: Context, report: Report) -> bool:
    """PRE-01: run only from the real GitPulse repository root. Returns False to stop."""
    code = "PRE-01"
    report.mark_ran(code)
    if _norm(ctx.cwd) != _norm(ctx.root):
        report.fail(
            code,
            "Komut GitPulse repo kökünden çalıştırılmalı (başka dizinden çağrı reddedildi). "
            "Önce GitPulse klasörüne geçin: cd <GitPulse repo kökü>",
        )
        return False
    ok = True
    for rel in (*REQUIRED_FILES, "scripts/check_isolation.py"):
        path = ctx.root / rel
        if path.is_symlink():
            report.fail(code, f"{rel} sembolik bağlantı olamaz (yabancı dizine yönlenebilir).")
            ok = False
        elif not path.is_file():
            report.fail(code, f"{rel} bulunamadı; bu dizin GitPulse repo kökü değil.")
            ok = False
    if (ctx.root / "scripts").is_symlink():
        report.fail(code, "scripts klasörü sembolik bağlantı olamaz.")
        ok = False
    if not ok:
        return False
    try:
        pyproject = tomllib.loads((ctx.root / "pyproject.toml").read_text(encoding="utf-8"))
    except (OSError, tomllib.TOMLDecodeError):
        report.fail(code, "pyproject.toml okunamadı.")
        return False
    if _as_dict(pyproject.get("project")).get("name") != PROJECT:
        report.fail(code, "pyproject.toml proje adı gitpulse-ai değil; yanlış repo.")
        return False
    try:
        result = ctx.run(("git", "rev-parse", "--show-toplevel"))
    except ToolMissingError:
        report.block(code, "git bulunamadı; repo kökü doğrulanamıyor.")
        return False
    except ToolTimeoutError:
        report.block(code, "git yanıt vermedi; repo kökü doğrulanamıyor.")
        return False
    toplevel = result.stdout.strip()
    if result.returncode != 0 or not toplevel:
        report.fail(code, "Bu dizin bir Git deposu değil; GitPulse repo kökü doğrulanamadı.")
        return False
    if _norm(toplevel) != _norm(ctx.root):
        report.fail(code, "Git deposu kökü GitPulse kökü ile aynı değil.")
        return False
    return True


def check_static_files(ctx: Context, report: Report) -> None:
    """PRE-04/11/12/14/15: implicit compose files, raw forbidden keys, .dockerignore."""
    report.mark_ran("PRE-04", "PRE-11", "PRE-12", "PRE-15")
    for name in OTHER_COMPOSE_FILES:
        if (ctx.root / name).exists():
            report.fail(
                "PRE-04",
                f"{name} bulunuyor; yalnız compose.yaml kullanılabilir (sessiz override riski).",
            )
    try:
        compose_text = (ctx.root / COMPOSE_FILE).read_text(encoding="utf-8")
    except OSError:
        report.fail("PRE-04", "compose.yaml okunamadı.")
        return
    for lineno, raw in enumerate(compose_text.splitlines(), start=1):
        stripped = raw.strip()
        if not stripped or stripped.startswith("#"):
            continue
        content = raw.split(" #", 1)[0]
        match = _RAW_KEY_RE.match(content)
        if match and match.group(1) in RAW_FORBIDDEN_KEYS:
            key = match.group(1)
            report.mark_ran(RAW_FORBIDDEN_KEYS[key])
            report.fail(RAW_FORBIDDEN_KEYS[key], f"compose.yaml satır {lineno}: '{key}' yasak.")
        if "docker.sock" in content:
            report.fail("PRE-11", f"compose.yaml satır {lineno}: Docker soketi bağlanamaz.")
    try:
        ignore_lines = [
            line.strip()
            for line in (ctx.root / ".dockerignore").read_text(encoding="utf-8").splitlines()
            if line.strip() and not line.strip().startswith("#")
        ]
    except OSError:
        ignore_lines = []
    if not ignore_lines or ignore_lines[0] != "*" or any(".env" in line for line in ignore_lines):
        report.fail(
            "PRE-15",
            ".dockerignore '*' ile başlamalı ve yalnız gerekli dosyalara izin vermeli "
            "(.env imaj bağlamına girmemeli).",
        )


def check_environment(ctx: Context, report: Report) -> bool:
    """PRE-02/03/04/13/14: inherited variables. Returns False when Docker is steered."""
    report.mark_ran("PRE-02", "PRE-03", "PRE-04", "PRE-13", "PRE-14")
    env_values: dict[str, str] = {}
    env_file = ctx.env_file
    if env_file.is_symlink():
        report.fail(
            "PRE-14", ".env sembolik bağlantı olamaz (başka projenin .env'ine yönlenebilir)."
        )
    elif env_file.is_file():
        try:
            env_values = read_env_file(env_file)
        except (OSError, UnicodeDecodeError):
            report.fail("PRE-14", "GitPulse .env dosyası okunamadı (UTF-8 olmalı).")
    docker_steered = False
    for source_name, mapping in (("ortamda", ctx.environ), (".env dosyasında", env_values)):
        for name, code in ENV_RULES.items():
            if name not in mapping:
                continue
            if name == "COMPOSE_PROJECT_NAME" and mapping[name].strip() == PROJECT:
                continue
            if name in DOCKER_STEERING_ENV:
                docker_steered = True
            report.fail(
                code,
                f"{name} {source_name} tanımlı; GitPulse bu değişkenle çalışmaz "
                "(değeri gösterilmez). Yalnız GitPulse'ı çalıştıracağınız oturumdan kaldırın.",
            )
    expected = {
        "GITPULSE_DB_HOST": DB_HOST,
        "GITPULSE_DB_PORT": str(DB_PORT),
        "GITPULSE_DB_NAME": DB_NAME,
        "GITPULSE_DB_USER": DB_USER,
    }
    for name, value in expected.items():
        actual = ctx.environ.get(name, env_values.get(name))
        if actual is not None and actual.strip() != value:
            report.fail("PRE-13", f"{name} beklenen GitPulse değerinde değil ({value} olmalı).")
    return not docker_steered


@dataclass
class DockerState:
    available: bool = False


def check_docker_daemon(ctx: Context, report: Report) -> DockerState:
    """PRE-03: only a reachable, local Docker Desktop daemon is trusted."""
    code = "PRE-03"
    report.mark_ran(code)
    try:
        current = ctx.run(("docker", "context", "show"))
        if current.returncode != 0 or not current.stdout.strip():
            report.block(code, "Docker context okunamadı.")
            return DockerState()
        name = current.stdout.strip()
        if name not in ALLOWED_CONTEXTS:
            report.block(
                code,
                f"Docker context '{name}' güvenilir yerel Docker Desktop bağlantısı değil "
                "(yalnız default / desktop-linux). Context'i kendiniz değiştirmeden önce "
                "hedefin bu bilgisayar olduğunu doğrulayın.",
            )
            return DockerState()
        inspected = ctx.run(("docker", "context", "inspect", name, "--format", FMT_ENDPOINT))
        endpoint = json.loads(inspected.stdout) if inspected.returncode == 0 else None
        if endpoint not in allowed_endpoints(ctx.home):
            report.block(code, "Docker bağlantı adresi yerel Docker Desktop adresi değil.")
            return DockerState()
        info = ctx.run(("docker", "info", "--format", FMT_OS))
    except ToolMissingError:
        report.block(code, "Docker CLI bulunamadı. Otomatik kurulum yapılmaz.")
        return DockerState()
    except ToolTimeoutError:
        report.block(code, "Docker yanıt vermedi.")
        return DockerState()
    except json.JSONDecodeError:
        report.block(code, "Docker context bilgisi çözümlenemedi.")
        return DockerState()
    if info.returncode != 0:
        report.block(
            code,
            "Docker daemon'a ulaşılamıyor (Docker Desktop kapalı olabilir). "
            "Ön kontrol Docker'ı başlatmaz; canlı kontroller yapılamadı.",
        )
        return DockerState()
    try:
        operating_system = json.loads(info.stdout)
    except json.JSONDecodeError:
        operating_system = None
    if operating_system != DOCKER_DESKTOP_OS:
        report.block(code, "Bağlı Docker daemon'ı Docker Desktop değil; güvenilir kabul edilmedi.")
        return DockerState()
    return DockerState(available=True)


def allowed_endpoints(home: Path) -> frozenset[str]:
    home_posix = home.as_posix()
    return frozenset(
        {
            "npipe:////./pipe/docker_engine",
            "npipe:////./pipe/dockerDesktopLinuxEngine",
            "unix:///var/run/docker.sock",
            f"unix://{home_posix}/.docker/run/docker.sock",
            f"unix://{home_posix}/.docker/desktop/docker.sock",
        }
    )


@dataclass
class ComposeFacts:
    instance_id: str | None = None
    host_port: int | None = None


def load_compose_config(ctx: Context, report: Report) -> dict[str, Any] | None:
    """PRE-15: render the configuration in memory only (it may contain secrets)."""
    report.mark_ran("PRE-15")
    try:
        result = ctx.run((*COMPOSE_BASE, "config", "--format", "json"))
    except ToolMissingError:
        report.block("PRE-15", "Docker CLI bulunamadı; compose config doğrulanamadı.")
        return None
    except ToolTimeoutError:
        report.block("PRE-15", "docker compose config yanıt vermedi.")
        return None
    if result.returncode != 0:
        missing = re.findall(r"required variable ([A-Z][A-Z0-9_]*) is missing", result.stderr)
        hint = ""
        if missing:
            hint = " Eksik değişkenler: " + ", ".join(sorted(set(missing))) + "."
        if not ctx.env_file.is_file():
            hint += " GitPulse .env dosyası yok; .env.example dosyasından oluşturun."
        report.fail(
            "PRE-15",
            "docker compose config başarısız (çıktı sır içerebileceği için gösterilmez)." + hint,
        )
        return None
    try:
        config = json.loads(result.stdout)
    except json.JSONDecodeError:
        report.fail("PRE-15", "compose config çıktısı JSON olarak çözümlenemedi.")
        return None
    if not isinstance(config, dict):
        report.fail("PRE-15", "compose config çıktısı beklenen yapıda değil.")
        return None
    return config


def analyse_compose_config(config: Mapping[str, Any], root: Path, report: Report) -> ComposeFacts:
    """Structural isolation rules on the resolved configuration (never printed)."""
    report.mark_ran(*(f"PRE-{n:02d}" for n in (2, 5, 7, 8, 9, 10, 11, 12, 13, 15, 16)))
    facts = ComposeFacts()
    if config.get("name") != PROJECT:
        report.fail("PRE-02", "Compose proje adı gitpulse-ai değil.")
    services = _as_dict(config.get("services"))
    extra = sorted(set(services) - SERVICES)
    missing = sorted(SERVICES - set(services))
    if extra:
        report.fail("PRE-05", "Beklenmeyen servis(ler): " + ", ".join(extra))
    if missing:
        report.fail("PRE-05", "Eksik servis(ler): " + ", ".join(missing))

    # Per-installation ownership id (all labels must agree; placeholder is refused).
    instance_ids: set[str] = set()
    label_sets: list[tuple[str, dict[str, Any]]] = []
    for name in sorted(services):
        label_sets.append((f"servis {name}", _as_dict(_as_dict(services[name]).get("labels"))))
    backend = _as_dict(services.get("backend"))
    label_sets.append(("backend imajı", _as_dict(_as_dict(backend.get("build")).get("labels"))))
    for key, section in (("volume", "volumes"), ("ağ", "networks")):
        for item_name, item in _as_dict(config.get(section)).items():
            label_sets.append((f"{key} {item_name}", _as_dict(_as_dict(item).get("labels"))))
    for where, labels in label_sets:
        if labels.get(GP_LABEL_PROJECT) != PROJECT or GP_LABEL_INSTANCE not in labels:
            report.fail("PRE-06", f"{where}: GitPulse sahiplik etiketleri eksik.")
            continue
        instance_ids.add(str(labels[GP_LABEL_INSTANCE]))
    if len(instance_ids) > 1:
        report.fail("PRE-06", "Kaynaklardaki GitPulse kurulum kimlikleri birbirini tutmuyor.")
    elif instance_ids:
        candidate = next(iter(instance_ids))
        if INSTANCE_ID_RE.fullmatch(candidate):
            facts.instance_id = candidate
        else:
            report.fail(
                "PRE-06",
                "GITPULSE_INSTANCE_ID 32 karakterlik küçük harfli onaltılık rastgele değer "
                "olmalı (bkz. .env.example).",
            )

    for name in sorted(services):
        _analyse_service(name, _as_dict(services[name]), root, report, facts)
    _analyse_top_level(config, report)
    return facts


def _analyse_service(
    name: str, svc: dict[str, Any], root: Path, report: Report, facts: ComposeFacts
) -> None:
    prefix = f"servis {name}"
    if "container_name" in svc:
        report.fail("PRE-11", f"{prefix}: container_name kullanılamaz.")
    if svc.get("privileged"):
        report.fail("PRE-11", f"{prefix}: privileged kullanılamaz.")
    for key in ("network_mode", "pid", "ipc", "userns_mode"):
        if svc.get(key):
            report.fail("PRE-11", f"{prefix}: {key} kullanılamaz (host ağı/süreç paylaşımı).")
    for key in ("cap_add", "devices"):
        if svc.get(key):
            report.fail("PRE-11", f"{prefix}: {key} kullanılamaz.")
    for key in ("env_file", "secrets", "configs", "volumes_from", "extends"):
        if svc.get(key):
            report.fail("PRE-12", f"{prefix}: {key} kullanılamaz (dış dosya/kaynak bağlantısı).")
    networks = svc.get("networks")
    if networks is not None and set(_as_dict(networks)) - {NETWORK_KEY}:
        report.fail("PRE-08", f"{prefix}: yalnız GitPulse default ağına bağlanabilir.")

    for mount in _as_list(svc.get("volumes")):
        mount = _as_dict(mount)
        source = str(mount.get("source", ""))
        if "docker.sock" in source or "docker_engine" in source:
            report.fail("PRE-11", f"{prefix}: Docker soketi bağlanamaz.")
        elif mount.get("type") != "volume":
            report.fail("PRE-12", f"{prefix}: bind/host bağlantısı kullanılamaz.")
        elif name != "db" or source != VOLUME_KEY or mount.get("target") != PGDATA_TARGET:
            report.fail("PRE-07", f"{prefix}: beklenmeyen volume bağlantısı.")

    ports = _as_list(svc.get("ports"))
    if name == "db" and ports:
        report.fail("PRE-10", "PostgreSQL (db) için host portu yayımlanamaz.")
    if name == "backend":
        _analyse_backend_port(ports, report, facts)

    env = _as_dict(svc.get("environment"))
    for forbidden in ENV_RULES:
        if forbidden in env and ENV_RULES[forbidden] == "PRE-14":
            report.fail("PRE-14", f"{prefix}: {forbidden} servis ortamına verilemez.")
    if name == "backend":
        _analyse_backend_env(env, report)
        _analyse_backend_build(svc, root, report)
    if name == "db":
        if env.get("POSTGRES_DB") != DB_NAME or env.get("POSTGRES_USER") != DB_USER:
            report.fail("PRE-13", "db: POSTGRES_DB/POSTGRES_USER gitpulse_db/gitpulse_user olmalı.")
        if svc.get("image") != DB_IMAGE:
            report.fail("PRE-15", "db: PostgreSQL imajı sabitlenmiş GitPulse imajı değil.")

    limits = _as_dict(_as_dict(_as_dict(svc.get("deploy")).get("resources")).get("limits"))
    max_cpus, max_memory = RESOURCE_LIMITS.get(name, (0.0, 0))
    cpus = _parse_float(limits.get("cpus"))
    memory = parse_bytes(limits.get("memory"))
    if cpus is None or not 0 < cpus <= max_cpus:
        report.fail("PRE-16", f"{prefix}: CPU sınırı yok veya {max_cpus:g} CPU'yu aşıyor.")
    if memory is None or not 0 < memory <= max_memory:
        report.fail("PRE-16", f"{prefix}: bellek sınırı yok veya {max_memory // MIB} MB'ı aşıyor.")
    logging_cfg = _as_dict(svc.get("logging"))
    options = _as_dict(logging_cfg.get("options"))
    max_size = parse_bytes(options.get("max-size"))
    max_file = _parse_float(options.get("max-file"))
    if (
        logging_cfg.get("driver") != "json-file"
        or max_size is None
        or not 0 < max_size <= LOG_MAX_SIZE_BYTES
        or max_file is None
        or not 0 < max_file <= LOG_MAX_FILES
    ):
        report.fail("PRE-16", f"{prefix}: log dosyası boyutu sınırlandırılmamış (10 MB x 3).")


def _analyse_backend_port(ports: list[Any], report: Report, facts: ComposeFacts) -> None:
    if len(ports) != 1:
        report.fail("PRE-09", "backend tam olarak bir host portu yayımlamalı.")
        return
    port = _as_dict(ports[0])
    if port.get("host_ip") != "127.0.0.1":
        report.fail("PRE-09", "backend yalnız 127.0.0.1 üzerinde yayımlanabilir (0.0.0.0 yasak).")
    if _parse_float(port.get("target")) != BACKEND_CONTAINER_PORT:
        report.fail("PRE-09", "backend container portu 8000 olmalı.")
    if port.get("protocol", "tcp") != "tcp":
        report.fail("PRE-09", "backend portu tcp olmalı.")
    published = str(port.get("published", ""))
    if not published.isdigit() or not MIN_HOST_PORT <= int(published) <= MAX_HOST_PORT:
        report.fail("PRE-09", "GITPULSE_HOST_PORT 1024-65535 arasında tek bir port olmalı.")
        return
    facts.host_port = int(published)


def _analyse_backend_env(env: dict[str, Any], report: Report) -> None:
    identity = {
        "GITPULSE_DB_HOST": DB_HOST,
        "GITPULSE_DB_PORT": str(DB_PORT),
        "GITPULSE_DB_NAME": DB_NAME,
        "GITPULSE_DB_USER": DB_USER,
    }
    for key, expected in identity.items():
        if str(env.get(key, "")) != expected:
            report.fail("PRE-13", f"backend: {key} {expected} olmalı.")
    password = env.get("GITPULSE_DB_PASSWORD")
    if not isinstance(password, str) or password.strip() in PLACEHOLDER_SECRETS:
        report.fail(
            "PRE-13",
            "GITPULSE_DB_PASSWORD gerçek ve benzersiz bir değer olmalı (şablon değeri kabul "
            "edilmez; değer gösterilmez).",
        )
    if str(env.get("GITHUB_API_VERSION", "")) not in SUPPORTED_GITHUB_API_VERSIONS:
        report.fail(
            "PRE-15",
            "GITHUB_API_VERSION GitHub'ın desteklediği sürümlerden biri olmalı: "
            + ", ".join(SUPPORTED_GITHUB_API_VERSIONS)
            + " (önerilen 2026-03-10).",
        )


def _analyse_backend_build(svc: dict[str, Any], root: Path, report: Report) -> None:
    if svc.get("image") != BACKEND_IMAGE:
        report.fail("PRE-16", f"backend imaj adı {BACKEND_IMAGE} olmalı.")
    build = _as_dict(svc.get("build"))
    if set(build) - {"context", "dockerfile", "labels"}:
        report.fail("PRE-12", "backend build yalnız context/dockerfile/labels içerebilir.")
    context = build.get("context")
    if not isinstance(context, str) or _norm(context) != _norm(root):
        report.fail("PRE-12", "backend build context GitPulse repo kökü olmalı.")
    if build.get("dockerfile") != "Dockerfile":
        report.fail("PRE-12", "backend Dockerfile repo kökündeki Dockerfile olmalı.")


def _analyse_top_level(config: Mapping[str, Any], report: Report) -> None:
    for key in ("secrets", "configs"):
        if config.get(key):
            report.fail("PRE-12", f"Üst düzey {key} kullanılamaz.")
    volumes = _as_dict(config.get("volumes"))
    if set(volumes) != {VOLUME_KEY}:
        report.fail("PRE-07", f"Yalnız {VOLUME_KEY} volume'ü tanımlanabilir.")
    for item_name, item in volumes.items():
        item = _as_dict(item)
        if item.get("external"):
            report.fail("PRE-11", f"volume {item_name}: external kullanılamaz.")
        if item.get("driver_opts"):
            report.fail("PRE-12", f"volume {item_name}: driver_opts ile host dizini bağlanamaz.")
        if item.get("driver") not in (None, "local"):
            report.fail("PRE-07", f"volume {item_name}: yalnız yerel sürücü kullanılabilir.")
        if item_name == VOLUME_KEY and item.get("name") != VOLUME_NAME:
            report.fail("PRE-07", f"volume adı {VOLUME_NAME} olmalı (global ad yasak).")
    networks = _as_dict(config.get("networks"))
    if set(networks) - {NETWORK_KEY}:
        report.fail("PRE-08", "Yalnız GitPulse default ağı tanımlanabilir.")
    for item_name, item in networks.items():
        item = _as_dict(item)
        if item.get("external"):
            report.fail("PRE-11", f"ağ {item_name}: external kullanılamaz.")
        if item.get("driver") not in (None, "bridge"):
            report.fail("PRE-08", f"ağ {item_name}: yalnız bridge sürücüsü kullanılabilir.")
        if item_name == NETWORK_KEY and item.get("name") != NETWORK_NAME:
            report.fail("PRE-08", f"ağ adı {NETWORK_NAME} olmalı.")


# ------------------------------------------------------------------ live ownership checks
def check_ownership(ctx: Context, report: Report, facts: ComposeFacts) -> set[str]:
    """PRE-06/07/08/16: existing gitpulse-ai resources must provably belong to this repo.

    Returns the IDs of verified GitPulse backend containers (used by the port check).
    """
    report.mark_ran("PRE-06", "PRE-07", "PRE-08", "PRE-16")
    instance = facts.instance_id
    config_file = _norm(ctx.root / COMPOSE_FILE)
    owned_backends: set[str] = set()

    projects = ctx.run(("docker", "compose", "ls", "-a", "--format", "json"))
    if projects.returncode != 0:
        report.block("PRE-06", "Compose proje listesi okunamadı.")
    else:
        try:
            entries = json.loads(projects.stdout or "[]")
        except json.JSONDecodeError:
            entries = None
            report.block("PRE-06", "Compose proje listesi çözümlenemedi.")
        for entry in _as_list(entries):
            entry = _as_dict(entry)
            if entry.get("Name") != PROJECT:
                continue
            files = [f.strip() for f in str(entry.get("ConfigFiles", "")).split(",") if f.strip()]
            if [_norm(f) for f in files] != [config_file]:
                report.fail(
                    "PRE-06",
                    "Aynı adlı 'gitpulse-ai' Compose projesi başka bir dizine/dosyaya ait; "
                    "yeniden kullanılmaz ve dokunulmaz.",
                )

    ids: set[str] = set()
    for argv in (
        ("docker", "ps", "-a", "--no-trunc", "--filter", f"label={LABEL_PROJECT}={PROJECT}",
         "--format", FMT_ID),
        ("docker", "ps", "-a", "--no-trunc", "--filter", f"name={PROJECT}", "--format", FMT_ID),
    ):  # fmt: skip
        listed = ctx.run(argv)
        if listed.returncode != 0:
            report.block("PRE-06", "Container listesi okunamadı.")
            return owned_backends
        ids.update(line.strip() for line in listed.stdout.splitlines() if line.strip())
    if ids:
        inspected = ctx.run(("docker", "container", "inspect", "--format", FMT_CONTAINER,
                             *sorted(ids)))  # fmt: skip
        if inspected.returncode != 0:
            report.block("PRE-06", "Container etiketleri okunamadı.")
            return owned_backends
        for cid, line in zip(sorted(ids), inspected.stdout.splitlines(), strict=False):
            parts = line.split("\t")
            if len(parts) != 3:
                report.block("PRE-06", "Container bilgisi çözümlenemedi.")
                continue
            try:
                cname = str(json.loads(parts[0])).lstrip("/")
                labels = _as_dict(json.loads(parts[1]))
            except json.JSONDecodeError:
                report.block("PRE-06", "Container bilgisi çözümlenemedi.")
                continue
            in_namespace = (
                labels.get(LABEL_PROJECT) == PROJECT
                or cname == PROJECT
                or (cname.startswith(f"{PROJECT}-") or cname.startswith(f"{PROJECT}_"))
            )
            if not in_namespace:
                continue  # e.g. "my-gitpulse-ai-tool" from another project: not ours, ignored
            problems = _container_problems(labels, ctx.root, config_file, instance)
            if problems:
                report.fail(
                    "PRE-06",
                    f"'{cname}' GitPulse adını taşıyor ama sahipliği doğrulanamadı "
                    f"({problems}); dokunulmaz.",
                )
            elif labels.get(LABEL_SERVICE) == "backend":
                owned_backends.add(cid)

    _check_named_resource(
        ctx, report, "volume", VOLUME_NAME, "PRE-07",
        {LABEL_PROJECT: PROJECT, LABEL_VOLUME: VOLUME_KEY}, instance,
    )  # fmt: skip
    _check_named_resource(
        ctx, report, "network", NETWORK_NAME, "PRE-08",
        {LABEL_PROJECT: PROJECT, LABEL_NETWORK: NETWORK_KEY}, instance,
    )  # fmt: skip
    _check_image(ctx, report, instance)
    return owned_backends


def _container_problems(
    labels: Mapping[str, Any], root: Path, config_file: str, instance: str | None
) -> str:
    problems = []
    if labels.get(LABEL_PROJECT) != PROJECT:
        problems.append("Compose projesi farklı")
    if labels.get(LABEL_SERVICE) not in SERVICES:
        problems.append("servis adı beklenmiyor")
    workdir = labels.get(LABEL_WORKDIR)
    if not isinstance(workdir, str) or _norm(workdir) != _norm(root):
        problems.append("proje dizini farklı")
    files = [f.strip() for f in str(labels.get(LABEL_CONFIG_FILES, "")).split(",") if f.strip()]
    if [_norm(f) for f in files] != [config_file]:
        problems.append("compose dosyası farklı")
    if instance is None or labels.get(GP_LABEL_INSTANCE) != instance:
        problems.append("kurulum kimliği eşleşmiyor")
    return ", ".join(problems)


def _check_named_resource(
    ctx: Context,
    report: Report,
    kind: str,
    expected_name: str,
    code: str,
    required: Mapping[str, str],
    instance: str | None,
) -> None:
    label_word = "volume" if kind == "volume" else "ağ"
    found: dict[str, set[str]] = {}
    for flt in (f"name={PROJECT}", f"label={LABEL_PROJECT}={PROJECT}"):
        listed = ctx.run(("docker", kind, "ls", "--filter", flt, "--format", FMT_NAME))
        if listed.returncode != 0:
            report.block(code, f"Docker {label_word} listesi okunamadı.")
            return
        found[flt] = {line.strip() for line in listed.stdout.splitlines() if line.strip()}
    labelled = found[f"label={LABEL_PROJECT}={PROJECT}"]
    names = labelled | found[f"name={PROJECT}"]
    for name in sorted(names):
        if name == expected_name:
            inspected = ctx.run(("docker", kind, "inspect", "--format", FMT_LABELS, name))
            if inspected.returncode != 0:
                report.block(code, f"{label_word} {name} etiketleri okunamadı.")
                continue
            try:
                labels = _as_dict(json.loads(inspected.stdout or "null"))
            except json.JSONDecodeError:
                report.block(code, f"{label_word} {name} etiketleri çözümlenemedi.")
                continue
            mismatched = [k for k, v in required.items() if labels.get(k) != v]
            if mismatched or instance is None or labels.get(GP_LABEL_INSTANCE) != instance:
                report.fail(
                    code,
                    f"{label_word} {name} mevcut ama bu GitPulse kurulumuna ait olduğu "
                    "kanıtlanamadı; yeniden kullanılmaz, silinmez, yeniden adlandırılmaz.",
                )
        elif name in labelled or name.startswith(f"{PROJECT}_") or name == PROJECT:
            report.fail(
                code,
                f"GitPulse ad alanında beklenmeyen {label_word} '{name}' bulundu; dokunulmaz.",
            )


def _check_image(ctx: Context, report: Report, instance: str | None) -> None:
    listed = ctx.run(("docker", "image", "ls", "--filter", f"reference={BACKEND_IMAGE}",
                      "--format", FMT_ID))  # fmt: skip
    if listed.returncode != 0:
        report.block("PRE-16", "Docker imaj listesi okunamadı.")
        return
    if not listed.stdout.strip():
        return  # will be built by GitPulse
    inspected = ctx.run(("docker", "image", "inspect", "--format", FMT_IMAGE_LABELS,
                         BACKEND_IMAGE))  # fmt: skip
    try:
        labels = _as_dict(json.loads(inspected.stdout or "null"))
    except json.JSONDecodeError:
        labels = {}
    if (
        inspected.returncode != 0
        or labels.get(GP_LABEL_PROJECT) != PROJECT
        or instance is None
        or labels.get(GP_LABEL_INSTANCE) != instance
    ):
        report.fail(
            "PRE-16",
            f"{BACKEND_IMAGE} imajı mevcut ama bu GitPulse kurulumuna ait değil; üzerine yazılmaz.",
        )


def check_port(
    ctx: Context, report: Report, facts: ComposeFacts, docker: DockerState, owned: set[str]
) -> None:
    """PRE-09: the published localhost port is free or held by this GitPulse backend."""
    code = "PRE-09"
    report.mark_ran(code)
    port = facts.host_port
    if port is None:
        return
    if docker.available:
        listed = ctx.run(("docker", "ps", "--no-trunc", "--filter", f"publish={port}",
                          "--format", FMT_ID))  # fmt: skip
        if listed.returncode != 0:
            report.block(code, "Port kullanan container'lar okunamadı.")
            return
        holders = {line.strip() for line in listed.stdout.splitlines() if line.strip()}
        if holders:
            if holders <= owned:
                return  # this GitPulse backend already holds the port
            report.fail(
                code,
                f"127.0.0.1:{port} GitPulse'a ait olmayan bir container tarafından kullanılıyor. "
                "Hiçbir servis durdurulmaz; .env içinde boş başka bir GITPULSE_HOST_PORT seçin.",
            )
            return
    if not ctx.port_probe(port):
        report.fail(
            code,
            f"127.0.0.1:{port} başka bir uygulama tarafından kullanılıyor. Hiçbir süreç "
            "durdurulmaz; .env içinde boş başka bir GITPULSE_HOST_PORT seçin.",
        )


# ----------------------------------------------------------------------------- driver
LIVE_CODES = ("PRE-06", "PRE-07", "PRE-08", "PRE-16")


def run_preflight(ctx: Context) -> Report:
    report = Report()
    if not check_repository(ctx, report):
        report.skip(CHECK_CODES, "Repo kökü doğrulanmadığı için çalıştırılmadı.")
        return report
    check_static_files(ctx, report)
    docker_trusted = check_environment(ctx, report)
    if docker_trusted:
        docker = check_docker_daemon(ctx, report)
    else:
        docker = DockerState()
        report.skip(
            ("PRE-06", "PRE-07", "PRE-08", "PRE-09", "PRE-16"),
            "Docker bağlantısı ortam değişkeniyle yönlendirildiği için canlı kontrol yapılmadı.",
        )
    config = load_compose_config(ctx, report) if docker_trusted else None
    facts = ComposeFacts()
    if config is not None:
        facts = analyse_compose_config(config, ctx.root, report)
    else:
        report.skip(
            [c for c in CHECK_CODES if c != "PRE-01"],
            "compose config doğrulanamadığı için çalıştırılmadı.",
        )
    owned: set[str] = set()
    if docker.available and config is not None:
        try:
            owned = check_ownership(ctx, report, facts)
        except (ToolMissingError, ToolTimeoutError):
            report.block("PRE-06", "Docker sahiplik kontrolleri sırasında yanıt alınamadı.")
    elif config is not None:
        report.mark_incomplete(
            (*LIVE_CODES, "PRE-09"),
            "Yapısal kontrol geçti; Docker'a ulaşılamadığı için mevcut kaynakların sahipliği "
            "ve Docker port yayınları canlı olarak kontrol edilemedi.",
        )
    if config is not None:
        try:
            check_port(ctx, report, facts, docker, owned)
        except (ToolMissingError, ToolTimeoutError):
            report.block("PRE-09", "Port kontrolü sırasında Docker yanıt vermedi.")
    return report


def render_text(report: Report) -> str:
    lines = ["GitPulse AI — Docker izolasyon ön kontrolü (salt-okunur)", ""]
    data = report.as_dict()
    for check in data["checks"]:
        lines.append(f"[{check['status']:<7}] {check['code']}  {check['title']}")
        for message in check["messages"]:
            lines.append(f"            - {message}")
    lines.append("")
    lines.append(f"SONUÇ: {data['result']}")
    if report.result is not Status.PASS:
        problem_codes = [c["code"] for c in data["checks"] if c["status"] != "PASS"]
        lines += [
            "",
            "DURUM: " + ("FAIL-CLOSED" if report.result is Status.FAIL else "BLOCKED"),
            "İŞLEM: GitPulse Docker/veritabanı işlemi öncesi izolasyon ön kontrolü",
            "TESPİT: " + ", ".join(problem_codes),
            "ETKİ: Hiçbir Docker/PostgreSQL kaynağı değiştirilmedi (ön kontrol yalnız okur).",
            "GÜVENLİ SONRAKİ ADIM: Sorunları yalnız GitPulse yapılandırmasında giderin; başka "
            "projelerin kaynaklarına dokunmayın. PASS alınmadan Docker komutu çalıştırmayın.",
        ]
    return "\n".join(lines)


def foreign_inventory(ctx: Context) -> dict[str, Any]:
    """Fingerprint of non-GitPulse Docker resources (for before/after comparison).

    Only IDs, names and states are hashed; nothing is printed except counts and hashes.
    """
    sections = {
        "containers": ("docker", "ps", "-a", "--no-trunc", "--format", FMT_INV_CONTAINERS),
        "volumes": ("docker", "volume", "ls", "--format", FMT_INV_VOLUMES),
        "networks": ("docker", "network", "ls", "--no-trunc", "--format", FMT_INV_NETWORKS),
        "images": ("docker", "image", "ls", "--no-trunc", "--format", FMT_INV_IMAGES),
    }
    inventory: dict[str, Any] = {}
    for section, argv in sections.items():
        result = ctx.run(argv)
        if result.returncode != 0:
            raise ToolTimeoutError(section)
        rows = []
        for line in result.stdout.splitlines():
            parts = line.strip().split("\t")
            if not parts or not parts[0]:
                continue
            if section in {"containers", "volumes", "networks"} and parts[-1] == PROJECT:
                continue  # GitPulse-owned
            if section == "images" and _is_gitpulse_image(parts[-1]):
                continue
            rows.append("\t".join(parts[:-1] if section != "images" else parts))
        rows.sort()
        digest = hashlib.sha256("\n".join(rows).encode("utf-8")).hexdigest()
        inventory[section] = {"count": len(rows), "sha256": digest}
    return inventory


def _is_gitpulse_image(reference: str) -> bool:
    """Images GitPulse itself may add: its backend image, the official base images it
    pulls (shared, never modified or removed by GitPulse) and dangling rebuild leftovers."""
    repository = reference.rsplit(":", 1)[0]
    return repository in {"gitpulse-ai-backend", "postgres", "python", "<none>"}


def build_context() -> Context:
    root = Path(__file__).resolve().parent.parent
    return Context(
        root=root,
        cwd=Path.cwd(),
        environ=os.environ,
        runner=SubprocessRunner(root),
    )


def main(argv: Sequence[str] | None = None, context: Context | None = None) -> int:
    parser = argparse.ArgumentParser(
        description="GitPulse AI salt-okunur Docker izolasyon ön kontrolü (fail-closed)."
    )
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--json", action="store_true", help="Raporu JSON olarak yazdır.")
    mode.add_argument(
        "--foreign-inventory",
        action="store_true",
        help="GitPulse dışı Docker kaynaklarının parmak izini yazdır (önce/sonra karşılaştırma).",
    )
    args = parser.parse_args(argv)
    reconfigure = getattr(sys.stdout, "reconfigure", None)
    if callable(reconfigure):
        reconfigure(errors="replace")
    ctx = context or build_context()

    if args.foreign_inventory:
        report = Report()
        if not check_repository(ctx, report) or not check_environment(ctx, report):
            print(render_text(report))
            return 2 if report.result is Status.BLOCKED else 1
        docker = check_docker_daemon(ctx, report)
        if not docker.available:
            print(render_text(report))
            return 2
        try:
            print(json.dumps(foreign_inventory(ctx), indent=2, sort_keys=True))
        except (ToolMissingError, ToolTimeoutError):
            print("Docker envanteri okunamadı.")
            return 2
        return 0

    report = run_preflight(ctx)
    if args.json:
        print(json.dumps(report.as_dict(), ensure_ascii=False, indent=2))
    else:
        print(render_text(report))
    return report.exit_code


if __name__ == "__main__":
    sys.exit(main())

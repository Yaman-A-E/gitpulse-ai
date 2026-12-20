"""Docker isolation preflight tests: ISO-01..ISO-20 (TEST_PLAN.md §9), SAFE-001..016, AT-12.

No real Docker daemon is used. ``FakeDocker`` answers the preflight's read-only commands
from an in-memory Docker state, so foreign projects, name collisions, occupied ports and
unreachable daemons can be simulated without creating or touching any real resource.

Requirements also covered here: AT-14, NFR-003.
"""

from __future__ import annotations

import copy
import json
import os
import re
import shutil
import socket
import subprocess
import sys
from collections.abc import Sequence
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import pytest

from app.core import config as app_config
from scripts import check_isolation as iso
from tests.conftest import (
    ALL_FAKE_SECRETS,
    FAKE_DB_PASSWORD,
    FAKE_GITHUB_TOKEN,
    FAKE_GROQ_KEY,
    REPO_ROOT,
    assert_no_secret,
)

pytestmark = pytest.mark.unit

FIXTURE = REPO_ROOT / "tests" / "fixtures" / "isolation" / "compose_config.json"
INSTANCE = "0123456789abcdef0123456789abcdef"
OTHER_INSTANCE = "fedcba9876543210fedcba9876543210"
COPIED_FILES = ("compose.yaml", "Dockerfile", ".dockerignore", "pyproject.toml")


# ----------------------------------------------------------------------------- fake docker
@dataclass
class FakeContainer:
    cid: str
    name: str
    labels: dict[str, str]
    state: str = "running"
    published: tuple[int, ...] = ()


@dataclass
class FakeDocker:
    """In-memory Docker/Git state that answers only the preflight's command shapes."""

    root: Path
    config: dict[str, Any] | None
    missing_tools: set[str] = field(default_factory=set)
    git_toplevel: str | None = None
    context: str = "desktop-linux"
    endpoint: str = "npipe:////./pipe/dockerDesktopLinuxEngine"
    daemon_os: str | None = "Docker Desktop"
    config_returncode: int = 0
    config_stderr: str = ""
    compose_projects: list[dict[str, str]] = field(default_factory=list)
    containers: list[FakeContainer] = field(default_factory=list)
    volumes: dict[str, dict[str, str]] = field(default_factory=dict)
    networks: dict[str, dict[str, str]] = field(default_factory=dict)
    images: dict[str, dict[str, str]] = field(default_factory=dict)
    calls: list[tuple[str, ...]] = field(default_factory=list)

    def __call__(self, argv: Sequence[str]) -> iso.CommandResult:
        args = tuple(argv)
        self.calls.append(args)
        if args[0] in self.missing_tools:
            raise iso.ToolMissingError(args[0])
        if args[0] == "git":
            top = self.git_toplevel if self.git_toplevel is not None else str(self.root)
            return iso.CommandResult(0, top + "\n") if top else iso.CommandResult(128, "")
        if args[:3] == ("docker", "context", "show"):
            return iso.CommandResult(0, self.context + "\n")
        if args[:3] == ("docker", "context", "inspect"):
            return iso.CommandResult(0, json.dumps(self.endpoint) + "\n")
        if args[:2] == ("docker", "info"):
            if self.daemon_os is None:
                return iso.CommandResult(1, "", "Cannot connect to the Docker daemon")
            return iso.CommandResult(0, json.dumps(self.daemon_os) + "\n")
        if args == (*iso.COMPOSE_BASE, "config", "--format", "json"):
            if self.config_returncode != 0 or self.config is None:
                return iso.CommandResult(self.config_returncode or 1, "", self.config_stderr)
            return iso.CommandResult(0, json.dumps(self.config))
        if args[:3] == ("docker", "compose", "ls"):
            return iso.CommandResult(0, json.dumps(self.compose_projects))
        if args[:2] == ("docker", "ps"):
            return self._ps(args[2:])
        if args[:3] == ("docker", "container", "inspect"):
            by_id = {c.cid: c for c in self.containers}
            lines = []
            for cid in args[5:]:
                c = by_id[cid]
                lines.append(
                    f"{json.dumps('/' + c.name)}\t{json.dumps(c.labels)}\t{json.dumps(c.state)}"
                )
            return iso.CommandResult(0, "\n".join(lines) + "\n")
        if args[1] in {"volume", "network"} and args[2] == "ls":
            store = self.volumes if args[1] == "volume" else self.networks
            return self._ls_named(store, args[3:], args[1])
        if args[1] in {"volume", "network"} and args[2] == "inspect":
            store = self.volumes if args[1] == "volume" else self.networks
            return iso.CommandResult(0, json.dumps(store[args[5]]) + "\n")
        if args[:3] == ("docker", "image", "ls"):
            return self._images(args[3:])
        if args[:3] == ("docker", "image", "inspect"):
            return iso.CommandResult(0, json.dumps(self.images[args[5]]) + "\n")
        raise AssertionError(f"unexpected command {args}")

    @staticmethod
    def _options(rest: Sequence[str]) -> tuple[bool, list[str], str]:
        all_flag, filters, fmt = False, [], ""
        items = list(rest)
        while items:
            token = items.pop(0)
            if token == "-a":
                all_flag = True
            elif token == "--filter":
                filters.append(items.pop(0))
            elif token == "--format":
                fmt = items.pop(0)
        return all_flag, filters, fmt

    @staticmethod
    def _matches(name: str, labels: dict[str, str], filters: list[str]) -> bool:
        for flt in filters:
            kind, _, value = flt.partition("=")
            if kind == "name" and value not in name:
                return False
            if kind == "label":
                key, _, expected = value.partition("=")
                if labels.get(key) != expected:
                    return False
        return True

    def _ps(self, rest: Sequence[str]) -> iso.CommandResult:
        all_flag, filters, fmt = self._options(rest)
        rows = []
        for c in self.containers:
            if not all_flag and c.state != "running":
                continue
            publish = [f for f in filters if f.startswith("publish=")]
            if publish and int(publish[0].split("=")[1]) not in c.published:
                continue
            if not self._matches(c.name, c.labels, [f for f in filters if f not in publish]):
                continue
            if fmt == iso.FMT_ID:
                rows.append(c.cid)
            else:
                project = c.labels.get(iso.LABEL_PROJECT, "")
                rows.append(f"{c.cid}\t{c.name}\t{c.state}\t{project}")
        return iso.CommandResult(0, "\n".join(rows) + ("\n" if rows else ""))

    def _ls_named(
        self, store: dict[str, dict[str, str]], rest: Sequence[str], kind: str
    ) -> iso.CommandResult:
        _, filters, fmt = self._options(rest)
        rows = []
        for name, labels in sorted(store.items()):
            if not self._matches(name, labels, filters):
                continue
            project = labels.get(iso.LABEL_PROJECT, "")
            if fmt == iso.FMT_NAME:
                rows.append(name)
            elif kind == "volume":
                rows.append(f"{name}\t{project}")
            else:
                rows.append(f"net-{name}\t{name}\t{project}")
        return iso.CommandResult(0, "\n".join(rows) + ("\n" if rows else ""))

    def _images(self, rest: Sequence[str]) -> iso.CommandResult:
        _, filters, fmt = self._options(rest)
        rows = []
        for ref in sorted(self.images):
            if filters and f"reference={ref}" not in filters:
                continue
            image_id = "sha256:" + str(abs(hash(ref)))
            rows.append(image_id if fmt == iso.FMT_ID else f"{image_id}\t{ref}")
        return iso.CommandResult(0, "\n".join(rows) + ("\n" if rows else ""))


# ----------------------------------------------------------------------------- fixtures
def gp_labels(instance: str = INSTANCE) -> dict[str, str]:
    return {iso.GP_LABEL_PROJECT: iso.PROJECT, iso.GP_LABEL_INSTANCE: instance}


def owned_container(
    root: Path,
    service: str,
    cid: str,
    *,
    published: tuple[int, ...] = (),
    overrides: dict[str, str] | None = None,
) -> FakeContainer:
    labels = {
        iso.LABEL_PROJECT: iso.PROJECT,
        iso.LABEL_SERVICE: service,
        iso.LABEL_WORKDIR: str(root),
        iso.LABEL_CONFIG_FILES: str(root / "compose.yaml"),
        **gp_labels(),
    }
    labels.update(overrides or {})
    return FakeContainer(cid, f"gitpulse-ai-{service}-1", labels, published=published)


def owned_volume_labels() -> dict[str, str]:
    return {iso.LABEL_PROJECT: iso.PROJECT, iso.LABEL_VOLUME: iso.VOLUME_KEY, **gp_labels()}


def owned_network_labels() -> dict[str, str]:
    return {iso.LABEL_PROJECT: iso.PROJECT, iso.LABEL_NETWORK: iso.NETWORK_KEY, **gp_labels()}


def load_fixture_config(root: Path) -> dict[str, Any]:
    text = FIXTURE.read_text(encoding="utf-8")
    config: dict[str, Any] = json.loads(text)
    config["services"]["backend"]["build"]["context"] = str(root)
    return config


@dataclass
class Scenario:
    root: Path
    docker: FakeDocker
    environ: dict[str, str]
    port_free: bool = True

    @property
    def config(self) -> dict[str, Any]:
        assert self.docker.config is not None
        return self.docker.config

    def context(self, cwd: Path | None = None) -> iso.Context:
        return iso.Context(
            root=self.root,
            cwd=cwd or self.root,
            environ=self.environ,
            runner=self.docker,
            port_probe=lambda _port: self.port_free,
            home=Path("/Users/dev"),
        )

    def run(self, cwd: Path | None = None) -> iso.Report:
        return iso.run_preflight(self.context(cwd))

    def write_env(self, **values: str) -> None:
        lines = [f"{k}={v}" for k, v in values.items()]
        (self.root / ".env").write_text("\n".join(lines) + "\n", encoding="utf-8")


@pytest.fixture
def scenario(tmp_path: Path) -> Scenario:
    root = tmp_path / "gitpulse-ai"
    (root / "scripts").mkdir(parents=True)
    for rel in (*COPIED_FILES, "scripts/check_isolation.py"):
        shutil.copyfile(REPO_ROOT / rel, root / rel)
    sc = Scenario(root=root, docker=FakeDocker(root, load_fixture_config(root)), environ={})
    sc.write_env(
        GITPULSE_INSTANCE_ID=INSTANCE,
        GITPULSE_HOST_PORT="8001",
        GITPULSE_DB_PASSWORD=FAKE_DB_PASSWORD,
        GITHUB_API_VERSION="2026-03-10",
        LLM_MODEL="openai/gpt-oss-20b",
    )
    return sc


def statuses(report: iso.Report) -> dict[str, str]:
    return {c["code"]: c["status"] for c in report.as_dict()["checks"]}


def failed(report: iso.Report) -> set[str]:
    return {code for code, status in statuses(report).items() if status == "FAIL"}


def messages(report: iso.Report, code: str) -> str:
    return " ".join(
        m for c in report.as_dict()["checks"] if c["code"] == code for m in c["messages"]
    )


def assert_outputs_secret_free(report: iso.Report) -> None:
    assert_no_secret(iso.render_text(report))
    assert_no_secret(json.dumps(report.as_dict(), ensure_ascii=False))


def with_owned_resources(sc: Scenario) -> None:
    sc.docker.compose_projects = [
        {
            "Name": "gitpulse-ai",
            "Status": "running(2)",
            "ConfigFiles": str(sc.root / "compose.yaml"),
        }
    ]
    sc.docker.containers = [
        owned_container(sc.root, "backend", "c-backend", published=(8001,)),
        owned_container(sc.root, "db", "c-db"),
    ]
    sc.docker.volumes = {iso.VOLUME_NAME: owned_volume_labels()}
    sc.docker.networks = {iso.NETWORK_NAME: owned_network_labels()}
    sc.docker.images = {iso.BACKEND_IMAGE: gp_labels()}
    sc.port_free = False  # held by our own backend


# ----------------------------------------------------------------------------- ISO-01
def test_iso01_clean_gitpulse_namespace_passes(scenario: Scenario) -> None:
    """ISO-01 / SAFE-003: fresh machine, valid configuration -> PASS (exit 0)."""
    report = scenario.run()
    assert report.result is iso.Status.PASS, iso.render_text(report)
    assert report.exit_code == 0
    assert set(statuses(report).values()) == {"PASS"}
    assert_outputs_secret_free(report)


def test_iso01_existing_owned_resources_pass(scenario: Scenario) -> None:
    """ISO-01 / SAFE-004: our own running containers, volume, network and image -> PASS."""
    with_owned_resources(scenario)
    report = scenario.run()
    assert report.result is iso.Status.PASS, iso.render_text(report)


def test_unrelated_container_with_similar_name_is_ignored(scenario: Scenario) -> None:
    """A foreign project's 'my-gitpulse-ai-tool' container is not GitPulse's and not touched."""
    scenario.docker.containers = [
        FakeContainer("c-other", "my-gitpulse-ai-tool", {iso.LABEL_PROJECT: "tools"})
    ]
    assert scenario.run().result is iso.Status.PASS


# ----------------------------------------------------------------------------- ISO-02
def test_iso02_wrong_working_directory_fails_before_any_command(
    scenario: Scenario, tmp_path: Path
) -> None:
    """ISO-02 / SAFE-001: called from another directory -> FAIL, no command executed."""
    other = tmp_path / "other-project"
    other.mkdir()
    report = scenario.run(cwd=other)
    assert report.result is iso.Status.FAIL
    assert statuses(report)["PRE-01"] == "FAIL"
    assert scenario.docker.calls == []


def test_iso02_not_the_gitpulse_repository(scenario: Scenario) -> None:
    """ISO-02: wrong project name or git root mismatch -> FAIL."""
    pyproject = scenario.root / "pyproject.toml"
    pyproject.write_text(
        pyproject.read_text(encoding="utf-8").replace('name = "gitpulse-ai"', 'name = "other"'),
        encoding="utf-8",
    )
    assert "PRE-01" in failed(scenario.run())

    pyproject.write_bytes((REPO_ROOT / "pyproject.toml").read_bytes())
    scenario.docker.git_toplevel = str(scenario.root.parent)
    assert "PRE-01" in failed(scenario.run())

    scenario.docker.git_toplevel = ""
    assert "PRE-01" in failed(scenario.run())


def test_iso02_missing_required_file_fails(scenario: Scenario) -> None:
    (scenario.root / "Dockerfile").unlink()
    assert "PRE-01" in failed(scenario.run())


def _symlink_or_skip(link: Path, target: Path) -> None:
    try:
        os.symlink(target, link)
    except (OSError, NotImplementedError):
        pytest.skip("symbolic links are not permitted for this user on this OS")


def test_iso02_symlinked_compose_file_fails(scenario: Scenario, tmp_path: Path) -> None:
    foreign = tmp_path / "foreign-compose.yaml"
    foreign.write_text("services: {}\n", encoding="utf-8")
    (scenario.root / "compose.yaml").unlink()
    _symlink_or_skip(scenario.root / "compose.yaml", foreign)
    assert "PRE-01" in failed(scenario.run())


@pytest.mark.parametrize(("rel", "code"), [("compose.yaml", "PRE-01"), (".env", "PRE-14")])
def test_symlink_detection_without_os_symlink_support(
    scenario: Scenario, monkeypatch: pytest.MonkeyPatch, rel: str, code: str
) -> None:
    """Same rule as the two symlink tests, runnable where symlinks need admin rights."""
    target = scenario.root / rel
    original = Path.is_symlink

    def fake_is_symlink(self: Path) -> bool:
        return self == target or original(self)

    monkeypatch.setattr(Path, "is_symlink", fake_is_symlink)
    assert code in failed(scenario.run())


def test_env_file_symlink_is_refused(scenario: Scenario, tmp_path: Path) -> None:
    """A .env symlink could point at another project's secrets -> FAIL (PRE-14)."""
    foreign_env = tmp_path / "other-project.env"
    foreign_env.write_text("SOMETHING=1\n", encoding="utf-8")
    (scenario.root / ".env").unlink()
    _symlink_or_skip(scenario.root / ".env", foreign_env)
    assert "PRE-14" in failed(scenario.run())


# ----------------------------------------------------------------------------- ISO-03/04
def test_iso03_unexpected_compose_project_name_fails(scenario: Scenario) -> None:
    """ISO-03 / SAFE-002: COMPOSE_PROJECT_NAME other than gitpulse-ai -> FAIL."""
    scenario.environ["COMPOSE_PROJECT_NAME"] = "shop"
    report = scenario.run()
    assert "PRE-02" in failed(report)
    assert "shop" not in iso.render_text(report)  # values are never echoed

    scenario.environ["COMPOSE_PROJECT_NAME"] = "gitpulse-ai"
    assert scenario.run().result is iso.Status.PASS


def test_iso03_compose_project_name_in_env_file_fails(scenario: Scenario) -> None:
    with (scenario.root / ".env").open("a", encoding="utf-8") as fh:
        fh.write("COMPOSE_PROJECT_NAME=shop\n")
    assert "PRE-02" in failed(scenario.run())


def test_iso03_wrong_project_name_in_config_fails(scenario: Scenario) -> None:
    scenario.config["name"] = "shop"
    assert "PRE-02" in failed(scenario.run())


@pytest.mark.parametrize("variable", ["COMPOSE_FILE", "COMPOSE_PROFILES", "COMPOSE_ENV_FILES"])
def test_iso04_external_compose_file_variables_fail(scenario: Scenario, variable: str) -> None:
    """ISO-04: inherited Compose file/profile/env-file overrides -> FAIL."""
    scenario.environ[variable] = "../other/compose.yaml"
    assert "PRE-04" in failed(scenario.run())


@pytest.mark.parametrize("name", ["compose.override.yaml", "docker-compose.yml"])
def test_iso04_implicit_override_file_fails(scenario: Scenario, name: str) -> None:
    (scenario.root / name).write_text("services: {}\n", encoding="utf-8")
    assert "PRE-04" in failed(scenario.run())


def test_iso04_include_or_extends_in_compose_file_fails(scenario: Scenario) -> None:
    compose = scenario.root / "compose.yaml"
    compose.write_text(
        compose.read_text(encoding="utf-8") + "\ninclude:\n  - ../other/compose.yaml\n",
        encoding="utf-8",
    )
    assert "PRE-04" in failed(scenario.run())


# ----------------------------------------------------------------------------- ISO-05
@pytest.mark.parametrize("variable", ["DOCKER_HOST", "DOCKER_CONTEXT", "DOCKER_CONFIG"])
def test_iso05_docker_redirect_variables_fail_without_contacting_docker(
    scenario: Scenario, variable: str
) -> None:
    """ISO-05: DOCKER_HOST/CONTEXT/CONFIG -> FAIL and no Docker command is run."""
    scenario.environ[variable] = "tcp://remote.example:2376"
    report = scenario.run()
    assert "PRE-03" in failed(report)
    assert all(call[0] == "git" for call in scenario.docker.calls)
    assert "remote.example" not in iso.render_text(report)


def test_iso05_untrusted_context_is_blocked(scenario: Scenario) -> None:
    """ISO-05: a non-Docker-Desktop context is not trusted -> BLOCKED (exit 2)."""
    scenario.docker.context = "remote-ssh"
    report = scenario.run()
    assert statuses(report)["PRE-03"] == "BLOCKED"
    assert report.exit_code == 2


def test_iso05_remote_endpoint_is_blocked(scenario: Scenario) -> None:
    scenario.docker.context = "default"
    scenario.docker.endpoint = "tcp://10.0.0.5:2376"
    assert statuses(scenario.run())["PRE-03"] == "BLOCKED"


def test_iso05_non_docker_desktop_daemon_is_blocked(scenario: Scenario) -> None:
    scenario.docker.daemon_os = "Ubuntu 24.04 LTS"
    assert statuses(scenario.run())["PRE-03"] == "BLOCKED"


@pytest.mark.parametrize(
    ("context", "endpoint"),
    [
        ("desktop-linux", "npipe:////./pipe/dockerDesktopLinuxEngine"),
        ("default", "npipe:////./pipe/docker_engine"),
        ("desktop-linux", "unix:///Users/dev/.docker/run/docker.sock"),
        ("default", "unix:///var/run/docker.sock"),
    ],
)
def test_iso05_local_docker_desktop_endpoints_are_trusted(
    scenario: Scenario, context: str, endpoint: str
) -> None:
    scenario.docker.context = context
    scenario.docker.endpoint = endpoint
    assert scenario.run().result is iso.Status.PASS


# ----------------------------------------------------------------------------- ISO-06..08
def test_iso06_foreign_compose_project_with_same_name_fails(
    scenario: Scenario, tmp_path: Path
) -> None:
    """ISO-06 / SAFE-004: a 'gitpulse-ai' project from another directory -> FAIL."""
    scenario.docker.compose_projects = [
        {"Name": "gitpulse-ai", "Status": "running(1)",
         "ConfigFiles": str(tmp_path / "elsewhere" / "compose.yaml")}
    ]  # fmt: skip
    assert "PRE-06" in failed(scenario.run())


@pytest.mark.parametrize(
    "override",
    [
        {iso.LABEL_WORKDIR: "/srv/other-project"},
        {iso.LABEL_CONFIG_FILES: "/srv/other-project/compose.yaml"},
        {iso.GP_LABEL_INSTANCE: OTHER_INSTANCE},
        {iso.LABEL_SERVICE: "worker"},
    ],
)
def test_iso06_container_with_gitpulse_name_but_foreign_ownership_fails(
    scenario: Scenario, override: dict[str, str]
) -> None:
    """ISO-06: same project label but other directory/file/instance/service -> FAIL."""
    scenario.docker.containers = [owned_container(scenario.root, "db", "c-db", overrides=override)]
    report = scenario.run()
    assert "PRE-06" in failed(report)


def test_iso06_unlabelled_container_using_gitpulse_name_fails(scenario: Scenario) -> None:
    scenario.docker.containers = [FakeContainer("c-x", "gitpulse-ai-db-1", {})]
    assert "PRE-06" in failed(scenario.run())


@pytest.mark.parametrize(
    "labels",
    [
        {},
        {iso.LABEL_PROJECT: "shop", iso.LABEL_VOLUME: iso.VOLUME_KEY},
        {iso.LABEL_PROJECT: iso.PROJECT, iso.LABEL_VOLUME: iso.VOLUME_KEY},  # no instance label
        {iso.LABEL_PROJECT: iso.PROJECT, iso.LABEL_VOLUME: iso.VOLUME_KEY,
         **gp_labels(OTHER_INSTANCE)},
    ],
)  # fmt: skip
def test_iso07_volume_with_gitpulse_name_but_unproven_ownership_fails(
    scenario: Scenario, labels: dict[str, str]
) -> None:
    """ISO-07 / SAFE-005: existing gitpulse-ai_gitpulse_pgdata not provably ours -> FAIL."""
    scenario.docker.volumes = {iso.VOLUME_NAME: labels}
    assert "PRE-07" in failed(scenario.run())


def test_iso07_unexpected_volume_in_gitpulse_namespace_fails(scenario: Scenario) -> None:
    scenario.docker.volumes = {"gitpulse-ai_backup": {}}
    assert "PRE-07" in failed(scenario.run())


def test_iso07_volume_labelled_as_gitpulse_with_other_name_fails(scenario: Scenario) -> None:
    scenario.docker.volumes = {"pgdata": {iso.LABEL_PROJECT: iso.PROJECT}}
    assert "PRE-07" in failed(scenario.run())


def test_iso07_foreign_volume_with_unrelated_name_is_ignored(scenario: Scenario) -> None:
    scenario.docker.volumes = {"shop_pgdata": {iso.LABEL_PROJECT: "shop"}}
    assert scenario.run().result is iso.Status.PASS


@pytest.mark.parametrize(
    "labels",
    [
        {},
        {iso.LABEL_PROJECT: iso.PROJECT, iso.LABEL_NETWORK: "default", **gp_labels(OTHER_INSTANCE)},
    ],
)
def test_iso08_network_with_gitpulse_name_but_foreign_ownership_fails(
    scenario: Scenario, labels: dict[str, str]
) -> None:
    """ISO-08 / SAFE-011: same network name, foreign or unproven owner -> FAIL."""
    scenario.docker.networks = {iso.NETWORK_NAME: labels}
    assert "PRE-08" in failed(scenario.run())


# ----------------------------------------------------------------------------- ISO-09/10
def test_iso09_port_held_by_foreign_container_fails(scenario: Scenario) -> None:
    """ISO-09 / SAFE-006: 127.0.0.1:8001 used by another project -> FAIL, nothing stopped."""
    scenario.docker.containers = [
        FakeContainer("c-shop", "shop-web-1", {iso.LABEL_PROJECT: "shop"}, published=(8001,))
    ]
    scenario.port_free = False
    report = scenario.run()
    assert "PRE-09" in failed(report)
    assert "GITPULSE_HOST_PORT" in messages(report, "PRE-09")
    assert "shop" not in iso.render_text(report)


def test_iso09_port_held_by_other_process_fails(scenario: Scenario) -> None:
    scenario.port_free = False
    assert "PRE-09" in failed(scenario.run())


def test_iso09_alternative_port_is_checked(scenario: Scenario) -> None:
    """The explicitly chosen GITPULSE_HOST_PORT is the one that is checked."""
    scenario.config["services"]["backend"]["ports"][0]["published"] = "8011"
    report = scenario.run()
    assert report.result is iso.Status.PASS
    assert any("publish=8011" in call for call in scenario.docker.calls)


@pytest.mark.parametrize(
    ("host_ip", "published"),
    [("0.0.0.0", "8001"), ("", "8001"), ("127.0.0.1", "80"), ("127.0.0.1", "8001-8003")],  # noqa: S104
)
def test_iso09_backend_must_bind_localhost_on_a_single_unprivileged_port(
    scenario: Scenario, host_ip: str, published: str
) -> None:
    port = scenario.config["services"]["backend"]["ports"][0]
    port["host_ip"] = host_ip
    port["published"] = published
    assert "PRE-09" in failed(scenario.run())


def test_iso10_database_host_port_fails(scenario: Scenario) -> None:
    """ISO-10 / SAFE-007: any host port on db -> FAIL."""
    scenario.config["services"]["db"]["ports"] = [
        {"mode": "ingress", "host_ip": "127.0.0.1", "target": 5432, "published": "5433",
         "protocol": "tcp"}
    ]  # fmt: skip
    assert "PRE-10" in failed(scenario.run())


# ----------------------------------------------------------------------------- ISO-11..14
def test_iso11_external_volume_or_network_fails(scenario: Scenario) -> None:
    """ISO-11 / SAFE-010/011: external volume or network -> FAIL."""
    scenario.config["volumes"][iso.VOLUME_KEY]["external"] = True
    assert "PRE-11" in failed(scenario.run())
    del scenario.config["volumes"][iso.VOLUME_KEY]["external"]
    scenario.config["networks"]["default"]["external"] = True
    assert "PRE-11" in failed(scenario.run())


def test_iso11_global_volume_name_fails(scenario: Scenario) -> None:
    scenario.config["volumes"][iso.VOLUME_KEY]["name"] = "pgdata"
    assert "PRE-07" in failed(scenario.run())


@pytest.mark.parametrize(
    "line", ["    external: true", "    container_name: gitpulse", "    privileged: true"]
)
def test_iso11_forbidden_keys_in_raw_compose_file_fail(scenario: Scenario, line: str) -> None:
    compose = scenario.root / "compose.yaml"
    compose.write_text(
        compose.read_text(encoding="utf-8") + f"\nx-extra:\n{line}\n", encoding="utf-8"
    )
    assert "PRE-11" in failed(scenario.run())


def test_iso12_container_name_fails(scenario: Scenario) -> None:
    """ISO-12: fixed container_name -> FAIL."""
    scenario.config["services"]["db"]["container_name"] = "postgres"
    assert "PRE-11" in failed(scenario.run())


@pytest.mark.parametrize(
    ("service", "key", "value"),
    [
        ("backend", "privileged", True),
        ("backend", "network_mode", "host"),
        ("db", "pid", "host"),
        ("backend", "cap_add", ["SYS_ADMIN"]),
    ],
)
def test_iso13_privileged_or_host_namespaces_fail(
    scenario: Scenario, service: str, key: str, value: object
) -> None:
    """ISO-13 / SAFE-011: privileged, host network/pid, extra capabilities -> FAIL."""
    scenario.config["services"][service][key] = value
    assert "PRE-11" in failed(scenario.run())


@pytest.mark.parametrize("source", ["/var/run/docker.sock", "//./pipe/docker_engine"])
def test_iso13_docker_socket_mount_fails(scenario: Scenario, source: str) -> None:
    scenario.config["services"]["backend"]["volumes"] = [
        {"type": "bind", "source": source, "target": "/var/run/docker.sock"}
    ]
    assert "PRE-11" in failed(scenario.run())


def test_iso14_bind_mount_to_foreign_directory_fails(scenario: Scenario) -> None:
    """ISO-14 / SAFE-013: bind mount outside GitPulse -> FAIL."""
    scenario.config["services"]["db"]["volumes"] = [
        {"type": "bind", "source": "/srv/shop/pgdata", "target": iso.PGDATA_TARGET}
    ]
    assert "PRE-12" in failed(scenario.run())


def test_iso14_volume_driver_opts_host_path_fails(scenario: Scenario) -> None:
    scenario.config["volumes"][iso.VOLUME_KEY]["driver_opts"] = {
        "type": "none", "o": "bind", "device": "/srv/shop/pgdata"
    }  # fmt: skip
    assert "PRE-12" in failed(scenario.run())


def test_iso14_build_context_outside_repository_fails(scenario: Scenario, tmp_path: Path) -> None:
    scenario.config["services"]["backend"]["build"]["context"] = str(tmp_path / "other")
    assert "PRE-12" in failed(scenario.run())


@pytest.mark.parametrize("key", ["env_file", "secrets", "volumes_from"])
def test_iso14_external_file_links_fail(scenario: Scenario, key: str) -> None:
    scenario.config["services"]["backend"][key] = ["../other/.env"]
    assert "PRE-12" in failed(scenario.run())


# ----------------------------------------------------------------------------- ISO-15/16
def test_iso15_foreign_service_fails(scenario: Scenario) -> None:
    """ISO-15: a service other than backend/db -> FAIL."""
    scenario.config["services"]["redis"] = copy.deepcopy(scenario.config["services"]["db"])
    assert "PRE-05" in failed(scenario.run())


def test_iso15_missing_service_fails(scenario: Scenario) -> None:
    del scenario.config["services"]["db"]
    assert "PRE-05" in failed(scenario.run())


def test_iso15_unpinned_or_foreign_database_image_fails(scenario: Scenario) -> None:
    scenario.config["services"]["db"]["image"] = "postgres:16"
    assert "PRE-15" in failed(scenario.run())


def test_iso15_foreign_image_with_gitpulse_tag_is_not_overwritten(scenario: Scenario) -> None:
    """A local image already tagged gitpulse-ai-backend:local but not ours -> FAIL."""
    scenario.docker.images = {iso.BACKEND_IMAGE: {"maintainer": "someone-else"}}
    report = scenario.run()
    assert "PRE-16" in failed(report)


@pytest.mark.parametrize(
    ("key", "value"),
    [
        ("GITPULSE_DB_NAME", "shop_db"),
        ("GITPULSE_DB_HOST", "localhost"),
        ("GITPULSE_DB_HOST", "host.docker.internal"),
        ("GITPULSE_DB_USER", "postgres"),
        ("GITPULSE_DB_PORT", "5433"),
    ],
)
def test_iso16_wrong_database_identity_in_env_file_fails(
    scenario: Scenario, key: str, value: str
) -> None:
    """ISO-16 / SAFE-008: GITPULSE_DB_* pointing elsewhere -> FAIL."""
    with (scenario.root / ".env").open("a", encoding="utf-8") as fh:
        fh.write(f"{key}={value}\n")
    report = scenario.run()
    assert "PRE-13" in failed(report)
    assert value not in messages(report, "PRE-13")


def test_iso16_wrong_database_identity_in_config_fails(scenario: Scenario) -> None:
    scenario.config["services"]["backend"]["environment"]["GITPULSE_DB_HOST"] = "localhost"
    assert "PRE-13" in failed(scenario.run())
    scenario.config["services"]["backend"]["environment"]["GITPULSE_DB_HOST"] = "db"
    scenario.config["services"]["db"]["environment"]["POSTGRES_DB"] = "postgres"
    assert "PRE-13" in failed(scenario.run())


@pytest.mark.parametrize("variable", ["DATABASE_URL", "PGHOST", "PGPASSWORD"])
def test_iso16_global_database_variables_fail(scenario: Scenario, variable: str) -> None:
    """ISO-16 / SAFE-008: global DATABASE_URL / PG* in shell or .env -> FAIL."""
    scenario.environ[variable] = "postgresql://user:pw@other-host:5432/shop"
    report = scenario.run()
    assert "PRE-14" in failed(report)
    assert "other-host" not in iso.render_text(report)
    scenario.environ.clear()
    with (scenario.root / ".env").open("a", encoding="utf-8") as fh:
        fh.write(f"{variable}=x\n")
    assert "PRE-14" in failed(scenario.run())


def test_iso16_database_url_in_service_environment_fails(scenario: Scenario) -> None:
    scenario.config["services"]["backend"]["environment"]["DATABASE_URL"] = "postgresql://x"
    assert "PRE-14" in failed(scenario.run())


@pytest.mark.parametrize("password", ["", "REPLACE_WITH_UNIQUE_SECRET"])
def test_placeholder_database_password_fails(scenario: Scenario, password: str) -> None:
    scenario.config["services"]["backend"]["environment"]["GITPULSE_DB_PASSWORD"] = password
    assert "PRE-13" in failed(scenario.run())


# ----------------------------------------------------------------------------- ISO-17
def test_iso17_docker_cli_missing_is_blocked(scenario: Scenario) -> None:
    """ISO-17: Docker CLI not installed -> BLOCKED (exit 2), nothing installed."""
    scenario.docker.missing_tools = {"docker"}
    report = scenario.run()
    assert statuses(report)["PRE-03"] == "BLOCKED"
    assert report.result is iso.Status.BLOCKED
    assert report.exit_code == 2


def test_iso17_daemon_unreachable_is_blocked_but_static_rules_still_checked(
    scenario: Scenario,
) -> None:
    """ISO-17: daemon down -> BLOCKED; compose structure is still validated client-side."""
    scenario.docker.daemon_os = None
    report = scenario.run()
    result = statuses(report)
    assert result["PRE-03"] == "BLOCKED"
    assert report.exit_code == 2
    assert result["PRE-10"] == "PASS"
    # Live parts that could not run are never reported as PASS.
    for code in ("PRE-06", "PRE-07", "PRE-08", "PRE-09", "PRE-16"):
        assert result[code] == "NOT_RUN", code
        assert "canlı" in messages(report, code)
    assert not any(call[:2] == ("docker", "ps") for call in scenario.docker.calls)


def test_iso17_daemon_down_with_structural_violation_is_fail(scenario: Scenario) -> None:
    scenario.docker.daemon_os = None
    scenario.config["services"]["db"]["ports"] = [{"host_ip": "127.0.0.1", "published": "5432"}]
    assert scenario.run().result is iso.Status.FAIL


def test_git_missing_is_blocked(scenario: Scenario) -> None:
    scenario.docker.missing_tools = {"git"}
    report = scenario.run()
    assert statuses(report)["PRE-01"] == "BLOCKED"
    assert report.exit_code == 2


# ----------------------------------------------------------------------------- ISO-18
def test_iso18_resolved_secrets_are_never_printed(scenario: Scenario) -> None:
    """ISO-18 / SAFE-015: compose config contains secrets; reports never do."""
    env = scenario.config["services"]["backend"]["environment"]
    env["GITHUB_TOKEN"] = FAKE_GITHUB_TOKEN
    env["GROQ_API_KEY"] = FAKE_GROQ_KEY
    scenario.config["services"]["db"]["ports"] = [{"host_ip": "0.0.0.0", "published": "5432"}]  # noqa: S104
    report = scenario.run()
    assert report.result is iso.Status.FAIL
    assert_outputs_secret_free(report)
    for secret in ALL_FAKE_SECRETS:
        assert all(secret not in " ".join(call) for call in scenario.docker.calls)


def test_iso18_compose_config_error_output_is_not_printed(scenario: Scenario) -> None:
    scenario.docker.config_returncode = 1
    scenario.docker.config_stderr = (
        f"failed to read .env: line 3: unexpected character in '{FAKE_DB_PASSWORD}'\n"
        "required variable GITHUB_API_VERSION is missing a value: required"
    )
    report = scenario.run()
    assert "PRE-15" in failed(report)
    assert "GITHUB_API_VERSION" in messages(report, "PRE-15")
    assert_outputs_secret_free(report)


def test_missing_env_file_hint(scenario: Scenario) -> None:
    (scenario.root / ".env").unlink()
    scenario.docker.config_returncode = 1
    scenario.docker.config_stderr = "required variable GITPULSE_INSTANCE_ID is missing a value"
    report = scenario.run()
    assert ".env.example" in messages(report, "PRE-15")


@pytest.mark.parametrize("value", ["REPLACE_WITH_RANDOM_32_HEX", "ABCDEF", INSTANCE.upper()])
def test_instance_id_must_be_random_lowercase_hex(scenario: Scenario, value: str) -> None:
    for section in ("services",):
        for svc in scenario.config[section].values():
            svc["labels"][iso.GP_LABEL_INSTANCE] = value
    scenario.config["services"]["backend"]["build"]["labels"][iso.GP_LABEL_INSTANCE] = value
    scenario.config["volumes"][iso.VOLUME_KEY]["labels"][iso.GP_LABEL_INSTANCE] = value
    scenario.config["networks"]["default"]["labels"][iso.GP_LABEL_INSTANCE] = value
    assert "PRE-06" in failed(scenario.run())


def test_inconsistent_instance_labels_fail(scenario: Scenario) -> None:
    scenario.config["volumes"][iso.VOLUME_KEY]["labels"][iso.GP_LABEL_INSTANCE] = OTHER_INSTANCE
    assert "PRE-06" in failed(scenario.run())


@pytest.mark.parametrize("value", ["SET_VERIFIED_VERSION", "", "latest", "2025-01-01"])
def test_github_api_version_must_be_a_supported_version(scenario: Scenario, value: str) -> None:
    scenario.config["services"]["backend"]["environment"]["GITHUB_API_VERSION"] = value
    assert "PRE-15" in failed(scenario.run())


def test_older_supported_github_api_version_passes(scenario: Scenario) -> None:
    scenario.config["services"]["backend"]["environment"]["GITHUB_API_VERSION"] = "2022-11-28"
    assert "PRE-15" not in failed(scenario.run())


@pytest.mark.parametrize("content", ["!.env\n*\n", "app/\n", "*\n!app/\n!.env\n"])
def test_dockerignore_must_keep_env_out_of_the_image(scenario: Scenario, content: str) -> None:
    (scenario.root / ".dockerignore").write_text(content, encoding="utf-8")
    assert "PRE-15" in failed(scenario.run())


# ----------------------------------------------------------------------------- ISO-19
MUTATING_COMMANDS = [
    ("docker", "compose", "-p", "gitpulse-ai", "-f", "compose.yaml", "--project-directory", ".",
     "up", "-d"),
    ("docker", "compose", "-p", "gitpulse-ai", "-f", "compose.yaml", "--project-directory", ".",
     "down", "-v"),
    ("docker", "volume", "rm", "gitpulse-ai_gitpulse_pgdata"),
    ("docker", "volume", "prune", "-f"),
    ("docker", "network", "rm", "gitpulse-ai_default"),
    ("docker", "system", "prune", "-a"),
    ("docker", "stop", "abc"),
    ("docker", "rm", "-f", "abc"),
    ("docker", "exec", "abc", "psql"),
    ("docker", "context", "use", "remote"),
    ("docker", "ps", "rm"),
    ("docker", "ps", "-a", "--filter", "x", "&&", "docker", "rm"),
    ("docker", "container", "inspect", "abc"),
    ("docker", "container", "inspect", "--format", "{{json .Config.Env}}", "abc"),
    ("docker", "container", "inspect", "--format", iso.FMT_CONTAINER, "--size", "abc"),
    ("docker", "volume", "inspect", "gitpulse-ai_gitpulse_pgdata"),
    ("docker", "context", "inspect", "default"),
    ("docker", "context", "show", "--format", "x"),
    ("docker", "compose", "ls"),
    ("docker", "pull", "postgres:16"),
    ("docker", "build", "."),
    ("git", "push"),
    ("git", "rev-parse", "HEAD"),
    (),
]  # fmt: skip


@pytest.mark.parametrize("argv", MUTATING_COMMANDS)
def test_iso19_guard_refuses_anything_but_read_only_commands(argv: tuple[str, ...]) -> None:
    """ISO-19 / SAFE-003/013/014: the guard refuses every non-allowlisted command."""
    with pytest.raises(iso.UnsafeCommandError):
        iso.ensure_read_only(argv)


def test_iso19_full_run_only_issues_read_only_commands(scenario: Scenario) -> None:
    """ISO-19: every command of a full run passes the guard; no mutating verb is used."""
    with_owned_resources(scenario)
    scenario.docker.volumes["shop_pgdata"] = {iso.LABEL_PROJECT: "shop"}
    iso.run_preflight(scenario.context())
    assert scenario.docker.calls
    mutating = {"up", "down", "rm", "stop", "start", "restart", "exec", "prune", "kill",
                "create", "run", "build", "pull", "use"}  # fmt: skip
    for call in scenario.docker.calls:
        iso.ensure_read_only(call)
        assert not mutating & set(call[1:3]), call


def test_iso19_guard_runs_before_the_runner(scenario: Scenario) -> None:
    """The runner never even sees a refused command."""
    ctx = scenario.context()
    with pytest.raises(iso.UnsafeCommandError):
        ctx.run(("docker", "volume", "rm", iso.VOLUME_NAME))
    assert scenario.docker.calls == []


# ----------------------------------------------------------------------------- ISO-20
@pytest.mark.parametrize(
    ("service", "limits"),
    [
        ("backend", {}),
        ("backend", {"cpus": 4, "memory": "536870912"}),
        ("backend", {"cpus": 1, "memory": "2147483648"}),
        ("db", {"cpus": 1}),
        ("db", {"cpus": 0, "memory": "1073741824"}),
    ],
)
def test_iso20_resource_limits_are_enforced(
    scenario: Scenario, service: str, limits: dict[str, object]
) -> None:
    """ISO-20 / SAFE-016: missing or excessive CPU/memory limits -> FAIL."""
    scenario.config["services"][service]["deploy"]["resources"]["limits"] = limits
    assert "PRE-16" in failed(scenario.run())


@pytest.mark.parametrize(
    "logging_cfg",
    [
        {},
        {"driver": "json-file"},
        {"driver": "json-file", "options": {"max-size": "1g", "max-file": "3"}},
        {"driver": "json-file", "options": {"max-size": "10m", "max-file": "50"}},
    ],
)
def test_iso20_log_rotation_is_enforced(scenario: Scenario, logging_cfg: dict[str, object]) -> None:
    scenario.config["services"]["db"]["logging"] = logging_cfg
    assert "PRE-16" in failed(scenario.run())


# ----------------------------------------------------------------------------- contracts
def test_fixed_identities_match_application_settings() -> None:
    """The stdlib-only preflight duplicates constants; they must equal the app's."""
    assert iso.DB_HOST == app_config.EXPECTED_DB_HOST
    assert iso.DB_PORT == app_config.EXPECTED_DB_PORT
    assert iso.DB_NAME == app_config.EXPECTED_DB_NAME
    assert iso.DB_USER == app_config.EXPECTED_DB_USER
    assert app_config.PLACEHOLDER_SECRETS == iso.PLACEHOLDER_SECRETS


def test_compose_passes_every_setting_with_the_same_default() -> None:
    """Every Settings field reaches the backend; Compose defaults equal Settings defaults."""
    compose = (REPO_ROOT / "compose.yaml").read_text(encoding="utf-8")
    fixture = json.loads(FIXTURE.read_text(encoding="utf-8"))
    backend_env = fixture["services"]["backend"]["environment"]
    assert set(backend_env) == set(app_config.Settings.model_fields)
    defaults = dict(re.findall(r"\$\{([A-Z0-9_]+):-([^}]*)\}", compose))
    defaults.pop("GITPULSE_HOST_PORT")
    for name, compose_default in defaults.items():
        default = app_config.Settings.model_fields[name].default
        expected = "" if default is None else str(getattr(default, "value", default))
        assert compose_default == expected, name


def test_compose_and_dockerfile_pin_images_by_digest() -> None:
    compose = (REPO_ROOT / "compose.yaml").read_text(encoding="utf-8")
    dockerfile = (REPO_ROOT / "Dockerfile").read_text(encoding="utf-8")
    assert f"image: {iso.DB_IMAGE}" in compose
    assert re.search(r"^FROM python:3\.12\.\d+-slim-\w+@sha256:[0-9a-f]{64}$", dockerfile, re.M)
    assert re.search(r"^USER 10001:10001$", dockerfile, re.M)
    assert "--require-hashes" in dockerfile
    # No migration at container start: no ENTRYPOINT, CMD only starts uvicorn, and no
    # build/start instruction runs Alembic (migration files are only copied).
    instructions = [
        line.strip()
        for line in dockerfile.splitlines()
        if line.strip() and not line.strip().startswith("#")
    ]
    assert not any(line.startswith("ENTRYPOINT") for line in instructions)
    cmd = [line for line in instructions if line.startswith("CMD")]
    assert cmd == [
        'CMD ["python", "-m", "uvicorn", "app.main:create_app", "--factory", '
        '"--host", "0.0.0.0", "--port", "8000"]'
    ]
    assert not any(
        "alembic" in line.lower() for line in instructions if line.startswith(("RUN", "CMD"))
    )


@pytest.mark.skipif(shutil.which("docker") is None, reason="Docker CLI not installed")
def test_fixture_matches_the_real_compose_file(tmp_path: Path) -> None:
    """The fixture is exactly what `docker compose config` renders from compose.yaml.

    Client-side only (no daemon). Uses a temporary env file with fake values and a
    sanitised environment, so the developer's real .env and shell are never used.
    """
    env_file = tmp_path / "fake.env"
    env_file.write_text(
        f"GITPULSE_DB_PASSWORD={FAKE_DB_PASSWORD}\nGITPULSE_INSTANCE_ID={INSTANCE}\n"
        "GITHUB_API_VERSION=2026-03-10\nLLM_MODEL=openai/gpt-oss-20b\n",
        encoding="utf-8",
    )
    keep = {
        "PATH", "SYSTEMROOT", "SYSTEMDRIVE", "USERPROFILE", "HOME", "APPDATA",
        "LOCALAPPDATA", "PROGRAMDATA", "PROGRAMFILES", "TEMP", "TMP", "USER", "USERNAME",
    }  # fmt: skip
    env = {k: v for k, v in os.environ.items() if k.upper() in keep}
    docker = shutil.which("docker")
    assert docker is not None
    completed = subprocess.run(  # noqa: S603
        [docker, *iso.COMPOSE_BASE[1:], "--env-file", str(env_file), "config", "--format", "json"],
        cwd=REPO_ROOT, env=env, capture_output=True, text=True, encoding="utf-8", check=False,
        timeout=60,
    )  # fmt: skip
    assert completed.returncode == 0, "docker compose config failed"
    rendered = json.loads(completed.stdout)
    assert iso._norm(rendered["services"]["backend"]["build"]["context"]) == iso._norm(REPO_ROOT)
    rendered["services"]["backend"]["build"]["context"] = "__GITPULSE_ROOT__"
    assert rendered == json.loads(FIXTURE.read_text(encoding="utf-8"))
    report = iso.Report()
    iso.analyse_compose_config(load_fixture_config(REPO_ROOT), REPO_ROOT, report)
    assert not report.findings


# ----------------------------------------------------------------------------- CLI / output
def test_main_exit_codes_and_json_output(
    scenario: Scenario, capsys: pytest.CaptureFixture[str]
) -> None:
    assert iso.main(["--json"], context=scenario.context()) == 0
    data = json.loads(capsys.readouterr().out)
    assert data["result"] == "PASS"
    assert [c["code"] for c in data["checks"]] == [f"PRE-{n:02d}" for n in range(1, 17)]

    scenario.config["services"]["db"]["ports"] = [{"host_ip": "127.0.0.1", "published": "5432"}]
    assert iso.main([], context=scenario.context()) == 1
    text = capsys.readouterr().out
    assert "SONUÇ: FAIL" in text
    assert "ETKİ: Hiçbir Docker/PostgreSQL kaynağı değiştirilmedi" in text

    del scenario.config["services"]["db"]["ports"]
    scenario.docker.daemon_os = None
    assert iso.main([], context=scenario.context()) == 2
    assert "SONUÇ: BLOCKED" in capsys.readouterr().out


def test_cli_refuses_to_run_outside_the_repository(tmp_path: Path) -> None:
    """ISO-02 end-to-end: the real script, started from another directory, exits 1."""
    completed = subprocess.run(  # noqa: S603
        [sys.executable, "-I", "-X", "utf8", str(REPO_ROOT / "scripts" / "check_isolation.py")],
        cwd=tmp_path, capture_output=True, text=True, encoding="utf-8", errors="replace",
        check=False, timeout=60,
    )  # fmt: skip
    assert completed.returncode == 1
    assert "PRE-01" in completed.stdout
    assert "SONUÇ: FAIL" in completed.stdout


def test_foreign_inventory_hashes_only_non_gitpulse_resources(
    scenario: Scenario, capsys: pytest.CaptureFixture[str]
) -> None:
    """ISO-19 support: before/after fingerprint of foreign resources; names never printed."""
    scenario.docker.containers = [
        FakeContainer("c-shop", "shop-db-1", {iso.LABEL_PROJECT: "shop"}, state="running")
    ]
    scenario.docker.volumes = {"shop_pgdata": {iso.LABEL_PROJECT: "shop"}}
    scenario.docker.images = {"shop-web:1.0": {}}

    def inventory() -> dict[str, Any]:
        assert iso.main(["--foreign-inventory"], context=scenario.context()) == 0
        out = capsys.readouterr().out
        assert "shop" not in out
        data: dict[str, Any] = json.loads(out)
        return data

    before = inventory()
    assert before["containers"]["count"] == 1
    with_owned_resources(scenario)
    scenario.docker.containers.append(
        FakeContainer("c-shop", "shop-db-1", {iso.LABEL_PROJECT: "shop"}, state="running")
    )
    scenario.docker.volumes["shop_pgdata"] = {iso.LABEL_PROJECT: "shop"}
    scenario.docker.images["shop-web:1.0"] = {}
    scenario.docker.images["postgres:<none>"] = {}
    assert inventory() == before  # GitPulse's own resources do not change the fingerprint

    scenario.docker.containers[-1].state = "exited"
    assert inventory()["containers"] != before["containers"]


def test_port_probe_detects_a_bound_localhost_port() -> None:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as listener:
        listener.bind(("127.0.0.1", 0))
        listener.listen(1)
        port = listener.getsockname()[1]
        assert iso.port_is_free(port) is False
    assert iso.port_is_free(port) is True


@pytest.mark.parametrize(
    ("value", "expected"),
    [("536870912", 536870912), ("512M", 512 * iso.MIB), ("10m", 10 * iso.MIB),
     ("1g", 1024 * iso.MIB), (1073741824, 1073741824), ("lots", None), (True, None)],
)  # fmt: skip
def test_parse_bytes(value: object, expected: int | None) -> None:
    assert iso.parse_bytes(value) == expected


def test_read_env_file_handles_quotes_comments_and_export(tmp_path: Path) -> None:
    env = tmp_path / ".env"
    env.write_text(
        "# comment\nexport A=1\nB='two words'\nC=\"x # y\"\nD=plain # note\nnot-a-pair\n",
        encoding="utf-8",
    )
    assert iso.read_env_file(env) == {"A": "1", "B": "two words", "C": "x # y", "D": "plain"}

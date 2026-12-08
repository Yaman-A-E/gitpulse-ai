"""Typed GitHub REST DTOs and tolerant normalisers (ARCHITECTURE.md §7.3, DEVELOPMENT_RULES §5).

GitHub responses are untrusted external data. Every normaliser either returns a fully
validated, immutable DTO or rejects the item with a short reason; it never guesses
missing required values. Optional fields that GitHub may send as ``null`` (author,
body, closed/merged time) stay ``None``. Each DTO carries a GitHub ``html_url`` that was
checked against the object's own repository and identifier, so no link from another
host, repository or object can slip through.

Only the Python standard library and the GitPulse domain rules are used here.
"""

from __future__ import annotations

import re
from collections.abc import Mapping
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Any, Literal
from urllib.parse import urlsplit

from app.domain.entities import MAX_ITEM_NUMBER, DomainError, require_sha
from app.domain.enums import ItemState

GITHUB_API_ORIGIN = "https://api.github.com"
GITHUB_API_HOST = "api.github.com"
GITHUB_WEB_HOST = "github.com"

MAX_GITHUB_ID = 9_223_372_036_854_775_807  # PostgreSQL BIGINT
MAX_PATCH_CHARS = 20_000

# Owner: a GitHub user or organisation login (letters, digits, hyphen; max 39).
_OWNER_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9-]{0,38}$")
# Repository name: letters, digits, ".", "_" and "-" (max 100); "." and ".." are not names.
_REPO_RE = re.compile(r"^[A-Za-z0-9._-]{1,100}$")


class InvalidRepositoryReference(ValueError):
    """The owner/name pair is not a safe GitHub repository identifier."""


class GitHubItemRejected(ValueError):
    """A GitHub object failed validation; ``reason`` is a short, secret-free code."""

    def __init__(self, reason: str) -> None:
        super().__init__(reason)
        self.reason = reason


@dataclass(frozen=True, slots=True)
class RepoRef:
    """A syntactically safe ``owner/name`` pair. Only ever used as REST path segments.

    Parsing user-entered URLs into a ``RepoRef`` belongs to repository import (WP-06);
    this type guarantees that whatever reaches the client cannot change the host, add
    path segments, queries or fragments.
    """

    owner: str
    name: str

    def __post_init__(self) -> None:
        if not isinstance(self.owner, str) or not _OWNER_RE.fullmatch(self.owner):
            raise InvalidRepositoryReference("owner")
        if (
            not isinstance(self.name, str)
            or not _REPO_RE.fullmatch(self.name)
            or self.name in {".", ".."}
        ):
            raise InvalidRepositoryReference("name")

    @property
    def full_name(self) -> str:
        return f"{self.owner}/{self.name}"

    @property
    def api_path(self) -> str:
        return f"/repos/{self.owner}/{self.name}"


# ---------------------------------------------------------------- DTOs


@dataclass(frozen=True, slots=True)
class GitHubRepository:
    github_id: int
    owner: str
    name: str
    full_name: str
    default_branch: str
    html_url: str
    is_private: bool

    @property
    def ref(self) -> RepoRef:
        return RepoRef(self.owner, self.name)

    @property
    def api_path(self) -> str:
        return f"/repos/{self.owner}/{self.name}"


@dataclass(frozen=True, slots=True)
class GitHubCommitStats:
    additions: int
    deletions: int
    total: int


@dataclass(frozen=True, slots=True)
class GitHubCommitFile:
    filename: str
    status: str
    additions: int
    deletions: int
    changes: int
    patch: str | None
    patch_truncated: bool


@dataclass(frozen=True, slots=True)
class GitHubCommit:
    sha: str
    message: str
    committed_at: datetime
    html_url: str
    author_login: str | None = None
    authored_at: datetime | None = None
    # Present only on the single-commit endpoint; unknown stays None, never 0.
    stats: GitHubCommitStats | None = None
    files: tuple[GitHubCommitFile, ...] | None = None


@dataclass(frozen=True, slots=True)
class GitHubPullRequest:
    github_id: int
    number: int
    title: str
    state: ItemState
    draft: bool
    created_at: datetime
    updated_at: datetime
    html_url: str
    body: str | None = None
    closed_at: datetime | None = None
    merged_at: datetime | None = None

    @property
    def is_merged(self) -> bool:
        return self.merged_at is not None


@dataclass(frozen=True, slots=True)
class GitHubIssue:
    github_id: int
    number: int
    title: str
    state: ItemState
    created_at: datetime
    updated_at: datetime
    html_url: str
    body: str | None = None
    closed_at: datetime | None = None


@dataclass(frozen=True, slots=True)
class GitHubTimelineEvent:
    """One event of an issue timeline, reduced to what GitPulse uses.

    Only ``connected``/``disconnected`` carry a linked pull request: GitHub's own record
    that the issue and the pull request are linked (closing keyword or a manual link in
    the "Development" section). Every other event keeps only its name.
    """

    event: str
    pr_number: int | None = None
    pr_repository_id: int | None = None
    created_at: datetime | None = None

    @property
    def links_pull_request(self) -> bool:
        return self.pr_number is not None


# ---------------------------------------------------------------- field helpers


def _obj(value: Any, reason: str) -> Mapping[str, Any]:
    if not isinstance(value, Mapping):
        raise GitHubItemRejected(reason)
    return value


def _req_str(data: Mapping[str, Any], key: str, *, allow_empty: bool = False) -> str:
    value = data.get(key)
    if not isinstance(value, str) or (not allow_empty and not value.strip()):
        raise GitHubItemRejected(f"missing_{key}")
    return value


def _opt_str(data: Mapping[str, Any], key: str) -> str | None:
    value = data.get(key)
    if value is None:
        return None
    if not isinstance(value, str):
        raise GitHubItemRejected(f"invalid_{key}")
    return value


def _req_int(data: Mapping[str, Any], key: str, upper: int) -> int:
    value = data.get(key)
    if isinstance(value, bool) or not isinstance(value, int) or not 0 < value <= upper:
        raise GitHubItemRejected(f"invalid_{key}")
    return value


def _opt_count(data: Mapping[str, Any], key: str) -> int:
    value = data.get(key, 0)
    if value is None:
        return 0
    if isinstance(value, bool) or not isinstance(value, int) or value < 0:
        raise GitHubItemRejected(f"invalid_{key}")
    return value


def parse_github_datetime(value: Any) -> datetime | None:
    """Parse a GitHub ISO-8601 timestamp into an aware UTC datetime (``None`` stays None)."""
    if value is None:
        return None
    if not isinstance(value, str):
        raise GitHubItemRejected("invalid_timestamp")
    try:
        parsed = datetime.fromisoformat(value)
    except ValueError:
        raise GitHubItemRejected("invalid_timestamp") from None
    if parsed.tzinfo is None or parsed.utcoffset() is None:
        raise GitHubItemRejected("naive_timestamp")
    return parsed.astimezone(UTC)


def _req_dt(data: Mapping[str, Any], key: str) -> datetime:
    value = parse_github_datetime(data.get(key))
    if value is None:
        raise GitHubItemRejected(f"missing_{key}")
    return value


def _state(data: Mapping[str, Any]) -> ItemState:
    value = data.get("state")
    if not isinstance(value, str):
        raise GitHubItemRejected("invalid_state")
    try:
        return ItemState(value)
    except ValueError:
        raise GitHubItemRejected("invalid_state") from None


def _not_before(later: datetime | None, earlier: datetime, reason: str) -> None:
    if later is not None and later < earlier:
        raise GitHubItemRejected(reason)


# ---------------------------------------------------------------- html_url checks

HtmlKind = Literal["repository", "commit", "pull_request", "issue"]
_HTML_SUFFIX: dict[HtmlKind, str] = {
    "repository": "",
    "commit": "/commit/{id}",
    "pull_request": "/pull/{id}",
    "issue": "/issues/{id}",
}


def verified_html_url(raw: Any, full_name: str, kind: HtmlKind, identifier: str = "") -> str:
    """Return ``raw`` only if it is exactly the GitHub web URL of this very object.

    ``https://github.com/{owner}/{repo}`` (owner/repo compared case-insensitively, as on
    GitHub) followed by the object's own path. Any other scheme, host, port, credentials,
    query, fragment, repository or identifier is rejected.
    """
    if not isinstance(raw, str):
        raise GitHubItemRejected("missing_html_url")
    parts = urlsplit(raw)
    if (
        parts.scheme != "https"
        or parts.netloc != GITHUB_WEB_HOST
        or parts.query
        or parts.fragment
        or "%" in parts.path
        or "\\" in raw
    ):
        raise GitHubItemRejected("untrusted_html_url")
    expected_repo = f"/{full_name}"
    suffix = _HTML_SUFFIX[kind].format(id=identifier)
    path = parts.path
    if suffix:
        if not path.endswith(suffix):
            raise GitHubItemRejected("untrusted_html_url")
        repo_part = path[: -len(suffix)]
    else:
        repo_part = path
    if repo_part.lower() != expected_repo.lower():
        raise GitHubItemRejected("untrusted_html_url")
    return raw


# ---------------------------------------------------------------- normalisers


def normalize_repository(payload: Any) -> GitHubRepository:
    data = _obj(payload, "invalid_repository")
    owner = _req_str(_obj(data.get("owner"), "missing_owner"), "login")
    name = _req_str(data, "name")
    full_name = _req_str(data, "full_name")
    try:
        RepoRef(owner, name)
    except InvalidRepositoryReference:
        raise GitHubItemRejected("invalid_repository_name") from None
    if full_name != f"{owner}/{name}":
        raise GitHubItemRejected("inconsistent_full_name")
    private = data.get("private")
    if not isinstance(private, bool):
        raise GitHubItemRejected("missing_private")
    default_branch = _req_str(data, "default_branch")
    if len(default_branch) > 255:
        raise GitHubItemRejected("invalid_default_branch")
    return GitHubRepository(
        github_id=_req_int(data, "id", MAX_GITHUB_ID),
        owner=owner,
        name=name,
        full_name=full_name,
        default_branch=default_branch,
        html_url=verified_html_url(data.get("html_url"), full_name, "repository"),
        is_private=private,
    )


def _sha(data: Mapping[str, Any]) -> str:
    sha = _req_str(data, "sha")
    try:
        require_sha(sha)
    except DomainError:
        raise GitHubItemRejected("invalid_sha") from None
    return sha


def _commit_files(value: Any) -> tuple[GitHubCommitFile, ...] | None:
    if value is None:
        return None
    if not isinstance(value, list):
        raise GitHubItemRejected("invalid_files")
    files: list[GitHubCommitFile] = []
    for entry in value:
        item = _obj(entry, "invalid_files")
        patch = _opt_str(item, "patch")
        truncated = patch is not None and len(patch) > MAX_PATCH_CHARS
        files.append(
            GitHubCommitFile(
                filename=_req_str(item, "filename"),
                status=_req_str(item, "status"),
                additions=_opt_count(item, "additions"),
                deletions=_opt_count(item, "deletions"),
                changes=_opt_count(item, "changes"),
                patch=patch[:MAX_PATCH_CHARS] if patch is not None else None,
                patch_truncated=truncated,
            )
        )
    return tuple(files)


def normalize_commit(payload: Any, full_name: str) -> GitHubCommit:
    """A commit from the list, pull-request-commits or single-commit endpoint."""
    data = _obj(payload, "invalid_commit")
    sha = _sha(data)
    detail = _obj(data.get("commit"), "missing_commit")
    author_meta = detail.get("author")
    committer_meta = detail.get("committer")
    authored_at = (
        parse_github_datetime(author_meta.get("date")) if isinstance(author_meta, Mapping) else None
    )
    committed_at = (
        parse_github_datetime(committer_meta.get("date"))
        if isinstance(committer_meta, Mapping)
        else None
    )
    if committed_at is None:
        raise GitHubItemRejected("missing_committed_at")
    author = data.get("author")
    login = author.get("login") if isinstance(author, Mapping) else None
    stats_raw = data.get("stats")
    stats = None
    if isinstance(stats_raw, Mapping):
        stats = GitHubCommitStats(
            additions=_opt_count(stats_raw, "additions"),
            deletions=_opt_count(stats_raw, "deletions"),
            total=_opt_count(stats_raw, "total"),
        )
    return GitHubCommit(
        sha=sha,
        message=_req_str(detail, "message", allow_empty=True),
        committed_at=committed_at,
        html_url=verified_html_url(data.get("html_url"), full_name, "commit", sha),
        author_login=login if isinstance(login, str) and login else None,
        authored_at=authored_at,
        stats=stats,
        files=_commit_files(data.get("files")),
    )


def normalize_pull_request(payload: Any, full_name: str) -> GitHubPullRequest:
    data = _obj(payload, "invalid_pull_request")
    number = _req_int(data, "number", MAX_ITEM_NUMBER)
    state = _state(data)
    created_at = _req_dt(data, "created_at")
    closed_at = parse_github_datetime(data.get("closed_at"))
    merged_at = parse_github_datetime(data.get("merged_at"))
    draft = data.get("draft", False)
    if draft is None:
        draft = False
    if not isinstance(draft, bool):
        raise GitHubItemRejected("invalid_draft")
    if merged_at is not None and state is not ItemState.CLOSED:
        raise GitHubItemRejected("merged_but_open")
    _not_before(closed_at, created_at, "closed_before_created")
    _not_before(merged_at, created_at, "merged_before_created")
    return GitHubPullRequest(
        github_id=_req_int(data, "id", MAX_GITHUB_ID),
        number=number,
        title=_req_str(data, "title", allow_empty=True),
        state=state,
        draft=draft,
        created_at=created_at,
        updated_at=_req_dt(data, "updated_at"),
        html_url=verified_html_url(data.get("html_url"), full_name, "pull_request", str(number)),
        body=_opt_str(data, "body"),
        closed_at=closed_at,
        merged_at=merged_at,
    )


def is_pull_request_issue(payload: Any) -> bool:
    """``GET /issues`` also returns pull requests; those carry a ``pull_request`` key."""
    return isinstance(payload, Mapping) and payload.get("pull_request") is not None


def normalize_issue(payload: Any, full_name: str) -> GitHubIssue:
    data = _obj(payload, "invalid_issue")
    if is_pull_request_issue(data):
        raise GitHubItemRejected("pull_request_in_issues")
    number = _req_int(data, "number", MAX_ITEM_NUMBER)
    created_at = _req_dt(data, "created_at")
    closed_at = parse_github_datetime(data.get("closed_at"))
    _not_before(closed_at, created_at, "closed_before_created")
    return GitHubIssue(
        github_id=_req_int(data, "id", MAX_GITHUB_ID),
        number=number,
        title=_req_str(data, "title", allow_empty=True),
        state=_state(data),
        created_at=created_at,
        updated_at=_req_dt(data, "updated_at"),
        html_url=verified_html_url(data.get("html_url"), full_name, "issue", str(number)),
        body=_opt_str(data, "body"),
        closed_at=closed_at,
    )


TIMELINE_LINK_EVENTS = frozenset({"connected", "disconnected"})


def normalize_timeline_event(payload: Any) -> GitHubTimelineEvent:
    """Reduce an issue timeline event; a malformed link event is rejected.

    A link event counts only when its subject is a pull request with a number and the
    GitHub id of the repository it belongs to (compared with the synced repository later).
    """
    data = _obj(payload, "invalid_timeline_event")
    event = data.get("event")
    if not isinstance(event, str) or not event:
        raise GitHubItemRejected("missing_event")
    if event not in TIMELINE_LINK_EVENTS:
        return GitHubTimelineEvent(event=event)
    subject = data.get("subject")
    if not isinstance(subject, Mapping) or subject.get("type") != "pull_request":
        return GitHubTimelineEvent(event=event)  # linked to something else (e.g. a branch)
    repository = _obj(subject.get("repository"), "invalid_link_repository")
    return GitHubTimelineEvent(
        event=event,
        pr_number=_req_int(subject, "number", MAX_ITEM_NUMBER),
        pr_repository_id=_req_int(repository, "id", MAX_GITHUB_ID),
        created_at=parse_github_datetime(data.get("created_at")),
    )

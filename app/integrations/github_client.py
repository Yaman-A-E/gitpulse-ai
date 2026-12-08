"""Read-only GitHub REST client (ARCHITECTURE.md §7, DEVELOPMENT_RULES.md §5, WP-05).

Every GitHub read in GitPulse goes through :class:`GitHubClient`:

* One fixed origin, ``https://api.github.com``. Callers pass a validated
  :class:`~app.integrations.github_models.RepoRef` or a verified repository, never a URL,
  so user input cannot choose the host (SSRF guard). Every outgoing request is checked
  once more right before it is sent.
* Only ``GET``. Redirects are not followed automatically; a single GitHub API redirect
  for a renamed repository (``/repositories/{id}``) is followed after validation.
* ``Link`` pagination is followed only to the same endpoint on the same host, with the
  same query and a strictly increasing page number, inside a page and item budget.
* Rate limits, 5xx, timeouts and connection errors become typed errors; retries are
  bounded (at most three backoff retries, one short rate-limit wait, 90 s in total).
* Responses are size-limited, parsed as JSON and normalised into typed DTOs. Items that
  fail validation are skipped, counted and logged with a reason code (no content).
* The optional token is sent only to ``api.github.com`` and never appears in errors or
  logs. Without a token GitHub's lower anonymous limit applies.

Persistence and synchronisation policy live in later work packages; this module never
touches the database or the LLM.
"""

from __future__ import annotations

import asyncio
import json
import logging
import math
import re
import secrets
from collections import Counter
from collections.abc import AsyncIterator, Awaitable, Callable, Mapping
from dataclasses import dataclass, field
from datetime import UTC, datetime
from types import TracebackType
from typing import Any, Literal, Self
from urllib.parse import parse_qsl, urlsplit

import httpx2
from pydantic import SecretStr

from app import __version__
from app.core.config import GitHubApiVersion, Settings
from app.core.errors import AppError
from app.domain.entities import MAX_ITEM_NUMBER, DomainError, require_sha
from app.integrations.github_models import (
    GITHUB_API_HOST,
    GITHUB_API_ORIGIN,
    GitHubCommit,
    GitHubIssue,
    GitHubItemRejected,
    GitHubPullRequest,
    GitHubRepository,
    GitHubTimelineEvent,
    RepoRef,
    is_pull_request_issue,
    normalize_commit,
    normalize_issue,
    normalize_pull_request,
    normalize_repository,
    normalize_timeline_event,
)

logger = logging.getLogger("gitpulse.github")

USER_AGENT = f"GitPulse-AI/{__version__}"
ACCEPT = "application/vnd.github+json"
PER_PAGE = 100
DEFAULT_TIMEOUT = httpx2.Timeout(20.0, connect=5.0)
MAX_CONNECTIONS = 4
MAX_RESPONSE_BYTES = 8 * 1024 * 1024
MAX_PAGES_PER_LISTING = 50
MAX_PR_COMMITS = 250  # GitHub returns at most 250 commits for a pull request.
MAX_TIMELINE_EVENTS = 300  # timeline events read per issue (3 pages)

TRANSIENT_BACKOFF_SECONDS: tuple[float, ...] = (1.0, 2.0, 4.0)
MAX_JITTER_FRACTION = 0.25
MAX_RATE_LIMIT_WAIT_SECONDS = 60
SECONDARY_LIMIT_DEFAULT_WAIT_SECONDS = 60
MAX_TOTAL_WAIT_SECONDS = 90.0

_RETRYABLE_STATUS = frozenset({500, 502, 503, 504})
_REDIRECT_STATUS = frozenset({301, 302, 307, 308})
_LINK_RE = re.compile(r'<([^<>]*)>\s*;\s*rel="([^"]*)"')
_REPOSITORIES_PATH_RE = re.compile(r"^/repositories/([1-9][0-9]{0,18})(/.*)?$")
# Query keys a "next" link may add: page number and GitHub's opaque cursor.
_PAGING_KEYS = frozenset({"page", "after"})
_CURSOR_RE = re.compile(r"^[A-Za-z0-9+/=_-]{1,256}$")

ItemStateFilter = Literal["open", "closed", "all"]
SortField = Literal["created", "updated"]
SortDirection = Literal["asc", "desc"]


# ---------------------------------------------------------------- errors


class GitHubError(AppError):
    """Base class: maps to the uniform API error body; ``reason`` is a short code."""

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


class GitHubRepositoryUnavailable(GitHubError):
    """Missing, private, blocked or otherwise inaccessible repository/object (404)."""

    def __init__(self, reason: str) -> None:
        super().__init__(
            status_code=404,
            code="GITHUB_REPOSITORY_UNAVAILABLE",
            message="GitHub'da bu public repository veya kayıt bulunamadı ya da erişilemiyor.",
            reason=reason,
            retryable=False,
        )


class GitHubRateLimited(GitHubError):
    """GitHub primary or secondary rate limit; the caller may retry later (429)."""

    def __init__(
        self,
        reason: Literal["primary", "secondary"],
        *,
        retry_after_seconds: int | None = None,
        reset_at: datetime | None = None,
    ) -> None:
        super().__init__(
            status_code=429,
            code="GITHUB_RATE_LIMITED",
            message="GitHub hız limitine ulaşıldı; daha sonra yeniden deneyin.",
            reason=reason,
            retryable=True,
            details={
                "retry_after_seconds": retry_after_seconds,
                "reset_at": (
                    reset_at.isoformat().replace("+00:00", "Z") if reset_at is not None else None
                ),
            },
            headers=(
                {"Retry-After": str(retry_after_seconds)}
                if retry_after_seconds is not None
                else None
            ),
        )
        self.retry_after_seconds = retry_after_seconds
        self.reset_at = reset_at


class GitHubAuthFailed(GitHubError):
    """The server-side ``GITHUB_TOKEN`` was rejected (never falls back silently)."""

    def __init__(self) -> None:
        super().__init__(
            status_code=502,
            code="GITHUB_AUTH_FAILED",
            message=(
                "Sunucudaki GitHub token'ı GitHub tarafından kabul edilmedi. "
                "Yönetici GITHUB_TOKEN ayarını kontrol etmeli."
            ),
            reason="token_rejected",
            retryable=False,
        )


class GitHubUpstreamError(GitHubError):
    """GitHub failed or answered with something GitPulse will not accept (502)."""

    def __init__(
        self, reason: str, *, retryable: bool = False, details: dict[str, Any] | None = None
    ) -> None:
        super().__init__(
            status_code=502,
            code="GITHUB_UPSTREAM_ERROR",
            message="GitHub'dan geçerli bir yanıt alınamadı.",
            reason=reason,
            retryable=retryable,
            details=details,
        )


class GitHubTimeout(GitHubError):
    """GitHub kept timing out after the bounded retries (504, API_CONTRACT §1.3)."""

    def __init__(self) -> None:
        super().__init__(
            status_code=504,
            code="UPSTREAM_TIMEOUT",
            message="GitHub zamanında yanıt vermedi; daha sonra yeniden deneyin.",
            reason="timeout",
            retryable=True,
        )


def _transient_failure(reason: str) -> GitHubError:
    return GitHubTimeout() if reason == "timeout" else GitHubUpstreamError(reason, retryable=True)


class GitHubConflict(GitHubUpstreamError):
    """HTTP 409; for the commit list GitHub uses it for an empty repository."""

    def __init__(self) -> None:
        super().__init__("conflict")


# ---------------------------------------------------------------- results


@dataclass(frozen=True, slots=True)
class RateLimitStatus:
    """Last rate-limit headers seen (informational; never contains credentials)."""

    limit: int | None
    remaining: int | None
    reset_at: datetime | None
    resource: str | None


@dataclass(frozen=True, slots=True)
class GitHubListResult[T]:
    """Collected items plus an honest account of what was not collected.

    ``truncated`` is true when GitHub had more data than the item or page budget allowed;
    rejected items are counted per reason; ``/issues`` pull requests are counted apart.
    """

    items: tuple[T, ...]
    truncated: bool
    pages: int
    rejected: Mapping[str, int] = field(default_factory=dict)
    skipped_pull_requests: int = 0
    repository_empty: bool = False

    @property
    def rejected_total(self) -> int:
        return sum(self.rejected.values())


class GitHubPageStream[T]:
    """One paginated listing, fetched page by page (``async for page in stream``).

    Each iteration yields the accepted items of one GitHub page, so a caller can store a
    page before the next request is sent. Budgets, ``Link`` validation and item
    normalisation are the same as for the ``list_*`` methods (which drain a stream). After
    the iteration ends normally, ``truncated``, ``pages``, ``rejected``,
    ``skipped_pull_requests`` and ``repository_empty`` describe what was not collected.
    A GitHub error ends the iteration by raising; pages already yielded stay valid.
    """

    def __init__(
        self,
        client: GitHubClient,
        repo: GitHubRepository,
        suffix: str,
        params: Mapping[str, str],
        normalize: Callable[[Any], T],
        *,
        max_items: int,
        stop_before: Callable[[T], bool] | None = None,
        skip: Callable[[Any], bool] | None = None,
        conflict_means_empty: bool = False,
    ) -> None:
        _require_budget(max_items)
        self._client = client
        self._repo = repo
        self._suffix = suffix
        self._query = {**params, "per_page": str(PER_PAGE)}
        self._normalize = normalize
        self._max_items = max_items
        self._stop_before = stop_before
        self._skip = skip
        self._conflict_means_empty = conflict_means_empty
        self._started = False
        self.truncated = False
        self.pages = 0
        self.items_yielded = 0
        self.rejected: Counter[str] = Counter()
        self.skipped_pull_requests = 0
        self.repository_empty = False

    def __aiter__(self) -> AsyncIterator[tuple[T, ...]]:
        if self._started:
            raise RuntimeError("a GitHub page stream can be iterated only once")
        self._started = True
        return self._run()

    def result(self, items: list[T]) -> GitHubListResult[T]:
        return GitHubListResult(
            items=tuple(items),
            truncated=self.truncated,
            pages=self.pages,
            rejected=dict(self.rejected),
            skipped_pull_requests=self.skipped_pull_requests,
            repository_empty=self.repository_empty,
        )

    async def _run(self) -> AsyncIterator[tuple[T, ...]]:
        client, repo = self._client, self._repo
        origin = _Origin(repo.api_path, self._suffix, dict(self._query), repo.github_id)
        url: str = repo.api_path + self._suffix
        current_params: Mapping[str, str] | None = self._query
        last_page = 1
        visited: set[str] = set()
        while True:
            try:
                payload, headers = await client._get_json(origin, url, current_params)
            except GitHubConflict:
                if self._conflict_means_empty and self.pages == 0:
                    self.pages = 1
                    self.repository_empty = True
                    return
                raise
            self.pages += 1
            if not isinstance(payload, list):
                raise GitHubUpstreamError("invalid_payload", details={"field": "not_a_list"})
            next_link = client._next_link(headers, origin, last_page, visited)
            page_items: list[T] = []
            stop = False
            for raw in payload:
                if self._skip is not None and self._skip(raw):
                    self.skipped_pull_requests += 1
                    continue
                try:
                    item = self._normalize(raw)
                except GitHubItemRejected as exc:
                    self.rejected[exc.reason] += 1
                    logger.warning(
                        "github_item_rejected",
                        extra={"reason": exc.reason, "repository": repo.full_name},
                    )
                    continue
                if self._stop_before is not None and self._stop_before(item):
                    stop = True
                    break
                if self.items_yielded + len(page_items) >= self._max_items:
                    self.truncated = True
                    stop = True
                    break
                page_items.append(item)
            self.items_yielded += len(page_items)
            if page_items:
                yield tuple(page_items)
            if stop or next_link is None:
                return
            if self.items_yielded >= self._max_items or self.pages >= MAX_PAGES_PER_LISTING:
                self.truncated = True
                return
            url, last_page = next_link
            current_params = None


@dataclass(frozen=True, slots=True)
class _Origin:
    """What a follow-up URL (Link next / redirect) must stay equal to."""

    repo_prefix: str  # "/repos/{owner}/{name}"
    suffix: str  # e.g. "/commits" or ""
    params: Mapping[str, str]
    repo_id: int | None


# ---------------------------------------------------------------- helpers


def _require_item_number(number: int) -> None:
    if isinstance(number, bool) or not isinstance(number, int):
        raise ValueError("number must be a positive integer")
    if not 0 < number <= MAX_ITEM_NUMBER:
        raise ValueError("number must be a positive integer")


def _iso_z(value: datetime, name: str) -> str:
    if value.tzinfo is None or value.utcoffset() is None:
        raise ValueError(f"{name} must be timezone-aware")
    return value.astimezone(UTC).strftime("%Y-%m-%dT%H:%M:%SZ")


def _require_budget(max_items: int) -> None:
    if isinstance(max_items, bool) or not isinstance(max_items, int) or max_items <= 0:
        raise ValueError("max_items must be a positive integer")


def _header_int(headers: httpx2.Headers, name: str) -> int | None:
    raw = headers.get(name)
    if raw is None:
        return None
    try:
        value = int(raw.strip())
    except ValueError:
        return None
    return value if value >= 0 else None


def _ensure_github_api_url(url: httpx2.URL) -> None:
    """Last line of defence: nothing but HTTPS to api.github.com:443 leaves the client."""
    if (
        url.scheme != "https"
        or url.host != GITHUB_API_HOST
        or url.port not in (None, 443)
        or url.userinfo
        or url.fragment
    ):
        raise GitHubUpstreamError("blocked_host")


# ---------------------------------------------------------------- client


class GitHubClient:
    """Async, read-only GitHub REST client with one fixed host and bounded retries."""

    def __init__(
        self,
        *,
        api_version: GitHubApiVersion | str,
        token: SecretStr | None = None,
        transport: httpx2.AsyncBaseTransport | None = None,
        timeout: httpx2.Timeout = DEFAULT_TIMEOUT,
        sleep: Callable[[float], Awaitable[None]] = asyncio.sleep,
        jitter: Callable[[], float] | None = None,
        clock: Callable[[], datetime] | None = None,
    ) -> None:
        version = GitHubApiVersion(api_version)
        headers = {
            "Accept": ACCEPT,
            "X-GitHub-Api-Version": version.value,
            "User-Agent": USER_AGENT,
        }
        token_value = token.get_secret_value().strip() if token is not None else ""
        self._authenticated = bool(token_value)
        if self._authenticated:
            headers["Authorization"] = f"Bearer {token_value}"
        self._http = httpx2.AsyncClient(
            base_url=GITHUB_API_ORIGIN,
            headers=headers,
            timeout=timeout,
            limits=httpx2.Limits(
                max_connections=MAX_CONNECTIONS, max_keepalive_connections=MAX_CONNECTIONS
            ),
            follow_redirects=False,
            # Ignore proxy variables and .netrc: no credentials or hosts from the environment.
            trust_env=False,
            transport=transport,
        )
        self._api_version = version
        self._sleep = sleep
        self._jitter = jitter if jitter is not None else secrets.SystemRandom().random
        self._clock = clock if clock is not None else (lambda: datetime.now(UTC))
        self._rate_limit: RateLimitStatus | None = None

    @classmethod
    def from_settings(cls, settings: Settings, **kwargs: Any) -> GitHubClient:
        return cls(api_version=settings.GITHUB_API_VERSION, token=settings.github_token, **kwargs)

    # -------------------------------------------------------------- lifecycle
    @property
    def authenticated(self) -> bool:
        return self._authenticated

    @property
    def api_version(self) -> GitHubApiVersion:
        return self._api_version

    @property
    def rate_limit(self) -> RateLimitStatus | None:
        return self._rate_limit

    @property
    def is_closed(self) -> bool:
        return self._http.is_closed

    async def aclose(self) -> None:
        await self._http.aclose()

    async def __aenter__(self) -> Self:
        return self

    async def __aexit__(
        self,
        exc_type: type[BaseException] | None,
        exc: BaseException | None,
        tb: TracebackType | None,
    ) -> None:
        await self.aclose()

    # -------------------------------------------------------------- public reads
    async def get_repository(self, ref: RepoRef) -> GitHubRepository:
        """``GET /repos/{owner}/{repo}``; private repositories are refused."""
        origin = _Origin(ref.api_path, "", {}, None)
        payload, _ = await self._get_json(origin, ref.api_path, None)
        try:
            repository = normalize_repository(payload)
        except GitHubItemRejected as exc:
            raise GitHubUpstreamError("invalid_payload", details={"field": exc.reason}) from None
        if repository.is_private:
            raise GitHubRepositoryUnavailable("private")
        return repository

    async def list_commits(
        self,
        repo: GitHubRepository,
        *,
        max_items: int,
        since: datetime | None = None,
        until: datetime | None = None,
    ) -> GitHubListResult[GitHubCommit]:
        """Commits of the default branch, newest first (``GET /repos/{o}/{r}/commits``)."""
        stream = self.stream_commits(repo, max_items=max_items, since=since, until=until)
        items: list[GitHubCommit] = []
        async for page in stream:
            items.extend(page)
        return stream.result(items)

    def stream_commits(
        self,
        repo: GitHubRepository,
        *,
        max_items: int,
        since: datetime | None = None,
        until: datetime | None = None,
    ) -> GitHubPageStream[GitHubCommit]:
        """Default-branch commits page by page; an empty repository yields nothing."""
        params = {"sha": repo.default_branch}
        if since is not None:
            params["since"] = _iso_z(since, "since")
        if until is not None:
            params["until"] = _iso_z(until, "until")
        return GitHubPageStream(
            self,
            repo,
            "/commits",
            params,
            lambda raw: normalize_commit(raw, repo.full_name),
            max_items=max_items,
            conflict_means_empty=True,
        )

    async def get_commit(self, repo: GitHubRepository, sha: str) -> GitHubCommit:
        """One commit with stats and changed files (patches are size-limited)."""
        try:
            require_sha(sha)
        except DomainError:
            raise ValueError("sha must be a full lowercase hexadecimal Git hash") from None
        path = f"{repo.api_path}/commits/{sha}"
        origin = _Origin(repo.api_path, f"/commits/{sha}", {}, repo.github_id)
        payload, _ = await self._get_json(origin, path, None)
        try:
            commit = normalize_commit(payload, repo.full_name)
        except GitHubItemRejected as exc:
            raise GitHubUpstreamError("invalid_payload", details={"field": exc.reason}) from None
        if commit.sha != sha:
            raise GitHubUpstreamError("invalid_payload", details={"field": "sha_mismatch"})
        return commit

    async def list_pull_requests(
        self,
        repo: GitHubRepository,
        *,
        max_items: int,
        state: ItemStateFilter = "all",
        sort: SortField = "updated",
        direction: SortDirection = "desc",
        updated_since: datetime | None = None,
    ) -> GitHubListResult[GitHubPullRequest]:
        """``GET /repos/{o}/{r}/pulls``; with ``updated_since`` stops at older items."""
        stream = self.stream_pull_requests(
            repo,
            max_items=max_items,
            state=state,
            sort=sort,
            direction=direction,
            updated_since=updated_since,
        )
        items: list[GitHubPullRequest] = []
        async for page in stream:
            items.extend(page)
        return stream.result(items)

    def stream_pull_requests(
        self,
        repo: GitHubRepository,
        *,
        max_items: int,
        state: ItemStateFilter = "all",
        sort: SortField = "updated",
        direction: SortDirection = "desc",
        updated_since: datetime | None = None,
    ) -> GitHubPageStream[GitHubPullRequest]:
        """Pull requests page by page; with ``updated_since`` the stream stops at the first
        pull request updated before it (requires ``sort=updated``, ``direction=desc``)."""
        params = self._list_params(state, sort, direction)
        stop_before: Callable[[GitHubPullRequest], bool] | None = None
        if updated_since is not None:
            if sort != "updated" or direction != "desc":
                raise ValueError("updated_since requires sort='updated' and direction='desc'")
            _iso_z(updated_since, "updated_since")
            limit = updated_since

            def stop_before(pr: GitHubPullRequest) -> bool:
                return pr.updated_at < limit

        return GitHubPageStream(
            self,
            repo,
            "/pulls",
            params,
            lambda raw: normalize_pull_request(raw, repo.full_name),
            max_items=max_items,
            stop_before=stop_before,
        )

    async def list_pull_request_commits(
        self, repo: GitHubRepository, number: int, *, max_items: int = MAX_PR_COMMITS
    ) -> GitHubListResult[GitHubCommit]:
        """``GET /repos/{o}/{r}/pulls/{n}/commits`` (GitHub returns at most 250)."""
        _require_item_number(number)
        return await self._collect(
            repo,
            f"/pulls/{number}/commits",
            {},
            lambda raw: normalize_commit(raw, repo.full_name),
            max_items=min(max_items, MAX_PR_COMMITS),
        )

    async def list_issue_timeline(
        self, repo: GitHubRepository, number: int, *, max_items: int = MAX_TIMELINE_EVENTS
    ) -> GitHubListResult[GitHubTimelineEvent]:
        """``GET /repos/{o}/{r}/issues/{n}/timeline``: the issue's events, oldest first.

        GitPulse reads it only for ``connected``/``disconnected`` (GitHub's own issue-PR
        links); other events are reduced to their name.
        """
        _require_item_number(number)
        return await self._collect(
            repo,
            f"/issues/{number}/timeline",
            {},
            normalize_timeline_event,
            max_items=min(max_items, MAX_TIMELINE_EVENTS),
        )

    async def list_issues(
        self,
        repo: GitHubRepository,
        *,
        max_items: int,
        state: ItemStateFilter = "all",
        sort: SortField = "updated",
        direction: SortDirection = "desc",
        since: datetime | None = None,
    ) -> GitHubListResult[GitHubIssue]:
        """Real issues only: pull requests returned by ``/issues`` are counted, not kept."""
        stream = self.stream_issues(
            repo, max_items=max_items, state=state, sort=sort, direction=direction, since=since
        )
        items: list[GitHubIssue] = []
        async for page in stream:
            items.extend(page)
        return stream.result(items)

    def stream_issues(
        self,
        repo: GitHubRepository,
        *,
        max_items: int,
        state: ItemStateFilter = "all",
        sort: SortField = "updated",
        direction: SortDirection = "desc",
        since: datetime | None = None,
    ) -> GitHubPageStream[GitHubIssue]:
        """Real issues page by page. ``since`` is GitHub's own filter (issues updated at or
        after it). Pull requests returned by ``/issues`` are skipped and counted in
        ``skipped_pull_requests``; they do not use the item budget."""
        params = self._list_params(state, sort, direction)
        if since is not None:
            params["since"] = _iso_z(since, "since")
        return GitHubPageStream(
            self,
            repo,
            "/issues",
            params,
            lambda raw: normalize_issue(raw, repo.full_name),
            max_items=max_items,
            skip=is_pull_request_issue,
        )

    # -------------------------------------------------------------- internals
    @staticmethod
    def _list_params(state: str, sort: str, direction: str) -> dict[str, str]:
        if state not in ("open", "closed", "all"):
            raise ValueError("state must be open, closed or all")
        if sort not in ("created", "updated"):
            raise ValueError("sort must be created or updated")
        if direction not in ("asc", "desc"):
            raise ValueError("direction must be asc or desc")
        return {"state": state, "sort": sort, "direction": direction}

    async def _collect[T](
        self,
        repo: GitHubRepository,
        suffix: str,
        params: dict[str, str],
        normalize: Callable[[Any], T],
        *,
        max_items: int,
        stop_before: Callable[[T], bool] | None = None,
        skip: Callable[[Any], bool] | None = None,
        conflict_means_empty: bool = False,
    ) -> GitHubListResult[T]:
        stream = GitHubPageStream(
            self,
            repo,
            suffix,
            params,
            normalize,
            max_items=max_items,
            stop_before=stop_before,
            skip=skip,
            conflict_means_empty=conflict_means_empty,
        )
        items: list[T] = []
        async for page in stream:
            items.extend(page)
        return stream.result(items)

    def _next_link(
        self, headers: httpx2.Headers, origin: _Origin, last_page: int, visited: set[str]
    ) -> tuple[str, int] | None:
        """Validate the ``rel="next"`` link: same endpoint and query, only paging changes.

        GitHub pages with ``page`` (commits, pulls) and, for some endpoints such as
        ``/issues``, an opaque ``after`` cursor next to ``page``. Page numbers must grow,
        a cursor must be a plain token, and no URL may be visited twice.
        """
        raw = headers.get("link")
        if not raw:
            return None
        nexts = [url for url, rel in _LINK_RE.findall(raw) if "next" in rel.split()]
        if not nexts:
            return None
        if len(nexts) > 1:
            raise GitHubUpstreamError("unsafe_pagination_link")
        url = nexts[0]
        if url in visited:
            raise GitHubUpstreamError("unsafe_pagination_link")
        query = self._validated_followup(url, origin)
        paging = set(query) - set(origin.params)
        if not paging or not paging <= _PAGING_KEYS or not set(origin.params) <= set(query):
            raise GitHubUpstreamError("unsafe_pagination_link")
        if any(query[key] != value for key, value in origin.params.items()):
            raise GitHubUpstreamError("unsafe_pagination_link")
        page = last_page + 1
        if "page" in query:
            page_raw = query["page"]
            if not page_raw.isdigit() or len(page_raw) > 6 or int(page_raw) <= last_page:
                raise GitHubUpstreamError("unsafe_pagination_link")
            page = int(page_raw)
        if "after" in query and not _CURSOR_RE.fullmatch(query["after"]):
            raise GitHubUpstreamError("unsafe_pagination_link")
        visited.add(url)
        return url, page

    @staticmethod
    def _validated_followup(url: str, origin: _Origin) -> dict[str, str]:
        """Check a Link/redirect URL: same host, same endpoint; return its query."""
        parts = urlsplit(url)
        if (
            parts.scheme != "https"
            or parts.netloc != GITHUB_API_HOST
            or parts.fragment
            or "%2f" in parts.path.lower()
            or ".." in parts.path
        ):
            raise GitHubUpstreamError("unsafe_pagination_link")
        path = parts.path
        same_repo_path = path.lower() == (origin.repo_prefix + origin.suffix).lower()
        match = _REPOSITORIES_PATH_RE.fullmatch(path)
        by_id = (
            match is not None
            and (match.group(2) or "") == origin.suffix
            and (origin.repo_id is None or int(match.group(1)) == origin.repo_id)
        )
        if not (same_repo_path or by_id):
            raise GitHubUpstreamError("unsafe_pagination_link")
        pairs = parse_qsl(parts.query, keep_blank_values=True, strict_parsing=False)
        query = dict(pairs)
        if len(query) != len(pairs):
            raise GitHubUpstreamError("unsafe_pagination_link")
        return query

    async def _get_json(
        self, origin: _Origin, url: str, params: Mapping[str, str] | None
    ) -> tuple[Any, httpx2.Headers]:
        headers, body = await self._fetch(origin, url, params)
        try:
            return json.loads(body.decode("utf-8")), headers
        except (UnicodeDecodeError, ValueError):
            raise GitHubUpstreamError("invalid_json") from None

    async def _fetch(
        self, origin: _Origin, url: str, params: Mapping[str, str] | None
    ) -> tuple[httpx2.Headers, bytes]:
        waited = 0.0
        transient_retries = 0
        rate_limit_retried = False
        redirects = 0
        while True:
            reason: str
            status: int | None = None
            try:
                status, headers, body = await self._send_once(url, params)
            except httpx2.TimeoutException:
                reason = "timeout"
            except httpx2.TransportError:
                reason = "connection"
            except httpx2.DecodingError:
                raise GitHubUpstreamError("invalid_encoding") from None
            else:
                self._remember_rate_limit(headers)
                if 200 <= status < 300:
                    return headers, body
                if status in _REDIRECT_STATUS:
                    redirects += 1
                    location = headers.get("location")
                    if redirects > 1 or not location:
                        raise GitHubUpstreamError("unsafe_redirect")
                    try:
                        query = self._validated_followup(location, origin)
                    except GitHubUpstreamError:
                        raise GitHubUpstreamError("unsafe_redirect") from None
                    if query and query != dict(params or {}):
                        raise GitHubUpstreamError("unsafe_redirect")
                    url = location
                    if query:
                        params = None  # already part of the validated location
                    continue
                if status in (403, 429):
                    wait = self._rate_limit_wait(status, headers, body)
                    if wait is None:
                        raise GitHubRepositoryUnavailable("forbidden")
                    if rate_limit_retried or waited + wait > MAX_TOTAL_WAIT_SECONDS:
                        raise GitHubRateLimited("secondary", retry_after_seconds=math.ceil(wait))
                    rate_limit_retried = True
                    logger.warning(
                        "github_rate_limit_wait",
                        extra={"status": status, "wait_seconds": wait},
                    )
                    await self._sleep(wait)
                    waited += wait
                    continue
                if status not in _RETRYABLE_STATUS:
                    raise self._status_error(status)
                reason = "server_error"
            if transient_retries >= len(TRANSIENT_BACKOFF_SECONDS):
                raise _transient_failure(reason)
            delay = TRANSIENT_BACKOFF_SECONDS[transient_retries] * (
                1 + MAX_JITTER_FRACTION * min(max(self._jitter(), 0.0), 1.0)
            )
            if waited + delay > MAX_TOTAL_WAIT_SECONDS:
                raise _transient_failure(reason)
            transient_retries += 1
            logger.warning(
                "github_retry",
                extra={
                    "reason": reason,
                    "status": status,
                    "attempt": transient_retries,
                    "wait_seconds": round(delay, 2),
                },
            )
            await self._sleep(delay)
            waited += delay

    async def _send_once(
        self, url: str, params: Mapping[str, str] | None
    ) -> tuple[int, httpx2.Headers, bytes]:
        request = self._http.build_request("GET", url, params=params)
        _ensure_github_api_url(request.url)
        response = await self._http.send(request, stream=True)
        try:
            body = bytearray()
            async for chunk in response.aiter_bytes():
                body.extend(chunk)
                if len(body) > MAX_RESPONSE_BYTES:
                    raise GitHubUpstreamError("response_too_large")
        finally:
            await response.aclose()
        return response.status_code, response.headers, bytes(body)

    def _rate_limit_wait(self, status: int, headers: httpx2.Headers, body: bytes) -> float | None:
        """Seconds to wait before one retry, ``None`` if this is not a rate limit.

        Raises :class:`GitHubRateLimited` at once when waiting is not sensible (primary
        limit exhausted, or GitHub asks for a longer pause than the policy allows).
        """
        if _header_int(headers, "x-ratelimit-remaining") == 0:
            reset = _header_int(headers, "x-ratelimit-reset")
            reset_at = datetime.fromtimestamp(reset, tz=UTC) if reset is not None else None
            retry_after = (
                max(0, math.ceil((reset_at - self._clock()).total_seconds()))
                if reset_at is not None
                else None
            )
            raise GitHubRateLimited("primary", retry_after_seconds=retry_after, reset_at=reset_at)
        retry_after_header = _header_int(headers, "retry-after")
        if retry_after_header is not None:
            if retry_after_header > MAX_RATE_LIMIT_WAIT_SECONDS:
                raise GitHubRateLimited("secondary", retry_after_seconds=retry_after_header)
            return float(retry_after_header)
        if status == 429 or self._mentions_rate_limit(body):
            return float(SECONDARY_LIMIT_DEFAULT_WAIT_SECONDS)
        return None

    @staticmethod
    def _mentions_rate_limit(body: bytes) -> bool:
        try:
            data = json.loads(body.decode("utf-8"))
        except (UnicodeDecodeError, ValueError):
            return False
        message = data.get("message") if isinstance(data, dict) else None
        return isinstance(message, str) and "rate limit" in message.lower()

    def _status_error(self, status: int) -> GitHubError:
        if status == 401:
            if self._authenticated:
                return GitHubAuthFailed()
            return GitHubUpstreamError("unauthorized")
        if status == 404:
            return GitHubRepositoryUnavailable("not_found")
        if status == 410:
            return GitHubRepositoryUnavailable("gone")
        if status == 451:
            return GitHubRepositoryUnavailable("unavailable_for_legal_reasons")
        if status == 409:
            return GitHubConflict()
        if status == 422:
            return GitHubUpstreamError("unprocessable")
        return GitHubUpstreamError("unexpected_status", details={"status": status})

    def _remember_rate_limit(self, headers: httpx2.Headers) -> None:
        remaining = _header_int(headers, "x-ratelimit-remaining")
        if remaining is None:
            return
        reset = _header_int(headers, "x-ratelimit-reset")
        resource = headers.get("x-ratelimit-resource")
        self._rate_limit = RateLimitStatus(
            limit=_header_int(headers, "x-ratelimit-limit"),
            remaining=remaining,
            reset_at=datetime.fromtimestamp(reset, tz=UTC) if reset is not None else None,
            resource=resource if resource and resource.isascii() and len(resource) < 40 else None,
        )

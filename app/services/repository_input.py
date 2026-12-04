"""User input → safe GitHub repository reference (FR-001, FR-002, SEC-002).

Accepted (surrounding spaces are trimmed):

* ``owner/repo``
* ``https://github.com/owner/repo`` (also ``www.github.com``, without the scheme as
  ``github.com/owner/repo``), each optionally ending in ``/`` or ``.git``

Everything else is refused with ``400 INVALID_REPOSITORY_INPUT`` and a short reason:
other schemes (``http://`` included), other hosts, ports, credentials, extra path parts
(``/tree/main``, ``/issues``), queries, fragments, control/space characters and names
GitHub cannot have. The input is only *parsed*: no request is ever sent to it; the
GitHub client builds the one fixed ``api.github.com`` path from the validated parts.
"""

from __future__ import annotations

from urllib.parse import SplitResult, urlsplit

from app.core.errors import AppError
from app.integrations.github_models import InvalidRepositoryReference, RepoRef

GITHUB_WEB_HOSTS = frozenset({"github.com", "www.github.com"})


class InvalidRepositoryInput(AppError):
    def __init__(self, reason: str) -> None:
        super().__init__(
            status_code=400,
            code="INVALID_REPOSITORY_INPUT",
            message=(
                "GitHub repository adresi geçerli değil. "
                "Örnek: owner/repo veya https://github.com/owner/repo"
            ),
            retryable=False,
            details={"field": "repository", "reason": reason},
        )
        self.reason = reason


def _reference(owner: str, name: str) -> RepoRef:
    if name.lower().endswith(".git"):
        name = name[: -len(".git")]
    try:
        return RepoRef(owner, name)
    except InvalidRepositoryReference as exc:
        raise InvalidRepositoryInput(f"invalid_{exc.args[0]}") from None


def _from_url(text: str, parts: SplitResult) -> RepoRef:
    if parts.scheme.lower() != "https":
        raise InvalidRepositoryInput("unsupported_scheme")
    if parts.username is not None or parts.password is not None or "@" in parts.netloc:
        raise InvalidRepositoryInput("credentials_not_allowed")
    try:
        port = parts.port
    except ValueError:
        raise InvalidRepositoryInput("port_not_allowed") from None
    if port is not None or parts.netloc.endswith(":"):
        raise InvalidRepositoryInput("port_not_allowed")
    if (parts.hostname or "").lower() not in GITHUB_WEB_HOSTS:
        raise InvalidRepositoryInput("unsupported_host")
    if "?" in text or "#" in text:
        raise InvalidRepositoryInput("query_or_fragment")
    return _from_path(parts.path.removeprefix("/"))


def _from_path(path: str) -> RepoRef:
    if path.endswith("/"):
        path = path[:-1]
    segments = path.split("/")
    if len(segments) < 2 or not all(segments[:2]):
        raise InvalidRepositoryInput("missing_owner_or_name")
    if len(segments) > 2:
        raise InvalidRepositoryInput("extra_path")
    return _reference(segments[0], segments[1])


def parse_repository_input(raw: str) -> RepoRef:
    """Parse ``raw`` or raise :class:`InvalidRepositoryInput` (never touches the network)."""
    text = raw.strip()
    if not text:
        raise InvalidRepositoryInput("empty")
    if any(ch.isspace() or not ch.isprintable() for ch in text) or "\\" in text:
        raise InvalidRepositoryInput("invalid_characters")
    if "://" in text:
        return _from_url(text, urlsplit(text))
    lowered = text.lower()
    if lowered.startswith(tuple(f"{host}/" for host in GITHUB_WEB_HOSTS)) or lowered in (
        GITHUB_WEB_HOSTS
    ):
        return _from_url(text, urlsplit(f"https://{text}"))
    if "?" in text or "#" in text:
        raise InvalidRepositoryInput("query_or_fragment")
    if ":" in text or "@" in text:
        raise InvalidRepositoryInput("unsupported_host")
    first = text.split("/", 1)[0]
    if "." in first and text.count("/") >= 2:
        # Looks like "gitlab.com/owner/repo": another host without a scheme.
        raise InvalidRepositoryInput("unsupported_host")
    return _from_path(text)

"""Opt-in live smoke test against the real GitHub REST API (read-only, no token).

Runs only with ``pytest -m live``; the default test run never touches the network.
Target: the public GitPulse AI repository. Only GET requests are sent (about six), and
no result value except the repository's fixed identity is assumed.
"""

from __future__ import annotations

import asyncio

import pytest

from app.core.config import DEFAULT_GITHUB_API_VERSION
from app.integrations.github_client import GitHubClient
from app.integrations.github_models import RepoRef

pytestmark = pytest.mark.live

TARGET = RepoRef("Yaman-A-E", "gitpulse-ai")
TARGET_ID = 1465726939
WEB_PREFIX = "https://github.com/Yaman-A-E/gitpulse-ai/"


def test_public_repository_can_be_read_through_the_client() -> None:
    async def scenario() -> None:
        async with GitHubClient(api_version=DEFAULT_GITHUB_API_VERSION) as client:
            repo = await client.get_repository(TARGET)
            assert (repo.github_id, repo.is_private) == (TARGET_ID, False)
            assert repo.html_url.lower() == WEB_PREFIX.rstrip("/").lower()

            commits = await client.list_commits(repo, max_items=5)
            assert 1 <= len(commits.items) <= 5 and commits.rejected_total == 0
            for commit in commits.items:
                assert commit.html_url.lower().startswith(WEB_PREFIX.lower())

            detail = await client.get_commit(repo, commits.items[0].sha)
            assert detail.sha == commits.items[0].sha and detail.files is not None

            prs = await client.list_pull_requests(repo, max_items=5)
            assert prs.rejected_total == 0
            if prs.items:
                pr_commits = await client.list_pull_request_commits(
                    repo, prs.items[-1].number, max_items=5
                )
                assert pr_commits.rejected_total == 0 and pr_commits.items

            issues = await client.list_issues(repo, max_items=5)
            assert issues.rejected_total == 0

            assert client.rate_limit is not None and client.rate_limit.remaining is not None

    asyncio.run(scenario())

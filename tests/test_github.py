"""Tests for the GitHub API client."""

from __future__ import annotations

import json

import pytest

from repo_manager.errors import GitHubAPIError, TransportError
from repo_manager.github import GitHubClient
from repo_manager.models import MergeSettings
from tests.conftest import FakeTransport

SQUASH_MERGE_DEFAULTS = MergeSettings(
    allow_squash_merge=True,
    allow_merge_commit=False,
    allow_rebase_merge=False,
    delete_branch_on_merge=True,
)

API = "https://api.github.com"
TOKEN = "ghp_testtokenvalue"


def _client(transport: FakeTransport) -> GitHubClient:
    return GitHubClient(
        token=TOKEN,
        api_base_url=API,
        transport=transport,
        user_agent="repo-manager/test",
    )


def _repo_payload(name: str, **overrides: object) -> dict[str, object]:
    payload: dict[str, object] = {
        "name": name,
        "owner": {"login": "cloudmentor"},
        "archived": False,
        "disabled": False,
        "allow_squash_merge": True,
        "allow_merge_commit": True,
        "allow_rebase_merge": True,
        "delete_branch_on_merge": False,
        "temp_clone_token": "should-never-be-logged",
    }
    payload.update(overrides)
    return payload


def test_list_org_repositories_follows_pagination() -> None:
    transport = FakeTransport()
    first = f"{API}/orgs/cloudmentor/repos?per_page=100&type=all&sort=full_name"
    second = f"{API}/organizations/1/repos?page=2"
    transport.add(
        "GET",
        first,
        payload=[_repo_payload("alpha")],
        headers={"Link": f'<{second}>; rel="next"'},
    )
    transport.add("GET", second, payload=[_repo_payload("beta")])

    repos = _client(transport).list_org_repositories("cloudmentor")

    assert [repo.name for repo in repos] == ["alpha", "beta"]
    assert repos[0].settings is not None
    assert repos[0].settings.allow_merge_commit is True


def test_list_org_repositories_rejects_off_origin_pagination() -> None:
    transport = FakeTransport()
    first = f"{API}/orgs/cloudmentor/repos?per_page=100&type=all&sort=full_name"
    transport.add(
        "GET",
        first,
        payload=[_repo_payload("alpha")],
        headers={"Link": '<https://evil.example/next>; rel="next"'},
    )
    with pytest.raises(TransportError, match="not on the GitHub API origin"):
        _client(transport).list_org_repositories("cloudmentor")


def test_get_repository_requires_merge_settings() -> None:
    transport = FakeTransport()
    url = f"{API}/repos/cloudmentor/alpha"
    transport.add("GET", url, payload={"name": "alpha", "owner": {"login": "cloudmentor"}})
    with pytest.raises(GitHubAPIError, match="Merge settings"):
        _client(transport).get_repository("cloudmentor", "alpha")


def test_update_merge_settings_sends_only_managed_fields() -> None:
    transport = FakeTransport()
    url = f"{API}/repos/cloudmentor/alpha"
    transport.add(
        "PATCH",
        url,
        payload=_repo_payload(
            "alpha",
            allow_merge_commit=False,
            allow_rebase_merge=False,
            delete_branch_on_merge=True,
        ),
    )

    updated = _client(transport).update_merge_settings(
        "cloudmentor",
        "alpha",
        SQUASH_MERGE_DEFAULTS.as_patch(),
    )

    assert updated.settings == SQUASH_MERGE_DEFAULTS
    method, called_url, body = transport.calls[0]
    assert method == "PATCH"
    assert called_url == url
    assert body is not None
    assert json.loads(body) == SQUASH_MERGE_DEFAULTS.as_patch()


def test_redirect_to_other_origin_is_rejected() -> None:
    transport = FakeTransport()
    url = f"{API}/repos/cloudmentor/alpha"
    transport.add(
        "GET",
        url,
        status=301,
        headers={"Location": "https://evil.example/repos/cloudmentor/alpha"},
        payload={},
    )
    with pytest.raises(TransportError, match="not on the GitHub API origin"):
        _client(transport).get_repository("cloudmentor", "alpha")


def test_error_message_redacts_token() -> None:
    transport = FakeTransport()
    url = f"{API}/repos/cloudmentor/alpha"
    transport.add(
        "GET",
        url,
        status=401,
        payload={"message": f"Bad credentials {TOKEN}"},
    )
    with pytest.raises(GitHubAPIError, match=r"Bad credentials \*\*\*") as exc_info:
        _client(transport).get_repository("cloudmentor", "alpha")
    assert TOKEN not in str(exc_info.value)

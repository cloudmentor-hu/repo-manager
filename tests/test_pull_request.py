"""Tests for pull-request protection planning and application."""

from __future__ import annotations

import json

from repo_manager.github import GitHubClient
from repo_manager.merge_defaults import apply_plans, build_plans
from repo_manager.models import PullRequestPolicy
from tests.conftest import FakeTransport

API = "https://api.github.com"
POLICY = PullRequestPolicy(required=True, required_approving_review_count=0)


def _client(transport: FakeTransport) -> GitHubClient:
    return GitHubClient(
        token="ghp_testtokenvalue",
        api_base_url=API,
        transport=transport,
        user_agent="repo-manager/test",
    )


def _repo(name: str) -> dict[str, object]:
    return {
        "name": name,
        "owner": {"login": "cloudmentor"},
        "archived": False,
        "disabled": False,
        "default_branch": "main",
        "allow_squash_merge": True,
        "allow_merge_commit": False,
        "allow_rebase_merge": False,
        "delete_branch_on_merge": True,
    }


def _add_unprotected_repo(transport: FakeTransport, name: str) -> None:
    transport.add("GET", f"{API}/repos/cloudmentor/{name}/rules/branches/main", payload=[])
    transport.add(
        "GET",
        f"{API}/repos/cloudmentor/{name}/branches/main/protection",
        status=404,
        payload={"message": "Branch not protected"},
    )
    transport.add(
        "GET",
        f"{API}/repos/cloudmentor/{name}/rulesets?includes_parents=false&per_page=100",
        payload=[],
    )


def test_build_plans_requires_pull_request_when_unprotected() -> None:
    transport = FakeTransport()
    transport.add(
        "GET",
        f"{API}/orgs/cloudmentor/repos?per_page=100&type=all&sort=full_name",
        payload=[_repo("needs-pr")],
    )
    _add_unprotected_repo(transport, "needs-pr")

    plans = build_plans(_client(transport), org="cloudmentor", pull_request=POLICY)

    assert plans[0].action == "update"
    fields = {change.field: (change.current, change.desired) for change in plans[0].changes}
    assert fields["require_pull_request"] == (False, True)
    assert fields["required_approving_review_count"] == (None, 0)


def test_build_plans_marks_compliant_pull_request_policy() -> None:
    transport = FakeTransport()
    transport.add(
        "GET",
        f"{API}/orgs/cloudmentor/repos?per_page=100&type=all&sort=full_name",
        payload=[_repo("already-ok")],
    )
    transport.add(
        "GET",
        f"{API}/repos/cloudmentor/already-ok/rules/branches/main",
        payload=[
            {
                "type": "pull_request",
                "parameters": {"required_approving_review_count": 0},
            }
        ],
    )
    transport.add(
        "GET",
        f"{API}/repos/cloudmentor/already-ok/branches/main/protection",
        status=404,
        payload={"message": "Branch not protected"},
    )
    transport.add(
        "GET",
        f"{API}/repos/cloudmentor/already-ok/rulesets?includes_parents=false&per_page=100",
        payload=[],
    )

    plans = build_plans(_client(transport), org="cloudmentor", pull_request=POLICY)
    assert plans[0].action == "unchanged"


def test_apply_plans_creates_managed_ruleset() -> None:
    transport = FakeTransport()
    transport.add(
        "GET",
        f"{API}/orgs/cloudmentor/repos?per_page=100&type=all&sort=full_name",
        payload=[_repo("needs-pr")],
    )
    _add_unprotected_repo(transport, "needs-pr")
    transport.add(
        "GET",
        f"{API}/repos/cloudmentor/needs-pr/rulesets?includes_parents=false&per_page=100",
        payload=[],
    )
    transport.add(
        "POST",
        f"{API}/repos/cloudmentor/needs-pr/rulesets",
        status=201,
        payload={"id": 7, "name": "repo-manager"},
    )

    client = _client(transport)
    plans = build_plans(client, org="cloudmentor", pull_request=POLICY)
    results = apply_plans(client, plans)

    assert results[0].action == "updated"
    post = next(call for call in transport.calls if call[0] == "POST")
    assert post[2] is not None
    body = json.loads(post[2])
    assert body["name"] == "repo-manager"
    assert body["rules"][0]["parameters"]["required_approving_review_count"] == 0

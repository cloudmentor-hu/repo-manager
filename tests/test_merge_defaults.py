"""Tests for merge-default planning and application."""

from __future__ import annotations

from repo_manager.github import GitHubClient
from repo_manager.merge_defaults import apply_plans, build_plans
from repo_manager.models import MergeSettings, MergeSettingsPatch
from tests.conftest import FakeTransport

API = "https://api.github.com"
DESIRED = MergeSettingsPatch(
    values={
        "allow_squash_merge": True,
        "allow_merge_commit": False,
        "allow_rebase_merge": False,
        "delete_branch_on_merge": True,
    }
)
DESIRED_SETTINGS = MergeSettings(
    allow_squash_merge=True,
    allow_merge_commit=False,
    allow_rebase_merge=False,
    delete_branch_on_merge=True,
)


def _client(transport: FakeTransport) -> GitHubClient:
    return GitHubClient(
        token="ghp_testtokenvalue",
        api_base_url=API,
        transport=transport,
        user_agent="repo-manager/test",
    )


def _repo(name: str, **overrides: object) -> dict[str, object]:
    payload: dict[str, object] = {
        "name": name,
        "owner": {"login": "cloudmentor"},
        "archived": False,
        "disabled": False,
        "allow_squash_merge": True,
        "allow_merge_commit": True,
        "allow_rebase_merge": True,
        "delete_branch_on_merge": False,
    }
    payload.update(overrides)
    return payload


def test_build_plans_marks_updates_skips_and_compliant_repos() -> None:
    transport = FakeTransport()
    list_url = f"{API}/orgs/cloudmentor/repos?per_page=100&type=all&sort=full_name"
    transport.add(
        "GET",
        list_url,
        payload=[
            _repo("needs-change"),
            _repo(
                "already-ok",
                allow_merge_commit=False,
                allow_rebase_merge=False,
                delete_branch_on_merge=True,
            ),
            _repo("old-archive", archived=True),
        ],
    )

    plans = build_plans(_client(transport), org="cloudmentor", desired=DESIRED)
    actions = {plan.repository.name: plan.action for plan in plans}

    assert actions == {
        "needs-change": "update",
        "already-ok": "unchanged",
        "old-archive": "skipped",
    }
    update = next(plan for plan in plans if plan.repository.name == "needs-change")
    changed_fields = {change.field for change in update.changes}
    assert changed_fields == {
        "allow_merge_commit",
        "allow_rebase_merge",
        "delete_branch_on_merge",
    }


def test_apply_plans_patches_only_pending_updates() -> None:
    transport = FakeTransport()
    list_url = f"{API}/orgs/cloudmentor/repos?per_page=100&type=all&sort=full_name"
    transport.add("GET", list_url, payload=[_repo("needs-change")])
    transport.add(
        "PATCH",
        f"{API}/repos/cloudmentor/needs-change",
        payload=_repo(
            "needs-change",
            allow_merge_commit=False,
            allow_rebase_merge=False,
            delete_branch_on_merge=True,
        ),
    )
    client = _client(transport)
    plans = build_plans(client, org="cloudmentor", desired=DESIRED)
    results = apply_plans(client, plans, DESIRED)

    assert results[0].action == "updated"
    assert results[0].repository.settings == DESIRED_SETTINGS
    assert [call[0] for call in transport.calls] == ["GET", "PATCH"]
    patch_body = transport.calls[1][2]
    assert patch_body is not None
    assert b"allow_squash_merge" not in patch_body


def test_build_plans_continues_after_repository_inspect_failure() -> None:
    transport = FakeTransport()
    list_url = f"{API}/orgs/cloudmentor/repos?per_page=100&type=all&sort=full_name"
    transport.add(
        "GET",
        list_url,
        payload=[
            {
                "name": "broken",
                "owner": {"login": "cloudmentor"},
                "archived": False,
                "disabled": False,
            },
            _repo("needs-change"),
        ],
    )
    transport.add(
        "GET",
        f"{API}/repos/cloudmentor/broken",
        status=403,
        payload={"message": "Resource not accessible by integration"},
    )

    plans = build_plans(_client(transport), org="cloudmentor", desired=DESIRED)
    actions = {plan.repository.name: plan.action for plan in plans}
    assert actions == {"broken": "failed", "needs-change": "update"}


def test_exclude_list_skips_named_repositories() -> None:
    transport = FakeTransport()
    list_url = f"{API}/orgs/cloudmentor/repos?per_page=100&type=all&sort=full_name"
    transport.add("GET", list_url, payload=[_repo("keep"), _repo("skip-me")])
    plans = build_plans(
        _client(transport),
        org="cloudmentor",
        desired=DESIRED,
        exclude=("skip-me",),
    )
    assert [plan.repository.name for plan in plans] == ["keep"]

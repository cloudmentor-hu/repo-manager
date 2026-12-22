"""Plan and apply configured repository settings across an organization."""

from __future__ import annotations

import logging
from typing import TYPE_CHECKING

from repo_manager.constants import MERGE_METHOD_FIELDS
from repo_manager.errors import GitHubAPIError
from repo_manager.models import (
    MergeSettings,
    MergeSettingsPatch,
    PullRequestPolicy,
    PullRequestState,
    RepoPlan,
    Repository,
    SettingChange,
)
from repo_manager.validation import validate_org_name, validate_repo_name

if TYPE_CHECKING:
    from collections.abc import Iterable, Sequence

    from repo_manager.github import GitHubClient

LOGGER = logging.getLogger("repo_manager")


def build_plans(
    client: GitHubClient,
    *,
    org: str,
    desired: MergeSettingsPatch | None = None,
    pull_request: PullRequestPolicy | None = None,
    repo_filters: Sequence[str] = (),
    exclude: Sequence[str] = (),
    include_archived: bool = False,
) -> list[RepoPlan]:
    """Inspect organization repositories and plan configured updates."""
    org_name = validate_org_name(org)
    selected = {validate_repo_name(name) for name in repo_filters}
    excluded = {validate_repo_name(name) for name in exclude}
    repositories = client.list_org_repositories(org_name)
    if selected:
        repositories = [repo for repo in repositories if repo.name in selected]
        missing = selected.difference({repo.name for repo in repositories})
        if missing:
            missing_list = ", ".join(sorted(missing))
            msg = f"Repositories not found in organization {org_name}: {missing_list}"
            raise GitHubAPIError(msg, status=404)
    if excluded:
        repositories = [repo for repo in repositories if repo.name not in excluded]

    plans: list[RepoPlan] = []
    for listed in repositories:
        try:
            plans.append(
                _plan_repository(
                    client,
                    listed,
                    desired=desired,
                    pull_request=pull_request,
                    include_archived=include_archived,
                )
            )
        except GitHubAPIError as exc:
            LOGGER.exception("Failed to inspect %s", listed.full_name)
            plans.append(
                RepoPlan(
                    repository=listed,
                    action="failed",
                    changes=(),
                    reason=str(exc),
                )
            )
    return plans


def apply_plans(
    client: GitHubClient,
    plans: Iterable[RepoPlan],
    desired: MergeSettingsPatch | None = None,
) -> list[RepoPlan]:
    """Apply planned updates. Unchanged, skipped, and failed plans are preserved."""
    del desired
    results: list[RepoPlan] = []
    for plan in plans:
        if plan.action != "update":
            results.append(plan)
            continue
        try:
            updated = plan.repository
            if plan.merge_patch:
                updated = client.update_merge_settings(
                    plan.repository.owner,
                    plan.repository.name,
                    plan.merge_patch,
                )
            if plan.pull_request is not None:
                client.apply_pull_request_policy(
                    plan.repository.owner,
                    plan.repository.name,
                    plan.pull_request,
                )
        except GitHubAPIError as exc:
            LOGGER.exception("Failed to update %s", plan.repository.full_name)
            results.append(
                RepoPlan(
                    repository=plan.repository,
                    action="failed",
                    changes=plan.changes,
                    reason=str(exc),
                    merge_patch=plan.merge_patch,
                    pull_request=plan.pull_request,
                )
            )
            continue
        results.append(
            RepoPlan(
                repository=updated,
                action="updated",
                changes=plan.changes,
                merge_patch=plan.merge_patch,
                pull_request=plan.pull_request,
            )
        )
    return results


def summarize(plans: Sequence[RepoPlan]) -> dict[str, int]:
    """Count plans by action."""
    counts = {
        "update": 0,
        "updated": 0,
        "unchanged": 0,
        "skipped": 0,
        "failed": 0,
    }
    for plan in plans:
        counts[plan.action] = counts.get(plan.action, 0) + 1
    return counts


def _plan_repository(
    client: GitHubClient,
    listed: Repository,
    *,
    desired: MergeSettingsPatch | None,
    pull_request: PullRequestPolicy | None,
    include_archived: bool,
) -> RepoPlan:
    if listed.disabled:
        return RepoPlan(
            repository=listed,
            action="skipped",
            changes=(),
            reason="repository is disabled",
        )
    if listed.archived and not include_archived:
        return RepoPlan(
            repository=listed,
            action="skipped",
            changes=(),
            reason="repository is archived",
        )

    detailed = listed
    changes: list[SettingChange] = []
    merge_patch: dict[str, bool] | None = None

    if desired is not None:
        detailed, merge_changes, merge_failure = _plan_merge_settings(client, listed, desired)
        if merge_failure is not None:
            return merge_failure
        changes.extend(merge_changes)
        if merge_changes:
            merge_patch = {change.field: bool(change.desired) for change in merge_changes}

    if pull_request is not None:
        detailed, pr_changes, pr_failure = _plan_pull_request(client, detailed, pull_request)
        if pr_failure is not None:
            return pr_failure
        changes.extend(pr_changes)

    if not changes:
        return RepoPlan(repository=detailed, action="unchanged", changes=())
    return RepoPlan(
        repository=detailed,
        action="update",
        changes=tuple(changes),
        merge_patch=merge_patch,
        pull_request=(
            pull_request if any(_is_pull_request_change(change) for change in changes) else None
        ),
    )


def _plan_merge_settings(
    client: GitHubClient,
    listed: Repository,
    desired: MergeSettingsPatch,
) -> tuple[Repository, tuple[SettingChange, ...], RepoPlan | None]:
    detailed = (
        listed
        if listed.settings is not None
        else client.get_repository(
            listed.owner,
            listed.name,
        )
    )
    if detailed.settings is None:
        detailed = client.get_repository(listed.owner, listed.name)

    current = detailed.settings
    if current is None:
        msg = "Cannot diff merge settings because the current values are unavailable."
        raise GitHubAPIError(msg)

    target = current.with_patch(desired.values)
    if not _has_merge_method(target):
        return (
            detailed,
            (),
            RepoPlan(
                repository=detailed,
                action="failed",
                changes=(),
                reason="resulting settings would disable every merge method",
            ),
        )
    return detailed, _diff_settings(current, desired), None


def _plan_pull_request(
    client: GitHubClient,
    listed: Repository,
    desired: PullRequestPolicy,
) -> tuple[Repository, tuple[SettingChange, ...], RepoPlan | None]:
    detailed = listed
    if detailed.default_branch is None:
        detailed = client.get_repository(listed.owner, listed.name)
    branch = detailed.default_branch
    if branch is None:
        return (
            detailed,
            (),
            RepoPlan(
                repository=detailed,
                action="failed",
                changes=(),
                reason="default branch is unavailable",
            ),
        )
    state = client.get_pull_request_state(detailed.owner, detailed.name, branch)
    changes, failure = _diff_pull_request(state, desired)
    if failure is not None:
        return (
            detailed,
            (),
            RepoPlan(
                repository=detailed,
                action="failed",
                changes=(),
                reason=failure,
            ),
        )
    return detailed, changes, None


def _diff_settings(
    current: MergeSettings | None,
    desired: MergeSettingsPatch,
) -> tuple[SettingChange, ...]:
    if current is None:
        msg = "Cannot diff merge settings because the current values are unavailable."
        raise GitHubAPIError(msg)
    current_values = current.as_patch()
    return tuple(
        SettingChange(field=field, current=current_values[field], desired=desired_value)
        for field, desired_value in desired.changed_fields(current).items()
    )


def _diff_pull_request(
    state: PullRequestState,
    desired: PullRequestPolicy,
) -> tuple[tuple[SettingChange, ...], str | None]:
    if (
        desired.required
        and state.blocking_review_count is not None
        and state.blocking_review_count > desired.required_approving_review_count
    ):
        msg = (
            "An existing ruleset or branch protection requires "
            f"{state.blocking_review_count} approving review(s)."
        )
        return (), msg

    changes: list[SettingChange] = []
    if state.required != desired.required:
        changes.append(
            SettingChange(
                field="require_pull_request",
                current=state.required,
                desired=desired.required,
            )
        )
    current_count = state.required_approving_review_count
    if desired.required and current_count != desired.required_approving_review_count:
        changes.append(
            SettingChange(
                field="required_approving_review_count",
                current=current_count,
                desired=desired.required_approving_review_count,
            )
        )
    return tuple(changes), None


def _is_pull_request_change(change: SettingChange) -> bool:
    return change.field in {"require_pull_request", "required_approving_review_count"}


def _has_merge_method(settings: MergeSettings) -> bool:
    values = settings.as_patch()
    return any(values[field] for field in MERGE_METHOD_FIELDS)

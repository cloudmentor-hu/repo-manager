"""Plan and apply configured merge settings across organization repositories."""

from __future__ import annotations

import logging
from typing import TYPE_CHECKING

from repo_manager.constants import MERGE_METHOD_FIELDS
from repo_manager.errors import GitHubAPIError
from repo_manager.models import (
    MergeSettings,
    MergeSettingsPatch,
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
    desired: MergeSettingsPatch,
    repo_filters: Sequence[str] = (),
    exclude: Sequence[str] = (),
    include_archived: bool = False,
) -> list[RepoPlan]:
    """Inspect organization repositories and plan merge-setting updates."""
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
    desired: MergeSettingsPatch,
) -> list[RepoPlan]:
    """Apply planned updates. Unchanged, skipped, and failed plans are preserved."""
    results: list[RepoPlan] = []
    for plan in plans:
        if plan.action != "update":
            results.append(plan)
            continue
        patch = {change.field: change.desired for change in plan.changes}
        if not patch:
            patch = dict(desired.values)
        try:
            updated = client.update_merge_settings(
                plan.repository.owner,
                plan.repository.name,
                patch,
            )
        except GitHubAPIError as exc:
            LOGGER.exception("Failed to update %s", plan.repository.full_name)
            results.append(
                RepoPlan(
                    repository=plan.repository,
                    action="failed",
                    changes=plan.changes,
                    reason=str(exc),
                )
            )
            continue
        results.append(
            RepoPlan(
                repository=updated,
                action="updated",
                changes=plan.changes,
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
    desired: MergeSettingsPatch,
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
        return RepoPlan(
            repository=detailed,
            action="failed",
            changes=(),
            reason="resulting settings would disable every merge method",
        )

    changes = _diff_settings(current, desired)
    if not changes:
        return RepoPlan(repository=detailed, action="unchanged", changes=())
    return RepoPlan(repository=detailed, action="update", changes=changes)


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


def _has_merge_method(settings: MergeSettings) -> bool:
    values = settings.as_patch()
    return any(values[field] for field in MERGE_METHOD_FIELDS)

"""Domain models for repository merge settings."""

from __future__ import annotations

from dataclasses import dataclass
from typing import TYPE_CHECKING

from repo_manager.constants import MERGE_SETTING_FIELDS

if TYPE_CHECKING:
    from collections.abc import Mapping


@dataclass(frozen=True, slots=True)
class MergeSettings:
    """Merge-related repository settings managed by this tool."""

    allow_squash_merge: bool
    allow_merge_commit: bool
    allow_rebase_merge: bool
    delete_branch_on_merge: bool

    def as_patch(self) -> dict[str, bool]:
        """Return the GitHub API payload for these settings."""
        return {
            "allow_squash_merge": self.allow_squash_merge,
            "allow_merge_commit": self.allow_merge_commit,
            "allow_rebase_merge": self.allow_rebase_merge,
            "delete_branch_on_merge": self.delete_branch_on_merge,
        }

    def with_patch(self, patch: Mapping[str, bool]) -> MergeSettings:
        """Return a copy with the provided fields replaced."""
        values = self.as_patch()
        values.update(patch)
        return MergeSettings(
            allow_squash_merge=values["allow_squash_merge"],
            allow_merge_commit=values["allow_merge_commit"],
            allow_rebase_merge=values["allow_rebase_merge"],
            delete_branch_on_merge=values["delete_branch_on_merge"],
        )


@dataclass(frozen=True, slots=True)
class MergeSettingsPatch:
    """Desired merge settings loaded from configuration.

    Only keys present in the configuration are applied. Omitted keys stay unchanged.
    """

    values: Mapping[str, bool]

    def changed_fields(self, current: MergeSettings) -> dict[str, bool]:
        """Return the subset of configured fields that differ from the current state."""
        current_values = current.as_patch()
        return {
            field: desired
            for field, desired in self.values.items()
            if current_values[field] != desired
        }


def merge_settings_from_mapping(values: Mapping[str, bool]) -> MergeSettings:
    """Build merge settings from a complete field mapping."""
    missing = [field for field in MERGE_SETTING_FIELDS if field not in values]
    if missing:
        missing_fields = ", ".join(missing)
        msg = f"Merge settings are missing required fields: {missing_fields}"
        raise ValueError(msg)
    return MergeSettings(
        allow_squash_merge=values["allow_squash_merge"],
        allow_merge_commit=values["allow_merge_commit"],
        allow_rebase_merge=values["allow_rebase_merge"],
        delete_branch_on_merge=values["delete_branch_on_merge"],
    )


@dataclass(frozen=True, slots=True)
class Repository:
    """A GitHub repository and the settings relevant to this tool."""

    owner: str
    name: str
    archived: bool
    disabled: bool
    settings: MergeSettings | None

    @property
    def full_name(self) -> str:
        return f"{self.owner}/{self.name}"


@dataclass(frozen=True, slots=True)
class SettingChange:
    """A single field-level change."""

    field: str
    current: bool
    desired: bool


@dataclass(frozen=True, slots=True)
class RepoPlan:
    """Planned action for one repository."""

    repository: Repository
    action: str
    changes: tuple[SettingChange, ...]
    reason: str | None = None

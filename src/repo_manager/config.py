"""Load and validate the JSON configuration that drives repository updates."""

from __future__ import annotations

import json
import os
from collections.abc import Mapping
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from repo_manager.constants import (
    CONFIG_ENV_VAR,
    DEFAULT_API_BASE_URL,
    DEFAULT_CONFIG_FILENAME,
    DEFAULT_TIMEOUT_SECONDS,
    MAX_APPROVING_REVIEW_COUNT,
    MAX_CONFIG_BYTES,
    MERGE_METHOD_FIELDS,
    MERGE_SETTING_FIELDS,
    MIN_APPROVING_REVIEW_COUNT,
)
from repo_manager.errors import UsageError
from repo_manager.models import MergeSettingsPatch, PullRequestPolicy
from repo_manager.validation import (
    validate_api_base_url,
    validate_org_name,
    validate_repo_name,
    validate_timeout,
)

_TOP_LEVEL_KEYS = frozenset({"github", "selection", "settings"})
_GITHUB_KEYS = frozenset({"organization", "api_url", "timeout_seconds"})
_SELECTION_KEYS = frozenset({"include_archived", "repositories", "exclude"})
_SETTINGS_KEYS = frozenset({"merge", "pull_request"})
_PULL_REQUEST_KEYS = frozenset({"required", "required_approving_review_count"})
_FORBIDDEN_KEYS = frozenset(
    {
        "token",
        "access_token",
        "github_token",
        "gh_token",
        "password",
        "secret",
        "authorization",
    }
)


@dataclass(frozen=True, slots=True)
class AppConfig:
    """Validated runtime configuration."""

    organization: str | None
    api_url: str
    timeout_seconds: float
    include_archived: bool
    repositories: tuple[str, ...]
    exclude: tuple[str, ...]
    merge: MergeSettingsPatch | None
    pull_request: PullRequestPolicy | None
    source: Path


def resolve_config_path(explicit: str | None, *, cwd: Path | None = None) -> Path:
    """Resolve the configuration path from CLI, environment, or the default filename."""
    if explicit:
        return Path(explicit).expanduser()
    env_path = os.environ.get(CONFIG_ENV_VAR, "").strip()
    if env_path:
        return Path(env_path).expanduser()
    base = Path.cwd() if cwd is None else cwd
    return base / DEFAULT_CONFIG_FILENAME


def load_config(path: Path) -> AppConfig:
    """Load a JSON configuration file and reject unsafe or unknown content."""
    resolved = path.expanduser()
    if not resolved.is_file():
        msg = f"Configuration file not found: {resolved}"
        raise UsageError(msg)
    size = resolved.stat().st_size
    if size <= 0:
        msg = f"Configuration file is empty: {resolved}"
        raise UsageError(msg)
    if size > MAX_CONFIG_BYTES:
        msg = f"Configuration file exceeds the {MAX_CONFIG_BYTES} byte limit: {resolved}"
        raise UsageError(msg)

    try:
        raw = resolved.read_bytes()
        payload = json.loads(raw.decode("utf-8"), object_pairs_hook=_object_without_duplicates)
    except UnicodeDecodeError as exc:
        msg = f"Configuration file must be UTF-8 JSON: {resolved}"
        raise UsageError(msg) from exc
    except json.JSONDecodeError as exc:
        msg = f"Configuration file is not valid JSON: {exc.msg}"
        raise UsageError(msg) from exc

    if not isinstance(payload, dict):
        msg = "Configuration root must be a JSON object."
        raise UsageError(msg)
    _reject_forbidden_keys(payload)
    _reject_unknown_keys(payload, _TOP_LEVEL_KEYS, "root")

    github = _require_object(payload, "github", required=False)
    selection = _require_object(payload, "selection", required=False)
    settings = _require_object(payload, "settings", required=True)
    merge = _require_object(settings, "merge", required=False)
    pull_request = _require_object(settings, "pull_request", required=False)

    _reject_unknown_keys(github, _GITHUB_KEYS, "github")
    _reject_unknown_keys(selection, _SELECTION_KEYS, "selection")
    _reject_unknown_keys(settings, _SETTINGS_KEYS, "settings")
    _reject_unknown_keys(merge, frozenset(MERGE_SETTING_FIELDS), "settings.merge")
    _reject_unknown_keys(pull_request, _PULL_REQUEST_KEYS, "settings.pull_request")

    if not merge and not pull_request:
        msg = "settings must contain merge and/or pull_request."
        raise UsageError(msg)

    organization = _optional_org(github.get("organization"))
    api_url = validate_api_base_url(_optional_str(github.get("api_url"), DEFAULT_API_BASE_URL))
    timeout_seconds = validate_timeout(
        _optional_number(github.get("timeout_seconds"), DEFAULT_TIMEOUT_SECONDS)
    )
    include_archived = _optional_bool(selection.get("include_archived"), default=False)
    repositories = _repo_list(selection.get("repositories"), field="selection.repositories")
    exclude = _repo_list(selection.get("exclude"), field="selection.exclude")
    merge_patch = _merge_patch(merge) if merge else None
    pull_request_policy = _pull_request_policy(pull_request) if pull_request else None

    return AppConfig(
        organization=organization,
        api_url=api_url,
        timeout_seconds=timeout_seconds,
        include_archived=include_archived,
        repositories=repositories,
        exclude=exclude,
        merge=merge_patch,
        pull_request=pull_request_policy,
        source=resolved,
    )


def _object_without_duplicates(pairs: list[tuple[str, Any]]) -> dict[str, Any]:
    result: dict[str, Any] = {}
    for key, value in pairs:
        if key in result:
            msg = f"Configuration contains a duplicate key: {key}"
            raise UsageError(msg)
        result[key] = value
    return result


def _reject_forbidden_keys(payload: object, *, path: str = "root") -> None:
    if isinstance(payload, Mapping):
        for key, value in payload.items():
            if str(key).lower() in _FORBIDDEN_KEYS:
                msg = (
                    f"Configuration must not contain secrets ({path}.{key}). "
                    "Provide tokens through GH_TOKEN, GITHUB_TOKEN, or gh auth token."
                )
                raise UsageError(msg)
            _reject_forbidden_keys(value, path=f"{path}.{key}")
    elif isinstance(payload, list):
        for index, item in enumerate(payload):
            _reject_forbidden_keys(item, path=f"{path}[{index}]")


def _reject_unknown_keys(payload: Mapping[str, Any], allowed: frozenset[str], path: str) -> None:
    unknown = sorted(set(payload) - allowed)
    if unknown:
        unknown_keys = ", ".join(unknown)
        msg = f"Unknown configuration key(s) in {path}: {unknown_keys}"
        raise UsageError(msg)


def _require_object(payload: Mapping[str, Any], key: str, *, required: bool) -> dict[str, Any]:
    if key not in payload:
        if required:
            msg = f"Configuration is missing required object: {key}"
            raise UsageError(msg)
        return {}
    value = payload[key]
    if not isinstance(value, dict):
        msg = f"Configuration key {key} must be a JSON object."
        raise UsageError(msg)
    return value


def _optional_org(value: object) -> str | None:
    if value is None:
        return None
    if not isinstance(value, str):
        msg = "github.organization must be a string."
        raise UsageError(msg)
    return validate_org_name(value)


def _optional_str(value: object, default: str) -> str:
    if value is None:
        return default
    if not isinstance(value, str):
        msg = "Configuration string values must be JSON strings."
        raise UsageError(msg)
    return value


def _optional_number(value: object, default: float) -> float:
    if value is None:
        return default
    if isinstance(value, bool) or not isinstance(value, int | float):
        msg = "github.timeout_seconds must be a number."
        raise UsageError(msg)
    return float(value)


def _optional_bool(value: object, *, default: bool) -> bool:
    if value is None:
        return default
    if not isinstance(value, bool):
        msg = "Configuration boolean values must be JSON true or false."
        raise UsageError(msg)
    return value


def _repo_list(value: object, *, field: str) -> tuple[str, ...]:
    if value is None:
        return ()
    if not isinstance(value, list):
        msg = f"{field} must be a JSON array of repository names."
        raise UsageError(msg)
    names: list[str] = []
    seen: set[str] = set()
    for item in value:
        if not isinstance(item, str):
            msg = f"{field} must contain only repository name strings."
            raise UsageError(msg)
        name = validate_repo_name(item)
        if name in seen:
            msg = f"{field} contains a duplicate repository name: {name}"
            raise UsageError(msg)
        seen.add(name)
        names.append(name)
    return tuple(names)


def _merge_patch(payload: Mapping[str, Any]) -> MergeSettingsPatch:
    if not payload:
        msg = "settings.merge must contain at least one merge setting."
        raise UsageError(msg)

    values: dict[str, bool] = {}
    for field in MERGE_SETTING_FIELDS:
        if field not in payload:
            continue
        value = payload[field]
        if not isinstance(value, bool):
            msg = f"settings.merge.{field} must be a JSON boolean."
            raise UsageError(msg)
        values[field] = value

    if all(field in values and values[field] is False for field in MERGE_METHOD_FIELDS):
        msg = "settings.merge must leave at least one merge method enabled."
        raise UsageError(msg)
    return MergeSettingsPatch(values=values)


def _pull_request_policy(payload: Mapping[str, Any]) -> PullRequestPolicy:
    if "required" not in payload:
        msg = "settings.pull_request.required is required."
        raise UsageError(msg)
    required = payload["required"]
    if not isinstance(required, bool):
        msg = "settings.pull_request.required must be a JSON boolean."
        raise UsageError(msg)

    count_value = payload.get("required_approving_review_count", 0)
    if isinstance(count_value, bool) or not isinstance(count_value, int):
        msg = "settings.pull_request.required_approving_review_count must be an integer."
        raise UsageError(msg)
    if not (MIN_APPROVING_REVIEW_COUNT <= count_value <= MAX_APPROVING_REVIEW_COUNT):
        msg = (
            "settings.pull_request.required_approving_review_count must be between "
            f"{MIN_APPROVING_REVIEW_COUNT} and {MAX_APPROVING_REVIEW_COUNT}."
        )
        raise UsageError(msg)
    if not required and count_value != 0:
        msg = (
            "settings.pull_request.required_approving_review_count must be 0 "
            "when pull requests are not required."
        )
        raise UsageError(msg)
    return PullRequestPolicy(required=required, required_approving_review_count=count_value)

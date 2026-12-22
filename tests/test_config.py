"""Tests for JSON configuration loading and validation."""

from __future__ import annotations

import json
from typing import TYPE_CHECKING

import pytest

from repo_manager.config import load_config, resolve_config_path
from repo_manager.errors import UsageError

if TYPE_CHECKING:
    from pathlib import Path


def _write_config(path: Path, payload: object) -> Path:
    path.write_text(json.dumps(payload), encoding="utf-8")
    return path


def _valid_payload() -> dict[str, object]:
    return {
        "github": {"organization": "cloudmentor-hu"},
        "selection": {"include_archived": False, "repositories": [], "exclude": []},
        "settings": {
            "merge": {
                "allow_squash_merge": True,
                "allow_merge_commit": False,
                "allow_rebase_merge": False,
                "delete_branch_on_merge": True,
            }
        },
    }


def test_load_valid_config(tmp_path: Path) -> None:
    config = load_config(_write_config(tmp_path / "repo-manager.json", _valid_payload()))
    assert config.organization == "cloudmentor-hu"
    assert config.merge is not None
    assert config.merge.values["allow_squash_merge"] is True
    assert config.merge.values["delete_branch_on_merge"] is True


def test_partial_merge_settings_are_allowed(tmp_path: Path) -> None:
    payload = _valid_payload()
    payload["settings"] = {"merge": {"delete_branch_on_merge": True}}
    config = load_config(_write_config(tmp_path / "repo-manager.json", payload))
    assert config.merge is not None
    assert config.merge.values == {"delete_branch_on_merge": True}


def test_missing_config_file_is_rejected(tmp_path: Path) -> None:
    with pytest.raises(UsageError, match="not found"):
        load_config(tmp_path / "missing.json")


def test_unknown_keys_are_rejected(tmp_path: Path) -> None:
    payload = _valid_payload()
    payload["extra"] = True
    with pytest.raises(UsageError, match="Unknown configuration key"):
        load_config(_write_config(tmp_path / "repo-manager.json", payload))


def test_duplicate_keys_are_rejected(tmp_path: Path) -> None:
    path = tmp_path / "repo-manager.json"
    path.write_text(
        '{"settings": {"merge": {"allow_squash_merge": true, "allow_squash_merge": false}}}',
        encoding="utf-8",
    )
    with pytest.raises(UsageError, match="duplicate key"):
        load_config(path)


def test_secrets_in_config_are_rejected(tmp_path: Path) -> None:
    payload = _valid_payload()
    payload["github"] = {"organization": "cloudmentor-hu", "token": "ghp_not_allowed"}
    with pytest.raises(UsageError, match="must not contain secrets"):
        load_config(_write_config(tmp_path / "repo-manager.json", payload))


def test_all_merge_methods_disabled_is_rejected(tmp_path: Path) -> None:
    payload = _valid_payload()
    payload["settings"] = {
        "merge": {
            "allow_squash_merge": False,
            "allow_merge_commit": False,
            "allow_rebase_merge": False,
        }
    }
    with pytest.raises(UsageError, match="at least one merge method"):
        load_config(_write_config(tmp_path / "repo-manager.json", payload))


def test_string_booleans_are_rejected(tmp_path: Path) -> None:
    payload = _valid_payload()
    payload["settings"] = {"merge": {"allow_squash_merge": "true"}}
    with pytest.raises(UsageError, match="JSON boolean"):
        load_config(_write_config(tmp_path / "repo-manager.json", payload))


def test_resolve_config_path_prefers_explicit_argument(tmp_path: Path) -> None:
    explicit = tmp_path / "custom.json"
    assert resolve_config_path(str(explicit), cwd=tmp_path) == explicit


def test_pull_request_policy_is_loaded(tmp_path: Path) -> None:
    payload = _valid_payload()
    payload["settings"] = {"pull_request": {"required": True, "required_approving_review_count": 0}}
    config = load_config(_write_config(tmp_path / "repo-manager.json", payload))
    assert config.merge is None
    assert config.pull_request is not None
    assert config.pull_request.required is True
    assert config.pull_request.required_approving_review_count == 0


def test_review_count_out_of_range_is_rejected(tmp_path: Path) -> None:
    payload = _valid_payload()
    payload["settings"] = {
        "pull_request": {"required": True, "required_approving_review_count": 11}
    }
    with pytest.raises(UsageError, match="between 0 and 10"):
        load_config(_write_config(tmp_path / "repo-manager.json", payload))

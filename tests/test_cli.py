"""Tests for CLI validation and dry-run defaults."""

from __future__ import annotations

import json
from typing import TYPE_CHECKING

import pytest

from repo_manager.cli import main

if TYPE_CHECKING:
    from pathlib import Path


def test_help_exits_zero(capsys: pytest.CaptureFixture[str]) -> None:
    with pytest.raises(SystemExit) as exc_info:
        main(["--help"])
    assert exc_info.value.code == 0
    captured = capsys.readouterr()
    assert "dry-run" in captured.out


def test_invalid_org_returns_usage_error(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    config = tmp_path / "repo-manager.json"
    config.write_text(
        json.dumps({"settings": {"merge": {"allow_squash_merge": True}}}),
        encoding="utf-8",
    )
    exit_code = main(["repos", "apply", "--config", str(config), "--org", "bad/org"])
    captured = capsys.readouterr()
    assert exit_code == 2
    assert "Organization name" in captured.err


def test_missing_config_returns_usage_error(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    exit_code = main(["repos", "apply", "--config", str(tmp_path / "missing.json")])
    captured = capsys.readouterr()
    assert exit_code == 2
    assert "not found" in captured.err

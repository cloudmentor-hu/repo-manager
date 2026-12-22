"""Tests for credential resolution."""

from __future__ import annotations

import pytest

from repo_manager.auth import resolve_token
from repo_manager.errors import AuthError, UsageError


def test_prefers_gh_token_over_github_token() -> None:
    token = resolve_token(
        environ={"GH_TOKEN": "ghp_primarytoken", "GITHUB_TOKEN": "ghp_secondarytoken"},
        gh_token_provider=lambda: "ghp_clitokenvalue",
    )
    assert token == "ghp_primarytoken"


def test_falls_back_to_github_token() -> None:
    token = resolve_token(
        environ={"GITHUB_TOKEN": "ghp_secondarytoken"},
        gh_token_provider=lambda: None,
    )
    assert token == "ghp_secondarytoken"


def test_falls_back_to_gh_cli() -> None:
    token = resolve_token(environ={}, gh_token_provider=lambda: "ghp_clitokenvalue")
    assert token == "ghp_clitokenvalue"


def test_missing_token_raises_auth_error() -> None:
    with pytest.raises(AuthError, match="No GitHub token found"):
        resolve_token(environ={}, gh_token_provider=lambda: None)


def test_invalid_env_token_is_rejected() -> None:
    with pytest.raises(UsageError):
        resolve_token(environ={"GH_TOKEN": "bad token"}, gh_token_provider=lambda: None)

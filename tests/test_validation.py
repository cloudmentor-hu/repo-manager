"""Tests for input and URL validation."""

from __future__ import annotations

import pytest

from repo_manager.errors import UsageError
from repo_manager.validation import (
    validate_api_base_url,
    validate_org_name,
    validate_repo_name,
    validate_timeout,
    validate_token,
)


@pytest.mark.parametrize("value", ["cloudmentor", "Cloud-Mentor", "a", "org123"])
def test_validate_org_name_accepts_valid_logins(value: str) -> None:
    assert validate_org_name(value) == value


@pytest.mark.parametrize(
    "value",
    ["", "-leading", "trailing-", "has space", "org/name", "org_name", "a" * 40, "../etc"],
)
def test_validate_org_name_rejects_invalid_logins(value: str) -> None:
    with pytest.raises(UsageError):
        validate_org_name(value)


@pytest.mark.parametrize("value", ["repo", "repo-manager", ".github", "Repo_1.0"])
def test_validate_repo_name_accepts_valid_names(value: str) -> None:
    assert validate_repo_name(value) == value


@pytest.mark.parametrize("value", ["", ".", "..", "repo/name", "repo name", "a" * 101])
def test_validate_repo_name_rejects_invalid_names(value: str) -> None:
    with pytest.raises(UsageError):
        validate_repo_name(value)


def test_validate_token_accepts_printable_token() -> None:
    assert validate_token("ghp_exampletokenvalue") == "ghp_exampletokenvalue"


@pytest.mark.parametrize("value", ["", "short", "token with spaces", "tok\nen"])
def test_validate_token_rejects_invalid_values(value: str) -> None:
    with pytest.raises(UsageError):
        validate_token(value)


def test_validate_api_base_url_defaults_to_github() -> None:
    assert validate_api_base_url(None) == "https://api.github.com"


def test_validate_api_base_url_normalizes_ghes_path() -> None:
    assert (
        validate_api_base_url("https://github.example.com/api/v3/")
        == "https://github.example.com/api/v3"
    )


@pytest.mark.parametrize(
    "value",
    [
        "http://api.github.com",
        "https://user:pass@api.github.com",
        "https://api.github.com?x=1",
        "https://api.github.com#frag",
        "https://api.github.com/../admin",
        "file:///etc/passwd",
    ],
)
def test_validate_api_base_url_rejects_unsafe_urls(value: str) -> None:
    with pytest.raises(UsageError):
        validate_api_base_url(value)


def test_validate_timeout_bounds() -> None:
    assert validate_timeout(30) == 30
    with pytest.raises(UsageError):
        validate_timeout(0)
    with pytest.raises(UsageError):
        validate_timeout(121)

"""Resolve GitHub credentials without accepting tokens on the command line."""

from __future__ import annotations

import os
import shutil
import subprocess
from collections.abc import Callable, Mapping

from repo_manager.constants import TOKEN_ENV_VARS
from repo_manager.errors import AuthError
from repo_manager.validation import validate_token

GhTokenProvider = Callable[[], str | None]


def resolve_token(
    *,
    environ: Mapping[str, str] | None = None,
    gh_token_provider: GhTokenProvider | None = None,
) -> str:
    """Return a GitHub token from the environment or the GitHub CLI.

    Tokens are never read from command-line arguments, which would leak them
    through process listings and shell history.
    """
    env = os.environ if environ is None else environ
    for name in TOKEN_ENV_VARS:
        candidate = env.get(name, "").strip()
        if candidate:
            return validate_token(candidate)

    provider = read_gh_cli_token if gh_token_provider is None else gh_token_provider
    gh_token = provider()
    if gh_token:
        return validate_token(gh_token)

    msg = (
        "No GitHub token found. Set GH_TOKEN or GITHUB_TOKEN, or authenticate "
        "with the GitHub CLI (`gh auth login`)."
    )
    raise AuthError(msg)


def read_gh_cli_token() -> str | None:
    """Read a token from `gh auth token` when the GitHub CLI is installed."""
    gh_path = shutil.which("gh")
    if gh_path is None:
        return None

    try:
        completed = subprocess.run(  # noqa: S603
            [gh_path, "auth", "token"],
            check=False,
            capture_output=True,
            text=True,
            timeout=10,
            stdin=subprocess.DEVNULL,
        )
    except (OSError, subprocess.TimeoutExpired):
        return None

    if completed.returncode != 0:
        return None
    token = completed.stdout.strip()
    return token or None

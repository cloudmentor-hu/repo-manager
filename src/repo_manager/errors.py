"""Application error types and process exit codes."""

from __future__ import annotations


class RepoManagerError(Exception):
    """Base error for expected, user-facing failures."""

    exit_code = 1


class UsageError(RepoManagerError):
    """Invalid CLI input or unsafe invocation."""

    exit_code = 2


class AuthError(RepoManagerError):
    """Missing or unusable GitHub credentials."""

    exit_code = 3


class GitHubAPIError(RepoManagerError):
    """GitHub API request failed."""

    exit_code = 1

    def __init__(self, message: str, *, status: int | None = None) -> None:
        super().__init__(message)
        self.status = status


class TransportError(RepoManagerError):
    """Network, TLS, or response-handling failure."""

    exit_code = 1

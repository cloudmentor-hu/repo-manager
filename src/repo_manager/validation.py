"""Strict validation for CLI input, GitHub identifiers, and API URLs."""

from __future__ import annotations

import ipaddress
import re
from urllib.parse import urlparse

from repo_manager.constants import (
    DEFAULT_API_BASE_URL,
    MAX_BRANCH_NAME_LENGTH,
    MAX_TCP_PORT,
    MAX_TIMEOUT_SECONDS,
    MIN_PRINTABLE_ORD,
    MIN_TCP_PORT,
)
from repo_manager.errors import UsageError

# GitHub login: alphanumeric or single hyphens, 1-39 chars, no leading/trailing hyphen.
_ORG_RE = re.compile(r"^[A-Za-z0-9](?:[A-Za-z0-9]|-(?=[A-Za-z0-9])){0,38}$")
# Repository names: letters, digits, hyphen, underscore, period; 1-100 chars.
_REPO_RE = re.compile(r"^[A-Za-z0-9._-]{1,100}$")
_TOKEN_RE = re.compile(r"^[\x21-\x7E]{8,255}$")
_HOSTNAME_RE = re.compile(
    r"^(?=.{1,253}$)(?!-)[A-Za-z0-9-]{1,63}(?<!-)(?:\.(?!-)[A-Za-z0-9-]{1,63}(?<!-))*$"
)


def validate_org_name(value: str) -> str:
    """Validate a GitHub organization login."""
    org = value.strip()
    if not _ORG_RE.fullmatch(org):
        msg = (
            "Organization name must be 1-39 characters and contain only "
            "letters, digits, or single hyphens."
        )
        raise UsageError(msg)
    return org


def validate_repo_name(value: str) -> str:
    """Validate a GitHub repository name."""
    repo = value.strip()
    if repo in {".", ".."} or not _REPO_RE.fullmatch(repo):
        msg = (
            "Repository name must be 1-100 characters and contain only "
            "letters, digits, hyphens, underscores, or periods."
        )
        raise UsageError(msg)
    return repo


def validate_branch_name(value: str) -> str:
    """Validate a Git branch name before it is placed in an API path."""
    branch = value.strip()
    if (
        not branch
        or len(branch) > MAX_BRANCH_NAME_LENGTH
        or branch.startswith("/")
        or branch.endswith("/")
        or ".." in branch
        or any(
            ord(char) < MIN_PRINTABLE_ORD or char in {" ", "~", "^", ":", "?", "*", "[", "\\"}
            for char in branch
        )
    ):
        msg = "Branch name is missing or contains unsafe characters."
        raise UsageError(msg)
    return branch


def validate_token(value: str) -> str:
    """Validate a GitHub token without echoing it."""
    token = value.strip()
    if not _TOKEN_RE.fullmatch(token):
        msg = "GitHub token is missing or has an invalid format."
        raise UsageError(msg)
    return token


def validate_timeout(value: float) -> float:
    """Validate the HTTP timeout."""
    if value <= 0 or value > MAX_TIMEOUT_SECONDS:
        msg = f"Timeout must be greater than 0 and at most {MAX_TIMEOUT_SECONDS:.0f} seconds."
        raise UsageError(msg)
    return value


def validate_api_base_url(value: str | None) -> str:
    """Validate and normalize a GitHub API base URL.

    Only HTTPS URLs without credentials, query strings, or fragments are accepted.
    """
    raw = (value or DEFAULT_API_BASE_URL).strip()
    parsed = urlparse(raw)
    if parsed.scheme != "https":
        msg = "GitHub API URL must use HTTPS."
        raise UsageError(msg)
    if parsed.username is not None or parsed.password is not None:
        msg = "GitHub API URL must not contain credentials."
        raise UsageError(msg)
    if parsed.query or parsed.fragment:
        msg = "GitHub API URL must not contain a query string or fragment."
        raise UsageError(msg)
    hostname = parsed.hostname
    if hostname is None or not _is_valid_hostname(hostname):
        msg = "GitHub API URL must contain a valid hostname."
        raise UsageError(msg)
    if parsed.port is not None and not (MIN_TCP_PORT <= parsed.port <= MAX_TCP_PORT):
        msg = "GitHub API URL contains an invalid port."
        raise UsageError(msg)

    path = parsed.path.rstrip("/")
    if path in {"", "/"}:
        path = ""
    elif not path.startswith("/") or ".." in path.split("/"):
        msg = "GitHub API URL contains an invalid path."
        raise UsageError(msg)

    netloc = hostname if parsed.port is None else f"{hostname}:{parsed.port}"
    return f"https://{netloc}{path}"


def origin_of(url: str) -> tuple[str, str, int]:
    """Return the HTTPS origin of a URL as (scheme, hostname, port)."""
    parsed = urlparse(url)
    hostname = parsed.hostname
    if parsed.scheme != "https" or hostname is None:
        msg = "URL must be an absolute HTTPS URL."
        raise UsageError(msg)
    port = parsed.port or 443
    return (parsed.scheme, hostname.lower(), port)


def _is_valid_hostname(hostname: str) -> bool:
    try:
        ipaddress.ip_address(hostname)
    except ValueError:
        return bool(_HOSTNAME_RE.fullmatch(hostname))
    return True

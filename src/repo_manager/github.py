"""GitHub REST API client with strict URL, pagination, and secret handling."""

from __future__ import annotations

import json
import logging
import time
from typing import TYPE_CHECKING, Any
from urllib.parse import quote, urljoin

from repo_manager.constants import (
    DEFAULT_TIMEOUT_SECONDS,
    GITHUB_API_VERSION,
    HTTP_ERROR_MIN,
    HTTP_FORBIDDEN,
    HTTP_TOO_MANY_REQUESTS,
    MAX_PAGES,
    MAX_RATE_LIMIT_RETRIES,
    MAX_RATE_LIMIT_SLEEP_SECONDS,
    MAX_REDIRECTS,
    USER_AGENT_PRODUCT,
)
from repo_manager.errors import GitHubAPIError, TransportError
from repo_manager.http import HttpResponse, HttpTransport, parse_next_link
from repo_manager.models import MergeSettings, Repository
from repo_manager.redact import redact_text
from repo_manager.validation import origin_of, validate_org_name, validate_repo_name

if TYPE_CHECKING:
    from collections.abc import Mapping

LOGGER = logging.getLogger("repo_manager")


class GitHubClient:
    """Authenticated GitHub API client."""

    def __init__(
        self,
        *,
        token: str,
        api_base_url: str,
        transport: HttpTransport,
        timeout: float = DEFAULT_TIMEOUT_SECONDS,
        user_agent: str,
    ) -> None:
        self._token = token
        self._api_base_url = api_base_url.rstrip("/")
        self._transport = transport
        self._timeout = timeout
        self._user_agent = user_agent
        self._origin = origin_of(self._api_base_url + "/")

    def list_org_repositories(self, org: str) -> list[Repository]:
        """List repositories in an organization, following same-origin pagination."""
        org_name = validate_org_name(org)
        path = f"/orgs/{quote(org_name, safe='')}/repos?per_page=100&type=all&sort=full_name"
        repositories: list[Repository] = []
        next_url: str | None = self._url(path)
        pages = 0

        while next_url is not None:
            pages += 1
            if pages > MAX_PAGES:
                msg = "Exceeded the maximum number of paginated GitHub API pages."
                raise TransportError(msg)
            response = self._request("GET", next_url)
            payload = _parse_json(response)
            if not isinstance(payload, list):
                msg = "GitHub organization repository listing returned an unexpected payload."
                raise GitHubAPIError(msg, status=response.status)
            repositories.extend(_repository_from_list_item(item, org_name) for item in payload)
            next_url = parse_next_link(
                response.headers.get("link"),
                expected_origin=self._origin,
            )
        return repositories

    def get_repository(self, owner: str, repo: str) -> Repository:
        """Fetch a repository, including merge settings."""
        owner_name = validate_org_name(owner)
        repo_name = validate_repo_name(repo)
        path = f"/repos/{quote(owner_name, safe='')}/{quote(repo_name, safe='')}"
        response = self._request("GET", self._url(path))
        payload = _parse_json(response)
        if not isinstance(payload, dict):
            msg = "GitHub repository response was not an object."
            raise GitHubAPIError(msg, status=response.status)
        return _repository_from_detail(payload, owner_name, repo_name)

    def update_merge_settings(
        self,
        owner: str,
        repo: str,
        patch: Mapping[str, bool],
    ) -> Repository:
        """Update only the merge settings provided in the patch."""
        owner_name = validate_org_name(owner)
        repo_name = validate_repo_name(repo)
        path = f"/repos/{quote(owner_name, safe='')}/{quote(repo_name, safe='')}"
        body = json.dumps(dict(patch), separators=(",", ":")).encode("utf-8")
        response = self._request("PATCH", self._url(path), body=body)
        payload = _parse_json(response)
        if not isinstance(payload, dict):
            msg = "GitHub repository update returned an unexpected payload."
            raise GitHubAPIError(msg, status=response.status)
        return _repository_from_detail(payload, owner_name, repo_name)

    def _url(self, path: str) -> str:
        if not path.startswith("/"):
            msg = "API path must be absolute."
            raise TransportError(msg)
        return urljoin(self._api_base_url + "/", path.lstrip("/"))

    def _request(self, method: str, url: str, *, body: bytes | None = None) -> HttpResponse:
        headers = {
            "Accept": "application/vnd.github+json",
            "Authorization": f"Bearer {self._token}",
            "X-GitHub-Api-Version": GITHUB_API_VERSION,
            "User-Agent": self._user_agent,
        }
        if body is not None:
            headers["Content-Type"] = "application/json"

        current_url = url
        redirects = 0
        attempt = 0
        while True:
            LOGGER.debug("GitHub API %s %s", method, _safe_url_for_log(current_url))
            response = self._transport.request(
                method,
                current_url,
                headers=headers,
                body=body,
                timeout=self._timeout,
            )
            if response.status in {301, 302, 307, 308}:
                redirects += 1
                current_url = self._redirect_target(response, redirects)
                continue
            if self._should_retry_rate_limit(response) and attempt < MAX_RATE_LIMIT_RETRIES:
                delay = _rate_limit_delay(response, attempt)
                LOGGER.warning("GitHub rate limit reached; retrying in %.1f seconds.", delay)
                time.sleep(delay)
                attempt += 1
                continue
            if response.status >= HTTP_ERROR_MIN:
                raise GitHubAPIError(
                    _error_message(response, self._token),
                    status=response.status,
                )
            return response

    def _redirect_target(self, response: HttpResponse, redirects: int) -> str:
        if redirects > MAX_REDIRECTS:
            msg = "Exceeded the maximum number of GitHub API redirects."
            raise TransportError(msg)
        location = response.headers.get("location")
        if not location:
            msg = "GitHub API redirect was missing a Location header."
            raise TransportError(msg)
        target = urljoin(response.url, location)
        if origin_of(target) != self._origin:
            msg = "Refusing to follow a redirect that is not on the GitHub API origin."
            raise TransportError(msg)
        return target

    def _should_retry_rate_limit(self, response: HttpResponse) -> bool:
        if response.status == HTTP_TOO_MANY_REQUESTS:
            return True
        if response.status != HTTP_FORBIDDEN:
            return False
        remaining = response.headers.get("x-ratelimit-remaining")
        if remaining == "0":
            return True
        body = response.body.decode("utf-8", errors="replace").lower()
        return "rate limit" in body or "secondary rate limit" in body


def default_user_agent(version: str) -> str:
    """Return a stable User-Agent string."""
    return f"{USER_AGENT_PRODUCT}/{version}"


def _parse_json(response: HttpResponse) -> Any:
    if not response.body:
        msg = "GitHub API returned an empty response body."
        raise GitHubAPIError(msg, status=response.status)
    try:
        return json.loads(response.body.decode("utf-8"))
    except (UnicodeDecodeError, json.JSONDecodeError) as exc:
        msg = "GitHub API returned invalid JSON."
        raise GitHubAPIError(msg, status=response.status) from exc


def _repository_from_list_item(item: object, org: str) -> Repository:
    if not isinstance(item, dict):
        msg = "GitHub repository listing contained a non-object item."
        raise GitHubAPIError(msg)
    name = item.get("name")
    if not isinstance(name, str):
        msg = "GitHub repository listing item is missing a name."
        raise GitHubAPIError(msg)
    repo_name = validate_repo_name(name)
    owner = _owner_login(item, org)
    return Repository(
        owner=owner,
        name=repo_name,
        archived=bool(item.get("archived", False)),
        disabled=bool(item.get("disabled", False)),
        settings=_settings_from_payload(item),
    )


def _repository_from_detail(payload: Mapping[str, Any], owner: str, repo: str) -> Repository:
    name = payload.get("name")
    repo_name = validate_repo_name(name) if isinstance(name, str) else repo
    owner_name = _owner_login(payload, owner)
    settings = _settings_from_payload(payload)
    if settings is None:
        msg = (
            f"Merge settings for {owner_name}/{repo_name} are unavailable. "
            "The token needs contents read and write permission."
        )
        raise GitHubAPIError(msg)
    return Repository(
        owner=owner_name,
        name=repo_name,
        archived=bool(payload.get("archived", False)),
        disabled=bool(payload.get("disabled", False)),
        settings=settings,
    )


def _owner_login(payload: Mapping[str, Any], fallback: str) -> str:
    owner = payload.get("owner")
    if isinstance(owner, dict):
        login = owner.get("login")
        if isinstance(login, str):
            return validate_org_name(login)
    return fallback


def _settings_from_payload(payload: Mapping[str, Any]) -> MergeSettings | None:
    keys = (
        "allow_squash_merge",
        "allow_merge_commit",
        "allow_rebase_merge",
        "delete_branch_on_merge",
    )
    values: list[bool] = []
    for key in keys:
        value = payload.get(key)
        if not isinstance(value, bool):
            return None
        values.append(value)
    return MergeSettings(
        allow_squash_merge=values[0],
        allow_merge_commit=values[1],
        allow_rebase_merge=values[2],
        delete_branch_on_merge=values[3],
    )


def _error_message(response: HttpResponse, token: str) -> str:
    detail = ""
    try:
        payload = json.loads(response.body.decode("utf-8"))
    except (UnicodeDecodeError, json.JSONDecodeError):
        payload = None
    if isinstance(payload, dict):
        message = payload.get("message")
        if isinstance(message, str):
            detail = f": {message}"
    text = f"GitHub API request failed with HTTP {response.status}{detail}"
    return redact_text(text, (token,))


def _rate_limit_delay(response: HttpResponse, attempt: int) -> float:
    retry_after = response.headers.get("retry-after")
    if retry_after is not None:
        try:
            delay = float(retry_after)
        except ValueError:
            delay = 2.0**attempt
    else:
        delay = 2.0**attempt
    return min(max(delay, 1.0), MAX_RATE_LIMIT_SLEEP_SECONDS)


def _safe_url_for_log(url: str) -> str:
    return url.split("?", maxsplit=1)[0]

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
    HTTP_NOT_FOUND,
    HTTP_TOO_MANY_REQUESTS,
    MANAGED_RULESET_NAME,
    MAX_PAGES,
    MAX_RATE_LIMIT_RETRIES,
    MAX_RATE_LIMIT_SLEEP_SECONDS,
    MAX_REDIRECTS,
    USER_AGENT_PRODUCT,
)
from repo_manager.errors import GitHubAPIError, TransportError
from repo_manager.http import HttpResponse, HttpTransport, parse_next_link
from repo_manager.models import (
    MergeSettings,
    PullRequestPolicy,
    PullRequestState,
    Repository,
    RulesetSummary,
    managed_ruleset_payload,
)
from repo_manager.redact import redact_text
from repo_manager.validation import (
    origin_of,
    validate_branch_name,
    validate_org_name,
    validate_repo_name,
)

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

    def get_pull_request_state(self, owner: str, repo: str, branch: str) -> PullRequestState:
        """Return the effective pull-request protection for a branch."""
        owner_name = validate_org_name(owner)
        repo_name = validate_repo_name(repo)
        branch_name = validate_branch_name(branch)
        rules = self._get_branch_rules(owner_name, repo_name, branch_name)
        classic_count = self._classic_review_count(owner_name, repo_name, branch_name)
        managed = self._find_managed_ruleset(owner_name, repo_name)

        pull_request_rules = [rule for rule in rules if rule.get("type") == "pull_request"]
        review_counts = [
            count
            for rule in pull_request_rules
            if (count := _review_count_from_rule(rule)) is not None
        ]
        if classic_count is not None:
            review_counts.append(classic_count)

        required = bool(pull_request_rules) or classic_count is not None
        effective_count = max(review_counts) if review_counts else (0 if required else None)
        blocking = None
        if effective_count is not None and managed is not None:
            managed_count = _managed_review_count(managed)
            if managed_count is not None and effective_count > managed_count:
                blocking = effective_count
        elif effective_count not in {None, 0} and managed is None and required:
            blocking = effective_count

        return PullRequestState(
            required=required,
            required_approving_review_count=effective_count,
            managed_ruleset_id=None if managed is None else managed.ruleset_id,
            blocking_review_count=blocking,
        )

    def apply_pull_request_policy(
        self,
        owner: str,
        repo: str,
        policy: PullRequestPolicy,
    ) -> None:
        """Create or update the managed ruleset for the configured pull-request policy."""
        owner_name = validate_org_name(owner)
        repo_name = validate_repo_name(repo)
        managed = self._find_managed_ruleset(owner_name, repo_name)
        payload = managed_ruleset_payload(policy)
        body = json.dumps(payload, separators=(",", ":")).encode("utf-8")
        if managed is None:
            if not policy.required:
                return
            path = f"/repos/{quote(owner_name, safe='')}/{quote(repo_name, safe='')}/rulesets"
            self._request("POST", self._url(path), body=body)
            return
        path = (
            f"/repos/{quote(owner_name, safe='')}/{quote(repo_name, safe='')}"
            f"/rulesets/{managed.ruleset_id}"
        )
        self._request("PUT", self._url(path), body=body)

    def _get_branch_rules(
        self,
        owner: str,
        repo: str,
        branch: str,
    ) -> list[dict[str, Any]]:
        path = (
            f"/repos/{quote(owner, safe='')}/{quote(repo, safe='')}"
            f"/rules/branches/{quote(branch, safe='')}"
        )
        response = self._request("GET", self._url(path), allow_not_found=True)
        if response.status == HTTP_NOT_FOUND:
            return []
        payload = _parse_json(response)
        if not isinstance(payload, list):
            msg = "GitHub branch rules response was not a list."
            raise GitHubAPIError(msg, status=response.status)
        return [item for item in payload if isinstance(item, dict)]

    def _classic_review_count(self, owner: str, repo: str, branch: str) -> int | None:
        path = (
            f"/repos/{quote(owner, safe='')}/{quote(repo, safe='')}"
            f"/branches/{quote(branch, safe='')}/protection"
        )
        response = self._request("GET", self._url(path), allow_not_found=True)
        if response.status == HTTP_NOT_FOUND:
            return None
        payload = _parse_json(response)
        if not isinstance(payload, dict):
            return None
        reviews = payload.get("required_pull_request_reviews")
        if not isinstance(reviews, dict):
            return None
        count = reviews.get("required_approving_review_count")
        return count if isinstance(count, int) else 0

    def _find_managed_ruleset(self, owner: str, repo: str) -> RulesetSummary | None:
        path = (
            f"/repos/{quote(owner, safe='')}/{quote(repo, safe='')}"
            "/rulesets?includes_parents=false&per_page=100"
        )
        response = self._request("GET", self._url(path))
        payload = _parse_json(response)
        if not isinstance(payload, list):
            msg = "GitHub ruleset listing returned an unexpected payload."
            raise GitHubAPIError(msg, status=response.status)
        for item in payload:
            if not isinstance(item, dict) or item.get("name") != MANAGED_RULESET_NAME:
                continue
            ruleset_id = item.get("id")
            if not isinstance(ruleset_id, int):
                continue
            return self._get_ruleset(owner, repo, ruleset_id)
        return None

    def _get_ruleset(self, owner: str, repo: str, ruleset_id: int) -> RulesetSummary:
        path = f"/repos/{quote(owner, safe='')}/{quote(repo, safe='')}/rulesets/{ruleset_id}"
        response = self._request("GET", self._url(path))
        payload = _parse_json(response)
        if not isinstance(payload, dict):
            msg = "GitHub ruleset response was not an object."
            raise GitHubAPIError(msg, status=response.status)
        rules = payload.get("rules")
        parsed_rules = (
            tuple(rule for rule in rules if isinstance(rule, dict))
            if isinstance(rules, list)
            else ()
        )
        name = payload.get("name")
        enforcement = payload.get("enforcement")
        return RulesetSummary(
            ruleset_id=ruleset_id,
            name=name if isinstance(name, str) else MANAGED_RULESET_NAME,
            enforcement=enforcement if isinstance(enforcement, str) else "disabled",
            rules=parsed_rules,
        )

    def _url(self, path: str) -> str:
        if not path.startswith("/"):
            msg = "API path must be absolute."
            raise TransportError(msg)
        return urljoin(self._api_base_url + "/", path.lstrip("/"))

    def _request(
        self,
        method: str,
        url: str,
        *,
        body: bytes | None = None,
        allow_not_found: bool = False,
    ) -> HttpResponse:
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
            if allow_not_found and response.status == HTTP_NOT_FOUND:
                return response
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
        default_branch=_default_branch(item),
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
        default_branch=_default_branch(payload),
        settings=settings,
    )


def _owner_login(payload: Mapping[str, Any], fallback: str) -> str:
    owner = payload.get("owner")
    if isinstance(owner, dict):
        login = owner.get("login")
        if isinstance(login, str):
            return validate_org_name(login)
    return fallback


def _default_branch(payload: Mapping[str, Any]) -> str | None:
    value = payload.get("default_branch")
    if not isinstance(value, str) or not value:
        return None
    return validate_branch_name(value)


def _review_count_from_rule(rule: Mapping[str, Any]) -> int | None:
    parameters = rule.get("parameters")
    if not isinstance(parameters, dict):
        return 0
    count = parameters.get("required_approving_review_count")
    return count if isinstance(count, int) else 0


def _managed_review_count(ruleset: RulesetSummary) -> int | None:
    if ruleset.enforcement != "active":
        return None
    for rule in ruleset.rules:
        if rule.get("type") == "pull_request":
            return _review_count_from_rule(rule)
    return None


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

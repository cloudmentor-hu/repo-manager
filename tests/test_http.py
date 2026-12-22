"""Tests for pagination and origin checks."""

from __future__ import annotations

import pytest

from repo_manager.errors import TransportError, UsageError
from repo_manager.http import UrllibTransport, _NoRedirectHandler, parse_next_link
from repo_manager.validation import origin_of

ORIGIN = origin_of("https://api.github.com/")


def test_parse_next_link_returns_same_origin_url() -> None:
    header = (
        '<https://api.github.com/organizations/1/repos?page=2>; rel="next", '
        '<https://api.github.com/organizations/1/repos?page=5>; rel="last"'
    )
    assert parse_next_link(header, expected_origin=ORIGIN) == (
        "https://api.github.com/organizations/1/repos?page=2"
    )


def test_parse_next_link_returns_none_without_next() -> None:
    header = '<https://api.github.com/organizations/1/repos?page=1>; rel="prev"'
    assert parse_next_link(header, expected_origin=ORIGIN) is None


def test_parse_next_link_rejects_off_origin_url() -> None:
    header = '<https://evil.example/steal>; rel="next"'
    with pytest.raises(TransportError, match="not on the GitHub API origin"):
        parse_next_link(header, expected_origin=ORIGIN)


def test_origin_of_rejects_http() -> None:
    with pytest.raises(UsageError):
        origin_of("http://api.github.com/orgs")


def test_urllib_transport_rejects_http_urls() -> None:
    transport = UrllibTransport()
    with pytest.raises(UsageError, match="HTTPS"):
        transport.request(
            "GET",
            "http://api.github.com/orgs/cloudmentor/repos",
            headers={},
            body=None,
            timeout=1,
        )


def test_redirect_handler_does_not_follow() -> None:
    assert _NoRedirectHandler().redirect_request() is None

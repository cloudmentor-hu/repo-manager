"""Shared test fakes."""

from __future__ import annotations

import json
from typing import TYPE_CHECKING
from urllib.parse import urlparse

import pytest

from repo_manager.http import HttpResponse

if TYPE_CHECKING:
    from collections.abc import Mapping


class FakeTransport:
    """In-memory HTTP transport for GitHub client tests."""

    def __init__(self) -> None:
        self.calls: list[tuple[str, str, bytes | None]] = []
        self._routes: dict[tuple[str, str], HttpResponse | list[HttpResponse]] = {}

    def add(
        self,
        method: str,
        url: str,
        *,
        status: int = 200,
        payload: object | None = None,
        headers: Mapping[str, str] | None = None,
        body: bytes | None = None,
    ) -> None:
        encoded = body
        if encoded is None:
            encoded = b"" if payload is None else json.dumps(payload).encode("utf-8")
        response = HttpResponse(
            status=status,
            headers={key.lower(): value for key, value in (headers or {}).items()},
            body=encoded,
            url=url,
        )
        key = (method.upper(), url)
        existing = self._routes.get(key)
        if existing is None:
            self._routes[key] = response
        elif isinstance(existing, list):
            existing.append(response)
        else:
            self._routes[key] = [existing, response]

    def request(
        self,
        method: str,
        url: str,
        *,
        headers: Mapping[str, str],
        body: bytes | None,
        timeout: float,
    ) -> HttpResponse:
        del headers, timeout
        self.calls.append((method.upper(), url, body))
        key = (method.upper(), url)
        stored = self._routes.get(key)
        if stored is None:
            parsed = urlparse(url)
            msg = f"No fake route for {method} {parsed.path}"
            raise AssertionError(msg)
        if isinstance(stored, list):
            if not stored:
                msg = f"Fake route exhausted for {method} {url}"
                raise AssertionError(msg)
            return stored.pop(0)
        return stored


@pytest.fixture
def fake_transport() -> FakeTransport:
    return FakeTransport()

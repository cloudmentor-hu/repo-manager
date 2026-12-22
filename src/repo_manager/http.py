"""HTTPS transport with TLS verification, timeouts, and response limits."""

from __future__ import annotations

import ssl
import urllib.error
import urllib.request
from dataclasses import dataclass
from typing import TYPE_CHECKING, Protocol
from urllib.parse import urlparse

from repo_manager.constants import MAX_RESPONSE_BYTES
from repo_manager.errors import TransportError
from repo_manager.validation import origin_of

if TYPE_CHECKING:
    from collections.abc import Mapping


@dataclass(frozen=True, slots=True)
class HttpResponse:
    """Minimal HTTP response used by the GitHub client."""

    status: int
    headers: Mapping[str, str]
    body: bytes
    url: str


class HttpTransport(Protocol):
    """Protocol for injectable HTTP transports."""

    def request(
        self,
        method: str,
        url: str,
        *,
        headers: Mapping[str, str],
        body: bytes | None,
        timeout: float,
    ) -> HttpResponse:
        """Perform a single HTTP request and return the response."""


class _NoRedirectHandler(urllib.request.HTTPRedirectHandler):
    """Disable automatic redirects so the client can enforce same-origin checks."""

    def redirect_request(self, *args: object, **kwargs: object) -> None:
        del args, kwargs


class UrllibTransport:
    """Production HTTPS transport based on the Python standard library."""

    def __init__(self) -> None:
        self._ssl_context = ssl.create_default_context()
        self._opener = urllib.request.OpenerDirector()
        self._opener.add_handler(urllib.request.HTTPSHandler(context=self._ssl_context))
        self._opener.add_handler(_NoRedirectHandler())
        self._opener.add_handler(urllib.request.HTTPDefaultErrorHandler())
        self._opener.add_handler(urllib.request.HTTPErrorProcessor())
        self._opener.add_handler(urllib.request.UnknownHandler())

    def request(
        self,
        method: str,
        url: str,
        *,
        headers: Mapping[str, str],
        body: bytes | None,
        timeout: float,
    ) -> HttpResponse:
        origin_of(url)
        request = urllib.request.Request(  # noqa: S310
            url,
            data=body,
            method=method,
            headers=dict(headers),
        )
        try:
            with self._opener.open(request, timeout=timeout) as response:
                return HttpResponse(
                    status=int(response.status),
                    headers=_normalize_headers(response.headers),
                    body=_read_limited(response),
                    url=_response_url(response, url),
                )
        except urllib.error.HTTPError as exc:
            return HttpResponse(
                status=int(exc.code),
                headers=_normalize_headers(exc.headers),
                body=_read_limited(exc),
                url=_response_url(exc, url),
            )
        except urllib.error.URLError as exc:
            msg = f"HTTPS request failed: {exc.reason}"
            raise TransportError(msg) from exc
        except TimeoutError as exc:
            msg = "HTTPS request timed out."
            raise TransportError(msg) from exc


def parse_next_link(
    link_header: str | None, *, expected_origin: tuple[str, str, int]
) -> str | None:
    """Parse a GitHub Link header and return a same-origin next URL."""
    if not link_header:
        return None

    for part in link_header.split(","):
        section = part.strip()
        if 'rel="next"' not in section and "rel=next" not in section:
            continue
        start = section.find("<")
        end = section.find(">")
        if start == -1 or end == -1 or end <= start + 1:
            msg = "GitHub pagination Link header is malformed."
            raise TransportError(msg)
        next_url = section[start + 1 : end]
        if origin_of(next_url) != expected_origin:
            msg = "Refusing to follow a pagination URL that is not on the GitHub API origin."
            raise TransportError(msg)
        parsed = urlparse(next_url)
        if parsed.username or parsed.password or parsed.fragment:
            msg = "Refusing to follow an unsafe pagination URL."
            raise TransportError(msg)
        return next_url
    return None


def _normalize_headers(raw_headers: object) -> dict[str, str]:
    headers: dict[str, str] = {}
    items = getattr(raw_headers, "items", None)
    if not callable(items):
        return headers
    for key, value in items():
        headers[str(key).lower()] = str(value)
    return headers


def _response_url(response: object, fallback: str) -> str:
    url = getattr(response, "url", None)
    if isinstance(url, str) and url:
        return url
    return fallback


def _read_limited(response: object) -> bytes:
    read = getattr(response, "read", None)
    if not callable(read):
        msg = "HTTP response body could not be read."
        raise TransportError(msg)

    chunks: list[bytes] = []
    total = 0
    while True:
        chunk = read(65536)
        if not chunk:
            break
        if not isinstance(chunk, bytes):
            msg = "HTTP response body was not bytes."
            raise TransportError(msg)
        total += len(chunk)
        if total > MAX_RESPONSE_BYTES:
            msg = "HTTP response exceeded the maximum allowed size."
            raise TransportError(msg)
        chunks.append(chunk)
    return b"".join(chunks)

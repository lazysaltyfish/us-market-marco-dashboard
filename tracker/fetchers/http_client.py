"""HTTP client with browser UA, retries, conditional GET, and content validation."""

from __future__ import annotations

import gzip
import json
import re
import time
from dataclasses import dataclass
from urllib.parse import parse_qsl, urlencode, urlsplit, urlunsplit

import httpx

from tracker.config import (
    HTTP_BACKOFF,
    HTTP_CONNECT_TIMEOUT,
    HTTP_RETRIES,
    HTTP_TIMEOUT,
    USER_AGENT,
)

_SENSITIVE_QUERY_KEYS = frozenset({"api_key", "apikey", "token", "key", "secret", "access_token"})
_SENSITIVE_INLINE_RE = re.compile(r"(?i)([?&](?:api_key|apikey|token|key|secret|access_token)=)[^&\s'\"]+")


def redact_url(url: str) -> str:
    """Redact sensitive query parameters (e.g. api_key) before logging or storing URLs."""
    if not url or "?" not in url:
        return url
    try:
        parts = urlsplit(url)
        pairs = parse_qsl(parts.query, keep_blank_values=True)
        changed = False
        redacted: list[tuple[str, str]] = []
        for k, v in pairs:
            if k.lower() in _SENSITIVE_QUERY_KEYS and v:
                redacted.append((k, "REDACTED"))
                changed = True
            else:
                redacted.append((k, v))
        if not changed:
            return url
        return urlunsplit((parts.scheme, parts.netloc, parts.path, urlencode(redacted), parts.fragment))
    except Exception:
        return _SENSITIVE_INLINE_RE.sub(r"\1REDACTED", url)


def _redact_text(text: str) -> str:
    return _SENSITIVE_INLINE_RE.sub(r"\1REDACTED", text)


class FetchError(Exception):
    """Raised when an HTTP fetch fails or fails content-type/magic validation."""


@dataclass(frozen=True)
class NotModified:
    """Returned when a conditional GET receives HTTP 304 Not Modified."""

    url: str
    status_code: int = 304
    etag: str | None = None
    last_modified: str | None = None


@dataclass(frozen=True)
class FetchResponse:
    """Validated HTTP response payload and metadata."""

    url: str
    status_code: int
    content: bytes
    headers: dict[str, str]
    etag: str | None = None
    last_modified: str | None = None


def maybe_gunzip(data: bytes) -> bytes:
    """Decompress gzipped bytes if data starts with the gzip magic header."""
    if data.startswith(b"\x1f\x8b"):
        return gzip.decompress(data)
    return data


def validate_content(body: bytes, expect: str, url: str = "") -> None:
    """Validate response bytes against expected format; raise FetchError on mismatch."""
    if not body:
        raise FetchError(f"Empty response body from {url}")

    if expect == "csv":
        try:
            raw = maybe_gunzip(body)
        except OSError as exc:
            raise FetchError(f"Invalid gzip CSV from {url}: {exc}") from exc
        stripped = raw.lstrip()
        if not stripped:
            raise FetchError(f"Blank CSV response from {url}")
        if stripped.startswith(b"<"):
            raise FetchError(f"Expected CSV from {url}, got HTML/XML markup")
        first_line = stripped.splitlines()[0]
        if b"," not in first_line:
            raise FetchError(f"Expected CSV header with comma from {url}, got {first_line[:80]!r}")
    elif expect == "xls":
        if not body.startswith(b"\xd0\xcf\x11\xe0"):
            raise FetchError(f"Expected BIFF XLS magic D0 CF 11 E0 from {url}, got {body[:8]!r}")
    elif expect == "xlsx":
        if not body.startswith(b"PK\x03\x04"):
            raise FetchError(f"Expected XLSX/ZIP magic PK\\x03\\x04 from {url}, got {body[:8]!r}")
    elif expect == "json":
        try:
            obj = json.loads(body.decode("utf-8"))
        except Exception as exc:
            raise FetchError(f"Expected JSON from {url}: {exc}") from exc
        if not isinstance(obj, dict):
            raise FetchError(f"Expected JSON object (dict) from {url}, got {type(obj).__name__}")
    elif expect == "html":
        if b"<html" not in body.lower():
            raise FetchError(f"Expected HTML containing '<html' from {url}")
    else:
        raise ValueError(f"Unknown expect format: {expect!r}")


def _is_retryable_status(status_code: int) -> bool:
    return status_code == 429 or 500 <= status_code <= 599


def make_timeout(timeout: float = HTTP_TIMEOUT, connect_timeout: float = HTTP_CONNECT_TIMEOUT) -> httpx.Timeout:
    """Build an httpx.Timeout with an explicit bounded connect timeout."""
    return httpx.Timeout(timeout, connect=min(connect_timeout, timeout))


def get(
    url: str,
    *,
    source_id: str,
    headers: dict[str, str] | None = None,
    expect: str,
    etag: str | None = None,
    last_modified: str | None = None,
    timeout: float = HTTP_TIMEOUT,
    connect_timeout: float = HTTP_CONNECT_TIMEOUT,
    retries: int = HTTP_RETRIES,
    backoff: tuple[float, ...] = HTTP_BACKOFF,
    client: httpx.Client | None = None,
) -> FetchResponse | NotModified:
    """Perform a validated HTTP GET with retries and optional conditional headers."""
    req_headers: dict[str, str] = {"User-Agent": USER_AGENT}
    if headers:
        req_headers.update(headers)
    if etag:
        req_headers["If-None-Match"] = etag
    if last_modified:
        req_headers["If-Modified-Since"] = last_modified

    current_url = url
    yahoo_switched = False
    last_err: Exception | None = None
    owns_client = client is None
    httpx_timeout = make_timeout(timeout, connect_timeout)
    http = client or httpx.Client(follow_redirects=True, timeout=httpx_timeout, headers={"User-Agent": USER_AGENT})

    try:
        total_attempts = max(1, retries + 1)
        for attempt in range(total_attempts):
            safe_url = redact_url(current_url)
            try:
                resp = http.get(current_url, headers=req_headers, timeout=httpx_timeout)
            except (httpx.TimeoutException, httpx.TransportError) as exc:
                last_err = exc
                if attempt < retries:
                    delay = backoff[min(attempt, len(backoff) - 1)] if backoff else 0
                    if delay > 0:
                        time.sleep(delay)
                    continue
                raise FetchError(
                    f"[{source_id}] Transport/timeout error for {safe_url}: {_redact_text(str(exc))}"
                ) from exc

            safe_resp_url = redact_url(str(resp.url))

            if resp.status_code == 304:
                return NotModified(
                    url=safe_resp_url,
                    status_code=304,
                    etag=resp.headers.get("etag") or etag,
                    last_modified=resp.headers.get("last-modified") or last_modified,
                )

            if resp.status_code == 429 and source_id == "yahoo" and not yahoo_switched:
                if "query1.finance.yahoo.com" in current_url:
                    current_url = current_url.replace("query1.finance.yahoo.com", "query2.finance.yahoo.com", 1)
                    yahoo_switched = True
                    delay = backoff[0] if backoff else 0
                    if delay > 0:
                        time.sleep(delay)
                    continue

            if _is_retryable_status(resp.status_code):
                last_err = FetchError(f"[{source_id}] HTTP {resp.status_code} for {safe_url}")
                if attempt < retries:
                    delay = backoff[min(attempt, len(backoff) - 1)] if backoff else 0
                    if delay > 0:
                        time.sleep(delay)
                    continue
                raise last_err

            if resp.status_code != 200:
                raise FetchError(f"[{source_id}] HTTP {resp.status_code} for {safe_url}")

            body = resp.content
            validate_content(body, expect=expect, url=safe_resp_url)
            resp_headers = {k.lower(): v for k, v in resp.headers.items()}
            return FetchResponse(
                url=safe_resp_url,
                status_code=resp.status_code,
                content=body,
                headers=resp_headers,
                etag=resp_headers.get("etag"),
                last_modified=resp_headers.get("last-modified"),
            )

        raise FetchError(
            f"[{source_id}] Exhausted retries for {redact_url(current_url)}: {_redact_text(str(last_err))}"
        )
    finally:
        if owns_client:
            http.close()

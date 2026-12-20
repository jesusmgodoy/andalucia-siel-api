"""HTTP access to the SIEL API.

A single client used by every command. It rate-limits requests across threads,
retries transient failures with exponential backoff, honours ``Retry-After``
within a bounded wait, and stops promptly when cancellation is requested.

Failures are returned as data (:class:`FetchResult`), not raised, so callers can
archive unavailable responses exactly as they archive successful ones.
"""

from __future__ import annotations

import json
import math
import threading
import time
from collections.abc import Callable, Mapping
from dataclasses import dataclass, field
from datetime import UTC, datetime
from email.utils import parsedate_to_datetime
from typing import Any, Protocol
from urllib.parse import urlencode

import requests

from andalucia_siel import __version__

BASE_URL = "https://ws040.juntadeandalucia.es/siel-api"
USER_AGENT = f"andalucia-siel/{__version__} (+https://github.com/jesusmgodoy/andalucia-siel-api)"

#: HTTP statuses that may succeed if the same request is repeated later.
RETRYABLE_STATUSES = frozenset({408, 425, 429, 500, 502, 503, 504})
#: Statuses that ask clients to slow down; they pause every thread, not just one.
THROTTLE_STATUSES = frozenset({429, 503})
#: Response headers kept for provenance.
KEPT_HEADERS = ("Content-Type", "Date", "ETag", "Last-Modified", "Retry-After")

Params = Mapping[str, Any]
Validator = Callable[[Any], str | None]


class Cancelled(Exception):
    """Raised when a stop has been requested while a request was pending."""


class TransportError(Exception):
    """A request that produced no HTTP response (DNS, connection, timeout...)."""


@dataclass(frozen=True)
class RawResponse:
    status: int
    body: bytes
    headers: Mapping[str, str]


class Transport(Protocol):
    """Performs one GET request. Implementations must be thread-safe."""

    def get(self, url: str, timeout: tuple[float, float]) -> RawResponse: ...


class RequestsTransport:
    """Transport backed by ``requests``, with one session per thread."""

    def __init__(self, user_agent: str = USER_AGENT) -> None:
        self._user_agent = user_agent
        self._local = threading.local()

    def _session(self) -> requests.Session:
        session: requests.Session | None = getattr(self._local, "session", None)
        if session is None:
            session = requests.Session()
            session.headers.update({"Accept": "application/json", "User-Agent": self._user_agent})
            self._local.session = session
        return session

    def get(self, url: str, timeout: tuple[float, float]) -> RawResponse:
        try:
            response = self._session().get(url, timeout=timeout)
        except requests.RequestException as exc:
            raise TransportError(f"{type(exc).__name__}: {exc}") from exc
        headers = {
            name: response.headers[name] for name in KEPT_HEADERS if name in response.headers
        }
        return RawResponse(response.status_code, response.content, headers)


@dataclass(frozen=True)
class FetchResult:
    """Outcome of a request after all retries. ``error`` is ``None`` on success."""

    path: str
    params: dict[str, Any]
    url: str
    status: int | None
    body: bytes
    headers: dict[str, str]
    error: str | None
    attempts: int
    fetched_at: str
    duration_ms: int

    @property
    def ok(self) -> bool:
        return self.error is None

    def json(self) -> Any:
        return json.loads(self.body)


def parse_retry_after(value: str | None, *, cap: float, now: datetime | None = None) -> float:
    """Return the wait requested by a ``Retry-After`` header, clamped to ``[0, cap]``.

    Accepts delta-seconds or an HTTP date. Malformed, negative or non-finite
    values yield 0, so a broken header can never stall the client.
    """
    if not value:
        return 0.0
    try:
        seconds = float(value)
    except ValueError:
        try:
            moment = parsedate_to_datetime(value)
        except (TypeError, ValueError, IndexError, OverflowError):
            return 0.0
        if moment.tzinfo is None:
            moment = moment.replace(tzinfo=UTC)
        seconds = (moment - (now or datetime.now(UTC))).total_seconds()
    if not math.isfinite(seconds):
        return 0.0
    return min(max(seconds, 0.0), cap)


class RateLimiter:
    """Spaces requests at most ``max_rps`` per second across all threads."""

    def __init__(self, max_rps: float, stop: threading.Event) -> None:
        if not math.isfinite(max_rps) or max_rps <= 0:
            raise ValueError("max_rps must be a positive number")
        self._interval = 1.0 / max_rps
        self._next = 0.0
        self._lock = threading.Lock()
        self._stop = stop

    def acquire(self) -> None:
        # Re-check after every wait: a throttle response from another thread
        # may have pushed the next slot further away while we were sleeping.
        while True:
            if self._stop.is_set():
                raise Cancelled
            with self._lock:
                now = time.monotonic()
                delay = self._next - now
                if delay <= 0:
                    self._next = now + self._interval
                    return
            if self._stop.wait(delay):
                raise Cancelled

    def pause(self, seconds: float) -> None:
        """Delay every thread's next request by at least ``seconds``."""
        with self._lock:
            self._next = max(self._next, time.monotonic() + seconds)


def _utc_now() -> str:
    return datetime.now(UTC).isoformat(timespec="seconds")


@dataclass
class SielClient:
    """Thread-safe client for the SIEL API."""

    base_url: str = BASE_URL
    transport: Transport = field(default_factory=RequestsTransport)
    max_rps: float = 6.0
    max_retries: int = 2
    connect_timeout: float = 10.0
    read_timeout: float = 120.0  # per-party province counts take ~45 s
    backoff: float = 1.0
    max_backoff: float = 30.0
    max_retry_after: float = 300.0
    stop: threading.Event = field(default_factory=threading.Event)

    def __post_init__(self) -> None:
        if self.max_retries < 0:
            raise ValueError("max_retries cannot be negative")
        self._limiter = RateLimiter(self.max_rps, self.stop)

    def url(self, path: str, params: Params | None = None) -> str:
        path = path if path.startswith("/") else f"/{path}"
        query = urlencode(dict(params)) if params else ""
        return f"{self.base_url.rstrip('/')}{path}" + (f"?{query}" if query else "")

    def fetch(
        self, path: str, params: Params | None = None, *, validate: Validator | None = None
    ) -> FetchResult:
        """GET ``path`` and return the final outcome.

        A response succeeds when it is HTTP 200 with a JSON body that passes
        ``validate`` (a callable returning an error message or ``None``).
        Raises :class:`Cancelled` if a stop is requested before it completes.
        """
        params = dict(params or {})
        url = self.url(path, params)
        started = time.monotonic()
        status: int | None = None
        body = b""
        headers: dict[str, str] = {}
        error: str | None = None
        attempt = 0
        while True:
            attempt += 1
            self._limiter.acquire()
            retry_after = 0.0
            try:
                response = self.transport.get(url, (self.connect_timeout, self.read_timeout))
            except TransportError as exc:
                status, body, headers, error = None, b"", {}, str(exc)
                retryable = True
            else:
                status, body, headers = response.status, response.body, dict(response.headers)
                error, retryable = self._assess(response, validate)
                if status in THROTTLE_STATUSES:
                    retry_after = parse_retry_after(
                        headers.get("Retry-After"), cap=self.max_retry_after
                    )
            if error is None or not retryable or attempt > self.max_retries:
                break
            delay = max(min(self.backoff * 2 ** (attempt - 1), self.max_backoff), retry_after)
            if status in THROTTLE_STATUSES:
                self._limiter.pause(delay)
            if self.stop.wait(delay):
                raise Cancelled
        return FetchResult(
            path=path,
            params=params,
            url=url,
            status=status,
            body=body,
            headers=headers,
            error=error,
            attempts=attempt,
            fetched_at=_utc_now(),
            duration_ms=round((time.monotonic() - started) * 1000),
        )

    @staticmethod
    def _assess(response: RawResponse, validate: Validator | None) -> tuple[str | None, bool]:
        """Return ``(error, retryable)`` for a response."""
        if response.status != 200:
            return f"HTTP {response.status}", response.status in RETRYABLE_STATUSES
        try:
            data = json.loads(response.body)
        except (ValueError, UnicodeDecodeError):
            # The SIEL API occasionally returns truncated bodies under load.
            return "HTTP 200 without a valid JSON body", True
        problem = validate(data) if validate else None
        return (None, False) if problem is None else (problem, False)


def validate_catalog(data: Any) -> str | None:
    """Validator for ``/v1/opciones/*``: a list of ``{"clave", "valor"}`` objects."""
    if not isinstance(data, list):
        return f"catalog is a {type(data).__name__}, expected a list"
    for item in data:
        if not isinstance(item, dict) or "clave" not in item or "valor" not in item:
            return "catalog entry without 'clave' and 'valor'"
    return None


def validate_object(data: Any) -> str | None:
    """Validator for result endpoints, which return a JSON object."""
    return None if isinstance(data, dict) else f"expected a JSON object, got {type(data).__name__}"

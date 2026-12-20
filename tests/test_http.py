from __future__ import annotations

import threading
import time
from collections import deque
from datetime import UTC, datetime

import pytest

from andalucia_siel.http import (
    Cancelled,
    RateLimiter,
    RawResponse,
    SielClient,
    TransportError,
    parse_retry_after,
    validate_catalog,
    validate_object,
)


class FakeTransport:
    """Replays queued outcomes: a RawResponse, or an exception to raise."""

    def __init__(self, *outcomes: RawResponse | Exception) -> None:
        self.outcomes = deque(outcomes)
        self.calls: list[tuple[str, float]] = []

    def get(self, url: str, timeout: tuple[float, float]) -> RawResponse:
        self.calls.append((url, time.monotonic()))
        outcome = self.outcomes.popleft()
        if isinstance(outcome, Exception):
            raise outcome
        return outcome


def ok(body: bytes = b'{"a": 1}') -> RawResponse:
    return RawResponse(200, body, {"Content-Type": "application/json"})


def client(transport: FakeTransport, **kwargs: object) -> SielClient:
    options: dict[str, object] = {"max_rps": 1000.0, "backoff": 0.0, **kwargs}
    return SielClient(base_url="https://api.invalid", transport=transport, **options)  # type: ignore[arg-type]


def test_success_keeps_body_params_and_parameter_order() -> None:
    transport = FakeTransport(ok())
    result = client(transport).fetch(
        "/v1/resumen/mesa", {"tconvocatoria": 5, "fconvocatoria": 2026}
    )
    assert result.ok
    assert result.json() == {"a": 1}
    assert result.attempts == 1
    assert result.params == {"tconvocatoria": 5, "fconvocatoria": 2026}
    assert result.url == "https://api.invalid/v1/resumen/mesa?tconvocatoria=5&fconvocatoria=2026"
    assert result.headers == {"Content-Type": "application/json"}


def test_transient_status_is_retried() -> None:
    transport = FakeTransport(RawResponse(503, b"", {}), ok())
    result = client(transport).fetch("/x")
    assert result.ok
    assert result.attempts == 2


def test_permanent_status_is_not_retried() -> None:
    transport = FakeTransport(RawResponse(404, b"", {}))
    result = client(transport).fetch("/x")
    assert not result.ok
    assert result.status == 404
    assert result.error == "HTTP 404"
    assert result.attempts == 1


def test_retries_are_bounded_and_last_failure_is_reported() -> None:
    transport = FakeTransport(*(RawResponse(500, b"oops", {}) for _ in range(3)))
    result = client(transport, max_retries=2).fetch("/x")
    assert (result.status, result.body, result.attempts) == (500, b"oops", 3)
    assert not transport.outcomes


def test_invalid_json_on_200_is_retried() -> None:
    transport = FakeTransport(ok(b"{trunc"), ok())
    assert client(transport).fetch("/x").attempts == 2


def test_network_error_is_retried_then_reported() -> None:
    transport = FakeTransport(TransportError("ConnectTimeout"), TransportError("ConnectTimeout"))
    result = client(transport, max_retries=1).fetch("/x")
    assert result.status is None
    assert result.error == "ConnectTimeout"
    assert result.attempts == 2


def test_validation_failure_is_reported_without_retry() -> None:
    transport = FakeTransport(ok(b'{"not": "a list"}'))
    result = client(transport).fetch("/v1/opciones/provincia", validate=validate_catalog)
    assert result.error == "catalog is a dict, expected a list"
    assert result.attempts == 1


def test_validators() -> None:
    assert validate_catalog([{"clave": 4, "valor": "Almería"}]) is None
    assert validate_catalog([{"clave": 4}]) is not None
    assert validate_object({}) is None
    assert validate_object([]) is not None


def test_retry_after_is_honoured_and_pauses_other_requests() -> None:
    transport = FakeTransport(RawResponse(429, b"", {"Retry-After": "0.2"}), ok())
    started = time.monotonic()
    assert client(transport).fetch("/x").ok
    assert transport.calls[1][1] - started >= 0.19


@pytest.mark.parametrize(
    ("value", "expected"),
    [
        (None, 0.0),
        ("", 0.0),
        ("12", 12.0),
        ("-5", 0.0),
        ("inf", 0.0),
        ("nan", 0.0),
        ("99999", 300.0),
        ("garbage", 0.0),
        ("Sun, 20 Dec 2026 10:00:30 GMT", 30.0),
        ("Sun, 20 Dec 2026 09:00:00 GMT", 0.0),
    ],
)
def test_parse_retry_after(value: str | None, expected: float) -> None:
    now = datetime(2026, 12, 20, 10, 0, 0, tzinfo=UTC)
    assert parse_retry_after(value, cap=300.0, now=now) == pytest.approx(expected)


def test_stop_before_request_cancels() -> None:
    sc = client(FakeTransport(ok()))
    sc.stop.set()
    with pytest.raises(Cancelled):
        sc.fetch("/x")


def test_stop_during_backoff_cancels_promptly() -> None:
    sc = client(FakeTransport(RawResponse(503, b"", {}), ok()), backoff=30.0)
    threading.Timer(0.1, sc.stop.set).start()
    started = time.monotonic()
    with pytest.raises(Cancelled):
        sc.fetch("/x")
    assert time.monotonic() - started < 2


def test_rate_limiter_spaces_requests_across_threads() -> None:
    limiter = RateLimiter(50.0, threading.Event())
    started = time.monotonic()
    threads = [threading.Thread(target=limiter.acquire) for _ in range(6)]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join()
    # Six slots at 50 rps: the last one starts at least five intervals later.
    assert time.monotonic() - started >= 5 / 50 - 0.01


def test_rate_limiter_rejects_invalid_rates() -> None:
    with pytest.raises(ValueError, match="max_rps"):
        RateLimiter(0, threading.Event())

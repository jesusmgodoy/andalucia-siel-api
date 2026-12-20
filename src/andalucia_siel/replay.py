"""Serve recorded responses in place of the SIEL API.

Used by the test suite and to rebuild an archive offline from the original
responses shipped in a published data release.
"""

from __future__ import annotations

import json
import threading
from collections.abc import Mapping
from typing import Any
from urllib.parse import parse_qsl, urlsplit

from andalucia_siel.http import RawResponse, TransportError

#: A request identity independent of parameter order and value types.
Key = tuple[str, frozenset[tuple[str, str]]]


def replay_key(path: str, params: Mapping[str, Any]) -> Key:
    return path, frozenset((str(k), str(v)) for k, v in params.items())


class ReplayTransport:
    """A transport answering from a mapping of recorded responses.

    Unknown requests get HTTP 404. An entry may also be an exception, which is
    raised to simulate a network failure. ``calls`` records every URL asked for.
    """

    def __init__(self, base_url: str, responses: Mapping[Key, RawResponse | Exception]) -> None:
        self._prefix = urlsplit(base_url).path.rstrip("/")
        self._responses = dict(responses)
        self._lock = threading.Lock()
        self.calls: list[str] = []

    def add(self, path: str, params: Mapping[str, Any], response: RawResponse | Exception) -> None:
        self._responses[replay_key(path, params)] = response

    def get(self, url: str, timeout: tuple[float, float]) -> RawResponse:
        parts = urlsplit(url)
        path = parts.path.removeprefix(self._prefix)
        with self._lock:
            self.calls.append(url)
        outcome = self._responses.get(replay_key(path, dict(parse_qsl(parts.query))))
        if outcome is None:
            return RawResponse(404, b"", {})
        if isinstance(outcome, Exception):
            raise outcome
        return outcome


def json_response(data: Any, status: int = 200) -> RawResponse:
    body = json.dumps(data, ensure_ascii=False).encode()
    return RawResponse(status, body, {"Content-Type": "application/json"})


__all__ = ["Key", "ReplayTransport", "TransportError", "json_response", "replay_key"]

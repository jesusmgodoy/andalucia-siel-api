"""The SIEL OpenAPI specification, used to normalise request parameters.

Each GET endpoint accepts a fixed set of query parameters. Sending only those,
in the specification's order, gives every request one canonical URL and one
identity, whatever context the caller carries.
"""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass
from typing import Any


class SpecError(ValueError):
    """A request does not fit the specification."""


@dataclass(frozen=True)
class Endpoint:
    path: str
    params: tuple[str, ...]
    required: frozenset[str]


class ApiSpec:
    def __init__(self, endpoints: Mapping[str, Endpoint]) -> None:
        self._endpoints = dict(endpoints)

    @classmethod
    def from_openapi(cls, document: Mapping[str, Any]) -> ApiSpec:
        paths = document.get("paths")
        if not isinstance(paths, dict) or not paths:
            raise SpecError("specification without paths")
        endpoints: dict[str, Endpoint] = {}
        for path, methods in paths.items():
            get = methods.get("get") if isinstance(methods, dict) else None
            if not isinstance(get, dict):
                continue
            query = [p for p in get.get("parameters", []) if p.get("in") == "query"]
            endpoints[path] = Endpoint(
                path=path,
                params=tuple(p["name"] for p in query),
                required=frozenset(p["name"] for p in query if p.get("required")),
            )
        return cls(endpoints)

    @property
    def paths(self) -> frozenset[str]:
        return frozenset(self._endpoints)

    def __contains__(self, path: object) -> bool:
        return path in self._endpoints

    def normalize(self, path: str, params: Mapping[str, Any]) -> dict[str, Any]:
        """Keep the parameters ``path`` accepts, in specification order."""
        endpoint = self._endpoints.get(path)
        if endpoint is None:
            raise SpecError(f"{path} is not a GET endpoint of the specification")
        missing = sorted(endpoint.required - params.keys())
        if missing:
            raise SpecError(f"{path}: missing required parameters {missing}")
        return {name: params[name] for name in endpoint.params if name in params}

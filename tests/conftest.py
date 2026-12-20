"""A small synthetic SIEL API for offline tests.

Andalusia has its eight provinces, but only Almería (4) has a municipality:
one district, one census section and two polling stations, A and B.
"""

from __future__ import annotations

import json
from collections.abc import Iterator
from pathlib import Path
from typing import Any

import pytest

from andalucia_siel.http import SielClient
from andalucia_siel.replay import ReplayTransport, json_response
from andalucia_siel.spec import ApiSpec
from andalucia_siel.store import Store

FIXTURES = Path(__file__).parent / "fixtures"
SPEC_FILE = FIXTURES / "archive_api_schema.json"
BASE_URL = "https://siel.invalid/siel-api"
ELECTION = 202605
PROVINCES = {
    4: "Almería",
    11: "Cádiz",
    14: "Córdoba",
    18: "Granada",
    21: "Huelva",
    23: "Jaén",
    29: "Málaga",
    41: "Sevilla",
}


def identity(params: dict[str, Any]) -> dict[str, Any]:
    return {key: {"clave": value, "valor": value} for key, value in params.items()}


def summary(params: dict[str, Any], voters: int = 6, stations: int = 1) -> dict[str, Any]:
    return {
        "idescrutinio": identity(params),
        "censo": voters + 4,
        "abstenciones": 4,
        "votostotales": voters,
        "votosnulos": 1,
        "votosvalidos": voters - 1,
        "votosblanco": 1,
        "votoscandidatura": voters - 2,
        "nummesas": stations,
    }


def count(params: dict[str, Any], voters: int = 6) -> dict[str, Any]:
    party_votes = voters - 2
    return {
        "idescrutinio": identity(params),
        "votos": [
            {"conjunto": "PARTY A", "numvotos": party_votes - 1, "diputados": 0},
            {"conjunto": "PARTY B", "numvotos": 1, "diputados": 0},
        ],
    }


def build_fake_siel() -> ReplayTransport:
    t = ReplayTransport(BASE_URL, {})
    base = {"tconvocatoria": 5, "fconvocatoria": ELECTION, "cautonoma": 1}
    t.add(
        "/v1/opciones/provincia",
        {"cautonoma": 1},
        json_response([{"clave": k, "valor": v} for k, v in PROVINCES.items()]),
    )
    t.add(
        "/v1/opciones/fconvocatoria",
        {"tconvocatoria": 5},
        json_response([{"clave": ELECTION, "valor": "17/05/2026"}]),
    )

    def scope(level: str, params: dict[str, Any], cera: bool = False) -> None:
        extra = "rausentes/" if cera else ""
        if cera:
            stations = 0
        elif level == "mesa":
            stations = 1
        else:
            stations = 2 if level == "cautonoma" or params.get("provincia") == 4 else 0
        t.add(f"/v1/resumen/{extra}{level}", params, json_response(summary(params, 6, stations)))
        t.add(f"/v1/escrutinio/ambito/{extra}{level}", params, json_response(count(params)))

    scope("cautonoma", base)
    scope("cautonoma", base, cera=True)
    for code in PROVINCES:
        province = {**base, "provincia": code}
        scope("provincia", province)
        scope("provincia", province, cera=True)
        towns = [{"clave": 1, "valor": "Town"}] if code == 4 else []
        t.add("/v1/opciones/municipio", {"cautonoma": 1, "provincia": code}, json_response(towns))
    town = {**base, "provincia": 4, "municipio": 1}
    scope("municipio", town)
    t.add("/v1/opciones/distrito", town, json_response([{"clave": 1, "valor": "District 1"}]))
    district = {**town, "distrito": 1}
    scope("distrito", district)
    t.add("/v1/opciones/seccion", district, json_response([{"clave": 1, "valor": "0001"}]))
    section = {**district, "seccion": "0001"}
    scope("seccion", section)
    t.add(
        "/v1/opciones/mesa",
        section,
        json_response([{"clave": 1, "valor": "A"}, {"clave": 2, "valor": "B"}]),
    )
    for station in ("A", "B"):
        scope("mesa", {**section, "mesa": station})
    for level, params in (("cautonoma", base), ("provincia", {**base, "provincia": 4})):
        t.add(
            f"/v1/opciones/partido/{level}",
            params,
            json_response([{"clave": 7, "valor": "PARTY A"}]),
        )
        t.add(f"/v1/escrutinio/partido/{level}", {**params, "partido": 7}, json_response({}))
    t.add("/v1/celectos", base, json_response({"electos": []}))
    t.add("/api-docs", {}, json_response(json.loads(SPEC_FILE.read_text())))
    return t


@pytest.fixture
def spec() -> ApiSpec:
    return ApiSpec.from_openapi(json.loads((FIXTURES / "archive_api_schema.json").read_text()))


@pytest.fixture
def fake_siel() -> ReplayTransport:
    return build_fake_siel()


@pytest.fixture
def client(fake_siel: ReplayTransport) -> SielClient:
    return SielClient(
        base_url=BASE_URL, transport=fake_siel, max_rps=10_000, max_retries=0, backoff=0
    )


@pytest.fixture
def store(tmp_path: Path) -> Iterator[Store]:
    with Store(tmp_path / "archive.sqlite3") as s:
        yield s

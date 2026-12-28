from __future__ import annotations

import csv
import gzip
import hashlib
import json
from pathlib import Path
from typing import Any

import pytest

from andalucia_siel.crawl import Crawler
from andalucia_siel.export import export_election
from andalucia_siel.http import RawResponse, SielClient
from andalucia_siel.replay import ReplayTransport, json_response
from andalucia_siel.spec import ApiSpec
from andalucia_siel.store import Store
from tests.conftest import ELECTION, count, summary

STATION = {
    "tconvocatoria": 5,
    "fconvocatoria": ELECTION,
    "cautonoma": 1,
    "provincia": 4,
    "municipio": 1,
    "distrito": 1,
    "seccion": "0001",
}


def run(client: SielClient, store: Store, spec: ApiSpec, out: Path) -> dict[str, Any]:
    crawler = Crawler(client, store, spec, workers=2)
    crawler.crawl_election(5, ELECTION, crawler.provinces())
    return export_election(store, 5, ELECTION, out)


def rows(folder: Path, name: str) -> list[dict[str, str]]:
    with gzip.open(folder / name, "rt", encoding="utf-8", newline="") as stream:
        return list(csv.DictReader(stream))


def test_wide_results_have_stations_and_province_cera_only(
    client: SielClient, store: Store, spec: ApiSpec, tmp_path: Path
) -> None:
    manifest = run(client, store, spec, tmp_path)
    wide = rows(tmp_path / f"5-{ELECTION}", "results_wide.csv.gz")
    assert [r["record_type"] for r in wide] == ["station"] * 2 + ["cera"] * 8
    first = wide[0]
    assert (first["province_name"], first["section"], first["station"]) == ("Almería", "0001", "A")
    assert (first["electorate"], first["voters"], first["turnout_pct"]) == ("10", "6", "60.0")
    assert (first["PARTY A"], first["PARTY B"]) == ("3", "1")
    assert first["quality_status"] == "ok"
    assert wide[2]["station"] == "CERA"
    assert manifest["counts"]["stations"] == 2
    assert manifest["counts"]["cera_province_records"] == 8
    assert manifest["coverage"]["coverage_complete"] is True
    assert manifest["coverage"]["basis"] == "api_declared_count"


def test_unknown_votes_stay_empty_and_known_absences_are_zero(
    client: SielClient, store: Store, spec: ApiSpec, fake_siel: ReplayTransport, tmp_path: Path
) -> None:
    station_b = {**STATION, "mesa": "B"}
    fake_siel.add("/v1/escrutinio/ambito/mesa", station_b, RawResponse(500, b"", {}))
    station_a = {**STATION, "mesa": "A"}
    only_a = {
        "idescrutinio": {k: {"clave": v, "valor": v} for k, v in station_a.items()},
        "votos": [{"conjunto": "PARTY A", "numvotos": 4}],
    }
    fake_siel.add("/v1/escrutinio/ambito/mesa", station_a, json_response(only_a))
    manifest = run(client, store, spec, tmp_path)
    a, b = rows(tmp_path / f"5-{ELECTION}", "results_wide.csv.gz")[:2]
    assert (a["PARTY A"], a["PARTY B"]) == ("4", "0")
    assert (b["PARTY A"], b["PARTY B"]) == ("", "")
    assert b["fetch_status"] == "count_unavailable"
    assert b["quality_status"] == "incomplete"
    assert "HTTP 500" in b["fetch_error"]
    assert manifest["data_complete"] is False
    assert manifest["counts"]["station_fetch_status"] == {"count_unavailable": 1, "ok": 1}


def test_zero_summary_without_count_is_not_a_total_abstention(
    client: SielClient, store: Store, spec: ApiSpec, fake_siel: ReplayTransport, tmp_path: Path
) -> None:
    station_b = {**STATION, "mesa": "B"}
    zero = {
        **summary(station_b),
        "votostotales": 0,
        "votoscandidatura": 0,
        "abstenciones": 10,
        "votosvalidos": 0,
        "votosnulos": 0,
        "votosblanco": 0,
    }
    fake_siel.add("/v1/resumen/mesa", station_b, json_response(zero))
    fake_siel.add("/v1/escrutinio/ambito/mesa", station_b, RawResponse(500, b"", {}))
    run(client, store, spec, tmp_path)
    b = rows(tmp_path / f"5-{ELECTION}", "results_wide.csv.gz")[1]
    assert b["fetch_status"] == "zero_summary_without_count"
    assert b["PARTY A"] == ""
    issues = json.loads((tmp_path / f"5-{ELECTION}" / "source_issues.json").read_text())
    assert issues["by_category"] == {"zero_summary_without_count": 1}


def test_long_results_records_and_responses(
    client: SielClient, store: Store, spec: ApiSpec, tmp_path: Path
) -> None:
    run(client, store, spec, tmp_path)
    folder = tmp_path / f"5-{ELECTION}"
    long = rows(folder, "results_long.csv.gz")
    assert len(long) == 10 * 2
    assert {r["party_list"] for r in long} == {"PARTY A", "PARTY B"}
    with gzip.open(folder / "records.ndjson.gz", "rt") as stream:
        records = [json.loads(line) for line in stream]
    assert [r["record_type"] for r in records].count("cera_andalusia") == 1
    with gzip.open(folder / "responses.ndjson.gz", "rt") as stream:
        responses = [json.loads(line) for line in stream]
    assert len(responses) == len(list(store.responses(election_type=5, election=ELECTION)))
    assert all(r["ok"] and r["response"] is not None for r in responses)


def test_manifest_checksums_match_files(
    client: SielClient, store: Store, spec: ApiSpec, tmp_path: Path
) -> None:
    manifest = run(client, store, spec, tmp_path)
    folder = tmp_path / f"5-{ELECTION}"
    names = {f["name"] for f in manifest["files"]}
    assert names == {
        "results_wide.csv.gz",
        "results_long.csv.gz",
        "records.ndjson.gz",
        "responses.ndjson.gz",
        "source_issues.json",
    }
    for entry in manifest["files"]:
        assert hashlib.sha256((folder / entry["name"]).read_bytes()).hexdigest() == entry["sha256"]


def test_coverage_is_not_verified_when_counts_disagree(
    client: SielClient, store: Store, spec: ApiSpec, fake_siel: ReplayTransport, tmp_path: Path
) -> None:
    town = {k: v for k, v in STATION.items() if k not in ("distrito", "seccion")}
    fake_siel.add("/v1/resumen/municipio", town, json_response(summary(town, stations=3)))
    manifest = run(client, store, spec, tmp_path)
    coverage = manifest["coverage"]
    assert coverage["coverage_complete"] is False
    assert coverage["municipal_mismatches"] == [
        {"province": 4, "municipality": 1, "declared": 3, "catalog": 2}
    ]


@pytest.mark.parametrize("total", [2, 3])
def test_official_reference_decides_coverage(
    client: SielClient, store: Store, spec: ApiSpec, tmp_path: Path, total: int
) -> None:
    crawler = Crawler(client, store, spec)
    crawler.crawl_election(5, ELECTION, crawler.provinces())
    reference = {f"5/{ELECTION}": {"total": total, "provinces": {"4": total}}}
    manifest = export_election(store, 5, ELECTION, tmp_path, references=reference)
    assert manifest["coverage"]["coverage_complete"] is (total == 2)
    assert manifest["coverage"]["official_reference_matches"] is (total == 2)


@pytest.mark.parametrize("unnamed", [None, ""])
def test_a_municipality_without_a_catalog_name_takes_it_from_its_results(
    unnamed: str | None,
    client: SielClient,
    fake_siel: ReplayTransport,
    store: Store,
    spec: ApiSpec,
    tmp_path: Path,
) -> None:
    fake_siel.add(
        "/v1/opciones/municipio",
        {"cautonoma": 1, "provincia": 4},
        json_response([{"clave": 1, "valor": unnamed}]),
    )
    town = {k: STATION[k] for k in ("tconvocatoria", "fconvocatoria", "cautonoma", "provincia")}
    town["municipio"] = 1
    results = count(town)
    results["idescrutinio"]["municipio"]["valor"] = "EJIDO (EL)"
    fake_siel.add("/v1/escrutinio/ambito/municipio", town, json_response(results))
    run(client, store, spec, tmp_path)

    folder = tmp_path / f"5-{ELECTION}"
    for name in ("results_wide.csv.gz", "results_long.csv.gz"):
        stations = [r for r in rows(folder, name) if r["record_type"] == "station"]
        assert {r["municipality_name"] for r in stations} == {"EJIDO (EL)"}
    with gzip.open(folder / "records.ndjson.gz", "rt", encoding="utf-8") as stream:
        contexts = [json.loads(line)["context"] for line in stream]
    assert [c["municipality_name"] for c in contexts if "station" in c] == ["EJIDO (EL)"] * 2


def test_the_catalog_name_is_kept_when_there_is_one(
    client: SielClient, store: Store, spec: ApiSpec, tmp_path: Path
) -> None:
    run(client, store, spec, tmp_path)  # the results call this municipality "1"
    wide = rows(tmp_path / f"5-{ELECTION}", "results_wide.csv.gz")
    assert {r["municipality_name"] for r in wide[:2]} == {"Town"}

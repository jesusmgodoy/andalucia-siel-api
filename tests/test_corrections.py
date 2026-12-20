from __future__ import annotations

import csv
import gzip
from pathlib import Path
from typing import Any

import pytest

from andalucia_siel.corrections import StationData, reconcile_area
from andalucia_siel.crawl import Crawler
from andalucia_siel.export import export_election
from andalucia_siel.http import SielClient
from andalucia_siel.replay import ReplayTransport, json_response
from andalucia_siel.spec import ApiSpec
from andalucia_siel.store import Store
from tests.conftest import ELECTION, identity


def figures(
    censo: int, voters: int, null: int = 0, blank: int = 0, stations: int = 1
) -> dict[str, int]:
    """A consistent summary with ``voters - null - blank`` party-list votes."""
    return {
        "censo": censo,
        "votostotales": voters,
        "abstenciones": censo - voters,
        "votosnulos": null,
        "votosvalidos": voters - null,
        "votosblanco": blank,
        "votoscandidatura": voters - null - blank,
        "nummesas": stations,
    }


def omitting(summary: dict[str, int], votes: int) -> dict[str, int]:
    """The same summary with ``votes`` party-list votes moved to abstention."""
    return {
        **summary,
        "votostotales": summary["votostotales"] - votes,
        "votosvalidos": summary["votosvalidos"] - votes,
        "votoscandidatura": summary["votoscandidatura"] - votes,
        "abstenciones": summary["abstenciones"] + votes,
    }


def test_summary_that_omits_a_party_list_is_completed() -> None:
    a = StationData("A", figures(100, 60, 1, 1), {"X": 50, "Y": 8})
    b = StationData("B", omitting(figures(100, 70, 0, 2), 3), {"X": 65, "Y": 3})
    result = reconcile_area([a, b], figures(200, 130, 1, 3, 2), {"X": 115, "Y": 11})
    assert list(result) == ["B"]
    fixed = result["B"]
    assert fixed.rules == ("summary_omits_party_list_votes",)
    assert fixed.summary["votostotales"] == 70
    assert fixed.summary["abstenciones"] == 30
    assert fixed.votes == {"X": 65, "Y": 3}
    assert "voters 67 -> 70" in fixed.note


def test_nothing_changes_when_the_area_does_not_reconcile() -> None:
    a = StationData("A", figures(100, 60, 1, 1), {"X": 50, "Y": 8})
    b = StationData("B", omitting(figures(100, 70, 0, 2), 3), {"X": 65, "Y": 3})
    assert reconcile_area([a, b], figures(200, 131, 1, 3, 2), {"X": 116, "Y": 11}) == {}


def test_consistent_area_needs_no_correction() -> None:
    a = StationData("A", figures(100, 60, 1, 1), {"X": 58})
    b = StationData("B", figures(100, 70, 0, 2), {"X": 68})
    assert reconcile_area([a, b], figures(200, 130, 1, 3, 2), {"X": 126}) == {}


def test_station_holding_the_municipal_total_is_derived() -> None:
    # Málaga 1996: one station repeats the municipal total of X, and every
    # station summary leaves X out.
    a = StationData("A", omitting(figures(100, 60), 40), {"X": 40, "Y": 20})
    b = StationData("B", omitting(figures(100, 70), 30), {"X": 100, "Y": 40})
    c = StationData("C", omitting(figures(100, 50), 30), {"X": 30, "Y": 20})
    result = reconcile_area([a, b, c], figures(300, 180, stations=3), {"X": 100, "Y": 80})
    assert set(result) == {"A", "B", "C"}
    assert result["B"].votes == {"X": 30, "Y": 40}
    assert result["B"].rules == ("station_holds_municipal_total", "summary_omits_party_list_votes")
    assert result["B"].summary["votostotales"] == 70
    assert result["A"].rules == ("summary_omits_party_list_votes",)


def test_two_stations_holding_the_total_are_ambiguous() -> None:
    a = StationData("A", omitting(figures(100, 100), 100), {"X": 100})
    b = StationData("B", omitting(figures(100, 100), 100), {"X": 100})
    c = StationData("C", omitting(figures(100, 0), 0), {"X": 0})
    assert reconcile_area([a, b, c], figures(300, 100, stations=3), {"X": 100}) == {}


def test_missing_station_is_derived_from_the_aggregate() -> None:
    a = StationData("A", figures(100, 60, 1, 1), {"X": 50, "Y": 8})
    b = StationData("B", figures(90, 0), None)
    result = reconcile_area([a, b], figures(190, 130, 2, 3, 2), {"X": 110, "Y": 15})
    assert result["B"].rules == ("missing_station_derived",)
    assert result["B"].votes == {"X": 60, "Y": 7}
    assert result["B"].summary == {
        "censo": 90,
        "votostotales": 70,
        "abstenciones": 20,
        "votosnulos": 1,
        "votosvalidos": 69,
        "votosblanco": 2,
        "votoscandidatura": 67,
    }


@pytest.mark.parametrize(
    ("aggregate", "votes"),
    [
        (figures(191, 130, 2, 3, 2), {"X": 110, "Y": 15}),  # electorate does not add up
        (figures(190, 130, 2, 3, 2), {"X": 40, "Y": 15}),  # a negative vote count
        (figures(190, 180, 2, 3, 2), {"X": 160, "Y": 15}),  # more voters than electors
    ],
)
def test_missing_station_needs_a_plausible_exact_derivation(
    aggregate: dict[str, int], votes: dict[str, int]
) -> None:
    a = StationData("A", figures(100, 60, 1, 1), {"X": 50, "Y": 8})
    b = StationData("B", figures(90, 0), None)
    assert reconcile_area([a, b], aggregate, votes) == {}


def test_two_missing_stations_are_not_derived() -> None:
    a = StationData("A", figures(100, 60, 1, 1), {"X": 58})
    b = StationData("B", figures(90, 0), None)
    c = StationData("C", figures(90, 0), None)
    assert reconcile_area([a, b, c], figures(280, 130, 1, 1, 3), {"X": 128}) == {}


def test_duplicate_catalog_entry_is_not_a_station() -> None:
    # Villamanrique de la Condesa 1990: a fourth entry, copied electorate,
    # zero votes and no count, while the municipality declares three stations.
    a = StationData("A", figures(1135, 757, 1, 1), {"X": 755})
    b = StationData("B", figures(711, 508), {"X": 508})
    c = StationData("C", figures(660, 443, 2, 1), {"X": 440})
    ghost = StationData("D", figures(711, 0), None)
    result = reconcile_area([a, b, c, ghost], figures(2506, 1708, 3, 2, 3), {"X": 1703})
    assert list(result) == ["D"]
    assert result["D"].rules == ("not_a_station",)
    assert "declares 3 station(s)" in result["D"].note


def test_invalid_aggregate_is_ignored() -> None:
    a = StationData("A", omitting(figures(100, 60), 5), {"X": 60})
    assert reconcile_area([a], None, {"X": 60}) == {}
    assert reconcile_area([a], {"censo": -1}, {"X": 60}) == {}
    assert reconcile_area([a], figures(100, 60), None) == {}


def aggregate(params: dict[str, Any]) -> dict[str, Any]:
    """The section and municipality of the synthetic SIEL: stations A and B."""
    return {"idescrutinio": identity(params), **figures(20, 12, 2, 2, 2)}


def test_export_applies_verified_corrections(
    client: SielClient, store: Store, spec: ApiSpec, fake_siel: ReplayTransport, tmp_path: Path
) -> None:
    base = {"tconvocatoria": 5, "fconvocatoria": ELECTION, "cautonoma": 1, "provincia": 4}
    town, section = {**base, "municipio": 1}, {**base, "municipio": 1, "distrito": 1}
    section = {**section, "seccion": "0001"}
    station_b = {**section, "mesa": "B"}
    votes = {
        "votos": [{"conjunto": "PARTY A", "numvotos": 6}, {"conjunto": "PARTY B", "numvotos": 2}]
    }
    for level, params in (("municipio", town), ("seccion", section)):
        fake_siel.add(f"/v1/resumen/{level}", params, json_response(aggregate(params)))
        fake_siel.add(
            f"/v1/escrutinio/ambito/{level}",
            params,
            json_response({"idescrutinio": identity(params), **votes}),
        )
    broken = {"idescrutinio": identity(station_b), **omitting(figures(10, 6, 1, 1), 1)}
    fake_siel.add("/v1/resumen/mesa", station_b, json_response(broken))

    crawler = Crawler(client, store, spec)
    crawler.crawl_election(5, ELECTION, crawler.provinces())
    manifest = export_election(store, 5, ELECTION, tmp_path / "fixed")
    raw = export_election(store, 5, ELECTION, tmp_path / "raw", corrections=False)

    def station(folder: Path) -> dict[str, str]:
        path = folder / f"5-{ELECTION}" / "results_wide.csv.gz"
        with gzip.open(path, "rt", encoding="utf-8", newline="") as stream:
            return list(csv.DictReader(stream))[1]

    fixed, source = station(tmp_path / "fixed"), station(tmp_path / "raw")
    assert (source["quality_status"], source["voters"], source["correction"]) == (
        "inconsistent",
        "5",
        "",
    )
    assert (fixed["quality_status"], fixed["voters"], fixed["abstentions"]) == (
        "corrected",
        "6",
        "4",
    )
    assert fixed["correction"].startswith("summary_omits_party_list_votes:")
    assert manifest["corrections"]["by_rule"] == {"summary_omits_party_list_votes": 1}
    assert manifest["counts"]["station_quality"] == {"corrected": 1, "ok": 1}
    assert raw["corrections"] == {"applied": False, "by_rule": {}, "excluded_stations": []}


def test_single_inconsistent_station_with_confirmed_summary_gets_its_votes() -> None:
    # 1990: a lost digit, 88 instead of 188; the summary is right.
    a = StationData("A", figures(400, 300, 0, 0), {"X": 200, "Y": 100})
    b = StationData("B", figures(300, 250, 0, 0), {"X": 88, "Y": 62})
    result = reconcile_area([a, b], figures(700, 550, stations=2), {"X": 388, "Y": 162})
    assert result["B"].rules == ("single_inconsistent_station_derived",)
    assert result["B"].votes == {"X": 188, "Y": 62}
    assert "confirms its summary" in result["B"].note
    assert "X: 88 -> 188" in result["B"].note


def test_single_inconsistent_station_with_confirmed_votes_gets_its_summary() -> None:
    a = StationData("A", figures(400, 300), {"X": 300})
    b = StationData(
        "B", {**figures(300, 250), "votoscandidatura": 245, "votosblanco": 5}, {"X": 250}
    )
    result = reconcile_area([a, b], figures(700, 550, stations=2), {"X": 550})
    assert result["B"].summary["votoscandidatura"] == 250
    assert result["B"].summary["votosblanco"] == 0
    assert "confirms its vote count" in result["B"].note


def test_single_inconsistent_station_is_left_alone_if_both_halves_change() -> None:
    # The aggregate may come from another count: it must confirm half the station.
    a = StationData("A", figures(400, 300), {"X": 300})
    b = StationData("B", figures(300, 250), {"X": 240})
    assert reconcile_area([a, b], figures(700, 545, stations=2), {"X": 545}) == {}


def test_aggregate_that_echoes_a_zero_station_recovers_nothing() -> None:
    a = StationData("A", figures(100, 60), {"X": 60})
    b = StationData("B", figures(90, 0), None)
    assert reconcile_area([a, b], figures(190, 60, stations=2), {"X": 60}) == {}


def test_summary_with_extra_party_list_votes_is_reduced() -> None:
    a = StationData("A", figures(400, 300), {"X": 300})
    b = StationData("B", figures(300, 250), {"X": 240})
    c = StationData("C", figures(300, 250), {"X": 250})
    result = reconcile_area([a, b, c], figures(1000, 790, stations=3), {"X": 790})
    assert result["B"].rules == ("summary_overstates_party_list_votes",)
    assert result["B"].summary["votostotales"] == 240
    assert result["B"].summary["abstenciones"] == 60


def test_summary_with_extra_votes_is_kept_if_the_aggregate_disagrees() -> None:
    a = StationData("A", figures(400, 300), {"X": 300})
    b = StationData("B", figures(300, 250), {"X": 240})
    assert reconcile_area([a, b], figures(700, 550, stations=2), {"X": 540}) == {}


def test_official_municipal_summary_replaces_an_inconsistent_aggregate() -> None:
    from andalucia_siel.export import _summary_consistent

    good = figures(700, 550)
    assert _summary_consistent(good)
    assert not _summary_consistent({**good, "votostotales": 533})
    assert not _summary_consistent(None)

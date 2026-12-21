"""Checks of flagged stations against official provincial results."""

from __future__ import annotations

import csv
import gzip
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from andalucia_siel.crawl import Crawler
from andalucia_siel.export import export_election
from andalucia_siel.http import SielClient
from andalucia_siel.official import check_official
from andalucia_siel.quality import Assessment, FetchStatus, QualityStatus
from andalucia_siel.replay import ReplayTransport, json_response
from andalucia_siel.spec import ApiSpec
from andalucia_siel.store import Store
from tests.conftest import ELECTION, identity


@dataclass(frozen=True)
class Node:
    params: dict[str, Any]


@dataclass(frozen=True)
class Record:
    record_type: str
    node: Node
    summary_figures: dict[str, Any]
    votes: list[dict[str, Any]]
    fetch_status: FetchStatus = FetchStatus.OK
    assessment: Assessment = field(default_factory=lambda: Assessment(QualityStatus.OK))
    correction: Any = None


def station(
    censo: int,
    voters: int,
    party_votes: dict[str, int] | None,
    *,
    province: int = 41,
    record_type: str = "station",
) -> Record:
    zero = voters == 0 and party_votes is None
    listed = sum((party_votes or {}).values())
    summary = {
        "censo": censo,
        "votostotales": voters,
        "abstenciones": censo - voters,
        "votosnulos": 0 if zero else 1,
        "votosblanco": 0 if zero else 1,
        "votoscandidatura": listed,
        "votosvalidos": listed + (0 if zero else 1),
    }
    issues: tuple[str, ...] = ()
    status = QualityStatus.OK
    if zero:
        status, issues = QualityStatus.INCOMPLETE, ("vote list missing or invalid",)
    elif voters > censo:
        status = QualityStatus.INCOMPLETE
        issues = ("missing or invalid fields: censo, votostotales, abstenciones",)
    return Record(
        record_type=record_type,
        node=Node({"provincia": province}),
        summary_figures=summary,
        votes=[{"conjunto": p, "numvotos": n} for p, n in (party_votes or {}).items()],
        fetch_status=FetchStatus.ZERO_SUMMARY_WITHOUT_COUNT if zero else FetchStatus.OK,
        assessment=Assessment(status, issues),
    )


def official(**province: Any) -> dict[str, Any]:
    return {"publication": "BOJA test", "provinces": {"41": province}}


RECORDS = [
    station(100, 62, {"X": 40, "Y": 20}),
    station(80, 0, None),
    station(50, 12, {"X": 6, "Y": 4}, record_type="cera"),
]


def test_zero_station_settled_by_identical_party_figures() -> None:
    # The official voters differ (an error in the publication), the parties do not.
    checks = check_official(
        RECORDS,
        official(
            censo=230,
            votostotales=70,
            votosnulos=2,
            votosblanco=2,
            votoscandidatura=66,
            votes={"X": 46, "Y": 24},
        ),
    )
    assert list(checks) == [1]
    assert checks[1].status is QualityStatus.OFFICIAL_ZERO
    assert "all 2 official party-list figures" in checks[1].note
    assert checks[1].note.startswith("BOJA test: ")


def test_zero_station_settled_by_totals_without_room_for_its_votes() -> None:
    target = dict(censo=230, votosnulos=2, votosblanco=2, votoscandidatura=66)
    # 3 more official voters than the source: under 5% of the 80 electors.
    near = check_official(RECORDS, official(**target, votostotales=77, votes={"X": 47}))
    assert near[1].status is QualityStatus.OFFICIAL_ZERO
    assert "exceed the source's by 3" in near[1].note
    below = check_official(RECORDS, official(**target, votostotales=74, votes={}))
    assert "official voters of the province equal the source's sum" in below[1].note


def test_zero_station_left_flagged_when_the_official_result_has_room() -> None:
    # 50 more official voters: they could be this station's.
    target = dict(censo=230, votosnulos=2, votosblanco=2, votoscandidatura=66)
    assert check_official(RECORDS, official(**target, votostotales=124, votes={"X": 80})) == {}


def test_voters_beyond_electorate_confirmed_only_by_exact_totals() -> None:
    records = [station(100, 62, {"X": 40, "Y": 20}), station(553, 562, {"X": 300, "Y": 260})]
    exact = official(
        censo=653, votostotales=624, votosnulos=2, votosblanco=2, votoscandidatura=620, votes={}
    )
    checks = check_official(records, exact)
    assert list(checks) == [1]
    assert checks[1].status is QualityStatus.OFFICIAL_CONFIRMED
    assert "553 electors and 562 voters" in checks[1].note
    assert (
        check_official(
            records, {**exact, "provinces": {"41": {**exact["provinces"]["41"], "censo": 654}}}
        )
        == {}
    )


def test_other_provinces_and_missing_references_change_nothing() -> None:
    assert check_official(RECORDS, None) == {}
    other = {"publication": "x", "provinces": {"4": {"votostotales": 0, "votes": {}}}}
    assert check_official(RECORDS, other) == {}


def test_export_marks_official_zero_and_writes_its_zeros(
    client: SielClient, store: Store, spec: ApiSpec, fake_siel: ReplayTransport, tmp_path: Path
) -> None:
    station_b = {
        "tconvocatoria": 5,
        "fconvocatoria": ELECTION,
        "cautonoma": 1,
        "provincia": 4,
        "municipio": 1,
        "distrito": 1,
        "seccion": "0001",
        "mesa": "B",
    }
    zero = {
        "idescrutinio": identity(station_b),
        "censo": 10,
        "abstenciones": 10,
        "votostotales": 0,
        "votosnulos": 0,
        "votosvalidos": 0,
        "votosblanco": 0,
        "votoscandidatura": 0,
        "nummesas": 1,
    }
    fake_siel.add("/v1/resumen/mesa", station_b, json_response(zero))
    fake_siel.add("/v1/escrutinio/ambito/mesa", station_b, json_response({}, status=500))
    Crawler(client, store, spec).crawl_election(
        5, ELECTION, Crawler(client, store, spec).provinces()
    )
    # Station A and the CERA record: 6 voters each, PARTY A 3 and PARTY B 1 each.
    references = {
        f"5/{ELECTION}": {
            "official_results": {
                "publication": "BOJA test",
                "provinces": {
                    "4": {
                        "censo": 30,
                        "votostotales": 12,
                        "votosnulos": 2,
                        "votosblanco": 2,
                        "votoscandidatura": 8,
                        "votes": {"PARTY A": 6, "PARTY B": 2},
                    }
                },
            }
        }
    }
    manifest = export_election(store, 5, ELECTION, tmp_path / "out", references=references)
    raw = export_election(
        store, 5, ELECTION, tmp_path / "raw", references=references, corrections=False
    )

    def row_b(folder: Path) -> dict[str, str]:
        path = folder / f"5-{ELECTION}" / "results_wide.csv.gz"
        with gzip.open(path, "rt", encoding="utf-8", newline="") as stream:
            return next(r for r in csv.DictReader(stream) if r["station"] == "B")

    checked, source = row_b(tmp_path / "out"), row_b(tmp_path / "raw")
    assert (checked["quality_status"], checked["voters"], checked["PARTY A"]) == (
        "official_zero",
        "0",
        "0",
    )
    assert checked["official_check"].startswith("BOJA test: all 2 official party-list figures")
    assert (source["quality_status"], source["PARTY A"], source["official_check"]) == (
        "incomplete",
        "",
        "",
    )
    check = manifest["official_results_check"]
    assert (check["applied"], check["by_status"]) == (True, {"official_zero": 1})
    assert check["stations"][0]["station"] == "B"
    assert manifest["counts"]["station_quality"] == {"official_zero": 1, "ok": 1}
    assert raw["official_results_check"]["applied"] is False

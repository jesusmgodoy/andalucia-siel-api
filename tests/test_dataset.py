from __future__ import annotations

import csv
import gzip
import hashlib
import io
import json
import zipfile
from pathlib import Path
from typing import Any

import pytest
import requests

from andalucia_siel import cli, dataset
from andalucia_siel.dataset import Area, Dataset, DatasetError
from andalucia_siel.export import BASE_FIELDS
from andalucia_siel.light import light_name, write_seats
from tests.conftest import ELECTION
from tests.test_cli import offline  # noqa: F401  (fixture)
from tests.test_package import archived, package  # noqa: F401  (fixture)

OLD, NEW = 201503, 202605
LISTS = {
    OLD: ["PSOE-A - PARTIDO SOCIALISTA", "PP - PARTIDO POPULAR"],
    NEW: ["PSOE-A - PARTIDO SOCIALISTA", "PP - PARTIDO POPULAR", "PorA - POR ANDALUCÍA"],
}


def station(
    municipality: tuple[int, str], section: str, letter: str, votes: list[Any], **extra: Any
) -> dict[str, Any]:
    known = [v for v in votes if v != ""]
    row = {
        "record_type": "station",
        "province_code": 4,
        "province_name": "Almería",
        "municipality_code": municipality[0],
        "municipality_name": municipality[1],
        "district_code": 1,
        "section": section,
        "station": letter,
        "quality_status": "ok",
        "votes": votes,
    }
    if known:
        total = sum(known)
        row |= {"party_list_votes": total, "blank_votes": 2, "valid_votes": total + 2}
        row |= {"null_votes": 1, "voters": total + 3, "abstentions": 7, "electorate": total + 10}
    return row | extra


ALMERIA, LINEA, EJIDO = (13, "ALMERÍA"), (22, "L Linea de la Concepcion"), (902, "")
CERA = {"record_type": "cera", "municipality_code": "", "municipality_name": "", "station": "CERA"}
ROWS = {
    OLD: [station(ALMERIA, "0001", "A", [50, 30]), station(EJIDO, "0001", "A", [10, 40])],
    NEW: [
        station(ALMERIA, "0001", "A", [40, 40, 5]),
        station(ALMERIA, "0001", "B", [10, 60, 0]),
        station(ALMERIA, "0002", "U", ["", "", ""], quality_status="incomplete"),
        station(LINEA, "0001", "A", [20, 5, 0], quality_status="corrected", correction="why"),
        station(EJIDO, "0001", "A", [10, 70, 0]),
        station(ALMERIA, "", "", [3, 2, 1], district_code="", **CERA),
    ],
}


def packed(text: str) -> bytes:
    return gzip.compress(text.encode())


def write_release(folder: Path) -> Path:
    folder.mkdir(parents=True)
    entries = []
    for election, rows in ROWS.items():
        table = io.StringIO()
        writer = csv.writer(table)
        writer.writerow([*BASE_FIELDS, *LISTS[election]])
        for row in rows:
            writer.writerow([*(row.get(f, "") for f in BASE_FIELDS), *row["votes"]])
        seats = 2 if election == OLD else None
        province = {"votos": [{"conjunto": LISTS[election][0], "diputados": seats}]}
        ejido = {"idescrutinio": {"municipio": {"clave": 902, "valor": "EJIDO (EL)"}}}
        responses = [
            ("provincia", {"provincia": 4}, True, province),
            ("municipio", {"provincia": 4, "municipio": 902}, True, ejido),
            ("municipio", {"provincia": 4, "municipio": 13}, False, None),
        ]
        lines = "".join(
            json.dumps({"path": f"/v1/escrutinio/ambito/{p}", "params": q, "ok": k, "response": r})
            + "\n"
            for p, q, k, r in responses
        )
        name = f"andalusia-parliament-{election}.zip"
        with zipfile.ZipFile(folder / name, "w") as archive:
            archive.writestr(
                f"elections/5-{election}/results_wide.csv.gz", packed(table.getvalue())
            )
            archive.writestr(f"elections/5-{election}/responses.ndjson.gz", packed(lines))
        entries.append(
            {
                "election_type": 5,
                "election": election,
                "label": str(election),
                "stations": len(rows),
                "station_quality": {},
                "coverage_complete": True,
                "filename": name,
                "url": f"https://release.invalid/{name}",
                "sha256": hashlib.sha256((folder / name).read_bytes()).hexdigest(),
            }
        )
    catalog = {"version": "data-test", "elections": entries}
    (folder / "catalog.json").write_text(json.dumps(catalog))
    return folder


def add_light_packages(folder: Path) -> None:
    """Turn a release of full ZIPs into one that also has the light packages."""
    catalog = json.loads((folder / "catalog.json").read_text())
    for entry in catalog["elections"]:
        inside = f"elections/5-{entry['election']}/"
        responses, seats = folder / "responses.tmp", folder / "seats.tmp"
        light = folder / light_name(entry["filename"])
        with zipfile.ZipFile(folder / entry["filename"]) as full:
            responses.write_bytes(full.read(inside + "responses.ndjson.gz"))
            write_seats(responses, seats)
            with zipfile.ZipFile(light, "w") as archive:
                table = inside + "results_wide.csv.gz"
                archive.writestr(table, full.read(table))
                archive.write(seats, inside + "seats.json")
        entry["light"] = {
            "filename": light.name,
            "url": f"https://release.invalid/{light.name}",
            "sha256": hashlib.sha256(light.read_bytes()).hexdigest(),
        }
    (folder / "catalog.json").write_text(json.dumps(catalog))


@pytest.fixture
def release(tmp_path: Path) -> Path:
    return write_release(tmp_path / "release")


@pytest.fixture
def data(release: Path, tmp_path: Path) -> Dataset:
    return Dataset(cache=tmp_path / "cache", release=release)


def votes(result: dict[str, Any]) -> dict[str, int]:
    return {p["party"].split(" - ")[0]: p["votes"] for p in result["parties"]}


def test_only_the_elections_asked_for_are_loaded(data: Dataset) -> None:
    assert [e["loaded"] for e in data.elections()] == [False, False]
    data.results(NEW, Area())
    assert data.loaded() == {NEW}
    data.ensure([NEW, OLD])
    assert data.loaded() == {OLD, NEW}
    with pytest.raises(DatasetError, match="201503, 202605"):
        data.ensure([202405])


def test_province_results_add_cera_and_warn_about_unknown_figures(data: Dataset) -> None:
    result = data.results(NEW, data.area([NEW], "almeria"))
    assert votes(result) == {"PP": 177, "PSOE-A": 83, "PorA": 6}
    assert (result["stations"], result["includes_votes_from_abroad"]) == (5, True)
    assert result["quality"] == {"ok": 4, "corrected": 1, "incomplete": 1}
    assert result["quality_details"][0]["quality_status"] == "incomplete"
    assert "unknown, not zero" in result["notes"][0]
    assert "does not publish seats" in result["notes"][-1]
    assert "seats" not in result["parties"][0]
    without = data.results(NEW, Area(), include_cera=False)
    assert votes(without) == {"PP": 175, "PSOE-A": 80, "PorA": 5}


def test_unknown_station_has_no_figures(data: Dataset) -> None:
    area = data.area([NEW], None, "Almería", 1, 2, "u")
    result = data.results(NEW, area)
    assert result["voters"] is None
    assert result["turnout_pct"] is None
    assert result["parties"] == []


def test_published_seats_and_recovered_municipality_names(data: Dataset) -> None:
    result = data.results(OLD, Area(province=4))
    assert [(p["party"][:2], p["seats"]) for p in result["parties"]] == [("PP", 0), ("PS", 2)]
    assert data.find_municipalities("El Ejido", OLD)[0]["municipality"] == "EJIDO (EL)"


@pytest.mark.parametrize("name", ["La Línea de la Concepción", "linea", "22"])
def test_municipalities_are_found_by_name_or_code(data: Dataset, name: str) -> None:
    assert [m["municipality_code"] for m in data.find_municipalities(name, NEW, 4)] == [22]


@pytest.mark.parametrize(
    ("place", "message"),
    [
        ({"province": "Madrid"}, "unknown province"),
        ({"municipality": "Atlantis"}, "no municipality matches"),
        ({"municipality": "e"}, "several municipalities"),
        ({"municipality": "22"}, "only unique within a province"),
        ({"section": 1}, "in order"),
    ],
)
def test_unclear_areas_are_refused(data: Dataset, place: dict[str, Any], message: str) -> None:
    with pytest.raises(DatasetError, match=message):
        data.area([NEW], **place)


def test_compare_follows_one_party(data: Dataset) -> None:
    both = data.compare([NEW, OLD], data.area([NEW, OLD], None, "El Ejido"), party="psoe-a")
    assert [(r["election"], votes(r)) for r in both] == [
        (OLD, {"PSOE-A": 10}),
        (NEW, {"PSOE-A": 10}),
    ]
    missing = data.compare([OLD, NEW], Area(province=4, municipality=22))
    assert "no polling stations" in missing[0]["unavailable"]


def test_rank_by_party_and_by_metric(data: Dataset) -> None:
    ranking = data.rank(NEW, "municipality", party="PP")
    assert [(a["municipality_code"], a["votes"]) for a in ranking["areas"]] == [
        (902, 70),
        (13, 100),
        (22, 5),
    ]
    assert ranking["areas"][1]["flagged_stations"] == 1
    lowest = data.rank(NEW, "station", metric="turnout", ascending=True, limit=1)
    assert lowest["areas"][0]["municipality_code"] == 22
    assert lowest["areas_compared"] == 4  # the unknown station cannot be ranked
    with pytest.raises(DatasetError, match="either a party or a metric"):
        data.rank(NEW, "station")
    with pytest.raises(DatasetError, match="it has: PP, PSOE-A, PorA"):
        data.rank(NEW, "station", party="IU")


def test_sql_sees_only_the_chosen_elections(data: Dataset) -> None:
    data.ensure([OLD, NEW])
    for table in dataset.TABLES:
        found = data.query(f"SELECT DISTINCT election FROM {table}", [OLD])
        assert found["rows"] == [[OLD]]
    limited = data.query("SELECT * FROM stations", [NEW], limit=2)
    assert len(limited["rows"]) == 2
    assert limited["truncated"]


@pytest.mark.parametrize(
    "sql",
    [
        "DELETE FROM main.stations",
        "DROP TABLE main.votes",
        "ATTACH 'other.db' AS other",
        "PRAGMA main.user_version = 3",
        "SELECT 1; SELECT 2",
        "SELECT nope FROM stations",
        "",
    ],
)
def test_sql_cannot_write_or_leave_the_dataset(data: Dataset, sql: str) -> None:
    with pytest.raises(DatasetError):
        data.query(sql, [NEW])
    assert data.query("SELECT count(*) FROM stations", [NEW])["rows"] == [[6]]


def test_endless_sql_is_stopped(data: Dataset, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(dataset, "SQL_SECONDS", 0.05)
    endless = "WITH RECURSIVE t(n) AS (SELECT 1 UNION ALL SELECT n FROM t) SELECT count(*) FROM t"
    with pytest.raises(DatasetError, match="narrow or aggregate"):
        data.query(endless, [NEW])


def test_a_damaged_file_is_never_loaded(data: Dataset, release: Path) -> None:
    with (release / f"andalusia-parliament-{NEW}.zip").open("ab") as stream:
        stream.write(b"x")
    with pytest.raises(DatasetError, match="SHA-256"):
        data.ensure([NEW])
    assert data.loaded() == set()


def test_a_failed_load_leaves_nothing_behind(
    data: Dataset, monkeypatch: pytest.MonkeyPatch
) -> None:
    def broken(*_: Any) -> None:
        raise RuntimeError("stopped halfway")

    with monkeypatch.context() as patch:
        patch.setattr(dataset, "_index_name", broken)
        with pytest.raises(RuntimeError):
            data.ensure([NEW])
    assert data.loaded() == set()
    data.ensure([NEW])
    assert data.query("SELECT count(*) FROM stations", [NEW])["rows"] == [[6]]


class FakeResponse:
    def __init__(self, content: bytes) -> None:
        self.content = content

    def __enter__(self) -> FakeResponse:
        return self

    def __exit__(self, *_: object) -> None: ...

    def raise_for_status(self) -> None: ...

    def iter_content(self, _: int) -> list[bytes]:
        return [self.content]


def test_published_release_is_downloaded_once_then_used_offline(
    release: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    calls = []

    def get(url: str, **_: Any) -> FakeResponse:
        calls.append(url)
        return FakeResponse((release / url.rsplit("/", 1)[1]).read_bytes())

    def down(url: str, **_: Any) -> FakeResponse:
        raise requests.ConnectionError("offline")

    monkeypatch.setattr(dataset.requests, "get", get)
    cache = tmp_path / "downloads"
    Dataset(cache).ensure([NEW])
    assert [c.rsplit("/", 1)[1] for c in calls] == [
        "catalog.json",
        f"andalusia-parliament-{NEW}.zip",
    ]
    monkeypatch.setattr(dataset.requests, "get", down)
    assert Dataset(cache).results(NEW, Area())["stations"] == 5
    with pytest.raises(DatasetError, match="cannot download"):
        Dataset(cache).ensure([OLD])
    with pytest.raises(DatasetError, match="cannot download the release catalog"):
        _ = Dataset(tmp_path / "empty").catalog


def test_the_light_package_is_downloaded_instead_and_gives_the_same_results(
    data: Dataset, release: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    expected = [data.results(e, Area(province=4)) for e in (OLD, NEW)]
    assert expected[0]["parties"][1]["seats"] == 2
    add_light_packages(release)
    calls = []

    def get(url: str, **_: Any) -> FakeResponse:
        calls.append(url.rsplit("/", 1)[1])
        return FakeResponse((release / calls[-1]).read_bytes())

    monkeypatch.setattr(dataset.requests, "get", get)
    light = Dataset(tmp_path / "light")
    assert [light.results(e, Area(province=4)) for e in (OLD, NEW)] == expected
    assert calls == [
        "catalog.json",
        f"andalusia-parliament-{OLD}-mcp.zip",
        f"andalusia-parliament-{NEW}-mcp.zip",
    ]


def test_a_damaged_light_package_is_never_loaded(release: Path, tmp_path: Path) -> None:
    add_light_packages(release)
    with (release / f"andalusia-parliament-{NEW}-mcp.zip").open("ab") as stream:
        stream.write(b"x")
    damaged = Dataset(tmp_path / "cache", release)
    with pytest.raises(DatasetError, match=r"mcp\.zip does not match the SHA-256"):
        damaged.ensure([NEW])
    assert damaged.loaded() == set()


def test_a_release_built_by_this_version_can_be_read(
    archived: Path,  # noqa: F811
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
) -> None:
    folder = tmp_path / "built"
    assert package(archived, folder) == 0
    command = ["mcp", "--release", str(folder), "--cache", str(tmp_path / "c"), "--preload"]
    assert cli.main(command) == 0
    assert "1 elections ready" in capsys.readouterr().out
    result = Dataset(tmp_path / "c", folder).results(ELECTION, Area(), include_cera=False)
    assert result["stations"] == 2
    assert set(votes(result)) == {"PARTY A", "PARTY B"}


def test_missing_release_folder_is_a_clear_error(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    assert cli.main(["mcp", "--release", str(tmp_path / "no"), "--preload"]) == 1
    assert "no data release" in capsys.readouterr().err

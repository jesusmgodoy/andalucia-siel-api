"""Query a published data release: the layer behind the MCP server.

Elections are loaded on demand. The first query on an election downloads its ZIP
from the data release (or reads it from a local release folder), checks its
SHA-256 against the catalog and loads the polling stations into a SQLite index
in the cache folder. Later queries are offline.

The figures are those of ``results_wide.csv.gz``: areas are sums of polling
stations, never estimates. Unknown figures stay unknown, and every result says
how many of its stations are flagged.
"""

from __future__ import annotations

import csv
import gzip
import hashlib
import io
import itertools
import json
import logging
import os
import re
import sqlite3
import sys
import tempfile
import threading
import time
import unicodedata
import zipfile
from collections.abc import Iterable, Iterator, Mapping, Sequence
from contextlib import closing
from dataclasses import dataclass
from pathlib import Path
from typing import Any, BinaryIO

import requests

from andalucia_siel.export import BASE_FIELDS
from andalucia_siel.package import ATTRIBUTION, sha256

log = logging.getLogger("siel.dataset")

CATALOG_URL = "https://jesusmgodoy.github.io/andalucia-siel-api/catalog.json"
PARLIAMENT = 5
SCHEMA_VERSION = 1
MAX_SQL_ROWS = 500
SQL_SECONDS = 20.0

PROVINCE_NAMES = {
    4: "Almería",
    11: "Cádiz",
    14: "Córdoba",
    18: "Granada",
    21: "Huelva",
    23: "Jaén",
    29: "Málaga",
    41: "Sevilla",
}
FIGURES = (
    "electorate",
    "voters",
    "abstentions",
    "null_votes",
    "valid_votes",
    "blank_votes",
    "party_list_votes",
)
#: Statuses whose figures are contradictory or missing.
FLAGGED = ("inconsistent", "incomplete")
#: Elections whose province totals in the source are not the sum of their stations.
OTHER_COUNT = frozenset({198205, 198606, 199006})
ARTICLES = frozenset({"a", "de", "del", "el", "l", "la", "las", "los", "y"})
#: Area levels, each with the columns that identify an area of that level.
LEVELS: dict[str, tuple[str, ...]] = {
    "province": ("province_code", "province"),
    "municipality": ("province_code", "province", "municipality_code", "municipality"),
    "district": ("province_code", "province", "municipality_code", "municipality", "district"),
    "section": (
        "province_code", "province", "municipality_code", "municipality", "district", "section",
    ),
    "station": (
        "province_code", "province", "municipality_code", "municipality", "district", "section",
        "station",
    ),
}  # fmt: skip
#: Metric name -> (numerator, denominator).
METRICS = {
    "turnout": ("voters", "electorate"),
    "abstention": ("abstentions", "electorate"),
    "blank": ("blank_votes", "valid_votes"),
    "null": ("null_votes", "voters"),
}

SCHEMA = """
CREATE TABLE elections (election INTEGER PRIMARY KEY, label TEXT NOT NULL);
CREATE TABLE parties (
    party_id INTEGER PRIMARY KEY, election INTEGER NOT NULL, acronym TEXT NOT NULL,
    name TEXT NOT NULL, UNIQUE (election, name)
);
CREATE TABLE stations (
    station_id INTEGER PRIMARY KEY, election INTEGER NOT NULL, record_type TEXT NOT NULL,
    province_code INTEGER NOT NULL, province TEXT NOT NULL,
    municipality_code INTEGER, municipality TEXT, district INTEGER, section TEXT, station TEXT,
    electorate INTEGER, voters INTEGER, abstentions INTEGER, null_votes INTEGER,
    valid_votes INTEGER, blank_votes INTEGER, party_list_votes INTEGER,
    quality_status TEXT NOT NULL, quality_issues TEXT, correction TEXT, official_check TEXT
);
CREATE INDEX stations_area
    ON stations (election, province_code, municipality_code, district, section);
CREATE TABLE votes (
    station_id INTEGER NOT NULL, party_id INTEGER NOT NULL, election INTEGER NOT NULL,
    votes INTEGER, PRIMARY KEY (station_id, party_id)
) WITHOUT ROWID;
CREATE TABLE seats (
    election INTEGER NOT NULL, province_code INTEGER NOT NULL, party_id INTEGER NOT NULL,
    seats INTEGER NOT NULL, PRIMARY KEY (election, province_code, party_id)
) WITHOUT ROWID;
"""
TABLES = ("elections", "parties", "stations", "votes", "seats")


class DatasetError(Exception):
    """A request that cannot be answered; the message says how to fix it."""


def default_cache() -> Path:
    if configured := os.environ.get("SIEL_CACHE"):
        return Path(configured)
    if sys.platform == "win32" and (local := os.environ.get("LOCALAPPDATA")):
        return Path(local) / "andalucia-siel"
    return Path(os.environ.get("XDG_CACHE_HOME") or Path.home() / ".cache") / "andalucia-siel"


def plain(text: str) -> str:
    """Lower case, without accents or punctuation: ``Línea de la Concepción (La)`` ->
    ``linea de la concepcion la``."""
    decomposed = unicodedata.normalize("NFKD", text.casefold())
    letters = "".join(c for c in decomposed if not unicodedata.combining(c))
    return " ".join(re.findall(r"[a-z0-9]+", letters))


def _words(text: str) -> list[str]:
    """The words of a name in a fixed order, so ``El Ejido`` equals ``Ejido (El)``."""
    return sorted(plain(text).split())


def _key(text: str) -> list[str]:
    """The words that tell a name apart: the source writes ``L Linea de la Concepcion``."""
    return [w for w in _words(text) if w not in ARTICLES]


def acronym(name: str) -> str:
    return name.split(" - ", 1)[0].strip()


def _pct(part: int | None, total: int | None) -> float | None:
    return round(part / total * 100, 2) if part is not None and total else None


def _integer(text: str) -> int | None:
    return int(text) if text else None


@dataclass(frozen=True)
class Area:
    """A territory; every field left as ``None`` widens it."""

    province: int | None = None
    municipality: int | None = None
    district: int | None = None
    section: str | None = None
    station: str | None = None

    def where(self, alias: str = "s") -> tuple[str, list[Any]]:
        columns = {
            "province_code": self.province,
            "municipality_code": self.municipality,
            "district": self.district,
            "section": self.section,
            "station": self.station,
        }
        chosen = {k: v for k, v in columns.items() if v is not None}
        return "".join(f" AND {alias}.{k} = ?" for k in chosen), list(chosen.values())


class Dataset:
    """Read-only queries over a data release, loading elections as needed."""

    def __init__(self, cache: Path | None = None, release: Path | None = None) -> None:
        self.cache = cache or default_cache()
        self.release = release
        self._catalog: dict[str, Any] | None = None
        self._database: Path | None = None
        self._lock = threading.RLock()

    # --- catalog and loading -------------------------------------------------

    @property
    def catalog(self) -> dict[str, Any]:
        with self._lock:
            if self._catalog is None:
                raw = self._read_catalog()
                try:
                    catalog = json.loads(raw)
                    version = str(catalog["version"])
                    catalog["elections"] = [
                        e for e in catalog["elections"] if e["election_type"] == PARLIAMENT
                    ]
                except (ValueError, KeyError, TypeError) as exc:
                    raise DatasetError(f"the release catalog is not valid: {exc!r}") from exc
                # The content hash keeps two builds of one version apart.
                name = re.sub(r"[^\w.-]", "_", version)
                digest = hashlib.sha256(raw).hexdigest()[:10]
                self._database = self.cache / f"{name}-{digest}-v{SCHEMA_VERSION}.sqlite3"
                self._catalog = catalog
            return self._catalog

    def _read_catalog(self) -> bytes:
        if self.release is not None:
            try:
                return (self.release / "catalog.json").read_bytes()
            except OSError as exc:
                raise DatasetError(f"no data release in {self.release}: {exc}") from exc
        saved = self.cache / "catalog.json"
        try:
            response = requests.get(CATALOG_URL, timeout=(10, 30))
            response.raise_for_status()
            raw = response.content
            json.loads(raw)
        except (requests.RequestException, ValueError) as exc:
            if saved.exists():
                log.warning("catalog unavailable (%s); using the saved one", exc)
                return saved.read_bytes()
            raise DatasetError(f"cannot download the release catalog: {exc}") from exc
        self.cache.mkdir(parents=True, exist_ok=True)
        with tempfile.NamedTemporaryFile(dir=self.cache, delete=False) as stream:
            stream.write(raw)
        os.replace(stream.name, saved)
        return raw

    @property
    def available(self) -> list[int]:
        return sorted(int(e["election"]) for e in self.catalog["elections"])

    def _entry(self, election: int) -> dict[str, Any]:
        for entry in self.catalog["elections"]:
            if entry["election"] == election:
                return dict(entry)
        raise DatasetError(
            f"no election {election}; use YYYYMM, one of {', '.join(map(str, self.available))}"
        )

    def _connect(self, *, write: bool = False) -> sqlite3.Connection:
        _ = self.catalog
        assert self._database is not None
        mode = "rwc" if write else "ro"
        connection = sqlite3.connect(
            f"{self._database.absolute().as_uri()}?mode={mode}",
            uri=True,
            timeout=120,
            isolation_level=None,
        )
        connection.row_factory = sqlite3.Row
        return connection

    def loaded(self) -> set[int]:
        _ = self.catalog
        assert self._database is not None
        if not self._database.exists():
            return set()
        with closing(self._connect()) as db:
            if not db.execute("SELECT 1 FROM sqlite_master WHERE name = 'elections'").fetchone():
                return set()
            return {row[0] for row in db.execute("SELECT election FROM elections")}

    def ensure(self, elections: Iterable[int]) -> None:
        """Load the elections that are not in the index yet."""
        entries = [self._entry(e) for e in dict.fromkeys(elections)]
        with self._lock:
            loaded = self.loaded()
            for entry in entries:
                if entry["election"] not in loaded:
                    self._load(entry)

    def _load(self, entry: Mapping[str, Any]) -> None:
        self.cache.mkdir(parents=True, exist_ok=True)
        name = Path(str(entry["filename"])).name
        started = time.monotonic()
        with tempfile.TemporaryDirectory(dir=self.cache, prefix="load-") as folder:
            if self.release is not None:
                archive = self.release / name
                if not archive.exists():
                    raise DatasetError(f"{archive} is missing from the release folder")
            else:
                archive = Path(folder) / name
                self._download(str(entry["url"]), archive)
            if sha256(archive) != entry["sha256"]:
                raise DatasetError(f"{name} does not match the SHA-256 in the catalog")
            with closing(self._connect(write=True)) as db:
                db.execute("BEGIN IMMEDIATE")
                try:
                    self._index(db, entry, archive)
                except BaseException:
                    db.execute("ROLLBACK")
                    raise
                db.execute("COMMIT")
        log.info("loaded %s in %.1f s", entry["election"], time.monotonic() - started)

    @staticmethod
    def _download(url: str, target: Path) -> None:
        log.info("downloading %s", url)
        try:
            with requests.get(url, stream=True, timeout=(10, 60)) as response:
                response.raise_for_status()
                with target.open("wb") as stream:
                    for block in response.iter_content(1 << 20):
                        stream.write(block)
        except requests.RequestException as exc:
            raise DatasetError(f"cannot download {url}: {exc}") from exc

    def _index(self, db: sqlite3.Connection, entry: Mapping[str, Any], archive: Path) -> None:
        election = int(entry["election"])
        if not db.execute("SELECT 1 FROM sqlite_master WHERE name = 'elections'").fetchone():
            for statement in SCHEMA.split(";"):
                db.execute(statement)
        elif db.execute("SELECT 1 FROM elections WHERE election = ?", [election]).fetchone():
            return  # another process loaded it meanwhile
        folder = f"elections/{PARLIAMENT}-{election}/"
        with zipfile.ZipFile(archive) as files:
            with files.open(folder + "results_wide.csv.gz") as packed:
                parties = _index_stations(db, election, packed)  # type: ignore[arg-type]
            with files.open(folder + "responses.ndjson.gz") as packed:
                for province, municipality, response in _area_counts(packed):  # type: ignore[arg-type]
                    if municipality is None:
                        _index_seats(db, election, province, response, parties)
                    else:
                        _index_name(db, election, province, municipality, response)
        db.execute("INSERT INTO elections VALUES (?, ?)", [election, entry["label"]])

    # --- resolving names -----------------------------------------------------

    @staticmethod
    def province_code(province: str | int) -> int:
        text = str(province).strip()
        if text.isdigit() and int(text) in PROVINCE_NAMES:
            return int(text)
        for code, name in PROVINCE_NAMES.items():
            if plain(name) == plain(text):
                return code
        options = ", ".join(f"{name} ({code})" for code, name in PROVINCE_NAMES.items())
        raise DatasetError(f"unknown province {province!r}; use one of {options}")

    def find_municipalities(
        self, query: str, election: int, province: str | int | None = None
    ) -> list[dict[str, Any]]:
        """Municipalities matching a name or an INE code; whole-name matches come alone."""
        self.ensure([election])
        code = None if province is None else self.province_code(province)
        clause, values = Area(province=code).where()
        with closing(self._connect()) as db:
            rows = db.execute(
                "SELECT s.province_code, s.province, s.municipality_code, s.municipality, "
                "count(*) AS stations, sum(s.electorate) AS electorate FROM stations s "
                f"WHERE s.election = ? AND s.record_type = 'station'{clause} "
                "GROUP BY s.province_code, s.municipality_code ORDER BY s.municipality",
                [election, *values],
            ).fetchall()
        found = [dict(row) for row in rows]
        text = query.strip()
        if text.isdigit():
            return [m for m in found if m["municipality_code"] == int(text)]
        if not plain(text):
            return []
        for same in (_words, _key):
            wanted = same(text)
            exact = [m for m in found if wanted and same(m["municipality"] or "") == wanted]
            if exact:
                return exact
        return [m for m in found if plain(text) in plain(m["municipality"] or "")]

    def area(
        self,
        elections: Sequence[int],
        province: str | int | None = None,
        municipality: str | int | None = None,
        district: int | None = None,
        section: str | int | None = None,
        station: str | None = None,
    ) -> Area:
        """Turn names into codes, refusing anything ambiguous."""
        given = (municipality, district, section, station)
        for wide, narrow in itertools.pairwise(given):
            if narrow is not None and wide is None:
                raise DatasetError(
                    "narrow the area in order: municipality, district, section, station"
                )
        code = None if province is None else self.province_code(province)
        if municipality is None:
            return Area(province=code)
        if code is None and str(municipality).strip().isdigit():
            raise DatasetError("a municipality code is only unique within a province: add it")
        for election in sorted(elections, reverse=True):
            matches = self.find_municipalities(str(municipality), election, code)
            if len(matches) == 1:
                return Area(
                    province=matches[0]["province_code"],
                    municipality=matches[0]["municipality_code"],
                    district=district,
                    section=None if section is None else str(section).strip().upper().zfill(4),
                    station=None if station is None else station.strip().upper(),
                )
            if matches:
                names = ", ".join(f"{m['municipality']} ({m['province']})" for m in matches[:15])
                raise DatasetError(f"{municipality!r} matches several municipalities: {names}")
        raise DatasetError(
            f"no municipality matches {municipality!r}; try part of the name with find_municipality"
        )

    def find_parties(self, election: int, party: str) -> list[sqlite3.Row]:
        """The party lists of one election matching an acronym or part of a name."""
        with closing(self._connect()) as db:
            rows = db.execute(
                "SELECT party_id, acronym, name FROM parties WHERE election = ?", [election]
            ).fetchall()
        wanted = plain(party)
        if not wanted:
            return []
        for matches in (
            [r for r in rows if plain(r["name"]) == wanted],
            [r for r in rows if plain(r["acronym"]) == wanted],
            [r for r in rows if f" {wanted} " in f" {plain(r['name'])} "],
        ):
            if matches:
                return matches
        return []

    def _party(self, election: int, party: str) -> sqlite3.Row:
        matches = self.find_parties(election, party)
        if len(matches) == 1:
            return matches[0]
        if matches:
            names = "; ".join(r["name"] for r in matches)
            raise DatasetError(f"{party!r} matches several party lists in {election}: {names}")
        with closing(self._connect()) as db:
            names = ", ".join(
                r[0]
                for r in db.execute(
                    "SELECT p.acronym FROM parties p JOIN votes v USING (party_id) "
                    "WHERE p.election = ? GROUP BY p.party_id ORDER BY sum(v.votes) DESC",
                    [election],
                )
            )
        raise DatasetError(f"no party list matches {party!r} in {election}; it has: {names}")

    # --- queries -------------------------------------------------------------

    def elections(self) -> list[dict[str, Any]]:
        loaded = self.loaded()
        return [
            {
                "election": e["election"],
                "date": e["label"],
                "stations": e["stations"],
                "station_quality": e["station_quality"],
                "coverage_complete": e["coverage_complete"],
                "loaded": e["election"] in loaded,
            }
            for e in sorted(self.catalog["elections"], key=lambda e: int(e["election"]))
        ]

    def results(self, election: int, area: Area, *, include_cera: bool = True) -> dict[str, Any]:
        """Turnout, votes per party list, published seats and data quality of one area."""
        self.ensure([election])
        clause, values = area.where()
        cera = include_cera and area.municipality is None
        if not cera:
            clause += " AND s.record_type = 'station'"
        parameters = [election, *values]
        with closing(self._connect()) as db:
            sums = ", ".join(f"sum(s.{f}) AS {f}" for f in FIGURES)
            totals = db.execute(
                f"SELECT {sums}, sum(s.record_type = 'station') AS stations, "
                f"max(s.municipality) AS municipality FROM stations s WHERE s.election = ?{clause}",
                parameters,
            ).fetchone()
            if not totals["stations"]:
                raise DatasetError(f"no polling stations for that area in {election}")
            votes = db.execute(
                "SELECT p.party_id, p.name, sum(v.votes) AS votes FROM stations s "
                "JOIN votes v USING (station_id) JOIN parties p USING (party_id) "
                f"WHERE s.election = ?{clause} GROUP BY p.party_id "
                "HAVING sum(v.votes) > 0 ORDER BY 3 DESC, p.name",
                parameters,
            ).fetchall()
            seats = self._seats(db, election, area)
            statuses = {
                row[0]: row[1]
                for row in db.execute(
                    "SELECT s.quality_status, count(*) FROM stations s "
                    f"WHERE s.election = ?{clause} GROUP BY 1 ORDER BY 2 DESC",
                    parameters,
                )
            }
            details = db.execute(
                "SELECT s.record_type, s.province, s.municipality, s.district, s.section, "
                "s.station, s.quality_status, s.quality_issues, s.correction, s.official_check "
                f"FROM stations s WHERE s.election = ?{clause} AND s.quality_status <> 'ok' "
                "ORDER BY s.quality_status IN ('inconsistent', 'incomplete') DESC, s.station_id "
                "LIMIT 5",
                parameters,
            ).fetchall()
        figures = {f: totals[f] for f in FIGURES}
        # Votes the source could not give are unknown, so the sums are a lower bound.
        parties = []
        for row in votes:
            party = {
                "party": row["name"],
                "votes": row["votes"],
                "pct_of_valid": _pct(row["votes"], figures["valid_votes"]),
            }
            if seats:
                party["seats"] = seats.get(row["party_id"], 0)
            parties.append(party)
        return {
            "election": election,
            "date": self._entry(election)["label"],
            "area": self._describe(area, totals["municipality"]),
            "stations": totals["stations"],
            "includes_votes_from_abroad": cera,
            **figures,
            "turnout_pct": _pct(figures["voters"], figures["electorate"]),
            "blank_pct_of_valid": _pct(figures["blank_votes"], figures["valid_votes"]),
            "null_pct_of_voters": _pct(figures["null_votes"], figures["voters"]),
            "parties": parties,
            "quality": statuses,
            "quality_details": [
                {k: row[k] for k in row.keys() if row[k] is not None}  # noqa: SIM118
                for row in details
            ],
            "notes": self._notes(election, area, statuses, bool(seats)),
        }

    @staticmethod
    def _seats(db: sqlite3.Connection, election: int, area: Area) -> dict[int, int]:
        if area.municipality is not None:
            return {}
        clause = "" if area.province is None else " AND province_code = ?"
        values = [] if area.province is None else [area.province]
        return {
            row[0]: row[1]
            for row in db.execute(
                "SELECT party_id, sum(seats) FROM seats WHERE election = ?"
                f"{clause} GROUP BY party_id",
                [election, *values],
            )
        }

    @staticmethod
    def _describe(area: Area, municipality: str | None) -> dict[str, Any]:
        described: dict[str, Any] = {
            "province": "Andalucía" if area.province is None else PROVINCE_NAMES[area.province]
        }
        if area.municipality is not None:
            described |= {"municipality": municipality, "municipality_code": area.municipality}
        for key in ("district", "section", "station"):
            if (value := getattr(area, key)) is not None:
                described[key] = value
        return described

    @staticmethod
    def _notes(election: int, area: Area, statuses: Mapping[str, int], seats: bool) -> list[str]:
        notes = []
        if n := statuses.get("incomplete"):
            notes.append(
                f"{n} record(s) lack figures in the source; they are unknown, not zero, "
                "so the sums may fall short."
            )
        if n := statuses.get("inconsistent"):
            notes.append(f"{n} record(s) hold figures that contradict each other in the source.")
        if n := statuses.get("corrected"):
            notes.append(f"{n} record(s) carry a verified correction of a known source error.")
        if area.municipality is None:
            if not seats:
                notes.append("The source does not publish seats for this election.")
            if election in OTHER_COUNT:
                notes.append(
                    "In 1982, 1986 and 1990 the source's province totals and seats come from "
                    "another count, so they differ from these sums of polling stations."
                )
        return notes

    def compare(
        self,
        elections: Sequence[int],
        area: Area,
        *,
        party: str | None = None,
        top: int = 6,
    ) -> list[dict[str, Any]]:
        """The same area in several elections, oldest first."""
        self.ensure(elections)
        compared: list[dict[str, Any]] = []
        for election in sorted(set(elections)):
            try:
                full = self.results(election, area)
            except DatasetError as exc:
                compared.append({"election": election, "unavailable": str(exc)})
                continue
            if party is None:
                parties = full["parties"][:top]
            else:
                names = {r["name"] for r in self.find_parties(election, party)}
                parties = [p for p in full["parties"] if p["party"] in names]
            keep = ("election", "date", "area", "electorate", "voters", "turnout_pct")
            compared.append(
                {k: full[k] for k in keep}
                | {"valid_votes": full["valid_votes"], "parties": parties}
                | {"quality": full["quality"], "notes": full["notes"]}
            )
        return compared

    def rank(
        self,
        election: int,
        level: str,
        *,
        party: str | None = None,
        metric: str | None = None,
        area: Area | None = None,
        ascending: bool = False,
        min_electorate: int = 0,
        limit: int = 20,
    ) -> dict[str, Any]:
        """Areas of one level ordered by the share of a party list or by a turnout metric."""
        if (party is None) == (metric is None):
            raise DatasetError("give either a party or a metric")
        if level not in LEVELS:
            raise DatasetError(f"level must be one of {', '.join(LEVELS)}")
        self.ensure([election])
        columns = LEVELS[level]
        clause, values = (area or Area()).where()
        chosen = None
        join, parameters = "", []
        if party is not None:
            chosen = self._party(election, party)
            join = "LEFT JOIN votes v ON v.station_id = s.station_id AND v.party_id = ? "
            parameters.append(chosen["party_id"])
            part, whole = "coalesce(sum(v.votes), 0)", "sum(s.valid_votes)"
        else:
            if metric not in METRICS:
                raise DatasetError(f"metric must be one of {', '.join(METRICS)}")
            part, whole = (f"sum(s.{c})" for c in METRICS[metric])
        selected = ", ".join(f"s.{c}" for c in columns)
        group = ", ".join(f"s.{c}" for c in columns if c not in ("province", "municipality"))
        order = "ASC" if ascending else "DESC"
        with closing(self._connect()) as db:
            rows = db.execute(
                f"SELECT {selected}, sum(s.electorate) AS electorate, {part} AS value, "
                f"{whole} AS total, "
                "sum(s.quality_status IN ('inconsistent', 'incomplete')) AS flagged_stations "
                f"FROM stations s {join}"
                f"WHERE s.election = ? AND s.record_type = 'station'{clause} GROUP BY {group} "
                f"HAVING {whole} > 0 AND sum(s.electorate) >= ? "
                f"ORDER BY 1.0 * {part} / {whole} {order}, {group}",
                [*parameters, election, *values, min_electorate],
            ).fetchall()
        names = ("votes", "valid_votes") if metric is None else METRICS[metric]
        ranking = []
        for row in rows[:limit]:
            item = {c: row[c] for c in (*columns, "electorate")}
            item |= {names[0]: row["value"], names[1]: row["total"]}
            item["pct"] = _pct(row["value"], row["total"])
            if row["flagged_stations"]:
                item["flagged_stations"] = row["flagged_stations"]
            ranking.append(item)
        return {
            "election": election,
            "level": level,
            "ranked_by": chosen["name"] if chosen is not None else metric,
            "order": "lowest first" if ascending else "highest first",
            "areas_compared": len(rows),
            "areas": ranking,
            "notes": ["Votes from abroad (CERA) are left out: they belong to no municipality."],
        }

    def query(self, sql: str, elections: Sequence[int], limit: int = 100) -> dict[str, Any]:
        """Run one read-only SELECT over the chosen elections."""
        chosen = sorted(set(elections))
        if not chosen:
            raise DatasetError("name at least one election")
        self.ensure(chosen)
        limit = max(1, min(limit, MAX_SQL_ROWS))
        scope = ", ".join(map(str, chosen))
        deadline = time.monotonic() + SQL_SECONDS
        with closing(self._connect()) as db:
            # Temporary views hide the elections that happen to be loaded but were not asked for.
            for table in TABLES:
                db.execute(
                    f"CREATE TEMP VIEW {table} AS SELECT * FROM main.{table} "
                    f"WHERE election IN ({scope})"
                )
            db.setlimit(sqlite3.SQLITE_LIMIT_LENGTH, 10_000_000)
            db.set_authorizer(_only_reads)
            db.set_progress_handler(lambda: time.monotonic() > deadline, 10_000)
            try:
                cursor = db.execute(sql)
                if cursor.description is None:
                    raise DatasetError("only SELECT statements are allowed")
                columns = [c[0] for c in cursor.description]
                rows = [list(row) for row in cursor.fetchmany(limit + 1)]
            except sqlite3.OperationalError as exc:
                if "interrupted" in str(exc):
                    raise DatasetError(
                        f"the query took over {SQL_SECONDS:.0f} s: narrow or aggregate it"
                    ) from exc
                raise DatasetError(f"SQL error: {exc}") from exc
            except (sqlite3.Error, sqlite3.Warning) as exc:
                raise DatasetError(f"SQL error (one read-only SELECT is allowed): {exc}") from exc
        rows = [[c.hex() if isinstance(c, bytes) else c for c in row] for row in rows]
        return {"columns": columns, "rows": rows[:limit], "truncated": len(rows) > limit}

    @property
    def source(self) -> str:
        return f"{ATTRIBUTION} · andalucia-siel-api, {self.catalog['version']}"


def _only_reads(action: int, *_: str | None) -> int:
    allowed = {
        sqlite3.SQLITE_SELECT,
        sqlite3.SQLITE_READ,
        sqlite3.SQLITE_FUNCTION,
        sqlite3.SQLITE_RECURSIVE,
    }
    return sqlite3.SQLITE_OK if action in allowed else sqlite3.SQLITE_DENY


def _index_stations(db: sqlite3.Connection, election: int, packed: BinaryIO) -> dict[str, int]:
    """Load the wide table and return the id of each party list.

    Zeros are not stored: the table has a zero both for a list without votes and for
    one that did not stand in the province. An empty cell (unknown) is stored as NULL.
    """
    reader = csv.reader(
        io.TextIOWrapper(gzip.GzipFile(fileobj=packed), encoding="utf-8-sig", newline="")
    )
    header = next(reader)
    if header[: len(BASE_FIELDS)] != BASE_FIELDS:
        raise DatasetError("this release has a table layout that this version cannot read")
    parties = {}
    for name in header[len(BASE_FIELDS) :]:
        cursor = db.execute(
            "INSERT INTO parties (election, acronym, name) VALUES (?, ?, ?)",
            [election, acronym(name), name],
        )
        assert cursor.lastrowid is not None
        parties[name] = cursor.lastrowid
    ids = list(parties.values())
    for cells in reader:
        row = dict(zip(BASE_FIELDS, cells, strict=False))
        cera = row["record_type"] == "cera"
        cursor = db.execute(
            f"INSERT INTO stations VALUES (NULL{', ?' * 20})",
            [
                election,
                row["record_type"],
                int(row["province_code"]),
                row["province_name"],
                _integer(row["municipality_code"]),
                row["municipality_name"] or None,
                _integer(row["district_code"]),
                row["section"] or None,
                None if cera else row["station"],
                *(_integer(row[f]) for f in FIGURES),
                row["quality_status"],
                row["quality_issues"] or None,
                row["correction"] or None,
                row["official_check"] or None,
            ],
        )
        station = cursor.lastrowid
        db.executemany(
            "INSERT INTO votes VALUES (?, ?, ?, ?)",
            (
                (station, party, election, _integer(cell))
                for party, cell in zip(ids, cells[len(BASE_FIELDS) :], strict=True)
                if cell != "0"
            ),
        )
    return parties


def _area_counts(packed: BinaryIO) -> Iterator[tuple[int, int | None, dict[str, Any]]]:
    """The source's own vote counts of each province and municipality."""
    prefix = "/v1/escrutinio/ambito/"
    paths = {f"{prefix}provincia", f"{prefix}municipio"}
    markers = [f'"{path}"'.encode() for path in sorted(paths)]
    for line in gzip.GzipFile(fileobj=packed):
        if any(marker in line for marker in markers):
            item = json.loads(line)
            if item["path"] in paths and item["ok"]:
                params = item["params"]
                yield int(params["provincia"]), params.get("municipio"), item["response"]


def _index_seats(
    db: sqlite3.Connection,
    election: int,
    province: int,
    response: Mapping[str, Any],
    parties: Mapping[str, int],
) -> None:
    for vote in response.get("votos") or ():
        if vote.get("diputados") and vote["conjunto"] in parties:
            db.execute(
                "INSERT INTO seats VALUES (?, ?, ?, ?)",
                [election, province, parties[vote["conjunto"]], int(vote["diputados"])],
            )


def _index_name(
    db: sqlite3.Connection,
    election: int,
    province: int,
    municipality: int,
    response: Mapping[str, Any],
) -> None:
    """Name the municipalities that the source's catalog lists without one.

    The catalog has no name for most municipalities created since the 1980s (El Ejido,
    for example), so neither has the wide table; their own vote count does.
    """
    name = ((response.get("idescrutinio") or {}).get("municipio") or {}).get("valor")
    if name:
        db.execute(
            "UPDATE stations SET municipality = ? WHERE election = ? AND province_code = ? "
            "AND municipality_code = ? AND municipality IS NULL",
            [name, election, province, municipality],
        )

"""Build the per-election data files from the archive, without network access.

Files written to ``<output>/<election_type>-<election>/``:

``results_wide.csv.gz``
    One row per polling station plus one CERA row per province; one column per
    party list. The Andalusia-wide CERA row is left out so votes cast abroad
    are not counted twice.
``results_long.csv.gz``
    The same records, one row per record and party list.
``records.ndjson.gz``
    Structured records with the original summary and count, statuses and URLs.
``responses.ndjson.gz``
    Every archived response of the election, with provenance.
``source_issues.json``
    Failed requests grouped by likely cause.
``manifest.json``
    Counts, coverage, quality and SHA-256 of every file. Written last.

Missing values are left empty: an unknown vote count is never written as zero.
"""

from __future__ import annotations

import base64
import csv
import gzip
import hashlib
import io
import json
import shutil
import tempfile
from collections import Counter
from collections.abc import Iterator, Mapping
from dataclasses import dataclass, replace
from datetime import UTC, datetime
from pathlib import Path
from typing import Any, cast

from andalucia_siel import __version__
from andalucia_siel.audit import classify_failures, reconcile_coverage
from andalucia_siel.corrections import (
    FIGURES,
    NOT_A_STATION,
    Correction,
    StationData,
    reconcile_area,
)
from andalucia_siel.crawl import count_path, summary_path
from andalucia_siel.official import OfficialCheck, check_official
from andalucia_siel.quality import (
    Assessment,
    FetchStatus,
    QualityStatus,
    assess,
    classify_fetch,
    is_count,
)
from andalucia_siel.store import Node, Store, StoredResponse, canonical

LOCATION_FIELDS = [
    "province_code",
    "province_name",
    "municipality_code",
    "municipality_name",
    "district_code",
    "district_name",
    "section_code",
    "section",
    "station_code",
    "station",
]
FIGURE_FIELDS = [
    "electorate",
    "voters",
    "abstentions",
    "turnout_pct",
    "abstention_pct",
    "null_votes",
    "null_pct_of_voters",
    "valid_votes",
    "blank_votes",
    "blank_pct_of_valid",
    "party_list_votes",
]
STATUS_FIELDS = [
    "fetch_status",
    "fetch_error",
    "quality_status",
    "quality_issues",
    "correction",
    "official_check",
]
BASE_FIELDS = [
    "record_type",
    "election_type",
    "election",
    *LOCATION_FIELDS,
    *STATUS_FIELDS,
    *FIGURE_FIELDS,
]
VOTE_FIELDS = ["party_list", "votes", "vote_pct", "seats"]


def pct(part: Any, total: Any) -> float | None:
    if not isinstance(part, int | float) or not isinstance(total, int | float) or not total:
        return None
    return round(part / total * 100, 4)


@dataclass(frozen=True)
class ResultRecord:
    """A summary/count pair for one scope, with its statuses."""

    record_type: str  # "station", "cera" (province) or "cera_andalusia"
    node: Node
    summary: Any
    count: Any
    summary_response: StoredResponse | None
    count_response: StoredResponse | None
    fetch_status: FetchStatus
    assessment: Assessment
    correction: Correction | None = None
    official: OfficialCheck | None = None

    @property
    def excluded(self) -> bool:
        return self.correction is not None and NOT_A_STATION in self.correction.rules

    @property
    def source_votes(self) -> list[dict[str, Any]]:
        votes = self.count.get("votos") if isinstance(self.count, dict) else None
        return [v for v in votes if isinstance(v, dict)] if isinstance(votes, list) else []

    @property
    def votes(self) -> list[dict[str, Any]]:
        """Votes per party list, corrected when a verified correction applies."""
        if self.correction is None:
            return self.source_votes
        corrected = self.correction.votes
        valid = self.correction.summary.get("votosvalidos")
        seats = {v.get("conjunto"): v.get("diputados") for v in self.source_votes}
        order = [
            party
            for v in self.source_votes
            if isinstance(party := v.get("conjunto"), str) and party in corrected
        ]
        order += sorted(set(corrected) - set(order), key=lambda p: (-corrected[p], p))
        return [
            {
                "conjunto": party,
                "numvotos": corrected[party],
                "porcentajeVotos": round(corrected[party] / valid * 100, 2) if valid else None,
                "diputados": seats.get(party),
            }
            for party in order
        ]

    @property
    def summary_figures(self) -> dict[str, Any]:
        if self.correction is not None:
            return self.correction.summary
        return self.summary if isinstance(self.summary, dict) else {}

    @property
    def quality_status(self) -> QualityStatus:
        if self.correction is not None:
            return QualityStatus.CORRECTED
        if self.official is not None:
            return self.official.status
        return self.assessment.status

    @property
    def party_votes_known(self) -> bool:
        """Whether a party list absent from this record truly got zero votes."""
        if self.correction is not None:
            return True
        if self.official is not None and self.official.status is QualityStatus.OFFICIAL_ZERO:
            return True  # the official count gives every party list zero
        return (
            self.fetch_status is FetchStatus.OK
            and self.assessment.status is not QualityStatus.INCOMPLETE
        )

    @property
    def fetch_error(self) -> str | None:
        errors = [
            f"{r.path}: {r.error}"
            for r in (self.summary_response, self.count_response)
            if r is not None and not r.ok
        ]
        missing = [
            name
            for name, r in (("summary", self.summary_response), ("count", self.count_response))
            if r is None
        ]
        errors += [f"{name}: not requested" for name in missing]
        return " | ".join(errors) or None

    def base_row(self) -> dict[str, Any]:
        s = self.summary_figures
        voters, electorate, valid = s.get("votostotales"), s.get("censo"), s.get("votosvalidos")
        context = self.node.context
        row: dict[str, Any] = {
            "record_type": "cera" if self.record_type.startswith("cera") else "station",
            "election_type": self.node.params["tconvocatoria"],
            "election": self.node.params["fconvocatoria"],
            **{field: context.get(field) for field in LOCATION_FIELDS},
            "fetch_status": self.fetch_status.value,
            "fetch_error": self.fetch_error,
            "quality_status": self.quality_status.value,
            "quality_issues": self.assessment.issues_text or None,
            "correction": self._correction_text(),
            "official_check": self.official.note if self.official else None,
            "electorate": electorate,
            "voters": voters,
            "abstentions": s.get("abstenciones"),
            "turnout_pct": pct(voters, electorate),
            "abstention_pct": pct(s.get("abstenciones"), electorate),
            "null_votes": s.get("votosnulos"),
            "null_pct_of_voters": pct(s.get("votosnulos"), voters),
            "valid_votes": valid,
            "blank_votes": s.get("votosblanco"),
            "blank_pct_of_valid": pct(s.get("votosblanco"), valid),
            "party_list_votes": s.get("votoscandidatura"),
        }
        if self.record_type.startswith("cera"):
            row["station"] = "CERA"
        return row

    def _correction_text(self) -> str | None:
        if self.correction is None:
            return None
        return f"{', '.join(self.correction.rules)}: {self.correction.note}"

    def to_json(self) -> dict[str, Any]:
        correction = None
        if self.correction is not None:
            correction = {
                "rules": list(self.correction.rules),
                "notes": list(self.correction.notes),
                "summary": self.correction.summary or None,
                "votes": self.correction.votes or None,
            }
        return {
            "record_type": self.record_type,
            "params": self.node.params,
            "context": self.node.context,
            "fetch_status": self.fetch_status.value,
            "fetch_error": self.fetch_error,
            "quality_status": self.quality_status.value,
            "quality_issues": list(self.assessment.issues),
            "correction": correction,
            "official_check": (
                {"status": self.official.status.value, "note": self.official.note}
                if self.official
                else None
            ),
            "summary_url": self.summary_response.url if self.summary_response else None,
            "count_url": self.count_response.url if self.count_response else None,
            "summary": self.summary,
            "count": self.count,
        }


def build_record(store: Store, record_type: str, node: Node) -> ResultRecord:
    cera = record_type.startswith("cera")
    summary_response = store.get(summary_path(node.level, cera=cera), node.params)
    count_response = store.get(count_path(node.level, cera=cera), node.params)
    summary = store.data(summary_response)
    count = store.data(count_response)
    fetch_status = classify_fetch(
        cera=cera,
        summary_ok=bool(summary_response and summary_response.ok),
        count_ok=bool(count_response and count_response.ok),
        summary=summary if isinstance(summary, dict) else None,
    )
    return ResultRecord(
        record_type=record_type,
        node=node,
        summary=summary,
        count=count,
        summary_response=summary_response,
        count_response=count_response,
        fetch_status=fetch_status,
        assessment=assess(summary, count, node.params, fetch_status=fetch_status),
    )


def station_key(node: Node) -> tuple[Any, ...]:
    p = node.params
    return (p["provincia"], p["municipio"], p["distrito"], str(p["seccion"]), str(p["mesa"]))


def iter_records(store: Store, election_type: int, election: int) -> Iterator[ResultRecord]:
    """Polling stations in territorial order, then CERA for Andalusia and provinces."""
    for node in sorted(store.nodes(election_type, election, "mesa"), key=station_key):
        yield build_record(store, "station", node)
    for node in store.nodes(election_type, election, "cautonoma"):
        yield build_record(store, "cera_andalusia", node)
    provinces = store.nodes(election_type, election, "provincia")
    for node in sorted(provinces, key=lambda n: n.params["provincia"]):
        yield build_record(store, "cera", node)


def name_municipalities(
    store: Store, election_type: int, election: int, records: list[ResultRecord]
) -> list[ResultRecord]:
    """Name the municipalities that the source's catalog lists without a name.

    The catalog has no name for 28 municipalities, most of them created since the
    1980s (El Ejido, Torremolinos...), but their own results state it.
    """
    names: dict[tuple[Any, Any], str] = {}
    for node in store.nodes(election_type, election, "municipio"):
        if node.context.get("municipality_name"):
            continue
        for path in (count_path("municipio"), summary_path("municipio")):
            data = store.data(store.get(path, node.params))
            identity = data.get("idescrutinio") if isinstance(data, dict) else None
            place = identity.get("municipio") if isinstance(identity, dict) else None
            name = place.get("valor") if isinstance(place, dict) else None
            if isinstance(name, str) and name.strip():
                names[node.params["provincia"], node.params["municipio"]] = name
                break

    def named(record: ResultRecord) -> ResultRecord:
        node = record.node
        name = names.get((node.params.get("provincia"), node.params.get("municipio")))
        if name is None:
            return record
        return replace(
            record, node=replace(node, context={**node.context, "municipality_name": name})
        )

    return [named(r) for r in records] if names else records


def _aggregate(store: Store, level: str, node: Node) -> tuple[Any, dict[str, int] | None]:
    summary = store.data(store.get(summary_path(level), node.params))
    count = store.data(store.get(count_path(level), node.params))
    votes = count.get("votos") if isinstance(count, dict) else None
    if not isinstance(votes, list) or not all(
        isinstance(v, dict) and isinstance(v.get("conjunto"), str) and is_count(v.get("numvotos"))
        for v in votes
    ):
        return summary, None
    return summary, {v["conjunto"]: v["numvotos"] for v in votes}


def apply_corrections(
    store: Store,
    election_type: int,
    election: int,
    records: list[ResultRecord],
    references: Mapping[str, Any] | None = None,
) -> list[ResultRecord]:
    """Attach verified corrections to station records: by section, district, municipality.

    Where the API municipal summary is internally inconsistent, an official municipal
    summary from ``references`` (IECA) is used as the target instead.
    """
    official = ((references or {}).get(f"{election_type}/{election}") or {}).get(
        "municipal_summaries", {}
    )
    stations = {station_key(r.node): r for r in records if r.record_type == "station"}

    def data(key: tuple[Any, ...], found: Mapping[tuple[Any, ...], Correction]) -> StationData:
        record, correction = stations[key], found.get(key)
        if correction is not None:
            return StationData(key, correction.summary, correction.votes)
        votes = None
        if record.count_response is not None and record.count_response.ok:
            source = record.source_votes
            if all(
                isinstance(v.get("conjunto"), str) and is_count(v.get("numvotos")) for v in source
            ):
                votes = {v["conjunto"]: v["numvotos"] for v in source}
        return StationData(key, record.summary if isinstance(record.summary, dict) else None, votes)

    found: dict[tuple[Any, ...], Correction] = {}
    for level, width in (("seccion", 4), ("distrito", 3), ("municipio", 2)):
        groups: dict[tuple[Any, ...], list[tuple[Any, ...]]] = {}
        for key in stations:
            groups.setdefault(key[:width], []).append(key)
        label = {"seccion": "section", "distrito": "district"}.get(level, "municipal")
        for node in store.nodes(election_type, election, level):
            p = node.params
            area = (p["provincia"], p["municipio"], p.get("distrito"), str(p.get("seccion")))
            keys = groups.get(area[:width])
            if not keys:
                continue
            summary, votes = _aggregate(store, level, node)
            reference = official.get(f"{p['provincia']}/{p['municipio']}")
            use_reference = bool(
                level == "municipio" and reference and not _summary_consistent(summary)
            )
            if use_reference:
                summary = {**(summary or {}), **{k: reference[k] for k in FIGURES}}
            stage = reconcile_area(
                [data(k, found) for k in keys if k not in found or found[k].summary],
                summary,
                votes,
                level=label,
            )
            for hashable, correction in stage.items():
                key = cast(tuple[Any, ...], hashable)
                if use_reference:
                    correction = replace(
                        correction,
                        notes=(
                            *correction.notes,
                            "the API municipal summary is inconsistent; verified against the "
                            "official IECA municipal results instead",
                        ),
                    )
                if key in found and correction.summary:
                    previous = found[key]
                    correction = Correction(
                        rules=tuple(dict.fromkeys(previous.rules + correction.rules)),
                        summary=correction.summary,
                        votes=correction.votes,
                        notes=previous.notes + correction.notes,
                    )
                found[key] = correction
    return [
        replace(r, correction=found[station_key(r.node)])
        if r.record_type == "station" and station_key(r.node) in found
        else r
        for r in records
    ]


def _open_csv(path: Path) -> Any:
    return _gzip_text(path, newline="")


def _gzip_text(path: Path, newline: str | None = None) -> io.TextIOWrapper:
    """A text stream into a gzip file with no timestamp, so equal data gives equal bytes."""
    raw = gzip.GzipFile(path, "wb", mtime=0)
    return io.TextIOWrapper(raw, encoding="utf-8", newline=newline)


def _sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as stream:
        for block in iter(lambda: stream.read(1 << 20), b""):
            digest.update(block)
    return digest.hexdigest()


def export_election(
    store: Store,
    election_type: int,
    election: int,
    output: Path,
    *,
    references: Mapping[str, Any] | None = None,
    corrections: bool = True,
    generated_at: str | None = None,
) -> dict[str, Any]:
    """Write the election's files and return its manifest.

    ``generated_at`` fixes the manifest timestamp, so that a release built twice
    from the same archive is byte-identical; by default it is the current time.

    With ``corrections`` (the default), verified corrections of known source
    errors are applied to the tables; the original responses are kept as-is.

    Files are built in a temporary folder and moved into place at the end, the
    manifest last, so an interrupted export never leaves a mix of old and new.
    """
    target = Path(output) / f"{election_type}-{election}"
    target.parent.mkdir(parents=True, exist_ok=True)
    records = name_municipalities(
        store, election_type, election, list(iter_records(store, election_type, election))
    )
    if corrections:
        records = apply_corrections(store, election_type, election, records, references)
        official = ((references or {}).get(f"{election_type}/{election}") or {}).get(
            "official_results"
        )
        checks = check_official(records, official)
        records = [
            replace(r, official=checks[i]) if i in checks else r for i, r in enumerate(records)
        ]
    tabular = [r for r in records if r.record_type != "cera_andalusia" and not r.excluded]
    parties = sorted({v["conjunto"] for r in tabular for v in r.votes if v.get("conjunto")})

    with tempfile.TemporaryDirectory(prefix=".export-", dir=target.parent) as temp:
        folder = Path(temp)
        with _open_csv(folder / "results_wide.csv.gz") as stream:
            writer = csv.DictWriter(stream, fieldnames=BASE_FIELDS + parties)
            writer.writeheader()
            for record in tabular:
                row = record.base_row()
                default = 0 if record.party_votes_known else None
                row.update(dict.fromkeys(parties, default))
                row.update(
                    {v["conjunto"]: v.get("numvotos") for v in record.votes if v.get("conjunto")}
                )
                writer.writerow(row)
        with _open_csv(folder / "results_long.csv.gz") as stream:
            writer = csv.DictWriter(stream, fieldnames=BASE_FIELDS + VOTE_FIELDS)
            writer.writeheader()
            for record in tabular:
                base = record.base_row()
                for vote in record.votes:
                    writer.writerow(
                        {
                            **base,
                            "party_list": vote.get("conjunto"),
                            "votes": vote.get("numvotos"),
                            "vote_pct": vote.get("porcentajeVotos"),
                            "seats": vote.get("diputados"),
                        }
                    )
        with _gzip_text(folder / "records.ndjson.gz") as stream:
            for record in records:
                stream.write(canonical(record.to_json()) + "\n")
        response_count = 0
        with _gzip_text(folder / "responses.ndjson.gz") as stream:
            for response in store.responses(election_type=election_type, election=election):
                response_count += 1
                stream.write(canonical(_response_json(store, response)) + "\n")
        issues = classify_failures(store, election_type, election)
        (folder / "source_issues.json").write_text(
            json.dumps(issues, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
        )

        stations = [r for r in records if r.record_type == "station" and not r.excluded]
        excluded = [r for r in records if r.excluded]
        cera = [r for r in records if r.record_type == "cera"]
        coverage = reconcile_coverage(
            store,
            election_type,
            election,
            references or {},
            excluded=[r.node.params for r in excluded],
        )
        quality = Counter(r.quality_status.value for r in stations)
        applied = Counter(rule for r in records if r.correction for rule in r.correction.rules)
        checked = [r for r in records if r.official is not None]
        official_results = ((references or {}).get(f"{election_type}/{election}") or {}).get(
            "official_results"
        )
        manifest = {
            "election_type": election_type,
            "election": election,
            "generated_at": generated_at or datetime.now(UTC).isoformat(timespec="seconds"),
            "exporter": f"andalucia-siel {__version__}",
            "coverage": coverage,
            "counts": {
                "stations": len(stations),
                "cera_province_records": len(cera),
                "responses": response_count,
                "failed_requests": issues["failed_requests"],
                "station_quality": dict(sorted(quality.items())),
                "station_fetch_status": dict(
                    sorted(Counter(r.fetch_status.value for r in stations).items())
                ),
                "cera_quality": dict(
                    sorted(Counter(r.assessment.status.value for r in cera).items())
                ),
            },
            "source_issue_counts": issues["by_category"],
            "corrections": {
                "applied": corrections,
                "by_rule": dict(sorted(applied.items())),
                "excluded_stations": [
                    {**r.node.context, "reason": r.correction.note}
                    for r in excluded
                    if r.correction is not None
                ],
            },
            "official_results_check": {
                "applied": corrections and bool(official_results),
                "source": (official_results or {}).get("source"),
                "publication": (official_results or {}).get("publication"),
                "by_status": dict(sorted(Counter(r.quality_status.value for r in checked).items())),
                "stations": [
                    {**r.node.context, "status": r.quality_status.value, "note": r.official.note}
                    for r in checked
                    if r.official is not None
                ],
            },
            "data_complete": coverage["coverage_complete"]
            and quality.get(QualityStatus.INCOMPLETE.value, 0) == 0,
            "files": [
                {"name": p.name, "bytes": p.stat().st_size, "sha256": _sha256(p)}
                for p in sorted(folder.iterdir())
            ],
        }
        (folder / "manifest.json").write_text(
            json.dumps(manifest, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
        )
        target.mkdir(exist_ok=True)
        for path in sorted(folder.iterdir(), key=lambda p: p.name == "manifest.json"):
            shutil.move(path, target / path.name)
    return manifest


def _response_json(store: Store, response: StoredResponse) -> dict[str, Any]:
    body = store.body(response)
    data: dict[str, Any] = {
        "request_id": response.request_id,
        "path": response.path,
        "params": response.params,
        "url": response.url,
        "status": response.status,
        "ok": response.ok,
        "error": response.error,
        "attempts": response.attempts,
        "fetched_at": response.fetched_at,
        "sha256": response.sha256,
        "headers": response.headers,
    }
    try:
        data["response"] = json.loads(body) if body else None
    except (ValueError, UnicodeDecodeError):
        data["response_base64"] = base64.b64encode(body).decode()
    return data


def _summary_consistent(summary: Mapping[str, Any] | None) -> bool:
    if not summary or not all(is_count(summary.get(k)) for k in FIGURES):
        return False
    return bool(
        summary["censo"] == summary["votostotales"] + summary["abstenciones"]
        and summary["votostotales"] == summary["votosvalidos"] + summary["votosnulos"]
        and summary["votosvalidos"] == summary["votosblanco"] + summary["votoscandidatura"]
    )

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
import json
import shutil
import tempfile
from collections import Counter
from collections.abc import Iterator, Mapping
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from andalucia_siel import __version__
from andalucia_siel.audit import classify_failures, reconcile_coverage
from andalucia_siel.crawl import count_path, summary_path
from andalucia_siel.quality import Assessment, FetchStatus, QualityStatus, assess, classify_fetch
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
STATUS_FIELDS = ["fetch_status", "fetch_error", "quality_status", "quality_issues"]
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

    @property
    def votes(self) -> list[dict[str, Any]]:
        votes = self.count.get("votos") if isinstance(self.count, dict) else None
        return [v for v in votes if isinstance(v, dict)] if isinstance(votes, list) else []

    @property
    def party_votes_known(self) -> bool:
        """Whether a party list absent from this record truly got zero votes."""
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
        s = self.summary if isinstance(self.summary, dict) else {}
        voters, electorate, valid = s.get("votostotales"), s.get("censo"), s.get("votosvalidos")
        context = self.node.context
        row: dict[str, Any] = {
            "record_type": "cera" if self.record_type.startswith("cera") else "station",
            "election_type": self.node.params["tconvocatoria"],
            "election": self.node.params["fconvocatoria"],
            **{field: context.get(field) for field in LOCATION_FIELDS},
            "fetch_status": self.fetch_status.value,
            "fetch_error": self.fetch_error,
            "quality_status": self.assessment.status.value,
            "quality_issues": self.assessment.issues_text or None,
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

    def to_json(self) -> dict[str, Any]:
        return {
            "record_type": self.record_type,
            "params": self.node.params,
            "context": self.node.context,
            "fetch_status": self.fetch_status.value,
            "fetch_error": self.fetch_error,
            "quality_status": self.assessment.status.value,
            "quality_issues": list(self.assessment.issues),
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


def _open_csv(path: Path) -> Any:
    return gzip.open(path, "wt", encoding="utf-8", newline="")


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
) -> dict[str, Any]:
    """Write the election's files and return its manifest.

    Files are built in a temporary folder and moved into place at the end, the
    manifest last, so an interrupted export never leaves a mix of old and new.
    """
    target = Path(output) / f"{election_type}-{election}"
    target.parent.mkdir(parents=True, exist_ok=True)
    records = list(iter_records(store, election_type, election))
    tabular = [r for r in records if r.record_type != "cera_andalusia"]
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
        with gzip.open(folder / "records.ndjson.gz", "wt", encoding="utf-8") as stream:
            for record in records:
                stream.write(canonical(record.to_json()) + "\n")
        response_count = 0
        with gzip.open(folder / "responses.ndjson.gz", "wt", encoding="utf-8") as stream:
            for response in store.responses(election_type=election_type, election=election):
                response_count += 1
                stream.write(canonical(_response_json(store, response)) + "\n")
        issues = classify_failures(store, election_type, election)
        (folder / "source_issues.json").write_text(
            json.dumps(issues, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
        )

        stations = [r for r in records if r.record_type == "station"]
        cera = [r for r in records if r.record_type == "cera"]
        coverage = reconcile_coverage(store, election_type, election, references or {})
        quality = Counter(r.assessment.status.value for r in stations)
        manifest = {
            "election_type": election_type,
            "election": election,
            "generated_at": datetime.now(UTC).isoformat(timespec="seconds"),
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

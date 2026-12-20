#!/usr/bin/env python3
"""Rebuild a published v1 data release with the v2 code, offline, and compare.

The v1 release ships every original API response of each election
(``respuestas.ndjson.gz``). They are served to the v2 crawler through a replay
transport, so the whole pipeline runs as it would against the live API. The v2
exports are then compared field by field with the v1 combined CSV.

Usage:
    python scripts/validate_against_v1.py RELEASE.zip WORKDIR [--election 202605 ...]
"""

from __future__ import annotations

import argparse
import base64
import csv
import gzip
import io
import json
import re
import sys
import zipfile
from collections import Counter, defaultdict
from pathlib import Path
from typing import Any

from andalucia_siel.crawl import Crawler
from andalucia_siel.export import export_election
from andalucia_siel.http import RawResponse, SielClient, TransportError
from andalucia_siel.replay import ReplayTransport, json_response
from andalucia_siel.spec import ApiSpec
from andalucia_siel.store import Store

ROOT = Path(__file__).resolve().parents[1]
BASE_URL = "https://replay.invalid/siel-api"
V1_QUALITY = {"ok": "ok", "inconsistente": "inconsistent", "incompleto": "incomplete"}
V1_FETCH = {
    "ok": "ok",
    "mesa_no_disponible": "summary_unavailable",
    "escrutinio_no_disponible": "count_unavailable",
    "resumen_cero_sin_escrutinio": "zero_summary_without_count",
    "cera_no_disponible": "cera_unavailable",
}
#: v1 combined-CSV column -> v2 wide-CSV column.
V1_COLUMNS = {
    "censo": "electorate",
    "votantes": "voters",
    "abstenciones": "abstentions",
    "participacion_pct": "turnout_pct",
    "abstencion_pct": "abstention_pct",
    "votos_nulos": "null_votes",
    "nulos_pct_votantes": "null_pct_of_voters",
    "votos_validos": "valid_votes",
    "votos_blanco": "blank_votes",
    "blanco_pct_validos": "blank_pct_of_valid",
    "votos_candidaturas": "party_list_votes",
}
V1_FIXED = {
    "tipo_registro",
    "ambito",
    "fuente_registro",
    "estado_descarga",
    "error_descarga",
    "estado_calidad",
    "incidencias_calidad",
    "tconvocatoria",
    "fconvocatoria",
    "provincia_clave",
    "provincia_nombre",
    "municipio_clave",
    "municipio_nombre",
    "distrito_clave",
    "distrito_nombre",
    "seccion_clave",
    "seccion_valor",
    "mesa_clave",
    "mesa_valor",
    *V1_COLUMNS,
}


def read_ndjson_gz(data: bytes) -> list[dict[str, Any]]:
    with gzip.open(io.BytesIO(data), "rt", encoding="utf-8") as stream:
        return [json.loads(line) for line in stream if line.strip()]


def read_csv_gz(data: bytes) -> list[dict[str, str]]:
    with gzip.open(io.BytesIO(data), "rt", encoding="utf-8", newline="") as stream:
        return list(csv.DictReader(stream))


def recorded(entry: dict[str, Any]) -> RawResponse | Exception:
    if entry["ok"]:
        return json_response(entry["response"])
    if entry["status"] is None:
        return TransportError(entry["error"] or "network error")
    body = base64.b64decode(entry.get("response_bytes_base64") or "")
    return RawResponse(entry["status"], body, {})


def build_transport(
    release: zipfile.ZipFile, elections: list[int]
) -> tuple[ReplayTransport, dict[int, list[dict[str, Any]]], dict[int, list[dict[str, str]]]]:
    transport = ReplayTransport(BASE_URL, {})
    responses: dict[int, list[dict[str, Any]]] = {}
    combined: dict[int, list[dict[str, str]]] = {}
    municipalities: dict[int, dict[int, str]] = defaultdict(dict)
    provinces: dict[int, str] = {}
    for election in elections:
        folder = f"elecciones/{election}/"
        entries = read_ndjson_gz(release.read(folder + "respuestas.ndjson.gz"))
        responses[election] = entries
        for entry in entries:
            transport.add(entry["path"], entry["params"], recorded(entry))
            if entry["path"] == "/v1/resumen/municipio":
                p = entry["params"]
                name = ""
                if entry["ok"]:
                    name = (
                        (entry["response"].get("idescrutinio") or {}).get("municipio") or {}
                    ).get("valor") or ""
                municipalities[p["provincia"]].setdefault(p["municipio"], name)
                if name:
                    municipalities[p["provincia"]][p["municipio"]] = name
        [csv_name] = [
            n
            for n in release.namelist()
            if re.fullmatch(rf"{folder}andalucia_t5_{election}_\w+\.csv\.gz", n)
        ]
        combined[election] = read_csv_gz(release.read(csv_name))
        for row in combined[election]:
            provinces[int(row["provincia_clave"])] = row["provincia_nombre"]

    # Catalogs without an election are not part of a release; rebuild them.
    transport.add(
        "/v1/opciones/provincia",
        {"cautonoma": 1},
        json_response([{"clave": k, "valor": v} for k, v in sorted(provinces.items())]),
    )
    transport.add(
        "/v1/opciones/fconvocatoria",
        {"tconvocatoria": 5},
        json_response([{"clave": e, "valor": str(e)} for e in elections]),
    )
    for province, towns in municipalities.items():
        transport.add(
            "/v1/opciones/municipio",
            {"cautonoma": 1, "provincia": province},
            json_response([{"clave": k, "valor": v} for k, v in sorted(towns.items())]),
        )
    return transport, responses, combined


def norm(value: Any) -> str:
    if value in (None, ""):
        return ""
    try:
        number = float(value)
    except (TypeError, ValueError):
        return str(value)
    return repr(round(number, 4))


def v1_key(row: dict[str, str]) -> tuple[str, ...]:
    if row["tipo_registro"] == "cera":
        return ("cera", row["provincia_clave"])
    return (
        row["provincia_clave"],
        row["municipio_clave"],
        row["distrito_clave"],
        row["seccion_valor"],
        row["mesa_valor"],
    )


def v2_key(row: dict[str, str]) -> tuple[str, ...]:
    if row["record_type"] == "cera":
        return ("cera", row["province_code"])
    return (
        row["province_code"],
        row["municipality_code"],
        row["district_code"],
        row["section"],
        row["station"],
    )


def compare(
    election: int,
    v1_rows: list[dict[str, str]],
    v2_rows: list[dict[str, str]],
    v1_responses: list[dict[str, Any]],
    store: Store,
) -> dict[str, Any]:
    old = {v1_key(r): r for r in v1_rows}
    new = {v2_key(r): r for r in v2_rows}
    differences: Counter[str] = Counter()
    examples: dict[str, list[Any]] = defaultdict(list)

    def note(kind: str, example: Any) -> None:
        differences[kind] += 1
        if len(examples[kind]) < 5:
            examples[kind].append(example)

    for key in old.keys() - new.keys():
        note("record only in v1", key)
    for key in new.keys() - old.keys():
        note("record only in v2", key)
    parties = [c for c in (v1_rows[0].keys() if v1_rows else []) if c not in V1_FIXED]
    for key in old.keys() & new.keys():
        a, b = old[key], new[key]
        if V1_QUALITY[a["estado_calidad"]] != b["quality_status"]:
            note("quality status", (key, a["estado_calidad"], b["quality_status"]))
        if V1_FETCH.get(a["estado_descarga"], a["estado_descarga"]) != b["fetch_status"]:
            note("fetch status", (key, a["estado_descarga"], b["fetch_status"]))
        for v1_col, v2_col in V1_COLUMNS.items():
            if norm(a[v1_col]) != norm(b[v2_col]):
                note(f"figure {v2_col}", (key, a[v1_col], b[v2_col]))
        for party in parties:
            if norm(a[party]) != norm(b.get(party)):
                note("party votes", (key, party, a[party], b.get(party)))
    v1_ids = {r["key"] for r in v1_responses}
    v2_ids = {r.request_id for r in store.responses(election_type=5, election=election)}
    v1_ok = {r["key"] for r in v1_responses if r["ok"]}
    v2_ok = {r.request_id for r in store.responses(election_type=5, election=election) if r.ok}
    if v1_ids - v2_ids:
        note("request only in v1", len(v1_ids - v2_ids))
    if v2_ids - v1_ids:
        note("request only in v2", len(v2_ids - v1_ids))
    if v1_ok != v2_ok:
        note("successful request sets differ", len(v1_ok ^ v2_ok))
    return {
        "election": election,
        "v1_records": len(old),
        "v2_records": len(new),
        "v1_requests": len(v1_ids),
        "v2_requests": len(v2_ids),
        "differences": dict(differences),
        "examples": {k: [repr(e) for e in v] for k, v in examples.items()},
    }


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("release", type=Path, help="v1 release ZIP with every election")
    parser.add_argument("workdir", type=Path, help="folder for the rebuilt archive and exports")
    parser.add_argument("--election", type=int, action="append", help="limit to these elections")
    parser.add_argument("--workers", type=int, default=8)
    args = parser.parse_args()

    spec = ApiSpec.from_openapi(
        json.loads((ROOT / "tests/fixtures/archive_api_schema.json").read_text())
    )
    references = json.loads((ROOT / "src/andalucia_siel/references.json").read_text())
    args.workdir.mkdir(parents=True, exist_ok=True)
    reports = []
    with zipfile.ZipFile(args.release) as release, Store(args.workdir / "archive.sqlite3") as store:
        available = sorted(
            {
                int(m.group(1))
                for n in release.namelist()
                if (m := re.match(r"elecciones/(\d+)/", n))
            }
        )
        # One election at a time keeps memory bounded.
        for election in args.election or available:
            transport, responses, combined = build_transport(release, [election])
            client = SielClient(base_url=BASE_URL, transport=transport, max_rps=1e9, max_retries=0)
            crawler = Crawler(client, store, spec, workers=args.workers)
            crawler.crawl_election(5, election, crawler.provinces())
            crawler.crawl_parties(5, election)
            manifest = export_election(
                store,
                5,
                election,
                args.workdir / "exports",
                references=references,
                corrections=False,  # v1 published the source figures as they are
            )
            folder = args.workdir / "exports" / f"5-{election}"
            v2_rows = read_csv_gz((folder / "results_wide.csv.gz").read_bytes())
            report = compare(election, combined[election], v2_rows, responses[election], store)
            report["v2_coverage_complete"] = manifest["coverage"]["coverage_complete"]
            reports.append(report)
            status = "identical" if not report["differences"] else report["differences"]
            print(
                f"[{election}] {report['v2_records']} records, "
                f"{report['v2_requests']} requests: {status}",
                flush=True,
            )
    (args.workdir / "validation.json").write_text(json.dumps(reports, indent=2) + "\n")
    return 0 if all(not r["differences"] for r in reports) else 1


if __name__ == "__main__":
    sys.exit(main())

"""The light package: the part of an election that the MCP server reads.

``andalusia-parliament-YYYYMM-mcp.zip`` holds the wide table, byte for byte as in the
full ZIP, and the published seats, which the full ZIP only has inside its 8 MB of API
responses. It is about 25 times smaller. Releases before it have only the full ZIP.
"""

from __future__ import annotations

import gzip
import json
from collections.abc import Iterator, Mapping
from pathlib import Path
from typing import Any, BinaryIO

TABLE = "results_wide.csv.gz"
SEATS = "seats.json"
RESPONSES = "responses.ndjson.gz"


def light_name(filename: str) -> str:
    """The name of the light package of a ZIP: ``x.zip`` -> ``x-mcp.zip``."""
    return f"{filename.removesuffix('.zip')}-mcp.zip"


def area_counts(packed: BinaryIO) -> Iterator[tuple[int, int | None, dict[str, Any]]]:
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


def province_seats(province: int, response: Mapping[str, Any]) -> list[dict[str, Any]]:
    """The seats of each party list in the source's count of a province."""
    return [
        {"province_code": province, "party": vote["conjunto"], "seats": int(vote["diputados"])}
        for vote in response.get("votos") or ()
        if vote.get("diputados")
    ]


def write_seats(responses: Path, target: Path) -> None:
    """Write the seats found in ``responses.ndjson.gz``; an empty list if none are published."""
    with responses.open("rb") as packed:
        seats = [
            seat
            for province, municipality, response in area_counts(packed)
            if municipality is None
            for seat in province_seats(province, response)
        ]
    seats.sort(key=lambda seat: (seat["province_code"], seat["party"]))
    target.write_text(json.dumps(seats, ensure_ascii=False, indent=0) + "\n", encoding="utf-8")

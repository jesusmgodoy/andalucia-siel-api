"""Build a data release from the archive.

A release holds one ZIP per election, a ZIP with every election, a light package
per parliament election for the MCP server (:mod:`andalucia_siel.light`), a catalog
with the figures and SHA-256 hash of each file, a ``SHA256SUMS.txt`` and the data
guide. Every number in the guide and on the download page is computed from the
exports, never typed by hand.

Builds are reproducible: given the same archive, version and edition date, the
files are byte-identical (fixed timestamps, sorted entries, no gzip mtime).
"""

from __future__ import annotations

import hashlib
import html
import json
import shutil
import tempfile
import zipfile
from collections import Counter
from collections.abc import Iterable, Mapping, Sequence
from datetime import date
from importlib import resources
from pathlib import Path
from typing import Any

from andalucia_siel.export import export_election
from andalucia_siel.light import RESPONSES, SEATS, TABLE, light_name, write_seats
from andalucia_siel.store import Store

PARLIAMENT = 5
REPOSITORY = "jesusmgodoy/andalucia-siel-api"
SOURCE = "https://resultadoseleccionesandalucia.es/"
SOURCE_LEGAL = "https://resultadoseleccionesandalucia.es/aviso-legal.html"
ATTRIBUTION = "Información obtenida del Portal de la Junta de Andalucía"
TYPE_NAMES = {5: "parliament", 1: "referendum"}
TYPE_TITLES = {5: "Parliament of Andalusia", 1: "Andalusian referendums"}
SITE = "https://jesusmgodoy.github.io/andalucia-siel-api/"
GUIDES = ("README.md", "REUSE.md")
QUALITY_ORDER = (
    "ok",
    "corrected",
    "official_confirmed",
    "official_zero",
    "inconsistent",
    "incomplete",
)
MONTHS = (
    "January", "February", "March", "April", "May", "June",
    "July", "August", "September", "October", "November", "December",
)  # fmt: skip
MONTHS_ES = (
    "enero", "febrero", "marzo", "abril", "mayo", "junio",
    "julio", "agosto", "septiembre", "octubre", "noviembre", "diciembre",
)  # fmt: skip


class ReleaseError(Exception):
    """The release cannot be built as asked."""


def release_url(version: str) -> str:
    return f"https://github.com/{REPOSITORY}/releases/download/{version}/"


def election_label(election_type: int, election: int, references: Mapping[str, Any]) -> str:
    """The polling day in English, e.g. "17 May 2026"; the month if the day is unknown."""
    days = (references.get("election_days") or {}).get(str(election_type)) or {}
    day = days.get(str(election))
    if day:
        parsed = date.fromisoformat(day)
        return f"{parsed.day} {MONTHS[parsed.month - 1]} {parsed.year}"
    return f"{MONTHS[election % 100 - 1]} {election // 100}"


def file_name(election_type: int, election: int | None = None, span: str = "") -> str:
    name = TYPE_NAMES.get(election_type, f"type-{election_type}")
    return f"andalusia-{name}-{election if election is not None else span}.zip"


def sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as stream:
        for block in iter(lambda: stream.read(1 << 20), b""):
            digest.update(block)
    return digest.hexdigest()


def write_zip(target: Path, entries: Iterable[tuple[str, Path]], edition: date) -> None:
    """A ZIP with fixed timestamps and sorted entries; gzip members are stored as-is."""
    stamp = (edition.year, edition.month, edition.day, 0, 0, 0)
    with zipfile.ZipFile(target, "w") as archive:
        for name, source in sorted(entries):
            info = zipfile.ZipInfo(name, date_time=stamp)
            info.external_attr = 0o644 << 16
            info.compress_type = (
                zipfile.ZIP_STORED if name.endswith(".gz") else zipfile.ZIP_DEFLATED
            )
            with source.open("rb") as reader, archive.open(info, "w") as writer:
                shutil.copyfileobj(reader, writer, 1 << 20)


def _template(name: str) -> str:
    return resources.files("andalucia_siel").joinpath("templates", name).read_text("utf-8")


def _fill(template: str, values: Mapping[str, str]) -> str:
    for key, value in values.items():
        template = template.replace("{{" + key + "}}", value)
    if "{{" in template:
        start = template.index("{{")
        raise ReleaseError(f"unfilled placeholder {template[start : start + 30]!r}")
    return template


def _number(value: int) -> str:
    return f"{value:,}"


def _plural(n: int, word: str) -> str:
    return f"{_number(n)} {word}{'' if n == 1 else 's'}"


def _size(n: int) -> str:
    return f"{n / 1e6:.0f} MB" if n >= 1e6 else f"{max(n / 1e3, 1):.0f} kB"


def _quality(counts: Mapping[str, int]) -> list[tuple[str, int]]:
    known = [(k, counts[k]) for k in QUALITY_ORDER if counts.get(k)]
    return known + sorted((k, v) for k, v in counts.items() if k not in QUALITY_ORDER and v)


def _flagged(counts: Mapping[str, int]) -> int:
    """Stations whose source figures are contradictory, impossible or missing."""
    return counts.get("inconsistent", 0) + counts.get("incomplete", 0)


def build_release(
    store: Store,
    output: Path,
    pairs: Sequence[tuple[int, int]],
    *,
    version: str,
    edition: date,
    references: Mapping[str, Any],
    corrections: bool = True,
    base_url: str | None = None,
    site: Path | None = None,
) -> dict[str, Any]:
    """Export ``pairs`` and write the release files into ``output``; return the catalog."""
    if not pairs:
        raise ReleaseError("no election to package")
    output = Path(output)
    if output.exists() and any(output.iterdir()):
        raise ReleaseError(f"{output} is not empty; choose a new folder for the release")
    output.mkdir(parents=True, exist_ok=True)
    base_url = base_url or release_url(version)
    stamp = f"{edition.isoformat()}T00:00:00+00:00"
    pairs = sorted(pairs)

    with tempfile.TemporaryDirectory(prefix=".package-", dir=output) as temp:
        staging = Path(temp)
        manifests = {
            pair: export_election(
                store,
                *pair,
                staging / "elections",
                references=references,
                corrections=corrections,
                generated_at=stamp,
            )
            for pair in pairs
        }
        catalog = _catalog(manifests, version, edition, references, base_url, corrections)
        for name in GUIDES:
            (staging / name).write_text(_guide(name, catalog), encoding="utf-8")
        guides = [(name, staging / name) for name in GUIDES]

        for item in catalog["elections"]:
            folder = staging / "elections" / f"{item['election_type']}-{item['election']}"
            entries = guides + [(f"elections/{folder.name}/{f.name}", f) for f in folder.iterdir()]
            target = output / item["filename"]
            write_zip(target, entries, edition)
            item.update(bytes=target.stat().st_size, sha256=sha256(target))
            if item["election_type"] == PARLIAMENT:
                item["light"] = _light_package(item, folder, staging, output, edition, base_url)

        everything = guides + [
            (f"elections/{f.parent.name}/{f.name}", f) for f in (staging / "elections").glob("*/*")
        ]
        target = output / catalog["all"]["filename"]
        write_zip(target, everything, edition)
        catalog["all"].update(bytes=target.stat().st_size, sha256=sha256(target))

        for name, path in guides:
            shutil.copyfile(path, output / name)

    (output / "catalog.json").write_text(
        json.dumps(catalog, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
    )
    files = sorted(p for p in output.iterdir() if p.is_file() and p.name != "SHA256SUMS.txt")
    (output / "SHA256SUMS.txt").write_text("".join(f"{sha256(p)}  {p.name}\n" for p in files))
    if site is not None:
        write_site(catalog, Path(site))
    return catalog


def _light_package(
    item: Mapping[str, Any],
    folder: Path,
    staging: Path,
    output: Path,
    edition: date,
    base_url: str,
) -> dict[str, Any]:
    """Write the light package of an election and return its catalog entry."""
    # Outside the election's folder: the full ZIPs take every file in it.
    seats = staging / f"seats-{item['election']}.json"
    write_seats(folder / RESPONSES, seats)
    target = output / light_name(item["filename"])
    entries = [
        ("REUSE.md", staging / "REUSE.md"),
        (f"elections/{folder.name}/{TABLE}", folder / TABLE),
        (f"elections/{folder.name}/{SEATS}", seats),
    ]
    write_zip(target, entries, edition)
    return {
        "filename": target.name,
        "url": base_url + target.name,
        "bytes": target.stat().st_size,
        "sha256": sha256(target),
    }


def _catalog(
    manifests: Mapping[tuple[int, int], Mapping[str, Any]],
    version: str,
    edition: date,
    references: Mapping[str, Any],
    base_url: str,
    corrections: bool,
) -> dict[str, Any]:
    types = sorted({t for t, _ in manifests})
    years = sorted({e // 100 for _, e in manifests})
    span = f"{years[0]}-{years[-1]}" if years[0] != years[-1] else str(years[0])
    all_name = (
        file_name(types[0], span=span) if len(types) == 1 else f"andalusia-elections-{span}.zip"
    )
    elections = []
    for (election_type, election), manifest in sorted(manifests.items(), reverse=True):
        counts = manifest["counts"]
        name = file_name(election_type, election)
        elections.append(
            {
                "election_type": election_type,
                "election": election,
                "label": election_label(election_type, election, references),
                "stations": counts["stations"],
                "cera_province_records": counts["cera_province_records"],
                "station_quality": dict(_quality(counts["station_quality"])),
                "corrections": (manifest.get("corrections") or {}).get("by_rule", {}),
                "official_checks": (manifest.get("official_results_check") or {}).get(
                    "by_status", {}
                ),
                "coverage_complete": manifest["coverage"]["coverage_complete"],
                "coverage_basis": manifest["coverage"]["basis"],
                "failed_requests": counts["failed_requests"],
                "filename": name,
                "url": base_url + name,
            }
        )
    totals: Counter[str] = Counter()
    for item in elections:
        totals.update(item["station_quality"])
    return {
        "version": version,
        "edition": edition.isoformat(),
        "scope": ", ".join(TYPE_TITLES.get(t, f"type {t}") for t in types),
        "source": SOURCE,
        "source_legal": SOURCE_LEGAL,
        "attribution": ATTRIBUTION,
        "repository": f"https://github.com/{REPOSITORY}",
        "release_url": base_url.replace("/releases/download/", "/releases/tag/").rstrip("/"),
        "corrections_applied": corrections,
        "stations": sum(item["stations"] for item in elections),
        "station_quality": dict(_quality(totals)),
        "all": {"filename": all_name, "url": base_url + all_name},
        "elections": elections,
    }


def _quality_table(catalog: Mapping[str, Any]) -> str:
    rows = [
        "| Election | Stations | Quality | Corrections | Settled by official results |",
        "|---|---:|---|---|---|",
    ]
    for item in catalog["elections"]:
        quality = ", ".join(f"{k} {_number(v)}" for k, v in item["station_quality"].items())
        fixes = ", ".join(f"`{k}` {v}" for k, v in item["corrections"].items()) or "none"
        settled = (
            ", ".join(f"`{k}` {v}" for k, v in item.get("official_checks", {}).items()) or "none"
        )
        rows.append(
            f"| {item['label']} | {_number(item['stations'])} | {quality} | {fixes} | {settled} |"
        )
    return "\n".join(rows)


def _guide(name: str, catalog: Mapping[str, Any]) -> str:
    quality = catalog["station_quality"]
    return _fill(
        _template(name),
        {
            "VERSION": catalog["version"],
            "EDITION": catalog["edition"],
            "SCOPE": catalog["scope"],
            "ELECTIONS_PHRASE": _plural(len(catalog["elections"]), "election"),
            "STATIONS": _number(catalog["stations"]),
            "OK": _number(quality.get("ok", 0)),
            "CORRECTED": _number(quality.get("corrected", 0)),
            "FLAGGED": _number(_flagged(quality)),
            "OFFICIAL": _number(
                quality.get("official_confirmed", 0) + quality.get("official_zero", 0)
            ),
            "CORRECTIONS": "applied" if catalog["corrections_applied"] else "not applied",
            "QUALITY_TABLE": _quality_table(catalog),
            "REPOSITORY": catalog["repository"],
            "SOURCE": catalog["source"],
            "SOURCE_LEGAL": catalog["source_legal"],
            "ATTRIBUTION": catalog["attribution"],
        },
    )


def _spanish_number(value: int) -> str:
    return _number(value).replace(",", ".")


def _spanish_label(label: str) -> str:
    """An ``election_label`` in Spanish: "17 May 2026" becomes "17 de mayo de 2026"."""
    *day, month, year = label.split()
    return " de ".join([*day, MONTHS_ES[MONTHS.index(month)], year])


def write_site(catalog: Mapping[str, Any], folder: Path) -> None:
    """Write the download page and its catalog into ``folder`` (e.g. GitHub Pages' docs/).

    The page is in English, with a Spanish version in ``es/``. ``sitemap.xml`` lists
    both for search engines.
    """
    (folder / "es").mkdir(parents=True, exist_ok=True)
    (folder / "index.html").write_text(_page(catalog, spanish=False), encoding="utf-8")
    (folder / "es" / "index.html").write_text(_page(catalog, spanish=True), encoding="utf-8")
    (folder / "catalog.json").write_text(
        json.dumps(catalog, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
    )
    urls = "".join(
        f"<url><loc>{SITE}{path}</loc><lastmod>{catalog['edition']}</lastmod></url>\n"
        for path in ("", "es/")
    )
    (folder / "sitemap.xml").write_text(
        '<?xml version="1.0" encoding="UTF-8"?>\n'
        f'<urlset xmlns="http://www.sitemaps.org/schemas/sitemap/0.9">\n{urls}</urlset>\n',
        encoding="utf-8",
    )


def _dataset(catalog: Mapping[str, Any], *, spanish: bool) -> str:
    """The page's schema.org description, which Google Dataset Search reads."""
    elections = catalog["elections"]
    first, last = (elections[i]["election"] for i in (-1, 0))
    years = f"({first // 100}\N{EN DASH}{last // 100})"
    if spanish:
        name = f"Resultados de las elecciones andaluzas por mesa electoral {years}"
        description = (
            "Resultados de las elecciones al Parlamento de Andalucía en "
            f"{_spanish_number(catalog['stations'])} mesas electorales: censo, votantes, votos "
            "nulos, en blanco y votos de cada candidatura, con los códigos INE de municipio y "
            "sección censal."
        )
    else:
        name = f"Andalusian election results by polling station {years}"
        description = (
            "Results of the elections to the Parliament of Andalusia (Spain) in "
            f"{_number(catalog['stations'])} polling stations: electorate, voters, null and blank "
            "votes and the votes of every party list, with INE codes of municipality and census "
            "section."
        )
    data = {
        "@context": "https://schema.org/",
        "@type": "Dataset",
        "name": name,
        "description": description,
        "url": SITE + ("es/" if spanish else ""),
        "version": catalog["edition"],
        "dateModified": catalog["edition"],
        "temporalCoverage": "/".join(f"{e // 100}-{e % 100:02d}" for e in (first, last)),
        "spatialCoverage": {"@type": "Place", "name": "Andalucía, España"},
        "creator": {
            "@type": "Person",
            "name": "Jesus M. Godoy",
            "url": "https://github.com/jesusmgodoy",
        },
        "isAccessibleForFree": True,
        "license": catalog["source_legal"],
        "isBasedOn": catalog["source"],
        "distribution": {
            "@type": "DataDownload",
            "encodingFormat": "application/zip",
            "contentUrl": catalog["all"]["url"],
        },
    }
    text = json.dumps(data, ensure_ascii=False, separators=(",", ":")).replace("<", "\\u003c")
    return f'<script type="application/ld+json">{text}</script>\n'


def _page(catalog: Mapping[str, Any], *, spanish: bool) -> str:
    elections = catalog["elections"]
    stations = catalog["stations"]
    number = _spanish_number if spanish else _number
    flagged = _flagged(catalog["station_quality"])
    share = f"{100 * flagged / max(stations, 1):.2f}"
    if spanish:
        share = share.replace(".", ",") + "\N{NO-BREAK SPACE}%"
        elections_phrase = f"{len(elections)} {'elección' if len(elections) == 1 else 'elecciones'}"
        stations_phrase = f"{number(stations)} {'mesa' if stations == 1 else 'mesas'}"
    else:
        share += "%"
        elections_phrase = _plural(len(elections), "election")
        stations_phrase = _plural(stations, "polling station")
    rows = []
    for item in elections:
        label = html.escape(_spanish_label(item["label"]) if spanish else item["label"])
        size = _size(item["bytes"])
        count = _flagged(item["station_quality"])
        notice = f"<b>{number(count)}</b>" if count else "0"
        rows.append(
            f'<tr><th scope="row">{label}</th><td>{number(item["stations"])}</td>'
            f"<td>{notice}</td>"
            f'<td><a href="{html.escape(item["url"])}" aria-label="{size}, ZIP, {label}">'
            f"{size}</a></td></tr>"
        )
    return _fill(
        _template("download_page.es.html" if spanish else "download_page.html"),
        {
            "STYLE": _template("download_page.css"),
            "DATA": _dataset(catalog, spanish=spanish),
            "ELECTIONS_PHRASE": elections_phrase,
            "STATIONS_PHRASE": stations_phrase,
            "FIRST": str(elections[-1]["election"] // 100),
            "LAST": str(elections[0]["election"] // 100),
            "STATIONS": number(stations),
            "CORRECTED": number(catalog["station_quality"].get("corrected", 0)),
            "FLAGGED": number(flagged),
            "FLAGGED_PCT": share,
            "EDITION": html.escape(catalog["edition"]),
            "ALL_URL": html.escape(catalog["all"]["url"]),
            "ALL_SIZE": _size(catalog["all"]["bytes"]),
            "RELEASE": html.escape(catalog["release_url"]),
            "REPOSITORY": html.escape(catalog["repository"]),
            "SOURCE": html.escape(catalog["source"]),
            "SOURCE_LEGAL": html.escape(catalog["source_legal"]),
            "ATTRIBUTION": html.escape(catalog["attribution"]),
            "ROWS": "\n".join(rows),
        },
    )

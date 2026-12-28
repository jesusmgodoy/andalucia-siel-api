"""Command-line interface: ``siel <command>``."""

from __future__ import annotations

import argparse
import contextlib
import json
import logging
import math
import signal
import sys
from collections.abc import Iterator, Sequence
from datetime import UTC, date, datetime
from pathlib import Path
from typing import Any

from andalucia_siel import __version__
from andalucia_siel.crawl import (
    PARLIAMENT,
    PROVINCES,
    REFERENDUM,
    Crawler,
    DiskReserveError,
    SourceError,
)
from andalucia_siel.dataset import Dataset, DatasetError
from andalucia_siel.export import export_election
from andalucia_siel.http import Cancelled, SielClient, validate_catalog, validate_object
from andalucia_siel.package import ReleaseError, build_release
from andalucia_siel.spec import ApiSpec, SpecError
from andalucia_siel.store import Store

log = logging.getLogger("siel")

ELECTION_TYPES = {
    "parliament": (PARLIAMENT,),
    "referendum": (REFERENDUM,),
    "all": (PARLIAMENT, REFERENDUM),
}
DATABASE = "archive.sqlite3"
REFERENCES = Path(__file__).with_name("references.json")


class UsageError(Exception):
    """A problem with the command line or the data folder, reported without a traceback."""


def positive(kind: type[int] | type[float]) -> Any:
    def parse(text: str) -> int | float:
        value = kind(text)
        if not math.isfinite(value) or value <= 0:
            raise argparse.ArgumentTypeError(f"must be a positive number, got {text}")
        return value

    return parse


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="siel",
        description="Archive and export Andalusian Parliament election results from the SIEL API.",
    )
    parser.add_argument("--version", action="version", version=f"%(prog)s {__version__}")
    parser.add_argument("-v", "--verbose", action="store_true", help="show debug logging")
    commands = parser.add_subparsers(dest="command", metavar="<command>")

    data = argparse.ArgumentParser(add_help=False)
    data.add_argument(
        "--data", type=Path, default=Path("data"), help="archive folder (default: ./data)"
    )
    data.add_argument(
        "--election",
        type=int,
        action="append",
        metavar="YYYYMM",
        help="only this election, e.g. 202605; repeatable",
    )

    archive = commands.add_parser(
        "archive",
        parents=[data],
        help="download results into the archive, then export them",
        description="Download every result of the selected elections into a resumable "
        "SQLite archive, then export the data files. Run it again to resume.",
    )
    archive.add_argument(
        "--type",
        choices=sorted(ELECTION_TYPES),
        default="parliament",
        help="election type to archive (default: parliament)",
    )
    archive.add_argument(
        "--province",
        type=int,
        action="append",
        metavar="CODE",
        help="only this province (INE code, e.g. 18); repeatable",
    )
    archive.add_argument(
        "--workers", type=positive(int), default=6, help="concurrent requests (default: 6)"
    )
    archive.add_argument(
        "--max-rps",
        type=positive(float),
        default=6.0,
        help="maximum requests per second (default: 6)",
    )
    archive.add_argument(
        "--timeout",
        type=positive(float),
        default=120.0,
        help="read timeout per request, in seconds (default: 120)",
    )
    archive.add_argument(
        "--retries", type=int, default=2, help="immediate retries per request (default: 2)"
    )
    archive.add_argument(
        "--reserve-gib",
        type=float,
        default=2.0,
        help="stop when free disk space falls below this many GiB (default: 2)",
    )
    archive.add_argument(
        "--retry-failed",
        action="store_true",
        help="request again every response that failed before",
    )
    archive.add_argument(
        "--refresh",
        action="store_true",
        help="refresh the election catalogs to discover new elections",
    )
    archive.add_argument(
        "--party-distributions",
        action="store_true",
        help="also fetch per-party distributions: slow, and they repeat the municipal counts",
    )
    archive.add_argument("--no-export", action="store_true", help="do not export afterwards")
    archive.add_argument(
        "--no-corrections",
        action="store_true",
        help="export the source figures as they are, without verified corrections",
    )

    export = commands.add_parser(
        "export", parents=[data], help="write the data files from the archive, offline"
    )
    export.add_argument("--output", type=Path, help="destination folder (default: <data>/exports)")
    export.add_argument(
        "--no-corrections",
        action="store_true",
        help="export the source figures as they are, without verified corrections",
    )

    package = commands.add_parser(
        "package",
        parents=[data],
        help="build a data release (ZIPs, catalog, checksums, guide), offline",
        description="Export the archived elections and build a reproducible data release: "
        "one ZIP per election, one with every election, catalog.json, SHA256SUMS.txt and "
        "the data guide.",
    )
    package.add_argument("--output", type=Path, required=True, help="new, empty release folder")
    package.add_argument(
        "--edition",
        type=date.fromisoformat,
        default=None,
        metavar="YYYY-MM-DD",
        help="edition date, used for the file timestamps (default: today)",
    )
    package.add_argument(
        "--version-name",
        dest="version_name",
        help="release tag, also used in the download URLs (default: data-<edition>)",
    )
    package.add_argument(
        "--site", type=Path, help="also write the download page and catalog here, e.g. docs"
    )
    package.add_argument(
        "--no-corrections",
        action="store_true",
        help="package the source figures as they are, without verified corrections",
    )

    commands.add_parser("status", parents=[data], help="summarise the archive, offline")

    elections = commands.add_parser("elections", help="list the elections the API offers")
    elections.add_argument(
        "--type",
        choices=sorted(ELECTION_TYPES),
        default="parliament",
        help="election type (default: parliament)",
    )

    server = commands.add_parser(
        "mcp",
        help="serve the published results to AI assistants (needs the mcp extra)",
        description="Run an MCP server over stdio that answers questions about the published "
        "data release. Elections are downloaded to a cache folder when first needed.",
    )
    server.add_argument(
        "--release", type=Path, help="read a local release folder instead of the published one"
    )
    server.add_argument("--cache", type=Path, help="cache folder (default: the user's cache)")
    server.add_argument(
        "--preload", action="store_true", help="load every election into the cache and exit"
    )
    return parser


@contextlib.contextmanager
def exclusive(folder: Path) -> Iterator[None]:
    """Refuse to run two archivers on the same folder (POSIX only)."""
    folder.mkdir(parents=True, exist_ok=True)
    try:
        import fcntl
    except ImportError:  # Windows: no advisory locking
        yield
        return
    with (folder / ".lock").open("a") as handle:
        try:
            fcntl.flock(handle, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            raise UsageError(f"another process is already using {folder}") from None
        yield


def make_client(**options: Any) -> SielClient:
    """Create the API client (a seam for tests)."""
    return SielClient(**options)


def load_spec(client: SielClient, store: Store) -> ApiSpec:
    result = client.fetch("/api-docs", validate=validate_object)
    stored = store.save(result)
    document = store.data(stored)
    if document is None:
        raise SourceError(f"the API specification is unavailable: {result.error}")
    return ApiSpec.from_openapi(document)


def references() -> dict[str, Any]:
    return json.loads(REFERENCES.read_text()) if REFERENCES.exists() else {}


def run_archive(args: argparse.Namespace) -> int:
    if args.province and not set(args.province) <= PROVINCES:
        raise UsageError(f"--province must be one of {sorted(PROVINCES)}")
    if args.retries < 0:
        raise UsageError("--retries cannot be negative")
    if not math.isfinite(args.reserve_gib) or args.reserve_gib < 0:
        raise UsageError("--reserve-gib must be zero or positive")
    with exclusive(args.data), Store(args.data / DATABASE) as store:
        client = make_client(
            max_rps=args.max_rps, max_retries=args.retries, read_timeout=args.timeout
        )
        signal.signal(signal.SIGTERM, lambda *_: client.stop.set())
        spec = load_spec(client, store)
        crawler = Crawler(
            client,
            store,
            spec,
            workers=args.workers,
            retry_failed=args.retry_failed,
            reserve_bytes=int(args.reserve_gib * 1024**3),
            party_distributions=args.party_distributions,
        )
        provinces = crawler.provinces(refresh=args.refresh)
        plan = []
        for election_type in ELECTION_TYPES[args.type]:
            available = crawler.elections(election_type, refresh=args.refresh)
            chosen = [e for e in available if not args.election or e in args.election]
            plan += [(election_type, e) for e in chosen]
        missing = set(args.election or ()) - {e for _, e in plan}
        if missing:
            raise UsageError(f"elections not offered by the API: {sorted(missing)}")
        for election_type, election in plan:
            log.info("archiving %s/%s", election_type, election)
            crawler.crawl_election(
                election_type, election, provinces, province_filter=args.province
            )
        if not args.province:
            for election_type, election in plan:
                log.info("archiving elected deputies for %s/%s", election_type, election)
                crawler.crawl_parties(election_type, election)
        for election_type, election in plan:
            if crawler.retry_transient(election_type, election):
                crawler.crawl_election(
                    election_type, election, provinces, province_filter=args.province
                )
                if not args.province:
                    crawler.crawl_parties(election_type, election)
        stats = crawler.stats
        print(f"Requests: {stats.requests} new ({stats.failed} failed), {stats.reused} reused.")
        if not args.no_export:
            for election_type, election in plan:
                export_one(
                    store,
                    election_type,
                    election,
                    args.data / "exports",
                    corrections=not args.no_corrections,
                )
    return 0


def export_one(
    store: Store, election_type: int, election: int, output: Path, *, corrections: bool = True
) -> None:
    manifest = export_election(
        store, election_type, election, output, references=references(), corrections=corrections
    )
    counts = manifest["counts"]
    details = manifest["coverage"]
    if details["coverage_complete"]:
        coverage = "complete"
    elif details["basis"] == "partial_archive":
        coverage = f"partial archive ({details['provinces_archived']} of 8 provinces)"
    else:
        coverage = "not verified"
    print(
        f"{election_type}-{election}: {counts['stations']} polling stations, "
        f"quality {counts['station_quality']}, coverage {coverage} -> "
        f"{output / f'{election_type}-{election}'}"
    )


def archived_elections(store: Store, chosen: Sequence[int] | None) -> list[tuple[int, int]]:
    return [p for p in store.elections() if not chosen or p[1] in chosen]


def open_existing(folder: Path) -> Store:
    if not (folder / DATABASE).exists():
        raise UsageError(f"no archive in {folder}; run `siel archive` first")
    return Store(folder / DATABASE)


def run_export(args: argparse.Namespace) -> int:
    with open_existing(args.data) as store:
        pairs = archived_elections(store, args.election)
        if not pairs:
            raise UsageError("no matching election in the archive")
        for election_type, election in pairs:
            export_one(
                store,
                election_type,
                election,
                args.output or args.data / "exports",
                corrections=not args.no_corrections,
            )
    return 0


def run_package(args: argparse.Namespace) -> int:
    edition = args.edition or datetime.now(UTC).date()
    version = args.version_name or f"data-{edition.isoformat()}"
    with open_existing(args.data) as store:
        pairs = archived_elections(store, args.election)
        if not pairs:
            raise UsageError("no matching election in the archive")
        try:
            catalog = build_release(
                store,
                args.output,
                pairs,
                version=version,
                edition=edition,
                references=references(),
                corrections=not args.no_corrections,
                site=args.site,
            )
        except ReleaseError as exc:
            raise UsageError(str(exc)) from None
    for item in catalog["elections"]:
        print(f"{item['filename']}: {item['stations']} polling stations, {item['station_quality']}")
    print(f"{catalog['all']['filename']}: {catalog['stations']} polling stations")
    print(
        f"Release {version} written to {args.output}"
        + (f"; page in {args.site}" if args.site else "")
    )
    return 0


def run_status(args: argparse.Namespace) -> int:
    with open_existing(args.data) as store:
        for election_type, election in archived_elections(store, args.election):
            responses = list(store.responses(election_type=election_type, election=election))
            failed = sum(not r.ok for r in responses)
            stations = len(store.nodes(election_type, election, "mesa"))
            phases = store.phases(election_type, election)
            print(
                f"{election_type}-{election}: {stations} polling stations, "
                f"{len(responses)} responses ({failed} failed), "
                f"finished phases: {', '.join(phases) or 'none'}"
            )
    return 0


def run_elections(args: argparse.Namespace) -> int:
    client = make_client(max_rps=6.0, max_retries=2)
    for election_type in ELECTION_TYPES[args.type]:
        result = client.fetch(
            "/v1/opciones/fconvocatoria",
            {"tconvocatoria": election_type},
            validate=validate_catalog,
        )
        if not result.ok:
            raise SourceError(f"the election catalog is unavailable: {result.error}")
        for item in sorted(result.json(), key=lambda i: int(i["clave"]), reverse=True):
            print(f"{election_type}\t{item['clave']}\t{item['valor']}")
    return 0


def run_mcp(args: argparse.Namespace) -> int:
    dataset = Dataset(cache=args.cache, release=args.release)
    if args.preload:
        for election in dataset.available:
            dataset.ensure([election])
        print(f"{len(dataset.available)} elections ready in {dataset.cache}")
        return 0
    try:
        from andalucia_siel.mcp_server import build_server
    except ModuleNotFoundError as exc:
        if exc.name is None or exc.name.split(".")[0] not in ("mcp", "pydantic"):
            raise
        raise UsageError("the MCP server needs: pip install 'andalucia-siel[mcp]'") from None
    build_server(dataset).run("stdio")
    return 0


def main(argv: Sequence[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    logging.basicConfig(
        level=logging.DEBUG if args.verbose else logging.INFO,
        format="%(asctime)s %(levelname)s %(message)s",
    )
    commands = {
        "archive": run_archive,
        "export": run_export,
        "package": run_package,
        "status": run_status,
        "elections": run_elections,
        "mcp": run_mcp,
    }
    if args.command is None:
        parser.print_help()
        return 2
    try:
        return commands[args.command](args)
    except (Cancelled, KeyboardInterrupt):
        print("Stopped. Everything fetched so far is saved; run again to resume.", file=sys.stderr)
        return 130
    except (UsageError, SourceError, SpecError, DiskReserveError, DatasetError) as exc:
        print(f"siel: error: {exc}", file=sys.stderr)
        return 1

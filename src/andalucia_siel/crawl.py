"""Walk the SIEL territorial tree and archive every response.

For each election the crawler visits Andalusia, its provinces, municipalities,
districts, census sections and polling stations. At every scope it fetches the
turnout summary and the vote count (plus votes from abroad, CERA, for Andalusia
and the provinces), then asks the catalog for the next level down.

The walk is resumable: a response already archived successfully is never
requested again. It is also cancellable: setting the client's ``stop`` event,
or interrupting the process, drops queued work and returns promptly.
"""

from __future__ import annotations

import logging
import shutil
import threading
from collections import deque
from collections.abc import Callable, Iterable, Mapping, Sequence
from concurrent.futures import FIRST_COMPLETED, Future, ThreadPoolExecutor, wait
from dataclasses import dataclass, field
from typing import Any, TypeVar

from andalucia_siel.http import RETRYABLE_STATUSES, SielClient, validate_catalog, validate_object
from andalucia_siel.spec import ApiSpec
from andalucia_siel.store import Node, Store, StoredResponse, request_id

log = logging.getLogger(__name__)

T = TypeVar("T")
R = TypeVar("R")

ANDALUSIA = 1
PARLIAMENT = 5
REFERENDUM = 1
PROVINCES = frozenset({4, 11, 14, 18, 21, 23, 29, 41})

#: Territorial levels below each scope; Andalusia's provinces are seeded directly.
CHILD_LEVEL = {
    "provincia": "municipio",
    "municipio": "distrito",
    "distrito": "seccion",
    "seccion": "mesa",
}
#: Levels identified in requests by the catalog's ``valor`` (text) rather than its ``clave``.
VALUE_KEYED_LEVELS = frozenset({"seccion", "mesa"})
#: English context fields for each level: (code field, name or value field).
CONTEXT_FIELDS = {
    "provincia": ("province_code", "province_name"),
    "municipio": ("municipality_code", "municipality_name"),
    "distrito": ("district_code", "district_name"),
    "seccion": ("section_code", "section"),
    "mesa": ("station_code", "station"),
}
#: Levels with votes from abroad (CERA).
CERA_LEVELS = frozenset({"cautonoma", "provincia"})
#: Levels with per-party distributions.
PARTY_LEVELS = ("cautonoma", "provincia", "municipio")
PARTY_PATHS = ("/v1/escrutinio/partido/", "/v1/opciones/partido/")


def summary_path(level: str, *, cera: bool = False) -> str:
    return f"/v1/resumen/{'rausentes/' if cera else ''}{level}"


def count_path(level: str, *, cera: bool = False) -> str:
    return f"/v1/escrutinio/ambito/{'rausentes/' if cera else ''}{level}"


class SourceError(RuntimeError):
    """The source cannot provide what is needed to plan the archive."""


class DiskReserveError(RuntimeError):
    """Free disk space fell below the configured reserve; nothing more is fetched."""


@dataclass
class CrawlStats:
    requests: int = 0
    reused: int = 0
    failed: int = 0
    lock: threading.Lock = field(default_factory=threading.Lock, repr=False)

    def add(self, *, requested: bool, ok: bool) -> None:
        with self.lock:
            if requested:
                self.requests += 1
                self.failed += not ok
            else:
                self.reused += 1


class Crawler:
    def __init__(
        self,
        client: SielClient,
        store: Store,
        spec: ApiSpec,
        *,
        workers: int = 6,
        retry_failed: bool = False,
        reserve_bytes: int = 0,
        party_distributions: bool = True,
    ) -> None:
        if workers < 1:
            raise ValueError("workers must be at least 1")
        self.client = client
        self.store = store
        self.spec = spec
        self.workers = workers
        self.retry_failed = retry_failed
        self.reserve_bytes = reserve_bytes
        self.party_distributions = party_distributions
        self.stats = CrawlStats()
        self._identity_locks = [threading.Lock() for _ in range(256)]

    # -- single requests ---------------------------------------------------

    def request(
        self, path: str, params: Mapping[str, Any], *, catalog: bool = False, force: bool = False
    ) -> StoredResponse | None:
        """Return the archived response for a request, fetching it if needed.

        Returns ``None`` for endpoints the specification does not offer.
        A failed response is fetched again only with ``retry_failed`` or ``force``.
        """
        if path not in self.spec:
            return None
        params = self.spec.normalize(path, params)
        lock = self._identity_locks[int(request_id(path, params)[:8], 16) % 256]
        with lock:  # concurrent callers of one identity share a single fetch
            stored = self.store.get(path, params)
            if stored and not force and (stored.ok or not self.retry_failed):
                self.stats.add(requested=False, ok=stored.ok)
                return stored
            self._check_disk()
            result = self.client.fetch(
                path, params, validate=validate_catalog if catalog else validate_object
            )
            self.stats.add(requested=True, ok=result.ok)
            return self.store.save(result)

    def _check_disk(self) -> None:
        if (
            self.reserve_bytes
            and shutil.disk_usage(self.store.path.parent).free < self.reserve_bytes
        ):
            raise DiskReserveError(
                f"less than {self.reserve_bytes / 1024**3:g} GiB free next to {self.store.path}; "
                "free some space or lower --reserve-gib, then run again to resume"
            )

    def catalog(
        self, name: str, params: Mapping[str, Any], *, force: bool = False
    ) -> list[dict[str, Any]] | None:
        stored = self.request(f"/v1/opciones/{name}", params, catalog=True, force=force)
        data = self.store.data(stored)
        return data if isinstance(data, list) else None

    # -- planning ----------------------------------------------------------

    def provinces(self, *, refresh: bool = False) -> list[dict[str, Any]]:
        provinces = self.catalog("provincia", {"cautonoma": ANDALUSIA}, force=refresh)
        if provinces is None:
            raise SourceError("the province catalog is unavailable")
        codes = {int(p["clave"]) for p in provinces}
        if codes != PROVINCES:
            raise SourceError(f"unexpected provinces for Andalusia: {sorted(codes)}")
        return sorted(provinces, key=lambda p: int(p["clave"]))

    def elections(self, election_type: int, *, refresh: bool = False) -> list[int]:
        dates = self.catalog("fconvocatoria", {"tconvocatoria": election_type}, force=refresh)
        if dates is None:
            raise SourceError(f"the election catalog for type {election_type} is unavailable")
        return sorted((int(d["clave"]) for d in dates), reverse=True)

    # -- core walk ---------------------------------------------------------

    def crawl_election(
        self,
        election_type: int,
        election: int,
        provinces: Sequence[Mapping[str, Any]],
        *,
        province_filter: Iterable[int] | None = None,
    ) -> None:
        """Archive every scope of one election down to its polling stations."""
        selected = set(province_filter) if province_filter else None
        phase = "core" if selected is None else f"core:{','.join(map(str, sorted(selected)))}"
        if self.store.phase_done(election_type, election, phase) and not self.retry_failed:
            return
        base = {"cautonoma": ANDALUSIA, "tconvocatoria": election_type, "fconvocatoria": election}
        context = {"election_type": election_type, "election": election}
        items: list[Node] = []
        if selected is None:
            items.append(Node("cautonoma", base, context))
        for province in provinces:
            code = int(province["clave"])
            if selected is None or code in selected:
                items.append(
                    Node(
                        "provincia",
                        {**base, "provincia": code},
                        {**context, "province_code": code, "province_name": province["valor"]},
                    )
                )
        self._drain(items, self._visit)
        self.store.mark_phase(election_type, election, phase)

    def _visit(self, node: Node) -> list[Node]:
        self.store.add_node(node)
        self.request(summary_path(node.level), node.params)
        self.request(count_path(node.level), node.params)
        if node.level in CERA_LEVELS:
            self.request(summary_path(node.level, cera=True), node.params)
            self.request(count_path(node.level, cera=True), node.params)
        child_level = CHILD_LEVEL.get(node.level)
        if child_level is None:
            return []
        stored = self.request(f"/v1/opciones/{child_level}", node.params, catalog=True)
        children = self.store.data(stored)
        if not isinstance(children, list):
            error = stored.error if stored else "endpoint not offered by the API"
            self.store.fail_branch(node, error or "catalog unavailable")
            log.warning("catalog unavailable below %s %s: %s", node.level, node.params, error)
            return []
        self.store.clear_branch(node)
        code_field, label_field = CONTEXT_FIELDS[child_level]
        result = []
        for child in children:
            value = child["valor"] if child_level in VALUE_KEYED_LEVELS else int(child["clave"])
            result.append(
                Node(
                    child_level,
                    {**node.params, child_level: value},
                    {**node.context, code_field: child["clave"], label_field: child["valor"]},
                )
            )
        return result

    # -- per-party distributions ------------------------------------------

    def crawl_parties(self, election_type: int, election: int) -> None:
        """Archive the elected deputies and, optionally, per-party distributions.

        Per-party distributions (``/v1/escrutinio/partido/*``) repeat the
        municipal counts party by party: on the 1982-2026 archive, 48,309 of
        48,309 comparable figures are identical. They are slow (about 45 s per
        request) and caused every timeout of the v1 edition, so they are
        optional.
        """
        phase = "parties" if self.party_distributions else "elected"
        done = self.store.phase_done(election_type, election, phase) or self.store.phase_done(
            election_type, election, "parties"
        )
        if done and not self.retry_failed:
            return
        base = {"cautonoma": ANDALUSIA, "tconvocatoria": election_type, "fconvocatoria": election}
        self.request("/v1/celectos", base)
        if not self.party_distributions:
            self.store.mark_phase(election_type, election, phase)
            return
        scopes = [
            node
            for level in PARTY_LEVELS
            for node in self.store.nodes(election_type, election, level)
        ]
        self._drain(scopes, self._visit_parties)
        self.store.mark_phase(election_type, election, "parties")

    def _visit_parties(self, node: Node) -> list[Node]:
        parties = self.catalog(f"partido/{node.level}", node.params)
        for party in parties or []:
            self.request(
                f"/v1/escrutinio/partido/{node.level}", {**node.params, "partido": party["clave"]}
            )
        return []

    # -- retries -----------------------------------------------------------

    def retry_transient(self, election_type: int, election: int) -> bool:
        """Fetch once more every failure that may be transient.

        Returns ``True`` if a catalog was recovered, in which case the caller
        should walk the election again to reach the branches below it.
        """
        failed = [
            r
            for r in self.store.responses(
                election_type=election_type, election=election, failed_only=True
            )
            if (r.status is None or r.status in RETRYABLE_STATUSES or r.status == 200)
            and (self.party_distributions or not r.path.startswith(PARTY_PATHS))
        ]
        recovered_catalog = False

        def retry(response: StoredResponse) -> list[None]:
            nonlocal recovered_catalog
            catalog = response.path.startswith("/v1/opciones/")
            stored = self.request(response.path, response.params, catalog=catalog, force=True)
            if catalog and stored is not None and stored.ok:
                recovered_catalog = True
            return []

        self._drain(failed, retry)
        if recovered_catalog:
            for phase in ("core", "parties", "elected"):
                self.store.clear_phase(election_type, election, phase)
        return recovered_catalog

    # -- scheduling --------------------------------------------------------

    def _drain(self, items: Iterable[T], worker: Callable[[T], Iterable[R]]) -> None:
        """Run ``worker`` over a growing queue with a bounded number of futures.

        Workers return their children instead of submitting them, so one large
        municipality can use the whole pool. Any error or interruption sets the
        client's stop event, drops queued work and propagates.
        """
        ready: deque[Any] = deque(items)
        pending: set[Future[Iterable[R]]] = set()
        pool = ThreadPoolExecutor(max_workers=self.workers, thread_name_prefix="siel")
        try:
            while ready or pending:
                while ready and len(pending) < self.workers * 2:
                    pending.add(pool.submit(worker, ready.popleft()))
                done, pending = wait(pending, timeout=0.5, return_when=FIRST_COMPLETED)
                for future in done:
                    ready.extend(future.result())
        except BaseException:
            self.client.stop.set()
            raise
        finally:
            pool.shutdown(wait=True, cancel_futures=True)

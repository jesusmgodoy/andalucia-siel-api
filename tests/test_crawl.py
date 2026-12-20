from __future__ import annotations

from typing import Any

import pytest

from andalucia_siel.crawl import Crawler, DiskReserveError, SourceError
from andalucia_siel.http import Cancelled, RawResponse, SielClient, TransportError
from andalucia_siel.replay import ReplayTransport, json_response
from andalucia_siel.spec import ApiSpec
from andalucia_siel.store import Store
from tests.conftest import BASE_URL, ELECTION, build_fake_siel

STATION_B = {
    "tconvocatoria": 5,
    "fconvocatoria": ELECTION,
    "cautonoma": 1,
    "provincia": 4,
    "municipio": 1,
    "distrito": 1,
    "seccion": "0001",
    "mesa": "B",
}
SECTION = {k: v for k, v in STATION_B.items() if k != "mesa"}


def crawl(client: SielClient, store: Store, spec: ApiSpec, **options: Any) -> Crawler:
    crawler = Crawler(client, store, spec, workers=3, **options)
    crawler.crawl_election(5, ELECTION, crawler.provinces())
    return crawler


def test_walks_every_scope_down_to_polling_stations(
    client: SielClient, store: Store, spec: ApiSpec
) -> None:
    crawl(client, store, spec)
    stations = store.nodes(5, ELECTION, "mesa")
    assert [n.params["mesa"] for n in stations] == ["A", "B"]
    assert stations[1].context == {
        "election_type": 5,
        "election": ELECTION,
        "province_code": 4,
        "province_name": "Almería",
        "municipality_code": 1,
        "municipality_name": "Town",
        "district_code": 1,
        "district_name": "District 1",
        "section_code": 1,
        "section": "0001",
        "station_code": 2,
        "station": "B",
    }
    assert len(store.nodes(5, ELECTION, "provincia")) == 8
    cera = {"tconvocatoria": 5, "fconvocatoria": ELECTION, "cautonoma": 1, "provincia": 41}
    stored = store.get("/v1/resumen/rausentes/provincia", cera)
    assert stored is not None
    assert stored.ok
    assert all(r.ok for r in store.responses(election=ELECTION))


def test_requests_carry_only_the_parameters_the_endpoint_accepts(
    client: SielClient, store: Store, spec: ApiSpec, fake_siel: ReplayTransport
) -> None:
    crawl(client, store, spec)
    municipality_catalogs = [u for u in fake_siel.calls if "/opciones/municipio" in u]
    assert municipality_catalogs
    assert all(
        u.endswith("?cautonoma=1&provincia=" + u.rsplit("=", 1)[1]) for u in municipality_catalogs
    )


def test_resuming_never_refetches_archived_success(
    client: SielClient, store: Store, spec: ApiSpec, fake_siel: ReplayTransport
) -> None:
    crawl(client, store, spec)
    first = len(fake_siel.calls)
    crawl(client, store, spec)  # phase checkpoint: nothing to do
    store.clear_phase(5, ELECTION, "core")
    crawler = crawl(client, store, spec)  # walk again: every response is reused
    assert len(fake_siel.calls) == first
    assert crawler.stats.requests == 0
    assert crawler.stats.reused > 0


def test_failure_is_kept_and_only_retried_on_request(
    client: SielClient, store: Store, spec: ApiSpec, fake_siel: ReplayTransport
) -> None:
    fake_siel.add("/v1/escrutinio/ambito/mesa", STATION_B, RawResponse(404, b"", {}))
    crawl(client, store, spec)
    failed = store.get("/v1/escrutinio/ambito/mesa", STATION_B)
    assert failed is not None
    assert (failed.ok, failed.status, failed.attempts) == (False, 404, 1)

    store.clear_phase(5, ELECTION, "core")
    crawl(client, store, spec)
    failed = store.get("/v1/escrutinio/ambito/mesa", STATION_B)
    assert failed is not None
    assert failed.attempts == 1

    fake_siel.add("/v1/escrutinio/ambito/mesa", STATION_B, json_response({"votos": []}))
    crawl(client, store, spec, retry_failed=True)
    recovered = store.get("/v1/escrutinio/ambito/mesa", STATION_B)
    assert recovered is not None
    assert (recovered.ok, recovered.attempts) == (True, 2)


def test_unavailable_catalog_is_a_recorded_branch_and_recovers_on_retry(
    client: SielClient, store: Store, spec: ApiSpec, fake_siel: ReplayTransport
) -> None:
    fake_siel.add("/v1/opciones/mesa", SECTION, RawResponse(503, b"", {}))
    crawler = crawl(client, store, spec)
    assert store.nodes(5, ELECTION, "mesa") == []
    [branch] = store.failed_branches(5, ELECTION)
    assert branch["error"] == "HTTP 503"

    fake_siel.add(
        "/v1/opciones/mesa",
        SECTION,
        json_response([{"clave": 1, "valor": "A"}, {"clave": 2, "valor": "B"}]),
    )
    assert crawler.retry_transient(5, ELECTION) is True
    crawler.crawl_election(5, ELECTION, crawler.provinces())
    assert len(store.nodes(5, ELECTION, "mesa")) == 2
    assert store.failed_branches(5, ELECTION) == []


def test_permanent_errors_are_not_retried_as_transient(
    client: SielClient, store: Store, spec: ApiSpec, fake_siel: ReplayTransport
) -> None:
    fake_siel.add("/v1/escrutinio/ambito/mesa", STATION_B, RawResponse(404, b"", {}))
    crawler = crawl(client, store, spec)
    calls = len(fake_siel.calls)
    assert crawler.retry_transient(5, ELECTION) is False
    assert len(fake_siel.calls) == calls


def test_stop_cancels_the_walk_promptly(store: Store, spec: ApiSpec) -> None:
    source = build_fake_siel()
    calls: list[str] = []

    class StoppingTransport:
        def get(self, url: str, timeout: tuple[float, float]) -> RawResponse:
            calls.append(url)
            if len(calls) >= 20:
                client.stop.set()
            return source.get(url, timeout)

    client = SielClient(
        base_url=BASE_URL, transport=StoppingTransport(), max_rps=10_000, max_retries=0, backoff=0
    )
    crawler = Crawler(client, store, spec, workers=3)
    provinces = crawler.provinces()
    with pytest.raises(Cancelled):
        crawler.crawl_election(5, ELECTION, provinces)
    assert len(calls) < 30
    assert not store.phase_done(5, ELECTION, "core")


def test_province_filter_skips_other_provinces_and_andalusia(
    client: SielClient, store: Store, spec: ApiSpec
) -> None:
    crawler = Crawler(client, store, spec)
    crawler.crawl_election(5, ELECTION, crawler.provinces(), province_filter=[18])
    assert [n.params["provincia"] for n in store.nodes(5, ELECTION, "provincia")] == [18]
    assert store.nodes(5, ELECTION, "cautonoma") == []
    assert store.phase_done(5, ELECTION, "core:18")
    assert not store.phase_done(5, ELECTION, "core")


def test_party_distributions(client: SielClient, store: Store, spec: ApiSpec) -> None:
    crawler = crawl(client, store, spec)
    crawler.crawl_parties(5, ELECTION)
    params = {"tconvocatoria": 5, "fconvocatoria": ELECTION, "cautonoma": 1, "partido": 7}
    stored = store.get("/v1/escrutinio/partido/cautonoma", params)
    assert stored is not None
    assert stored.ok
    assert store.phase_done(5, ELECTION, "parties")


def test_elected_deputies_only_by_default_in_the_cli(
    client: SielClient, store: Store, spec: ApiSpec, fake_siel: ReplayTransport
) -> None:
    crawl(client, store, spec)
    timeout = {"tconvocatoria": 5, "fconvocatoria": ELECTION, "cautonoma": 1, "partido": 7}
    fake_siel.add("/v1/escrutinio/partido/cautonoma", timeout, TransportError("read timeout"))
    full = Crawler(client, store, spec)
    full.crawl_parties(5, ELECTION)
    assert not store.get("/v1/escrutinio/partido/cautonoma", timeout).ok

    lean = Crawler(client, store, spec, party_distributions=False)
    calls = len(fake_siel.calls)
    lean.retry_transient(5, ELECTION)
    assert len(fake_siel.calls) == calls  # distribution timeouts are not retried
    other = {"tconvocatoria": 5, "fconvocatoria": 199001, "cautonoma": 1}
    lean.crawl_parties(5, 199001)
    assert store.get("/v1/celectos", other) is not None
    assert store.phase_done(5, 199001, "elected")
    assert not store.phase_done(5, 199001, "parties")


def test_unexpected_province_catalog_is_rejected(
    client: SielClient, store: Store, spec: ApiSpec, fake_siel: ReplayTransport
) -> None:
    fake_siel.add(
        "/v1/opciones/provincia",
        {"cautonoma": 1},
        json_response([{"clave": 4, "valor": "Almería"}]),
    )
    with pytest.raises(SourceError, match="unexpected provinces"):
        Crawler(client, store, spec).provinces()


def test_elections_are_listed_newest_first(
    client: SielClient, store: Store, spec: ApiSpec, fake_siel: ReplayTransport
) -> None:
    fake_siel.add(
        "/v1/opciones/fconvocatoria",
        {"tconvocatoria": 5},
        json_response([{"clave": 198205, "valor": "a"}, {"clave": ELECTION, "valor": "b"}]),
    )
    assert Crawler(client, store, spec).elections(5) == [ELECTION, 198205]


def test_disk_reserve_stops_before_any_request(
    client: SielClient,
    store: Store,
    spec: ApiSpec,
    fake_siel: ReplayTransport,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    usage = type("Usage", (), {"free": 10})()
    monkeypatch.setattr("andalucia_siel.crawl.shutil.disk_usage", lambda _: usage)
    with pytest.raises(DiskReserveError, match="reserve-gib"):
        Crawler(client, store, spec, reserve_bytes=1024).provinces()
    assert fake_siel.calls == []

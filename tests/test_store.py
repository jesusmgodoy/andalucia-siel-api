from __future__ import annotations

import threading
from pathlib import Path

import pytest

from andalucia_siel.http import FetchResult
from andalucia_siel.spec import ApiSpec, SpecError
from andalucia_siel.store import Node, Store, node_id, request_id

PARAMS = {"cautonoma": 1, "fconvocatoria": 202605, "tconvocatoria": 5}


def result(
    body: bytes = b'{"x": 1}',
    *,
    error: str | None = None,
    status: int = 200,
    attempts: int = 1,
    params: dict[str, object] | None = None,
) -> FetchResult:
    return FetchResult(
        path="/v1/resumen/cautonoma",
        params=params or PARAMS,
        url="https://x/v1/resumen",
        status=status,
        body=body,
        headers={"Date": "d"},
        error=error,
        attempts=attempts,
        fetched_at="2026-12-20T10:00:00+00:00",
        duration_ms=5,
    )


def test_identities_match_the_v1_archiver() -> None:
    # Key of this response in the published v1 release (respuestas.ndjson.gz).
    key = request_id(
        "/v1/escrutinio/ambito/cautonoma",
        {"tconvocatoria": 5, "cautonoma": 1, "fconvocatoria": 202605},
    )
    assert key == "c14d72e0940bb32dda609a58f044a10bdef108ba37886d06096933044e08b483"
    assert node_id("mesa", PARAMS) == node_id("mesa", dict(reversed(PARAMS.items())))


def test_exact_bytes_and_metadata_are_kept(store: Store) -> None:
    body = b'{"x": 1,   "y": "\xc3\xa1"}'
    stored = store.save(result(body))
    assert store.body(stored) == body
    assert store.data(stored) == {"x": 1, "y": "á"}
    assert (stored.election_type, stored.election, stored.headers) == (5, 202605, {"Date": "d"})


def test_failure_never_replaces_success_but_attempts_accumulate(store: Store) -> None:
    store.save(result(attempts=2))
    stored = store.save(result(b"", error="HTTP 503", status=503, attempts=3))
    assert stored.ok
    assert stored.attempts == 5
    assert store.data(stored) == {"x": 1}


def test_success_replaces_failure(store: Store) -> None:
    store.save(result(b"", error="HTTP 503", status=503))
    stored = store.save(result())
    assert (stored.ok, stored.status, stored.error, stored.attempts) == (True, 200, None, 2)


def test_failed_response_has_no_data(store: Store) -> None:
    assert store.data(store.save(result(b"", error="HTTP 404", status=404))) is None


def test_global_catalogs_have_no_election(store: Store) -> None:
    stored = store.save(result(params={"cautonoma": 1, "provincia": 4}))
    assert (stored.election_type, stored.election) == (None, None)


def test_concurrent_writes_from_many_threads(store: Store) -> None:
    def write(n: int) -> None:
        for i in range(20):
            store.save(result(params={**PARAMS, "provincia": n * 100 + i}))

    threads = [threading.Thread(target=write, args=(n,)) for n in range(8)]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join()
    assert len(list(store.responses(election=202605))) == 160


def test_nodes_branches_and_phases(store: Store) -> None:
    node = Node("provincia", {**PARAMS, "provincia": 4}, {"province_name": "Almería"})
    store.add_node(node)
    store.add_node(node)
    assert store.nodes(5, 202605, "provincia") == [node]
    store.fail_branch(node, "HTTP 500")
    assert store.failed_branches(5, 202605)[0]["error"] == "HTTP 500"
    store.clear_branch(node)
    assert store.failed_branches(5, 202605) == []
    store.mark_phase(5, 202605, "core")
    assert store.phase_done(5, 202605, "core")
    store.clear_phase(5, 202605, "core")
    assert not store.phase_done(5, 202605, "core")


def test_reopening_keeps_everything(tmp_path: Path) -> None:
    with Store(tmp_path / "a.sqlite3") as first:
        first.save(result())
    with Store(tmp_path / "a.sqlite3") as second:
        stored = second.get("/v1/resumen/cautonoma", PARAMS)
        assert stored is not None
        assert stored.ok


def test_spec_normalizes_order_and_extra_parameters(spec: ApiSpec) -> None:
    params = {"provincia": 4, "fconvocatoria": 202605, "cautonoma": 1}
    assert list(spec.normalize("/v1/opciones/municipio", params)) == ["cautonoma", "provincia"]
    with pytest.raises(SpecError, match="missing required"):
        spec.normalize("/v1/resumen/mesa", params)
    with pytest.raises(SpecError, match="not a GET endpoint"):
        spec.normalize("/v1/escrutinio/axml", {})

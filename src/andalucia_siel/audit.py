"""Coverage reconciliation and source-failure classification.

Both describe the archive; neither removes, replaces or invents a response.
"""

from __future__ import annotations

from collections import Counter
from collections.abc import Mapping, Sequence
from typing import Any

from andalucia_siel.crawl import PROVINCES
from andalucia_siel.store import Store, canonical

COVERAGE_NOTE = (
    "Official physical-table counts confirm the number of polling stations, "
    "not the accuracy of their votes."
)
FAILURE_NOTE = (
    "Categories explain failures without hiding them: every failed response remains in the archive."
)


def _is_int(value: Any) -> bool:
    return isinstance(value, int) and not isinstance(value, bool)


def reconcile_coverage(
    store: Store,
    election_type: int,
    election: int,
    references: Mapping[str, Any],
    *,
    excluded: Sequence[Mapping[str, Any]] = (),
) -> dict[str, Any]:
    """Compare the enumerated polling stations with the counts the API declares.

    ``excluded`` lists catalog entries proven not to be polling stations.

    Coverage is complete when no catalog branch failed, every municipal count
    matches the catalog, and the total matches the official physical-table
    reference (if one exists) or else the Andalusia-wide ``nummesas`` (less one
    CERA table per province when every province total counts one).
    """
    by_province: Counter[str] = Counter()
    by_municipality: Counter[tuple[int, int]] = Counter()
    skip = {canonical(params) for params in excluded}
    for node in store.nodes(election_type, election, "mesa"):
        if canonical(node.params) in skip:
            continue
        by_province[str(node.params["provincia"])] += 1
        by_municipality[(node.params["provincia"], node.params["municipio"])] += 1
    enumerated = sum(by_province.values())

    base = {"tconvocatoria": election_type, "fconvocatoria": election, "cautonoma": 1}
    andalusia = store.data(store.get("/v1/resumen/cautonoma", base))
    declared = andalusia.get("nummesas") if isinstance(andalusia, dict) else None

    municipal_sum = 0
    municipal_by_province: Counter[int] = Counter()
    mismatches = []
    for node in store.nodes(election_type, election, "municipio"):
        data = store.data(store.get("/v1/resumen/municipio", node.params))
        count = data.get("nummesas") if isinstance(data, dict) else None
        if not isinstance(count, int) or isinstance(count, bool):
            continue
        municipal_sum += count
        municipal_by_province[node.params["provincia"]] += count
        key = (node.params["provincia"], node.params["municipio"])
        if by_municipality[key] != count:
            mismatches.append(
                {
                    "province": key[0],
                    "municipality": key[1],
                    "declared": count,
                    "catalog": by_municipality[key],
                }
            )

    # Some elections count one CERA table per province in the province and
    # Andalusia totals (1990, 2018, 2022), on top of the municipal stations.
    extra_by_province = {}
    for node in store.nodes(election_type, election, "provincia"):
        data = store.data(store.get("/v1/resumen/provincia", node.params))
        count = data.get("nummesas") if isinstance(data, dict) else None
        if isinstance(count, int) and not isinstance(count, bool):
            province = node.params["provincia"]
            extra_by_province[province] = count - municipal_by_province[province]
    cera_tables_counted = bool(extra_by_province) and set(extra_by_province.values()) == {1}

    failed_branches = len(store.failed_branches(election_type, election))
    reference = references.get(f"{election_type}/{election}")
    if not reference or "total" not in reference:
        reference = None  # no official count of physical polling stations
    else:  # the official results by province are reported by the export, not here
        reference = {k: v for k, v in reference.items() if k != "official_results"}
    reference_match: bool | None = None
    if reference:
        provinces = {str(k): v for k, v in reference["provinces"].items()}
        reference_match = (
            reference["total"] == sum(provinces.values()) == enumerated
            and dict(by_province) == provinces
        )
    expected_declared = enumerated + (len(extra_by_province) if cera_tables_counted else 0)
    declared_match = _is_int(declared) and declared == expected_declared
    complete = (
        enumerated > 0
        and failed_branches == 0
        and not mismatches
        and (bool(reference_match) if reference else declared_match)
    )
    provinces_archived = len(store.nodes(election_type, election, "provincia"))
    if complete and reference_match:
        basis = "official_physical_tables"
    elif complete:
        basis = "api_declared_count"
    elif 0 < provinces_archived < len(PROVINCES):
        basis = "partial_archive"
    else:
        basis = "not_verified"
    return {
        "coverage_complete": complete,
        "basis": basis,
        "provinces_archived": provinces_archived,
        "catalog_count": enumerated,
        "excluded_catalog_entries": len(skip),
        "declared_count": declared,
        "declared_includes_cera_tables": cera_tables_counted,
        "municipal_declared_sum": municipal_sum,
        "municipal_mismatches": mismatches,
        "province_catalog_counts": dict(sorted(by_province.items(), key=lambda i: int(i[0]))),
        "failed_catalog_branches": failed_branches,
        "official_reference": reference,
        "official_reference_matches": reference_match,
        "note": COVERAGE_NOTE,
    }


def classify_failures(
    store: Store, election_type: int | None = None, election: int | None = None
) -> dict[str, Any]:
    """Group failed responses by their most likely cause."""
    categories: Counter[str] = Counter()
    endpoints: Counter[str] = Counter()
    details = []
    for response in store.responses(
        election_type=election_type, election=election, failed_only=True
    ):
        path, params = response.path, response.params
        category, reason = "source_http_error", response.error
        if path in ("/v1/resumen/municipio", "/v1/escrutinio/ambito/municipio"):
            districts = store.data(store.get("/v1/opciones/distrito", params))
            if districts == []:
                category = "municipality_without_breakdown"
                reason = (
                    "The municipal result fails and the district catalog is empty. This does "
                    "not prove that polling stations are missing."
                )
        elif path == "/v1/escrutinio/ambito/mesa":
            summary = store.data(store.get("/v1/resumen/mesa", params))
            if (
                isinstance(summary, dict)
                and summary.get("votostotales") == 0
                and summary.get("votoscandidatura") == 0
            ):
                category = "zero_summary_without_count"
                reason = (
                    "The summary declares zero votes but the count is missing; total "
                    "abstention is not assumed and no zero votes are imputed."
                )
        if category == "source_http_error":
            if response.status is None:
                category = "timeout" if "Timeout" in (response.error or "") else "network_error"
            elif response.status == 404:
                category = "endpoint_unavailable"
        categories[category] += 1
        endpoints[path] += 1
        details.append(
            {
                "request_id": response.request_id,
                "endpoint": path,
                "params": params,
                "status": response.status,
                "category": category,
                "reason": reason,
                "source_error": response.error,
                "attempts": response.attempts,
            }
        )
    return {
        "failed_requests": len(details),
        "by_category": dict(sorted(categories.items())),
        "by_endpoint": dict(sorted(endpoints.items())),
        "details": details,
        "note": FAILURE_NOTE,
    }

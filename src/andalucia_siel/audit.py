"""Coverage reconciliation and source-failure classification.

Both describe the archive; neither removes, replaces or invents a response.
"""

from __future__ import annotations

from collections import Counter
from collections.abc import Mapping
from typing import Any

from andalucia_siel.store import Store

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
    store: Store, election_type: int, election: int, references: Mapping[str, Any]
) -> dict[str, Any]:
    """Compare the enumerated polling stations with the counts the API declares.

    Coverage is complete when no catalog branch failed, every municipal count
    matches the catalog, and the total matches the official physical-table
    reference (if one exists) or else the Andalusia-wide ``nummesas``.
    """
    by_province: Counter[str] = Counter()
    by_municipality: Counter[tuple[int, int]] = Counter()
    for node in store.nodes(election_type, election, "mesa"):
        by_province[str(node.params["provincia"])] += 1
        by_municipality[(node.params["provincia"], node.params["municipio"])] += 1
    enumerated = sum(by_province.values())

    base = {"tconvocatoria": election_type, "fconvocatoria": election, "cautonoma": 1}
    andalusia = store.data(store.get("/v1/resumen/cautonoma", base))
    declared = andalusia.get("nummesas") if isinstance(andalusia, dict) else None

    municipal_sum = 0
    mismatches = []
    for node in store.nodes(election_type, election, "municipio"):
        data = store.data(store.get("/v1/resumen/municipio", node.params))
        count = data.get("nummesas") if isinstance(data, dict) else None
        if not isinstance(count, int) or isinstance(count, bool):
            continue
        municipal_sum += count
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

    failed_branches = len(store.failed_branches(election_type, election))
    reference = references.get(f"{election_type}/{election}")
    reference_match: bool | None = None
    if reference:
        provinces = {str(k): v for k, v in reference["provinces"].items()}
        reference_match = (
            reference["total"] == sum(provinces.values()) == enumerated
            and dict(by_province) == provinces
        )
    declared_match = _is_int(declared) and declared == enumerated
    complete = (
        enumerated > 0
        and failed_branches == 0
        and not mismatches
        and (bool(reference_match) if reference else declared_match)
    )
    if complete and reference_match:
        basis = "official_physical_tables"
    elif complete:
        basis = "api_declared_count"
    else:
        basis = "not_verified"
    return {
        "coverage_complete": complete,
        "basis": basis,
        "catalog_count": enumerated,
        "declared_count": declared,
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

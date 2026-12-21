"""Quality checks on SIEL results.

These checks describe the source data; they never correct, impute or drop it.
Verified corrections are a separate step (``andalucia_siel.corrections``).
Every result pairs a turnout summary (``resumen``) with a vote count per party
list (``escrutinio``) for the same territorial scope.
"""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass
from enum import StrEnum
from typing import Any


class QualityStatus(StrEnum):
    OK = "ok"
    """Passed every check. This is not a comparison against official records."""
    INCONSISTENT = "inconsistent"
    """Complete, but the figures do not add up or the identity does not match."""
    INCOMPLETE = "incomplete"
    """A response is missing, or required values are absent or invalid."""
    CORRECTED = "corrected"
    """A known source error, fixed only because the result then adds up exactly
    to the source's own aggregate for the area (see ``corrections``)."""
    OFFICIAL_CONFIRMED = "official_confirmed"
    """Fails a check, but the official results of its province (BOJA) equal the
    source's figures exactly: the anomaly is in the official record itself."""
    OFFICIAL_ZERO = "official_zero"
    """Zero votes and no count, and the official results of its province hold no
    votes for it either: zero is the official figure (see ``official``)."""


class FetchStatus(StrEnum):
    OK = "ok"
    SUMMARY_UNAVAILABLE = "summary_unavailable"
    COUNT_UNAVAILABLE = "count_unavailable"
    ZERO_SUMMARY_WITHOUT_COUNT = "zero_summary_without_count"
    """The summary declares zero votes but the count failed: total abstention is
    not proven, so no zero is recorded for any party list."""
    CERA_UNAVAILABLE = "cera_unavailable"


@dataclass(frozen=True)
class Assessment:
    status: QualityStatus
    issues: tuple[str, ...] = ()

    @property
    def issues_text(self) -> str:
        return " | ".join(self.issues)


#: ``total = sum(parts)`` identities that every summary must satisfy.
SUMMARY_IDENTITIES: tuple[tuple[str, tuple[str, ...]], ...] = (
    ("censo", ("votostotales", "abstenciones")),
    ("votostotales", ("votosvalidos", "votosnulos")),
    ("votosvalidos", ("votosblanco", "votoscandidatura")),
)

#: Identity fields compared by ``valor`` instead of ``clave``.
VALUE_KEYED = frozenset({"seccion", "mesa"})


def is_count(value: Any) -> bool:
    """True for a non-negative integer (``bool`` excluded)."""
    return isinstance(value, int) and not isinstance(value, bool) and value >= 0


def classify_fetch(
    *, cera: bool, summary_ok: bool, count_ok: bool, summary: Mapping[str, Any] | None
) -> FetchStatus:
    """Describe which of the two responses of a result could be fetched."""
    if summary_ok and count_ok:
        return FetchStatus.OK
    if cera:
        return FetchStatus.CERA_UNAVAILABLE
    if not summary_ok:
        return FetchStatus.SUMMARY_UNAVAILABLE
    if summary and summary.get("votostotales") == 0 and summary.get("votoscandidatura") == 0:
        return FetchStatus.ZERO_SUMMARY_WITHOUT_COUNT
    return FetchStatus.COUNT_UNAVAILABLE


def assess(
    summary: Any,
    count: Any,
    expected_identity: Mapping[str, Any],
    *,
    fetch_status: FetchStatus = FetchStatus.OK,
) -> Assessment:
    """Check a summary/count pair against its request and against itself.

    ``expected_identity`` holds the request parameters; each must be echoed in
    the ``idescrutinio`` block of both responses.
    """
    issues: list[str] = []
    incomplete = fetch_status is not FetchStatus.OK
    summary = summary if isinstance(summary, dict) else {}
    count = count if isinstance(count, dict) else {}

    for name, payload in (("summary", summary), ("count", count)):
        identity = payload.get("idescrutinio")
        identity = identity if isinstance(identity, dict) else {}
        for key, expected in expected_identity.items():
            actual = identity.get(key)
            if isinstance(actual, dict):
                actual = actual.get("valor" if key in VALUE_KEYED else "clave")
            if actual is None:
                incomplete = True
                issues.append(f"{name}: missing identity {key}")
            elif str(actual) != str(expected):
                issues.append(f"{name}: identity {key}={actual!r}, expected {expected!r}")

    for total, parts in SUMMARY_IDENTITIES:
        values = [summary.get(field) for field in (total, *parts)]
        if not all(is_count(value) for value in values):
            incomplete = True
            issues.append(f"missing or invalid fields: {total}, {', '.join(parts)}")
        elif values[0] != sum(values[1:]):
            issues.append(f"{total}={values[0]} != {'+'.join(parts)}={sum(values[1:])}")

    votes = count.get("votos")
    if not isinstance(votes, list) or not all(
        isinstance(vote, dict) and vote.get("conjunto") and is_count(vote.get("numvotos"))
        for vote in votes
    ):
        incomplete = True
        issues.append("vote list missing or invalid")
    else:
        names = [vote["conjunto"] for vote in votes]
        if len(names) != len(set(names)):
            issues.append("duplicated party lists")
        total_votes = sum(vote["numvotos"] for vote in votes)
        declared = summary.get("votoscandidatura")
        if total_votes != declared:
            issues.append(f"sum of party-list votes={total_votes} != votoscandidatura={declared}")

    if incomplete:
        status = QualityStatus.INCOMPLETE
    elif issues:
        status = QualityStatus.INCONSISTENT
    else:
        status = QualityStatus.OK
    return Assessment(status, tuple(issues))

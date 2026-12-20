"""Verified corrections of known SIEL source errors at polling-station level.

The source publishes each municipality twice: as its polling stations and as
an aggregate of its own (``/v1/resumen/municipio`` and
``/v1/escrutinio/ambito/municipio``). Some station figures are wrong in known,
systematic ways. A correction is kept only if, once applied, every station of
the municipality adds up *exactly* to the aggregate: voters, valid, null,
blank and party-list votes, and the votes of every party list. If the area
does not reconcile, nothing in it is changed.

Rules, applied in this order:

``station_holds_municipal_total``
    One station reports the municipality's total for a party list instead of
    its own votes (Málaga, 1996). Its votes are the municipal total minus the
    other stations.
``summary_omits_party_list_votes``
    The station summary leaves out the votes of a party list that its vote
    count does include, and moves them to abstention (five provinces, 1996).
    The missing votes are added back to voters, valid and party-list votes.
``summary_overstates_party_list_votes``
    The reverse: the summary holds more party-list votes than the station's
    own count; voters are reduced by the excess. Kept only if the area then
    matches its aggregate exactly.

``not_a_station``
    A catalog entry with zero votes and no vote count, while the aggregate
    declares one station fewer and its electorate matches the other stations
    exactly (Villamanrique de la Condesa, 1990). It is left out of the tables.
``missing_station_derived``
    The only station of the area without a vote count, and with a summary of
    zero votes, gets the aggregate figures minus the other stations. The
    electorates of the stations must add up to the aggregate's.

Each rule is tried against the census section, then the district, then the
municipality, which catches the cases a smaller area alone cannot.

The original responses are never modified: corrections live only in the
exported tables, marked with ``quality_status=corrected`` and explained in the
``correction`` column.
"""

from __future__ import annotations

from collections.abc import Hashable, Mapping, Sequence
from dataclasses import dataclass, field
from typing import Any

from andalucia_siel.quality import SUMMARY_IDENTITIES, is_count

FIGURES = (
    "censo",
    "votostotales",
    "abstenciones",
    "votosnulos",
    "votosvalidos",
    "votosblanco",
    "votoscandidatura",
)
NOT_A_STATION = "not_a_station"
#: Summary fields that must add up exactly to the aggregate.
RECONCILED = ("votostotales", "votosnulos", "votosvalidos", "votosblanco", "votoscandidatura")


@dataclass(frozen=True)
class StationData:
    """What the source says about one polling station."""

    key: Hashable
    summary: Mapping[str, Any] | None
    votes: Mapping[str, int] | None
    """Votes per party list, or ``None`` when the count is unavailable."""


@dataclass(frozen=True)
class Correction:
    rules: tuple[str, ...]
    summary: dict[str, int]
    votes: dict[str, int]
    notes: tuple[str, ...] = field(default=())

    @property
    def note(self) -> str:
        return "; ".join(self.notes)


def _figures(summary: Mapping[str, Any] | None) -> dict[str, int] | None:
    if not isinstance(summary, Mapping):
        return None
    values = {name: summary.get(name) for name in FIGURES}
    if not all(is_count(v) for v in values.values()):
        return None
    return {k: int(v) for k, v in values.items() if v is not None}


def _consistent(summary: Mapping[str, int]) -> bool:
    return all(
        summary[total] == sum(summary[p] for p in parts) for total, parts in SUMMARY_IDENTITIES
    )


def reconcile_area(
    stations: Sequence[StationData],
    aggregate_summary: Mapping[str, Any] | None,
    aggregate_votes: Mapping[str, int] | None,
    *,
    level: str = "municipal",
) -> dict[Hashable, Correction]:
    """Return the verified corrections for the stations of one area.

    ``aggregate_summary`` and ``aggregate_votes`` are the source's own figures
    for the area (a census section or a municipality) that holds ``stations``.
    """
    target = _figures(aggregate_summary)
    if target is None or not aggregate_votes or not stations:
        return {}
    summaries = {s.key: _figures(s.summary) for s in stations}
    if any(v is None for v in summaries.values()):
        return {}
    figures: dict[Hashable, dict[str, int]] = {k: v for k, v in summaries.items() if v}
    votes = {s.key: dict(s.votes) if s.votes is not None else None for s in stations}
    rules: dict[Hashable, list[str]] = {k: [] for k in figures}
    notes: dict[Hashable, list[str]] = {k: [] for k in figures}
    excluded: dict[Hashable, str] = {}

    missing = [k for k, v in votes.items() if v is None]
    if len(missing) > 1:
        return {}
    if missing:
        key = missing[0]
        own = figures[key]
        if own["votostotales"] or own["votoscandidatura"]:
            return {}
        others = [k for k in figures if k != key]
        declared = (aggregate_summary or {}).get("nummesas")
        rest_electorate = sum(figures[k]["censo"] for k in others)
        if is_count(declared) and declared == len(others) and rest_electorate == target["censo"]:
            excluded[key] = (
                f"not a polling station: zero votes, no vote count, and the {level} aggregate "
                f"declares {declared} station(s) whose electorate {rest_electorate} matches "
                f"the other stations exactly"
            )
            for table in (figures, votes, rules, notes):
                del table[key]
        elif rest_electorate + own["censo"] == target["censo"]:
            derived_votes = {
                party: total - sum((votes[k] or {}).get(party, 0) for k in others)
                for party, total in aggregate_votes.items()
            }
            derived = dict(own)
            for name in RECONCILED:
                derived[name] = target[name] - sum(figures[k][name] for k in others)
            derived["abstenciones"] = own["censo"] - derived["votostotales"]
            if (
                derived["votostotales"] == 0  # the aggregate only echoes the zero summary
                or any(v < 0 for v in derived_votes.values())
                or any(derived[name] < 0 for name in FIGURES)
                or not _consistent(derived)
                or sum(derived_votes.values()) != derived["votoscandidatura"]
            ):
                return {}
            votes[key], figures[key] = derived_votes, derived
            rules[key].append("missing_station_derived")
            notes[key].append(
                "summary declared zero votes and the count was unavailable; figures derived "
                f"as the {level} aggregate minus the other {len(others)} station(s)"
            )
        else:
            return {}

    if len(figures) > 1:
        for party, total in aggregate_votes.items():
            values = {k: (v or {}).get(party, 0) for k, v in votes.items()}
            holders = [
                k
                for k, value in values.items()
                if value == total  # only a station whose own figures disagree
                and sum((votes[k] or {}).values()) != figures[k]["votoscandidatura"]
            ]
            if total > 0 and sum(values.values()) != total and len(holders) == 1:
                key = holders[0]
                derived_value = total - sum(v for k, v in values.items() if k != key)
                if derived_value < 0:
                    return {}
                (votes[key] or {})[party] = derived_value
                rules[key].append("station_holds_municipal_total")
                notes[key].append(
                    f"{party}: the source gives {total}, the {level} total; "
                    f"derived {derived_value} = {total} minus the other stations"
                )

    _derive_single_inconsistent(figures, votes, target, aggregate_votes, rules, notes, level)

    for key, summary in figures.items():
        gap = sum((votes[key] or {}).values()) - summary["votoscandidatura"]
        if gap < 0 and _consistent(summary) and summary["votoscandidatura"] + gap >= 0:
            for name in ("votoscandidatura", "votosvalidos", "votostotales"):
                summary[name] += gap
            summary["abstenciones"] -= gap
            rules[key].append("summary_overstates_party_list_votes")
            notes[key].append(
                f"summary counted {-gap} party-list vote(s) more than the station's own count; "
                f"voters {summary['votostotales'] - gap} -> {summary['votostotales']}"
            )
            continue
        if gap <= 0 or not _consistent(summary) or summary["abstenciones"] < gap:
            continue
        for name in ("votoscandidatura", "votosvalidos", "votostotales"):
            summary[name] += gap
        summary["abstenciones"] -= gap
        rules[key].append("summary_omits_party_list_votes")
        notes[key].append(
            f"summary left out {gap} party-list vote(s) counted as abstention; "
            f"voters {summary['votostotales'] - gap} -> {summary['votostotales']}"
        )

    changed = [k for k in figures if rules[k]]
    if not changed and not excluded:
        return {}
    for name in RECONCILED:
        if sum(f[name] for f in figures.values()) != target[name]:
            return {}
    parties = set(aggregate_votes) | {p for v in votes.values() for p in (v or {})}
    for party in parties:
        if sum((v or {}).get(party, 0) for v in votes.values()) != aggregate_votes.get(party, 0):
            return {}
    for key in changed:
        station_votes = votes[key] or {}
        if (
            not _consistent(figures[key])
            or sum(station_votes.values()) != (figures[key]["votoscandidatura"])
        ):
            return {}
    result = {
        k: Correction(
            rules=tuple(dict.fromkeys(rules[k])),
            summary=dict(figures[k]),
            votes=dict(votes[k] or {}),
            notes=tuple(notes[k]),
        )
        for k in changed
    }
    for key, note in excluded.items():
        result[key] = Correction(rules=(NOT_A_STATION,), summary={}, votes={}, notes=(note,))
    return result


def _derive_single_inconsistent(
    figures: dict[Hashable, dict[str, int]],
    votes: dict[Hashable, dict[str, int] | None],
    target: Mapping[str, int],
    aggregate_votes: Mapping[str, int],
    rules: dict[Hashable, list[str]],
    notes: dict[Hashable, list[str]],
    level: str,
) -> None:
    """Resolve the only inconsistent station of an area from the aggregate.

    Kept only if the derived station is fully consistent, has the station's own
    electorate, and leaves one half of the station's data (its summary or its
    vote count) exactly as the source gives it: the aggregate then confirms one
    half and corrects the other.
    """

    def consistent(key: Hashable) -> bool:
        station_votes = votes[key]
        return (
            station_votes is not None
            and _consistent(figures[key])
            and sum(station_votes.values()) == figures[key]["votoscandidatura"]
        )

    broken = [k for k in figures if not consistent(k)]
    if len(broken) != 1 or rules[broken[0]] or len(figures) < 2:
        return
    key = broken[0]
    own_summary, own_votes = figures[key], votes[key] or {}
    others = [k for k in figures if k != key]
    summary = {name: target[name] - sum(figures[k][name] for k in others) for name in FIGURES}
    derived_votes = {
        party: total - sum((votes[k] or {}).get(party, 0) for k in others)
        for party, total in aggregate_votes.items()
    }
    if (
        any(v < 0 for v in summary.values())
        or any(v < 0 for v in derived_votes.values())
        or not _consistent(summary)
        or sum(derived_votes.values()) != summary["votoscandidatura"]
        or summary["censo"] != own_summary["censo"]
    ):
        return
    same_summary = summary == own_summary
    same_votes = {p: n for p, n in derived_votes.items() if n} == {
        p: n for p, n in own_votes.items() if n
    }
    if same_summary == same_votes:  # both changed (or neither): not confirmed
        return
    changes = (
        [
            f"{p}: {own_votes.get(p, 0)} -> {n}"
            for p, n in derived_votes.items()
            if own_votes.get(p, 0) != n
        ]
        if same_summary
        else [
            f"{f}: {own_summary[f]} -> {summary[f]}"
            for f in FIGURES
            if own_summary[f] != summary[f]
        ]
    )
    gap = summary["votoscandidatura"] - own_summary["votoscandidatura"]
    omission = {
        **own_summary,
        **{f: own_summary[f] + gap for f in ("votoscandidatura", "votosvalidos", "votostotales")},
        "abstenciones": own_summary["abstenciones"] - gap,
    }
    if same_votes and gap != 0 and summary == omission:
        return  # the more specific summary rules explain it
    figures[key], votes[key] = summary, derived_votes
    rules[key].append("single_inconsistent_station_derived")
    half = "summary" if same_summary else "vote count"
    notes[key].append(
        f"the only inconsistent station of the {level} area; the aggregate minus the other "
        f"stations confirms its {half} and gives {', '.join(changes)}"
    )

"""Checks of flagged polling stations against the official results.

The Junta Electoral de Andalucía publishes the official results of every
election in BOJA, by province: electorate, voters, null, blank and party-list
votes, and the votes of each party list. They come from the proclamation
records of the provincial electoral boards (escrutinio general), not from the
SIEL. ``references.json`` holds them under ``official_results`` for the
elections where they settle a flagged station.

A province's polling stations plus its CERA record are compared with them.
The figures are never changed here; only the status of a station that the
source leaves incomplete is settled, with the evidence in ``official_check``.

``official_zero``
    The summary declares zero votes and the vote count fails. Either every
    official party-list figure of the province equals the source's sum
    (*exact*), or the publication gives every party list and their sum differs
    from the source's, in either direction, by less than 5% of the electorate
    of the province's zero-vote stations (*totals*), far below any turnout.
    The official count holds no votes for the station: zero is the official
    figure, so its party lists are written as 0.
``official_confirmed``
    The only problem is more voters than electorate (a negative abstention),
    and the province's official electorate, voters, null, blank and party-list
    votes equal the source's sums exactly, including this station. Its figures
    are the ones officially proclaimed; abstention stays empty.
"""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from typing import Any, Protocol

from andalucia_siel.quality import FetchStatus, QualityStatus, is_count

#: Official summary fields, named as in the SIEL summaries.
TOTALS = ("censo", "votostotales", "votosnulos", "votosblanco", "votoscandidatura")
#: The official and source party-list votes must differ, in either direction, by
#: less than this fraction of the zero-vote stations' electorate. A larger gap
#: means that the two counts differ, so they prove nothing about a station.
ROOM = 0.05


@dataclass(frozen=True)
class OfficialCheck:
    status: QualityStatus
    note: str


class Record(Protocol):
    """What the check reads from an export record."""

    @property
    def record_type(self) -> str: ...
    @property
    def fetch_status(self) -> FetchStatus: ...
    @property
    def correction(self) -> Any: ...
    @property
    def node(self) -> Any: ...
    @property
    def summary_figures(self) -> Mapping[str, Any]: ...
    @property
    def votes(self) -> list[dict[str, Any]]: ...
    @property
    def assessment(self) -> Any: ...


def _province(record: Record) -> str:
    return str(record.node.params["provincia"])


def _sums(records: Sequence[Record]) -> tuple[dict[str, int], dict[str, int]]:
    totals = dict.fromkeys(TOTALS, 0)
    votes: dict[str, int] = {}
    for record in records:
        figures = record.summary_figures
        for name in TOTALS:
            if is_count(figures.get(name)):
                totals[name] += figures[name]
        for vote in record.votes:
            party, number = vote.get("conjunto"), vote.get("numvotos")
            if isinstance(party, str) and isinstance(number, int) and is_count(number):
                votes[party] = votes.get(party, 0) + number
    return totals, votes


def _voters_beyond_electorate(record: Record) -> bool:
    """Complete and consistent, except that voters exceed the electorate."""
    s = record.summary_figures
    values = [s.get(n) for n in ("censo", "votostotales", "votosvalidos", *TOTALS[2:])]
    abstention = s.get("abstenciones")
    issues = record.assessment.issues
    return (
        record.fetch_status is FetchStatus.OK
        and record.correction is None
        and all(is_count(v) for v in values)
        and isinstance(abstention, int)
        and abstention < 0
        and abstention == s["censo"] - s["votostotales"]
        and s["votostotales"] == s["votosvalidos"] + s["votosnulos"]
        and s["votosvalidos"] == s["votosblanco"] + s["votoscandidatura"]
        and sum(int(v.get("numvotos") or 0) for v in record.votes) == s["votoscandidatura"]
        and len(issues) == 1
        and issues[0].startswith("missing or invalid fields: censo,")
    )


def check_official(
    records: Sequence[Record], official: Mapping[str, Any] | None
) -> dict[int, OfficialCheck]:
    """Settle flagged stations against official provincial results.

    Returns the checks by position in ``records``. ``official`` is the
    ``official_results`` entry of the election in ``references.json``.
    """
    if not official:
        return {}
    publication = official.get("publication") or official.get("source", "official results")
    results: dict[int, OfficialCheck] = {}
    for province, target in (official.get("provinces") or {}).items():
        members = [
            (i, r)
            for i, r in enumerate(records)
            if r.record_type in ("station", "cera") and _province(r) == str(province)
        ]
        if not members:
            continue
        totals, votes = _sums([r for _, r in members])
        party_targets: Mapping[str, int] = target.get("votes") or {}
        equal_parties = sum(1 for p, n in party_targets.items() if votes.get(p) == n)
        exact_parties = bool(party_targets) and equal_parties == len(party_targets)
        zero = [
            (i, r)
            for i, r in members
            if r.record_type == "station"
            and r.correction is None
            and r.fetch_status is FetchStatus.ZERO_SUMMARY_WITHOUT_COUNT
            and is_count(r.summary_figures.get("censo"))
        ]
        if zero:
            electorate = sum(r.summary_figures["censo"] for _, r in zero)
            official_votes, source_votes = sum(party_targets.values()), sum(votes.values())
            gap = official_votes - source_votes
            if exact_parties:
                evidence = (
                    f"all {len(party_targets)} official party-list figures of the province "
                    "equal the sum of the source's stations and CERA without this station"
                )
            elif set(votes) <= set(party_targets) and abs(gap) < ROOM * electorate:
                evidence = (
                    f"the official party-list votes of the province add up to {official_votes}, "
                    f"against {source_votes} in the source without its {len(zero)} zero-vote "
                    f"station(s) and their {electorate} electors: no room for their votes"
                )
            else:
                evidence = ""
            if evidence:
                note = (
                    f"{publication}: {evidence}; the official count holds no votes for it, "
                    "so zero is the official figure"
                )
                for i, _ in zero:
                    results[i] = OfficialCheck(QualityStatus.OFFICIAL_ZERO, note)
        if all(totals[n] == target[n] for n in TOTALS):
            for i, r in members:
                if r.record_type == "station" and _voters_beyond_electorate(r):
                    s = r.summary_figures
                    results[i] = OfficialCheck(
                        QualityStatus.OFFICIAL_CONFIRMED,
                        f"{publication}: the official electorate, voters, null, blank and "
                        "party-list votes of the province equal the source's sums exactly, "
                        f"including this station's {s['censo']} electors and "
                        f"{s['votostotales']} voters; the figures are the official ones",
                    )
    return results

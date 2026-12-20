from __future__ import annotations

import copy
import json
from typing import Any

import pytest

from andalucia_siel.quality import FetchStatus, QualityStatus, assess, classify_fetch
from tests.conftest import FIXTURES, count, summary

REAL_CASES = json.loads((FIXTURES / "quality_cases.json").read_text())
V1_STATUS = {"ok": "ok", "inconsistente": "inconsistent", "incompleto": "incomplete"}
PARAMS = {
    "tconvocatoria": 5,
    "fconvocatoria": 202605,
    "cautonoma": 1,
    "provincia": 4,
    "municipio": 1,
    "distrito": 1,
    "seccion": "0001",
    "mesa": "A",
}


@pytest.mark.parametrize("case", REAL_CASES, ids=[c["case"] for c in REAL_CASES])
def test_real_siel_responses(case: dict[str, Any]) -> None:
    """Recorded responses, including the known 1990, 1996 and 2018 anomalies."""
    record = case["record"]
    result = assess(record["resumen"], record["escrutinio"], record["source"]["params"])
    assert result.status == V1_STATUS[case["expected"]]


def test_consistent_result_is_ok() -> None:
    result = assess(summary(PARAMS), count(PARAMS), PARAMS)
    assert result.status is QualityStatus.OK
    assert result.issues == ()


def test_arithmetic_mismatch_is_inconsistent_and_figures_are_untouched() -> None:
    data = summary(PARAMS)
    data["censo"] += 1
    original = copy.deepcopy(data)
    result = assess(data, count(PARAMS), PARAMS)
    assert result.status is QualityStatus.INCONSISTENT
    assert result.issues == ("censo=11 != votostotales+abstenciones=10",)
    assert data == original


def test_party_votes_must_add_up() -> None:
    votes = count(PARAMS)
    votes["votos"][0]["numvotos"] += 5
    result = assess(summary(PARAMS), votes, PARAMS)
    assert result.status is QualityStatus.INCONSISTENT
    assert result.issues == ("sum of party-list votes=9 != votoscandidatura=4",)


def test_duplicated_party_lists_are_flagged() -> None:
    votes = count(PARAMS)
    votes["votos"][1]["conjunto"] = votes["votos"][0]["conjunto"]
    assert "duplicated party lists" in assess(summary(PARAMS), votes, PARAMS).issues


def test_wrong_identity_is_inconsistent() -> None:
    result = assess(summary({**PARAMS, "mesa": "B"}), count(PARAMS), PARAMS)
    assert result.status is QualityStatus.INCONSISTENT
    assert result.issues == ("summary: identity mesa='B', expected 'A'",)


def test_missing_identity_is_incomplete() -> None:
    data = summary(PARAMS)
    del data["idescrutinio"]
    result = assess(data, count(PARAMS), PARAMS)
    assert result.status is QualityStatus.INCOMPLETE


@pytest.mark.parametrize(
    "votes",
    [
        None,
        [],
        [{"conjunto": "", "numvotos": 1}],
        [{"conjunto": "X", "numvotos": -1}],
        [{"conjunto": "X", "numvotos": True}],
    ],
)
def test_missing_or_invalid_votes_are_incomplete(votes: Any) -> None:
    data = count(PARAMS)
    data["votos"] = votes
    result = assess(summary(PARAMS), data, PARAMS)
    expected = QualityStatus.INCONSISTENT if votes == [] else QualityStatus.INCOMPLETE
    assert result.status is expected


def test_negative_or_missing_summary_figures_are_incomplete() -> None:
    data = summary(PARAMS)
    data["abstenciones"] = -3
    assert assess(data, count(PARAMS), PARAMS).status is QualityStatus.INCOMPLETE


def test_failed_fetch_is_incomplete_even_with_valid_figures() -> None:
    result = assess(
        summary(PARAMS), count(PARAMS), PARAMS, fetch_status=FetchStatus.COUNT_UNAVAILABLE
    )
    assert result.status is QualityStatus.INCOMPLETE


def test_non_object_payloads_are_incomplete() -> None:
    assert assess(None, [], PARAMS).status is QualityStatus.INCOMPLETE


@pytest.mark.parametrize(
    ("cera", "summary_ok", "count_ok", "zero", "expected"),
    [
        (False, True, True, False, FetchStatus.OK),
        (False, False, True, False, FetchStatus.SUMMARY_UNAVAILABLE),
        (False, True, False, False, FetchStatus.COUNT_UNAVAILABLE),
        (False, True, False, True, FetchStatus.ZERO_SUMMARY_WITHOUT_COUNT),
        (True, True, False, True, FetchStatus.CERA_UNAVAILABLE),
        (True, True, True, False, FetchStatus.OK),
    ],
)
def test_classify_fetch(
    cera: bool, summary_ok: bool, count_ok: bool, zero: bool, expected: FetchStatus
) -> None:
    data = {"votostotales": 0 if zero else 6, "votoscandidatura": 0 if zero else 4}
    status = classify_fetch(cera=cera, summary_ok=summary_ok, count_ok=count_ok, summary=data)
    assert status is expected

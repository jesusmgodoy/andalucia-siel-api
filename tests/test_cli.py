from __future__ import annotations

from pathlib import Path
from typing import Any

import pytest

from andalucia_siel import cli
from andalucia_siel.http import SielClient
from andalucia_siel.replay import ReplayTransport
from tests.conftest import BASE_URL, ELECTION


@pytest.fixture
def offline(monkeypatch: pytest.MonkeyPatch, fake_siel: ReplayTransport) -> ReplayTransport:
    def make_client(**options: Any) -> SielClient:
        return SielClient(
            base_url=BASE_URL,
            transport=fake_siel,
            max_rps=10_000,
            backoff=0,
            max_retries=options["max_retries"],
        )

    monkeypatch.setattr(cli, "make_client", make_client)
    return fake_siel


def test_archive_then_export_and_status(
    offline: ReplayTransport, tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    assert cli.main(["archive", "--data", str(tmp_path), "--retries", "0"]) == 0
    out = capsys.readouterr().out
    assert f"5-{ELECTION}: 2 polling stations" in out
    assert (tmp_path / "exports" / f"5-{ELECTION}" / "manifest.json").exists()

    calls = len(offline.calls)
    assert cli.main(["archive", "--data", str(tmp_path), "--no-export"]) == 0
    assert len(offline.calls) == calls + 1  # only the specification is refreshed

    assert cli.main(["status", "--data", str(tmp_path)]) == 0
    assert "finished phases: core, elected" in capsys.readouterr().out
    assert cli.main(["export", "--data", str(tmp_path), "--output", str(tmp_path / "x")]) == 0
    assert (tmp_path / "x" / f"5-{ELECTION}" / "results_wide.csv.gz").exists()
    raw = ["export", "--data", str(tmp_path), "--output", str(tmp_path / "y"), "--no-corrections"]
    assert cli.main(raw) == 0
    assert '"applied": false' in (tmp_path / "y" / f"5-{ELECTION}" / "manifest.json").read_text()


def test_party_distributions_are_optional(offline: ReplayTransport, tmp_path: Path) -> None:
    assert cli.main(["archive", "--data", str(tmp_path), "--no-export"]) == 0
    assert not any("/v1/escrutinio/partido/" in url for url in offline.calls)
    command = ["archive", "--data", str(tmp_path), "--no-export", "--party-distributions"]
    assert cli.main(command) == 0
    assert any("/v1/escrutinio/partido/" in url for url in offline.calls)


def test_province_archive_reports_partial_coverage(
    offline: ReplayTransport, tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    assert cli.main(["archive", "--data", str(tmp_path), "--province", "4"]) == 0
    assert "coverage partial archive (1 of 8 provinces)" in capsys.readouterr().out
    assert cli.main(["status", "--data", str(tmp_path)]) == 0
    assert "finished phases: core:4" in capsys.readouterr().out


def test_unknown_election_is_a_clean_error(
    offline: ReplayTransport, tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    assert cli.main(["archive", "--data", str(tmp_path), "--election", "199001"]) == 1
    assert "elections not offered by the API: [199001]" in capsys.readouterr().err


def test_invalid_province_is_rejected(
    offline: ReplayTransport, tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    assert cli.main(["archive", "--data", str(tmp_path), "--province", "28"]) == 1
    assert "--province must be one of" in capsys.readouterr().err


def test_export_without_archive_is_a_clean_error(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    assert cli.main(["export", "--data", str(tmp_path)]) == 1
    assert "run `siel archive` first" in capsys.readouterr().err


def test_elections_are_listed(offline: ReplayTransport, capsys: pytest.CaptureFixture[str]) -> None:
    assert cli.main(["elections"]) == 0
    assert capsys.readouterr().out == f"5\t{ELECTION}\t17/05/2026\n"


def test_no_command_prints_help(capsys: pytest.CaptureFixture[str]) -> None:
    assert cli.main([]) == 2
    assert "archive" in capsys.readouterr().out


def test_non_positive_workers_are_rejected() -> None:
    with pytest.raises(SystemExit):
        cli.main(["archive", "--workers", "0"])

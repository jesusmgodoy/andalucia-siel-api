from __future__ import annotations

import hashlib
import json
import zipfile
from datetime import date
from pathlib import Path

import pytest

from andalucia_siel import cli
from andalucia_siel.package import _spanish_label, election_label, file_name
from andalucia_siel.replay import ReplayTransport
from tests.conftest import ELECTION
from tests.test_cli import offline  # noqa: F401  (fixture)

EDITION = "2026-12-20"


@pytest.fixture
def archived(offline: ReplayTransport, tmp_path: Path) -> Path:  # noqa: F811
    data = tmp_path / "data"
    assert cli.main(["archive", "--data", str(data), "--no-export"]) == 0
    return data


def package(data: Path, output: Path, *extra: str) -> int:
    return cli.main(
        ["package", "--data", str(data), "--output", str(output), "--edition", EDITION, *extra]
    )


def test_release_holds_zips_catalog_checksums_and_guide(
    archived: Path, tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    release = tmp_path / "release"
    assert package(archived, release, "--site", str(tmp_path / "site")) == 0
    assert f"Release data-{EDITION} written" in capsys.readouterr().out

    single = f"andalusia-parliament-{ELECTION}.zip"
    full = "andalusia-parliament-2026.zip"
    light = f"andalusia-parliament-{ELECTION}-mcp.zip"
    names = {p.name for p in release.iterdir()}
    documents = {"catalog.json", "SHA256SUMS.txt", "README.md", "REUSE.md"}
    assert names == {single, full, light} | documents

    with zipfile.ZipFile(release / single) as archive:
        members = set(archive.namelist())
        assert {"README.md", "REUSE.md"} <= members
        assert f"elections/5-{ELECTION}/results_wide.csv.gz" in members
        manifest = json.loads(archive.read(f"elections/5-{ELECTION}/manifest.json"))
    assert manifest["generated_at"] == f"{EDITION}T00:00:00+00:00"

    catalog = json.loads((release / "catalog.json").read_text())
    item = catalog["elections"][0]
    assert catalog["version"] == f"data-{EDITION}"
    assert item["label"] == "17 May 2026"
    assert item["stations"] == 2
    assert item["url"].endswith(f"/releases/download/data-{EDITION}/{single}")
    digest = hashlib.sha256((release / single).read_bytes()).hexdigest()
    assert item["sha256"] == digest
    assert f"{digest}  {single}" in (release / "SHA256SUMS.txt").read_text()

    guide = (release / "README.md").read_text()
    assert "{{" not in guide
    assert "1 election, 2 polling stations" in guide
    assert (
        "Información obtenida del Portal de la Junta de Andalucía"
        in (release / "REUSE.md").read_text()
    )
    page = (tmp_path / "site" / "index.html").read_text()
    assert "{{" not in page
    assert single in page
    assert '<html lang="en">' in page
    assert "1 election to the Parliament of Andalusia and 2 polling stations" in page
    assert "Flagged stations: 0 of 2 (0.00%)" in page
    spanish = (tmp_path / "site" / "es" / "index.html").read_text()
    assert "{{" not in spanish
    assert single in spanish
    assert '<html lang="es">' in spanish
    assert "1 elección al Parlamento de Andalucía y 2 mesas" in spanish
    assert "17 de mayo de 2026" in spanish
    assert "Mesas con avisos: 0 de 2 (0,00\N{NO-BREAK SPACE}%)" in spanish
    assert 'href="es/"' in page
    assert 'href="../"' in spanish
    for text in (page, spanish):
        assert 'install_github("jesusmgodoy/eleccionesandalucia")' in text
        assert "siel mcp</code>" in text
        assert text.count("<script") == text.count('<script type="application/ld+json">') == 1
        assert len(text.encode()) < 14_000  # fits in the first round trip, even uncompressed
        block = text.split('<script type="application/ld+json">')[1].split("</script>")[0]
        assert json.loads(block)["distribution"]["contentUrl"].endswith(full)
    assert (tmp_path / "site" / "catalog.json").exists()
    assert "/es/</loc>" in (tmp_path / "site" / "sitemap.xml").read_text()


def test_light_package_holds_what_the_mcp_server_reads(archived: Path, tmp_path: Path) -> None:
    release = tmp_path / "release"
    assert package(archived, release) == 0
    item = json.loads((release / "catalog.json").read_text())["elections"][0]
    light = release / item["light"]["filename"]
    assert light.name == f"andalusia-parliament-{ELECTION}-mcp.zip"
    assert item["light"]["url"].endswith(f"/releases/download/data-{EDITION}/{light.name}")
    assert item["light"]["bytes"] == light.stat().st_size < item["bytes"]
    assert item["light"]["sha256"] == hashlib.sha256(light.read_bytes()).hexdigest()
    assert f"{item['light']['sha256']}  {light.name}" in (release / "SHA256SUMS.txt").read_text()
    folder = f"elections/5-{ELECTION}/"
    with zipfile.ZipFile(light) as small, zipfile.ZipFile(release / item["filename"]) as full:
        assert set(small.namelist()) == {
            "REUSE.md",
            folder + "results_wide.csv.gz",
            folder + "seats.json",
        }
        table = folder + "results_wide.csv.gz"
        assert small.read(table) == full.read(table)
        assert folder + "seats.json" not in full.namelist()


def test_citation_names_the_published_edition() -> None:
    root = Path(__file__).parents[1]
    edition = json.loads((root / "docs" / "catalog.json").read_text())["edition"]
    citation = (root / "CITATION.cff").read_text()
    assert f'version: "{edition}"' in citation
    assert f"releases/tag/data-{edition}" in citation


def test_release_is_reproducible(archived: Path, tmp_path: Path) -> None:
    assert package(archived, tmp_path / "a") == 0
    assert package(archived, tmp_path / "b") == 0
    for path in (tmp_path / "a").iterdir():
        assert path.read_bytes() == (tmp_path / "b" / path.name).read_bytes(), path.name


def test_release_refuses_a_folder_with_files(
    archived: Path, tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    (tmp_path / "busy").mkdir()
    (tmp_path / "busy" / "old.zip").write_bytes(b"x")
    assert package(archived, tmp_path / "busy") == 1
    assert "is not empty" in capsys.readouterr().err


def test_labels_and_names() -> None:
    days = {"election_days": {"5": {"198205": "1982-05-23"}}}
    assert election_label(5, 198205, days) == "23 May 1982"
    assert election_label(5, 202605, {}) == "May 2026"
    assert _spanish_label("23 May 1982") == "23 de mayo de 1982"
    assert _spanish_label("May 2026") == "mayo de 2026"
    assert file_name(5, 198205) == "andalusia-parliament-198205.zip"
    assert file_name(5, span="1982-2026") == "andalusia-parliament-1982-2026.zip"
    assert date.fromisoformat(EDITION)

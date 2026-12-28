from __future__ import annotations

import asyncio
import sys
from pathlib import Path
from typing import Any

import pytest
from mcp import Client, StdioServerParameters

from andalucia_siel import cli
from andalucia_siel.dataset import Dataset
from andalucia_siel.mcp_server import build_server
from tests.test_dataset import NEW, OLD, data, release  # noqa: F401  (fixtures)

EXAMPLES: dict[str, dict[str, Any]] = {
    "list_elections": {},
    "find_municipality": {"query": "ejido", "election": NEW},
    "get_results": {"election": NEW, "municipality": "almería"},
    "compare_elections": {"elections": [OLD, NEW], "party": "PP"},
    "rank_areas": {"election": NEW, "level": "section", "metric": "turnout"},
    "query_sql": {"sql": "SELECT count(*) FROM stations", "elections": [NEW]},
}


def test_every_tool_is_read_only_documented_and_cites_the_source(
    data: Dataset,  # noqa: F811
) -> None:
    async def session() -> None:
        async with Client(build_server(data)) as client:
            tools = {tool.name: tool for tool in (await client.list_tools()).tools}
            assert set(tools) == set(EXAMPLES)
            for name, arguments in EXAMPLES.items():
                assert tools[name].description
                annotations = tools[name].annotations
                assert annotations is not None
                assert annotations.read_only_hint
                result = await client.call_tool(name, arguments)
                assert not result.is_error, result.content
                assert "Junta de Andalucía" in result.structured_content["source"]

    asyncio.run(session())


def test_the_model_reads_the_errors_it_can_fix(data: Dataset) -> None:  # noqa: F811
    async def session() -> None:
        async with Client(build_server(data)) as client:
            result = await client.call_tool("get_results", {"election": 202405})
            assert result.is_error
            assert "201503, 202605" in result.content[0].text

    asyncio.run(session())


def test_the_command_serves_over_stdio(release: Path, tmp_path: Path) -> None:  # noqa: F811
    async def session() -> None:
        options = ["--release", str(release), "--cache", str(tmp_path / "cache")]
        server = StdioServerParameters(
            command=sys.executable, args=["-m", "andalucia_siel", "mcp", *options]
        )
        async with Client(server) as client:
            result = await client.call_tool("get_results", {"election": NEW})
            assert result.structured_content["stations"] == 5

    asyncio.run(session())


def test_without_the_extra_the_command_says_what_to_install(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    monkeypatch.delitem(sys.modules, "andalucia_siel.mcp_server")
    monkeypatch.setitem(sys.modules, "mcp.server", None)
    assert cli.main(["mcp"]) == 1
    assert "andalucia-siel[mcp]" in capsys.readouterr().err

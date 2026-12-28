"""MCP server: lets an AI assistant query the published results (``siel mcp``).

Needs the ``mcp`` extra. Every tool is read-only and answers from a data release
through :mod:`andalucia_siel.dataset`; the SIEL API is never called.
"""

from __future__ import annotations

import functools
from collections.abc import Callable
from typing import Annotated, Any, Literal, ParamSpec

from mcp.server import MCPServer
from mcp.server.mcpserver.exceptions import ToolError
from mcp.types import ToolAnnotations
from pydantic import Field

from andalucia_siel import __version__
from andalucia_siel.dataset import MAX_SQL_ROWS, Dataset, DatasetError

P = ParamSpec("P")

INSTRUCTIONS = """\
Results of every election to the Parliament of Andalusia (Spain) since 1982, down to the
polling station, from the official SIEL API of the Junta de Andalucía. This is an
independent project, not an official service.

- Elections are named YYYYMM (202605 = May 2026). Call list_elections if unsure.
- Provinces and municipalities can be given by name, with or without accents.
- The first query on an election downloads about 10 MB; ask only for the elections you need.
- An unknown figure is never zero. Pass on the `notes` and `quality` that affect an answer.
- Party lists change name between elections (IU-CA, IULV-CA, PorA...). Do not add up or equate
  lists of different elections without saying so.
- Census sections and polling stations are redrawn between elections: the same code may not
  cover the same streets. Municipalities are comparable.
- Seats are published by the source only from 1982 to 2015. Do not present an estimate of the
  later ones as data.
- Cite the `source` field when you give figures; the licence of the data requires it.
"""

SQL_DESCRIPTION = f"""\
Run one read-only SQLite SELECT over the chosen elections, for questions the other tools do
not cover. At most {MAX_SQL_ROWS} rows are returned, so aggregate in SQL.

Tables:
- stations(station_id, election, record_type, province_code, province, municipality_code,
  municipality, district, section, station, electorate, voters, abstentions, null_votes,
  valid_votes, blank_votes, party_list_votes, quality_status, quality_issues, correction,
  official_check). record_type is 'station', or 'cera' for the votes from abroad (one row per
  province, without municipality). section is text such as '0004'.
- parties(party_id, election, acronym, name): ids are different in each election.
- votes(station_id, party_id, election, votes). Zeros are not stored: use LEFT JOIN and
  coalesce when they matter. votes IS NULL means unknown.
- seats(election, province_code, party_id, seats): only 1982-2015.
- elections(election, label)

Percentages of a party are over valid_votes; turnout is voters / electorate. Municipality
codes are unique only within a province."""

Election = Annotated[int, Field(description="Election as YYYYMM, e.g. 202605")]
Province = Annotated[
    str | None, Field(description="Province name or INE code; omit for all Andalusia")
]
Municipality = Annotated[
    str | None, Field(description="Municipality name, or its INE code together with the province")
]
District = Annotated[int | None, Field(description="Census district number")]
Section = Annotated[str | None, Field(description="Census section, e.g. 0004")]


def _reported(tool: Callable[P, dict[str, Any]]) -> Callable[P, dict[str, Any]]:
    """Show the model the errors it can correct."""

    @functools.wraps(tool)
    def wrapper(*args: P.args, **kwargs: P.kwargs) -> dict[str, Any]:
        try:
            return tool(*args, **kwargs)
        except DatasetError as exc:
            raise ToolError(str(exc)) from exc

    return wrapper


def build_server(dataset: Dataset) -> MCPServer[Any]:
    server: MCPServer[Any] = MCPServer(
        "andalucia-siel",
        title="Andalusian Parliament election results",
        instructions=INSTRUCTIONS,
        version=__version__,
        website_url="https://github.com/jesusmgodoy/andalucia-siel-api",
    )
    read_only = ToolAnnotations(read_only_hint=True, open_world_hint=False)

    @server.tool(title="List elections", annotations=read_only)
    @_reported
    def list_elections() -> dict[str, Any]:
        """List the elections with their date, polling stations and data quality."""
        return {"elections": dataset.elections(), "source": dataset.source}

    @server.tool(title="Find municipality", annotations=read_only)
    @_reported
    def find_municipality(
        query: Annotated[str, Field(description="Name or part of it", min_length=1)],
        election: Election = 202605,
        province: Province = None,
    ) -> dict[str, Any]:
        """Find municipalities by name, with their codes, polling stations and electorate."""
        found = dataset.find_municipalities(query, election, province)
        return {
            "election": election,
            "matches": len(found),
            "municipalities": found[:50],
            "source": dataset.source,
        }

    @server.tool(title="Get results", annotations=read_only)
    @_reported
    def get_results(
        election: Election,
        province: Province = None,
        municipality: Municipality = None,
        district: District = None,
        section: Section = None,
        station: Annotated[str | None, Field(description="Polling station letter")] = None,
        include_votes_from_abroad: Annotated[
            bool, Field(description="Add the CERA vote; only for Andalusia or a province")
        ] = True,
    ) -> dict[str, Any]:
        """Get turnout, votes per party list, seats (where published) and data quality of
        Andalusia, a province, a municipality, a district, a section or a polling station.
        Lists without votes in the area are left out."""
        area = dataset.area([election], province, municipality, district, section, station)
        found = dataset.results(election, area, include_cera=include_votes_from_abroad)
        return found | {"source": dataset.source}

    @server.tool(title="Compare elections", annotations=read_only)
    @_reported
    def compare_elections(
        elections: Annotated[
            list[int], Field(description="Elections as YYYYMM, two or more", min_length=2)
        ],
        province: Province = None,
        municipality: Municipality = None,
        party: Annotated[
            str | None,
            Field(description="Only lists matching this acronym or name; omit for the top ones"),
        ] = None,
        top: Annotated[int, Field(description="Lists per election", ge=1, le=40)] = 6,
    ) -> dict[str, Any]:
        """Follow turnout and party results of one area through several elections. Votes from
        abroad are included for Andalusia and provinces."""
        area = dataset.area(elections, province, municipality)
        return {
            "results": dataset.compare(elections, area, party=party, top=top),
            "source": dataset.source,
        }

    @server.tool(title="Rank areas", annotations=read_only)
    @_reported
    def rank_areas(
        election: Election,
        level: Literal["province", "municipality", "district", "section", "station"],
        party: Annotated[
            str | None, Field(description="Rank by the share of this list, e.g. PSOE-A")
        ] = None,
        metric: Annotated[
            Literal["turnout", "abstention", "blank", "null"] | None,
            Field(description="Rank by this instead of a party"),
        ] = None,
        province: Province = None,
        municipality: Municipality = None,
        lowest_first: bool = False,
        min_electorate: Annotated[
            int, Field(description="Skip areas with fewer electors", ge=0)
        ] = 0,
        limit: Annotated[int, Field(ge=1, le=100)] = 20,
    ) -> dict[str, Any]:
        """Rank provinces, municipalities, districts, sections or stations by the share of a
        party list or by turnout, abstention, blank or null votes, optionally within a province
        or municipality. Give either party or metric."""
        found = dataset.rank(
            election,
            level,
            party=party,
            metric=metric,
            area=dataset.area([election], province, municipality),
            ascending=lowest_first,
            min_electorate=min_electorate,
            limit=limit,
        )
        return found | {"source": dataset.source}

    @server.tool(title="Query with SQL", description=SQL_DESCRIPTION, annotations=read_only)
    @_reported
    def query_sql(
        sql: Annotated[str, Field(description="One SELECT statement")],
        elections: Annotated[
            list[int], Field(description="Elections to query, as YYYYMM", min_length=1)
        ],
        limit: Annotated[int, Field(ge=1, le=MAX_SQL_ROWS)] = 100,
    ) -> dict[str, Any]:
        return dataset.query(sql, elections, limit) | {"source": dataset.source}

    return server

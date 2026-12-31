# MCP server

`siel mcp` lets an AI assistant answer questions about the results: *"How has turnout
in El Ejido changed since 1986?"*, *"In which sections of Granada was the PP
strongest in 2026?"*. It is a local, read-only
[MCP](https://modelcontextprotocol.io) server over the
[published data release](https://github.com/jesusmgodoy/andalucia-siel-api/releases/latest).
It never calls the SIEL API.

## Install

It needs [uv](https://docs.astral.sh/uv/). In **Claude Code**:

```sh
claude mcp add andalucia-siel -- uvx --from "andalucia-siel[mcp] @ git+https://github.com/jesusmgodoy/andalucia-siel-api.git" siel mcp
```

In **Claude Desktop**, add this to `claude_desktop_config.json` and restart the
app. If it does not find `uvx`, write its full path (`which uvx`). Other MCP
clients take the same command.

```json
{
  "mcpServers": {
    "andalucia-siel": {
      "command": "uvx",
      "args": [
        "--from",
        "andalucia-siel[mcp] @ git+https://github.com/jesusmgodoy/andalucia-siel-api.git",
        "siel",
        "mcp"
      ]
    }
  }
}
```

From a checkout: `python3 -m pip install -e ".[mcp]"`, then use the full path of
`siel` as the command and `mcp` as its argument.

## Tools

| Tool | What it answers |
|---|---|
| `list_elections` | Which elections there are, with their coverage and quality |
| `find_municipality` | Codes, polling stations and electorate of a municipality |
| `get_results` | Results of Andalusia, a province, municipality, district, section or station |
| `compare_elections` | One area through several elections |
| `rank_areas` | Areas ordered by the share of a party list, turnout, abstention, blank or null votes |
| `query_sql` | Anything else, with one read-only SQL `SELECT` |

Every answer carries the attribution that the source requires.

## Data

- **Downloads.** The first question about an election downloads its light package,
  `andalusia-parliament-YYYYMM-mcp.zip` (under 0.5 MB): the wide table and the seats.
  Editions up to `data-2026-12-28` have none, so the full ZIP (7–12 MB) is used. The
  server checks the SHA-256 against the catalog and keeps an index of 2–3 MB. After
  that it works offline, apart from a check for a newer release at each start.
- **Everything at once.** `siel mcp --preload` loads the 13 elections (about 5 MB of
  downloads, or 120 MB without light packages) and exits. Do it first if you will
  compare many elections.
- **Cache.** `~/.cache/andalucia-siel`, or `%LOCALAPPDATA%\andalucia-siel` on
  Windows. Change it with `--cache` or `SIEL_CACHE`. It can be deleted at any time.
- **Your own release.** `siel mcp --release <folder>` reads a folder built by
  `siel package`.

## Reading the answers

- Areas are sums of polling stations, with the
  [verified corrections](corrections.md) applied. Andalusia and provinces include
  the votes from abroad (CERA) unless asked otherwise.
- `quality` and `notes` say how many records are flagged, corrected or unknown.
  An unknown figure is never counted as zero.
- From 1994 on, party votes by province equal the source's own province counts. In
  1982, 1986 and 1990 the source's province totals come from
  [another count](corrections.md#source-note-on-1982) and differ.
- **Seats** are given only for 1982–2015: the source does not publish them for 2018,
  2022 and 2026.
- The editions up to `data-2026-12-21` have
  [28 municipalities without a name](data-quality.md#municipality-names) in the CSV files.
  The server names them from the source's own results, so they can be found.
- Party lists change name between elections, and census sections are redrawn. Compare
  them with care.

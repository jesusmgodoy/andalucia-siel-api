# Andalusian Parliament election results

[![CI](https://github.com/jesusmgodoy/andalucia-siel-api/actions/workflows/ci.yml/badge.svg)](https://github.com/jesusmgodoy/andalucia-siel-api/actions/workflows/ci.yml)
[![License: MIT](https://img.shields.io/github/license/jesusmgodoy/andalucia-siel-api)](LICENSE)
[![Python 3.11+](https://img.shields.io/badge/python-3.11%2B-3776AB?logo=python&logoColor=white)](https://www.python.org/)
[![Data release](https://img.shields.io/github/v/release/jesusmgodoy/andalucia-siel-api?label=data%20release)](https://github.com/jesusmgodoy/andalucia-siel-api/releases/latest)

Polling-station results for every election to the Parliament of Andalusia since
1982, collected from the official SIEL API of the Junta de Andalucía and
published as documented, verifiable open data.

- **13 elections, 1982–2026**: 114,943 polling stations, plus votes cast from
  abroad (CERA) by province.
- **Straight from the source**: every API response ships unchanged with the CSV
  files, with its request URL and SHA-256 hash.
- **Honest about quality**: every record carries a quality status. 2,834
  stations carry a verified correction of a known source error, each one
  checked against the source's own totals; 37 more are settled against the
  official results published in BOJA. In the other 194 (0.17%) the Junta's own
  figures are contradictory, impossible or missing: they are published as the
  source gives them and flagged, never filled in.
- **Reproducible**: one command rebuilds a release byte for byte from the
  archive.

## Download the data

No installation needed. Pick an election on the
**[download page](https://jesusmgodoy.github.io/andalucia-siel-api/)** (also
[in Spanish](https://jesusmgodoy.github.io/andalucia-siel-api/es/)), or get the
files from the
[latest data release](https://github.com/jesusmgodoy/andalucia-siel-api/releases/latest):
one ZIP per election (7–12 MB), the full series (about 120 MB) and
`SHA256SUMS.txt`.

Each ZIP holds a wide CSV (one row per polling station, one column per party
list), a long-format table, the original API responses and a data guide.
Empty cells mean *unknown*, not zero: check `quality_status` before you
analyse the data.

### From R

The [eleccionesandalucia](https://github.com/jesusmgodoy/eleccionesandalucia)
package includes the same data and returns the votes, seats and turnout for the whole
region, or by province, municipality, census section or polling station:

```r
remotes::install_github("jesusmgodoy/eleccionesandalucia")
eleccionesandalucia::andalusia_results(2026, "municipality")
```

## Quick start

To build the data yourself (Python 3.11 or later):

```sh
python3 -m pip install git+https://github.com/jesusmgodoy/andalucia-siel-api.git

siel elections                              # list the elections the API offers
siel archive --election 202605              # download May 2026 into ./data, then export it
siel export --election 202605               # rebuild the files offline from the archive
siel package --output release --site docs   # build a full data release
```

`siel archive` is resumable: run it again after an interruption and it carries
on where it stopped. Requests are rate-limited (6 per second by default).

## Ask an AI assistant

`siel mcp` is an [MCP](https://modelcontextprotocol.io) server that lets Claude and
other assistants query the published results, down to the polling station:

```sh
claude mcp add andalucia-siel -- uvx --from "andalucia-siel[mcp] @ git+https://github.com/jesusmgodoy/andalucia-siel-api.git" siel mcp
```

See the [MCP server guide](docs/mcp.md) for Claude Desktop, the tools and how to read
the answers.

## How it works

1. **Archive**: walks the territorial tree, from province to municipality,
   district, census section and polling station, and stores every response in a
   SQLite archive, unchanged.
2. **Check**: validates identity, missing values and arithmetic (for example,
   *electorate = voters + abstentions*) and checks coverage against the number
   of stations the source declares.
3. **Correct**: fixes a known source error only when the corrected figures then
   add up exactly to the source's own totals for the area; every change is
   marked and explained in the data.
4. **Export and package**: writes the CSV files and a manifest, and builds
   release ZIPs with a catalog, checksums and the download page.

## Documentation

| Guide | Contents |
|---|---|
| [Usage](docs/usage.md) | Commands, options, resuming, running on a server |
| [Output files and data quality](docs/data-quality.md) | File layout, columns, coverage and quality checks |
| [MCP server](docs/mcp.md) | Connecting an AI assistant, tools and limits |
| [Corrections](docs/corrections.md) | Source errors found, the rules that fix them and what remains |
| [Publishing a release](docs/releasing.md) | Building and publishing a data edition |
| [Migrating from v1](docs/migration.md) | v1 → v2 names for commands, files and columns |

## Development

```sh
python3 -m pip install -e ".[dev]"
ruff check . && mypy && pytest
```

The tests run offline against recorded and synthetic API responses. GitHub
Actions runs them on Python 3.11 and 3.13.

## Source and attribution

The results come from the [SIEL API](https://ws040.juntadeandalucia.es/siel-api/swagger-ui.html)
behind [resultadoseleccionesandalucia.es](https://resultadoseleccionesandalucia.es/).
This is an independent project, not affiliated with or endorsed by the Junta de
Andalucía. If you redistribute the data, keep the attribution that the
[source's legal notice](https://resultadoseleccionesandalucia.es/aviso-legal.html)
requires: *"Información obtenida del Portal de la Junta de Andalucía"*
(Information obtained from the Portal of the Junta de Andalucía).

## License

The code is released under the [MIT License](LICENSE). The data is subject to
the source's reuse conditions, summarised in `REUSE.md` inside every release.

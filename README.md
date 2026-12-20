# Andalusian Parliament election results

[![Tests](https://github.com/jesusmgodoy/andalucia-siel-api/actions/workflows/tests.yml/badge.svg)](https://github.com/jesusmgodoy/andalucia-siel-api/actions/workflows/tests.yml)
[![License: MIT](https://img.shields.io/github/license/jesusmgodoy/andalucia-siel-api)](LICENSE)
[![Python 3.11+](https://img.shields.io/badge/python-3.11%2B-3776AB?logo=python&logoColor=white)](https://www.python.org/)
[![Data release](https://img.shields.io/github/v/release/jesusmgodoy/andalucia-siel-api?label=data%20release)](https://github.com/jesusmgodoy/andalucia-siel-api/releases/latest)

Polling-station results for every election to the Parliament of Andalusia since
1982, collected from the official SIEL API of the Junta de Andalucía and
published as documented, verifiable open data.

- **13 elections, 1982–2026**: 114,944 polling-station records, plus votes cast
  from abroad (CERA) by province.
- **Straight from the source**: the original API responses ship with the CSV
  files, together with their request URLs and SHA-256 hashes.
- **Honest about quality**: every record carries a quality flag. Inconsistencies
  in the source are reported, never silently corrected or filled with zeros.
- **Reproducible**: the tools that built the published data can rebuild or
  extend it.

## Download the data

No installation needed. Pick an election on the
**[download page](https://jesusmgodoy.github.io/andalucia-siel-api/)**, or get
the files from the
[latest data release](https://github.com/jesusmgodoy/andalucia-siel-api/releases/latest).

| Package | Size |
|---|---|
| One election | 11–19 MB ZIP |
| Full series, 1982–2026 | 192 MB ZIP |
| Checksums | `SHA256SUMS.txt` |

Each ZIP holds a wide CSV (one row per polling station, one column per party
list), long-format tables, the original API responses and the quality notes.
Empty cells mean *unknown*, not zero: check the `estado_calidad` (quality status)
column before you analyse the data.

## Quick start

To run the downloader yourself:

```sh
git clone https://github.com/jesusmgodoy/andalucia-siel-api.git
cd andalucia-siel-api
python3 -m pip install -r requirements.txt

# List the available elections
python3 scripts/download_mesas.py --list-convocatorias

# Download the May 2026 election into ./datasets
python3 scripts/download_mesas.py --convocatoria 202605 --output ./datasets
```

Add `--check` for a quick availability test that samples one polling station
per province, and `--resume` to continue an interrupted download.

## How it works

1. **Discover**: lists the elections and walks the territorial catalog, from
   province to municipality, district, census section and polling station.
2. **Fetch**: requests each station's turnout summary and per-party count, with
   rate limiting, retries and TLS verification.
3. **Keep**: stores every response unchanged, so any export can be rebuilt
   offline.
4. **Check and export**: validates identity, missing values and arithmetic (for
   example, *electorate = voters + abstentions*), then writes the CSV files and
   a manifest with coverage and quality counts.

## Documentation

| Guide | Contents |
|---|---|
| [Usage](docs/usage.md) | Commands and options, resuming, offline rebuilds, glossary of SIEL terms |
| [Output files and data quality](docs/data-quality.md) | File layout, coverage flags, quality checks, known source issues |
| [Exhaustive archive](docs/archivo-exhaustivo.md) | SQLite archiver for every GET endpoint, referendums included *(in Spanish)* |
| [Publishing a data edition](docs/publicar-datasets.md) | Building release packages and the download page *(in Spanish)* |

## Development

```sh
python3 -m unittest discover -s tests -v
```

The tests run offline, using recorded and synthetic API responses. GitHub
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

The code is released under the [MIT License](LICENSE). The data is subject to the
source's reuse terms; see [the reuse notes](docs/REUTILIZACION.md) (in Spanish).

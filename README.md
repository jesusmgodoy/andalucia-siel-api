# Andalusian Parliament election results — SIEL API

Reproducible downloader for the results of the **elections to the Parliament of
Andalusia** published at [resultadoseleccionesandalucia.es](https://resultadoseleccionesandalucia.es/).
It queries the public SIEL API of the **Junta de Andalucía**, keeps the original
responses and builds CSV exports. It does not scrape the website's HTML tables.

## Download the data already collected

**[Download page: 13 elections, 1982 to 2026](https://jesusmgodoy.github.io/andalucia-siel-api/)**

There is one ZIP per election and one with the whole series in the
[data edition of 21 October 2026](https://github.com/jesusmgodoy/andalucia-siel-api/releases/tag/datos-2026-10-21-v1).
They contain CSV files, structured responses and quality documentation, so you do
not need to run the downloader. The edition covers only the Parliament of
Andalusia and keeps the source's own issues; it does not certify historical
completeness. See the [guide](docs/LEEME.md), the [quality report](docs/CALIDAD.md)
and the [reuse terms](docs/REUTILIZACION.md) (these documents are currently in Spanish).

Large packages are distributed as release assets and are not part of the Git
history. See [how to reproduce and publish another edition](docs/publicar-datasets.md).

- API: <https://ws040.juntadeandalucia.es/siel-api>
- Swagger UI: <https://ws040.juntadeandalucia.es/siel-api/swagger-ui.html>
- OpenAPI specification: <https://ws040.juntadeandalucia.es/siel-api/api-docs>

## Glossary

Command-line options, output files and CSV columns keep the SIEL vocabulary:

| SIEL term | Meaning |
|---|---|
| `convocatoria` | Election (identified by `fconvocatoria`, e.g. `202605` = May 2026) |
| `tconvocatoria` | Election type (`5` = Parliament of Andalusia, `1` = referendum) |
| `mesa` | Polling station |
| `seccion`, `distrito`, `municipio`, `provincia` | Census section, district, municipality, province |
| `resumen` | Turnout summary (electorate, voters, blank and null votes…) |
| `escrutinio` | Vote count per party list (`candidatura`) |
| `CERA` / `rausentes` | Votes cast by Spanish residents abroad |
| `completo` / `parcial` | Complete / partial catalog coverage |
| `incidencias`, `calidad` | Issues, quality |

## Installation

Python **3.11 or later**:

```sh
python3 -m pip install -r requirements.txt
```

## Check availability without downloading every polling station

List the available elections:

```sh
python3 scripts/download_mesas.py --list-convocatorias
```

Check every election with a small sample:

```sh
python3 scripts/download_mesas.py --check --all --retries 0 --output ./check
```

Check 2026 only:

```sh
python3 scripts/download_mesas.py --check --convocatoria 202605 --output ./check-2026
```

`--check` queries the summaries and counts for Andalusia and its eight provinces,
the same CERA aggregates and **at most one polling station per province and
election**. It does not enumerate the full catalog: to find each station it
explores at most five municipalities and one district/section branch per
municipality. It is capped at 1,600 logical requests, plus the initial election
discovery; HTTP retries per request are controlled by `--retries`. If the cap is
reached, the report flags the scopes that could not be checked.

The `check_siel.json` report contains the responses, URLs, parameters, issues,
selections without historical districts and province-level reconciliations. A
successful sample **does not prove that every polling station is correct or
available**. The command exits with 1 if it finds issues or cannot complete a
check. The known HTTP 500 for the 1982 CERA data is reported but does not, on its
own, cause a failing exit code. A connection error before the catalog is fetched
may prevent the report from being written.

Party lists are reconciled by their literal labels. If the API uses different
acronyms or names across scopes, the report sets `etiquetas_no_comparables`
(non-comparable labels) and keeps the differences under their source names. Lists
are never merged by guesswork, and those variants are never attributed to lost
votes. `issues_by_type` separates these cases from numeric inconsistencies and
incomplete data.

Elections are discovered automatically; there is no need to add each one to the
code. On 18 October 2026 there were 13 available, from `198205` to `202605`.

## Download results

Smallest test, one polling station, with compressed raw data and files marked as
partial:

```sh
python3 scripts/download_mesas.py --convocatoria 202605 --limit-mesas 1 --compress-raw --output ./test
```

One full election:

```sh
python3 scripts/download_mesas.py --convocatoria 202605 --output ./datasets
```

Every election (large, optional download):

```sh
python3 scripts/download_mesas.py --all --workers 6 --compress-raw --output ./datasets
```

The API does not document a bulk download of all polling stations. A full
download queries each station and can take a long time and a lot of disk space.
Concurrency defaults to six workers; use `--check` to test availability.

Relative `--output` paths are resolved from the repository root. `--compress-raw`
writes new raw files as `.ndjson.gz`. When resuming, the existing format is
detected and kept; two copies of the raw data are never maintained. Readers and
CSV rebuilding accept both formats. Do not convert an existing file in a way that
leaves both a compressed and an uncompressed version in the same folder.

## Exhaustive archive: Parliament of Andalusia and referendums

To archive every data and catalog GET endpoint for both election types, use the
[exhaustive archiver](docs/archivo-exhaustivo.md) (documentation in Spanish):

```sh
python3 scripts/archive_siel.py --output ./data --workers 6 --max-rps 6
```

It discovers the Parliament of Andalusia elections (type 5) and referendums
(type 1); on 18 October 2026 there were 13 and 7 respectively. It first downloads
polling stations, CERA and aggregates for **all** elections, and then the
per-party distributions and transient-error retries. Compressed CSV/NDJSON files
are generated after the first phase of each election, and its manifest is updated
at the end. Other election types available in the API are not included.

Resuming is automatic, backed by SQLite, with no `--resume` flag. It also reuses
the database created by the earlier server runner, keeping its responses and
hashes. Do not mix this folder with the NDJSON files of `download_mesas.py`.

Show the current status without making any request:

```sh
python3 scripts/archive_siel.py --output ./data --status
```

Work is split into small territorial units with a bounded queue of futures, so
the polling stations of a single municipality can be downloaded in parallel.
Connections and queries are reused, and compression happens outside the SQLite
lock. The request rate limit and `Retry-After` avoid speeding up at the cost of
repeating overload errors. Source latency may still limit throughput.

To refresh the derived files of a finished archive without making requests, run
`python3 scripts/archive_siel.py --output ./data --repair`. The repair step
separates queries without a breakdown, keeps the original failures and checks
coverage against official references where they exist. Selective retries are
explicit and bounded; see the archiver documentation.

## Resuming and scope

```sh
python3 scripts/download_mesas.py --all --resume --output ./datasets
```

Records already fetched are not requested again. To also retry failed or
incomplete records:

```sh
python3 scripts/download_mesas.py --all --resume --retry-failed --output ./datasets
```

Retries replace the previous record instead of adding another row with the same
key. Arithmetic discrepancies in complete responses are not retried, because they
are issues in the source data. Unavailable CERA data is not requested again unless
`--retry-failed` or `--overwrite` is given.

The catalog stores election metadata, provinces, limit, enumeration status and a
fingerprint of its keys in `catalog_scope_<election>.json`. If a test limit is
removed or the selection is widened, the catalog is rebuilt. Older catalogs
without this metadata are also refreshed when resuming; this may require
re-enumerating, but valid polling stations are kept.

To narrow the scope, use a different folder: a resume whose raw data contains
records outside the requested selection is rejected. For example, `--province 18`
selects Granada. A corrupt NDJSON line or a duplicate key raises an explicit
error; the program never silently discards that data.

## Output files and coverage

- `raw/mesas_<election>.ndjson[.gz]`: original polling-station responses and context.
- `raw/rausentes_<election>.ndjson[.gz]`: aggregated CERA data for Andalusia and its provinces.
- `processed/mesas_<election>_catalog.csv`: catalog of the selection.
- `processed/mesas_<election>_long.csv`: one row per polling station and available party list.
- `processed/mesas_<election>_wide.csv`: one row per polling station, one column per party list.
- `processed/andalucia_<election>_completo.csv`: every polling station in the
  enumerated catalog, with no filters or limit, plus eight provincial CERA records.
- `processed/andalucia_<election>_parcial.csv`: a limited or provincial selection,
  one without CERA, or one whose full coverage cannot be proven from the metadata.
- `processed/mesas_<election>_incidencias.csv`: download or quality issues for polling stations.
- `processed/calidad_<election>.csv`: quality issues for polling stations and CERA.
- `processed/rausentes_<election>_long.csv` and `_wide.csv`: CERA derivatives.
- `manifest_<election>.json`: scope, coverage, statuses, counts and files.

The combined CSV keeps every polling station in the selection plus one CERA row
per province. It leaves out the Andalusia-wide CERA row to avoid counting votes
from abroad twice; that response is still kept in the raw data. Unknown vote
counts are left empty. Party-list columns are sorted in a stable order.

The `_completo` suffix describes **catalog coverage**; it does not certify that
every source figure is accurate. The manifest distinguishes:

- `coverage_complete`: catalog with no filters or limit, eight provinces and eight
  provincial CERA records; all keys present and unique.
- `data_complete`: complete coverage with no incomplete records.
- `quality_ok`: no incomplete data or inconsistencies were detected.

A CSV with complete coverage can therefore still contain issues and unknown
values. Always read the manifest and the quality report.

## Data quality

Besides `fuente_registro` (record source), `estado_descarga` (download status) and
`error_descarga` (download error), the CSV files include `estado_calidad`
(`ok`, `inconsistente` = inconsistent, or `incompleto` = incomplete) and
`incidencias_calidad` (quality issues). The checks cover territorial and election
identity, missing values, duplicated party lists and these equalities:

```text
electorate = voters + abstentions
voters = valid + null
valid = blank + party-list votes
sum of party-list votes = declared party-list votes
```

Original values are kept even when they do not add up: they are never corrected
or imputed. Party-list names and codes are kept exactly as returned by the API.
An HTTP 200 alone does not prove that a response is correct.

The October 2026 audit found differences in the 1990 aggregates (54 votes), in
three sampled 1996 polling stations (1, 1 and 190 votes) and in the 2018
aggregates (17 voters versus valid + null). This is not an exhaustive list of
issues. The 1982 CERA endpoint returns HTTP 500; its provincial rows are kept with
`cera_no_disponible` (CERA unavailable) and empty vote counts. If a polling-station
summary declares zero votes and the count request fails, the record is marked
`resumen_cero_sin_escrutinio` (zero summary without a count): total abstention is
not certified and no per-party votes are imputed. Older `ok_sin_votos` records
with errors are also exported as incomplete. If per-party votes are missing for a
non-empty polling station, it is marked `escrutinio_no_disponible` (count unavailable).

In 2026 the SIEL total electorate includes CERA. When comparing turnout with other
publications, state which electorate figure is used. The aggregate vote figures
that were checked match BOJA 108/2026 and its correction in BOJA 115/2026; each
polling station has not been certified against an external source.

## Rebuild derived files offline

```sh
python3 scripts/download_mesas.py --convocatoria 202605 --complete-only --output ./datasets
```

This requires raw data and a catalog whose keys are unique and match exactly. It
rejects records from other elections, duplicates, missing records and foreign
keys. Older catalogs without scope metadata only allow an export marked as
partial; use `--resume` to establish their scope. `--complete-only` accepts no new
filters or limits. With `--skip-rausentes`, CERA is excluded even if earlier raw
data exists, and the export is partial.

## TLS and HTTP retries

TLS verification is **enabled by default**. `--verify-tls` is still accepted for
backward compatibility. Only an installation that explicitly needs to disable it
should use `--insecure`.

The client uses exponential backoff for transient errors and honours
`Retry-After` on HTTP 429/503. Permanent HTTP errors such as 404 are not retried.
`--retries` sets the number of retries per request.

## Tests

The tests do not download any election results:

```sh
python3 -m unittest discover -s tests -v
```

GitHub Actions runs the suite on Python 3.11 and 3.13.

## License and attribution

The code is released under the [MIT License](LICENSE).

The election data comes from SIEL, Junta de Andalucía. This is an independent
project, not an official publication, and it is not endorsed by the Junta de
Andalucía. When redistributing the data, keep the attribution required by the
[source's legal notice](https://resultadoseleccionesandalucia.es/aviso-legal.html):
*"Información obtenida del Portal de la Junta de Andalucía"* ("Information
obtained from the Portal of the Junta de Andalucía"). See
[the reuse terms](docs/REUTILIZACION.md) for details.

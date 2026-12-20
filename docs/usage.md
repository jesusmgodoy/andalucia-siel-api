# Usage guide

Detailed usage of the command-line tools. For a quick overview, see the
[README](../README.md).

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

## Checking availability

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

## Downloading results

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

## Rebuilding derived files offline

```sh
python3 scripts/download_mesas.py --convocatoria 202605 --complete-only --output ./datasets
```

This requires raw data and a catalog whose keys are unique and match exactly. It
rejects records from other elections, duplicates, missing records and foreign
keys. Older catalogs without scope metadata only allow an export marked as
partial; use `--resume` to establish their scope. `--complete-only` accepts no new
filters or limits. With `--skip-rausentes`, CERA is excluded even if earlier raw
data exists, and the export is partial.

## Exhaustive archive

To archive every data and catalog GET endpoint for both election types, use the
[exhaustive archiver](archivo-exhaustivo.md) (documentation in Spanish):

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

## TLS and HTTP retries

TLS verification is **enabled by default**. `--verify-tls` is still accepted for
backward compatibility. Only an installation that explicitly needs to disable it
should use `--insecure`.

The client uses exponential backoff for transient errors and honours
`Retry-After` on HTTP 429/503. Permanent HTTP errors such as 404 are not retried.
`--retries` sets the number of retries per request.

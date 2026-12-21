# Migrating from v1

Version 2 is a rewrite with English names for every file, column and status
that the project defines. Names that come from the SIEL API itself (request
parameters such as `fconvocatoria`, and response fields such as `censo` or
`votostotales`) are unchanged inside the raw responses.

The source figures are the same: the v2 code rebuilds the published v1 edition
(`datos-2026-10-21-v1`) offline from its original responses and, with
`--no-corrections`, every polling station, CERA record, figure, party-list vote
and status matches. See
[`scripts/validate_against_v1.py`](../scripts/validate_against_v1.py).

By default v2 also applies [verified corrections](corrections.md) of known
source errors: 2,834 stations in 1990, 1996 and 2018, each one checked against
the source's own section, district or municipal totals.

## Commands

| v1 | v2 |
|---|---|
| `python3 scripts/download_mesas.py --convocatoria 202605` | `siel archive --election 202605` |
| `python3 scripts/download_mesas.py --all` | `siel archive` |
| `python3 scripts/archive_siel.py --output ./data` | `siel archive --type all --data ./data` |
| `--province 18` | `--province 18` |
| `--resume` | not needed: every run resumes |
| `--retry-failed` | `--retry-failed` |
| `--complete-only`, `--repair` | `siel export` |
| `archive_siel.py --status` | `siel status` |
| per-party distributions (always fetched) | `siel archive --party-distributions` (off by default: they repeat the municipal counts) |
| `--list-convocatorias` | `siel elections` |
| `--check` | `siel archive --election 202605 --province 4` for a small live test |
| `scripts/package_datasets.py`, `scripts/build_download_page.py` | `siel package --site docs` |

## Files per election

| v1 | v2 |
|---|---|
| `andalucia_t5_<election>_completo.csv.gz` / `_parcial.csv.gz` | `results_wide.csv.gz` (coverage is in the manifest, not the file name) |
| `mesas_largo.csv.gz`, `cera_largo.csv.gz` | `results_long.csv.gz` |
| `mesas.ndjson.gz`, `cera.ndjson.gz` | `records.ndjson.gz` |
| `respuestas.ndjson.gz` | `responses.ndjson.gz` |
| `incidencias_origen.json` | `source_issues.json` |
| `manifest.json` | `manifest.json` |
| `archivo.sqlite3` | `archive.sqlite3` |

## Release files

| v1 (`datos-2026-10-21-v1`) | v2 |
|---|---|
| `parlamento-andalucia-YYYYMM.zip` | `andalusia-parliament-YYYYMM.zip` |
| `parlamento-andalucia-1982-2026.zip` | `andalusia-parliament-1982-2026.zip` |
| `catalogo.json` | `catalog.json` |
| `LEEME.md`, `CALIDAD.md` | `README.md` (data guide, generated with the release figures) |
| `REUTILIZACION.md` | `REUSE.md` |
| `elecciones/<date>/` inside the ZIPs | `elections/<type>-<YYYYMM>/` |

## Columns

| v1 | v2 |
|---|---|
| `tipo_registro` (`mesa`, `cera`) | `record_type` (`station`, `cera`) |
| `tconvocatoria`, `fconvocatoria` | `election_type`, `election` |
| `provincia_clave`, `provincia_nombre` | `province_code`, `province_name` |
| `municipio_clave`, `municipio_nombre` | `municipality_code`, `municipality_name` |
| `distrito_clave`, `distrito_nombre` | `district_code`, `district_name` |
| `seccion_clave`, `seccion_valor` | `section_code`, `section` |
| `mesa_clave`, `mesa_valor` | `station_code`, `station` |
| `estado_descarga`, `error_descarga` | `fetch_status`, `fetch_error` |
| `estado_calidad`, `incidencias_calidad` | `quality_status`, `quality_issues` |
| (new) | `correction`: explanation of a verified correction, see [corrections](corrections.md) |
| (new) | `official_check`: evidence from the official results, see [corrections](corrections.md#official-results-check) |
| `censo`, `votantes`, `abstenciones` | `electorate`, `voters`, `abstentions` |
| `participacion_pct`, `abstencion_pct` | `turnout_pct`, `abstention_pct` |
| `votos_nulos`, `nulos_pct_votantes` | `null_votes`, `null_pct_of_voters` |
| `votos_validos`, `votos_blanco`, `blanco_pct_validos` | `valid_votes`, `blank_votes`, `blank_pct_of_valid` |
| `votos_candidaturas` | `party_list_votes` |
| `conjunto`, `numvotos`, `porcentajeVotos`, `diputados` (long format) | `party_list`, `votes`, `vote_pct`, `seats` |
| `ambito`, `fuente_registro` | removed (implied by `record_type` and `fetch_status`) |

Party-list columns keep the literal names returned by the API.

## Status values

| v1 | v2 |
|---|---|
| `ok` | `ok` |
| `inconsistente` | `inconsistent` |
| `incompleto` | `incomplete` |
| (new) | `corrected` |
| (new) | `official_confirmed`, `official_zero` |
| `mesa_no_disponible` | `summary_unavailable` |
| `escrutinio_no_disponible` | `count_unavailable` |
| `resumen_cero_sin_escrutinio` | `zero_summary_without_count` |
| `cera_no_disponible` | `cera_unavailable` |

## Source issue categories

| v1 | v2 |
|---|---|
| `error_http_origen` | `source_http_error` |
| `municipio_sin_desglose_en_api` | `municipality_without_breakdown` |
| `resumen_cero_sin_escrutinio` | `zero_summary_without_count` |
| `endpoint_no_disponible` | `endpoint_unavailable` |
| `timeout`, `error_red` | `timeout`, `network_error` |

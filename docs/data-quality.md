# Output files and data quality

What the downloader writes, what its coverage flags mean and which checks it
runs on the source data. See also the [usage guide](usage.md).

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

## Data quality checks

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

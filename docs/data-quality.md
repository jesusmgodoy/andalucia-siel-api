# Output files and data quality

What `siel export` writes, what each column means and which checks every record
goes through. See also the [usage guide](usage.md) and the
[corrections](corrections.md) applied to known source errors.

## Files per election

Each election is written to `<output>/<type>-<YYYYMM>/` (type 5 is the
Parliament of Andalusia, type 1 a referendum). Compressed files are gzip, UTF-8.

| File | Contents |
|---|---|
| `results_wide.csv.gz` | One row per polling station plus one CERA row per province; one column per party list |
| `results_long.csv.gz` | The same records, one row per record and party list |
| `records.ndjson.gz` | Each record with the original summary and count it was built from, statuses and URLs |
| `responses.ndjson.gz` | Every archived response of the election, unchanged, with request URL, time and SHA-256 |
| `source_issues.json` | Failed requests, grouped by likely cause |
| `manifest.json` | Coverage, counts, quality, corrections and the SHA-256 of every file; written last |

The wide CSV leaves out the Andalusia-wide CERA record so that votes cast abroad
are not counted twice; that response is still in `responses.ndjson.gz`.

## Columns

| Column | Meaning |
|---|---|
| `record_type` | `station` (polling station) or `cera` (votes from abroad, one per province) |
| `election_type`, `election` | `5` or `1`; election as `YYYYMM` |
| `province_code`, `province_name`, `municipality_code`, `municipality_name` | INE codes and source names |
| `district_code`, `district_name`, `section_code`, `section`, `station_code`, `station` | Census district, census section and polling-station letter |
| `fetch_status`, `fetch_error` | Whether both responses (summary and count) were obtained, and the error if not |
| `quality_status`, `quality_issues` | Result of the checks below |
| `correction` | What a verified correction changed, and why |
| `official_check` | The evidence from the official results (BOJA) behind an `official_*` status |
| `electorate`, `voters`, `abstentions`, `null_votes`, `valid_votes`, `blank_votes`, `party_list_votes` | Turnout figures from the source summary |
| `turnout_pct`, `abstention_pct`, `null_pct_of_voters`, `blank_pct_of_valid` | Percentages computed from those figures |
| one column per party list (wide) | Votes, under the literal name the API returns |
| `party_list`, `votes`, `vote_pct`, `seats` (long) | Party list, votes, share of valid votes as published, seats where published |

**An empty cell means unknown, never zero.** Party-list columns are sorted in a
stable order.

## Checks

Every record is checked against its request and against itself:

- **Identity**: the summary and the count echo the election and territory that
  were requested.
- **Missing values**: every turnout figure and every party-list vote is present
  and is a non-negative whole number.
- **Arithmetic**:

  ```text
  electorate  = voters + abstentions
  voters      = valid votes + null votes
  valid votes = blank votes + party-list votes
  party-list votes = sum of the votes of every party list
  ```

- **Duplicates**: no party list appears twice.

The result is one `quality_status`:

| Status | Meaning |
|---|---|
| `ok` | Passes every check. This is internal consistency, not a comparison with official records. |
| `corrected` | Had a known source error, fixed by a [verified correction](corrections.md). |
| `official_confirmed` | Fails a check, but the official results of its province equal the source exactly: the anomaly is in the official record. See [official results check](corrections.md#official-results-check). |
| `official_zero` | Zero votes and no count, and the official results hold no votes for it either: zero is the official figure. |
| `inconsistent` | Complete, but at least one equality fails. |
| `incomplete` | A response is missing, or a required value is absent or invalid. |

`quality_issues` lists every failed check, e.g.
`censo=412 != votostotales+abstenciones=410`.

`fetch_status` says why a record is incomplete when a request failed:
`summary_unavailable`, `count_unavailable`, `zero_summary_without_count` (the
summary reports no votes and the count request failed, so total abstention is
not certified and no party votes are imputed) or `cera_unavailable`.

An HTTP 200 alone does not prove a response is right: an answer that does not
match the expected structure is stored as a failure.

## Coverage

The manifest's `coverage` block compares the polling stations found with the
number the source declares for the election and, for 2018 and 2022, with the
official count of physical polling stations by province. `basis` says which:

| `basis` | Meaning |
|---|---|
| `official_physical_tables` | Complete, and matches the official count by province |
| `api_declared_count` | Complete, and matches the number the API declares |
| `partial_archive` | Only some provinces were archived |
| `not_verified` | Coverage could not be proven (e.g. failed branches) |

`data_complete` is true when coverage is complete and no record is incomplete
(an `official_zero` station is not incomplete: its official figure is known).
Complete coverage does not mean every figure is right: always read the quality
columns.

## Municipality names

The source's catalog lists 28 municipalities without a name, most of them created
since the 1980s (El Ejido, Torremolinos...). For those, `municipality_name` is the name
that the source gives in the municipality's own results. Editions up to
`data-2026-12-21` left it empty in 1,913 station rows; the code was always there.

## Source issues

`source_issues.json` groups failed requests by likely cause:
`source_http_error`, `municipality_without_breakdown` (the API has no districts
or sections for that municipality), `zero_summary_without_count`,
`endpoint_unavailable`, `timeout` and `network_error`.

## Known limits

- The 1982 CERA endpoint returns HTTP 500 for every province; those records are
  `incomplete` with `cera_unavailable` and empty figures.
- In 2026 the SIEL total electorate includes CERA. When comparing turnout with
  other publications, state which electorate is used.
- The 194 stations still flagged after corrections, and why they cannot be
  fixed, are listed in [corrections](corrections.md).

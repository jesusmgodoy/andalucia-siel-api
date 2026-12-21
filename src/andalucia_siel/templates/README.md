# Andalusian election results, polling-station level

Data release **{{VERSION}}**, edition {{EDITION}}. Scope: {{SCOPE}}.

{{ELECTIONS_PHRASE}}, {{STATIONS}} polling stations. {{OK}} pass every check
as published, {{CORRECTED}} carry a verified correction of a known source error,
{{OFFICIAL}} are settled against the official results of their province, and
{{FLAGGED}} are flagged as inconsistent or incomplete. Corrections are
{{CORRECTIONS}} in this release.

Built with the open-source tools at {{REPOSITORY}}, from the official SIEL API
behind {{SOURCE}}.

## Files

Each election sits in `elections/<type>-<YYYYMM>/` (type 5 is the Parliament of
Andalusia, type 1 a referendum). The `.gz` files are gzip-compressed UTF-8.

| File | Contents |
|---|---|
| `results_wide.csv.gz` | One row per polling station or CERA record, one column per party list. Start here. |
| `results_long.csv.gz` | The same records with one row per party list (`party_list`, `votes`, `vote_pct`, `seats`). |
| `records.ndjson.gz` | Each record with the API summary and count it was built from, and their URLs. |
| `responses.ndjson.gz` | Every API response, unchanged, with its request URL, time and SHA-256. |
| `source_issues.json` | Requests the source could not answer, classified by cause. |
| `manifest.json` | Coverage check, quality counts, corrections applied and the hash of every file. |

## Records

`record_type` is `station` (a polling station) or `cera` (votes cast from abroad,
one record per province). Territorial codes are INE codes; `section` is the
census section and `station` the polling-station letter.

Turnout columns: `electorate`, `voters`, `abstentions`, `null_votes`,
`valid_votes`, `blank_votes`, `party_list_votes`, plus percentages computed from
them. **An empty cell means unknown, never zero.**

## Quality

Check `quality_status` before analysing the data:

| Status | Meaning |
|---|---|
| `ok` | Passes every check: identity, missing values and arithmetic (e.g. electorate = voters + abstentions, party-list votes = the sum of the lists). Not a comparison with official records. |
| `corrected` | A known source error, fixed only because the station then adds up exactly to the source's own section, district or municipal totals (or, where those are inconsistent, the official IECA municipal results). The `correction` column says what changed and why; the original responses are kept unchanged. |
| `official_confirmed` | Fails a check (more voters than electorate), but the official results of its province, published in BOJA, equal the source's figures exactly, this station included: the figures are the officially proclaimed ones. |
| `official_zero` | Zero votes and no vote count in the source, and the official results of its province hold no votes for it either: zero is the official figure, and its party lists are written as 0. Such a station did not record a vote in the official count (it may not have opened, or its record may have been lost or annulled); leave it out when you study turnout. |
| `inconsistent` | Complete, but the figures do not add up. |
| `incomplete` | A response is missing, or required values are absent or invalid. |

`quality_issues` lists the failed checks; `official_check` gives the evidence
for the two `official_*` statuses, with the BOJA issue it comes from. To analyse
only records without known problems, keep `ok`, `corrected` and
`official_confirmed`, and report what you excluded.

{{QUALITY_TABLE}}

The coverage check in each `manifest.json` compares the stations found with the
number the source declares (and, for 2018 and 2022, with the official count of
physical polling stations). Known source errors and the rules used to correct
them are documented in `docs/corrections.md` of the repository.

## Verify a download

`SHA256SUMS.txt` and `catalog.json` hold the SHA-256 of every file in the
release:

```sh
sha256sum --check --ignore-missing SHA256SUMS.txt
```

## Attribution

See `REUSE.md`. When you redistribute the data, keep the attribution the
source requires: *"{{ATTRIBUTION}}"*.

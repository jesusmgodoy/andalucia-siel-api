# Verified corrections

The SIEL API publishes every result twice: once per polling station, and once
as aggregates for each census section and municipality. A few station figures
are wrong in systematic ways. The exporter corrects a station only when the
correction makes every station of the area add up **exactly** to the source's
own aggregate: voters, null, valid, blank and party-list votes, and the votes
of every party list. If the area does not reconcile, nothing in it changes.

- Corrected rows have `quality_status = corrected` and explain the change in
  the `correction` column, with the original source value.
- `records.ndjson.gz` keeps the original summary and count next to the
  corrected figures; `responses.ndjson.gz` is never modified.
- `siel export --no-corrections` writes the source figures as they are, which
  is what the v1 editions published.

## Rules

| Rule | What the source does | Correction |
|---|---|---|
| `summary_omits_party_list_votes` | The station summary leaves out the votes of one party list that its vote count includes, and counts them as abstention. | The missing votes are added back to voters, valid and party-list votes. |
| `station_holds_municipal_total` | One station reports the municipality's total for a party list instead of its own votes. | Its votes are the municipal total minus the other stations. |
| `missing_station_derived` | A station's summary declares zero votes and its vote count fails (HTTP 500). | Its figures are the section, district or municipal aggregate minus the other stations. The electorates must add up too, and the result must contain votes: an aggregate that only repeats the other stations recovers nothing. |
| `summary_overstates_party_list_votes` | A station's summary holds more party-list votes than its own count. | Voters are reduced by the excess and abstention raised by the same amount. |
| `single_inconsistent_station_derived` | The only inconsistent station of an area. | Its figures are the aggregate minus the other stations, kept only if the result is fully consistent, has the station's own electorate, and leaves either its summary or its vote count exactly as the source gives it (the aggregate confirms one half and corrects the other). |
| `not_a_station` | A catalog entry with zero votes and no count, while the municipality declares one station fewer and its electorate matches the other stations exactly. | The entry is left out of the tables and listed in the manifest. |

Each rule is tried first against the census section, then against the
municipality.

## What they fix

| Election | Corrected stations | Cause |
|---|---|---|
| 1990 | 22 inconsistent stations, 1 catalog entry | `single_inconsistent_station_derived` (10, e.g. a PSOE-A count of 88 that the municipality confirms as 188), `summary_overstates_party_list_votes` (8), `summary_omits_party_list_votes` (3), `station_holds_municipal_total` (1), `not_a_station` (Villamanrique de la Condesa, district 2, section 0002, station B) |
| 1996 | all 2,811 inconsistent stations | In each of five provinces, the station summaries leave out one party list: PSOE-A in Málaga, UAD in Cádiz, UC in Granada, FEA in Jaén and PH in Sevilla. In 35 municipalities of Málaga one station also reports the municipal PSOE-A total. After correction, stations plus CERA match the API's province totals exactly (Málaga: 689,150 voters, 270,977 PSOE-A votes). |
| 2018 | 1 inconsistent station | Córdoba, district 9, section 0018, station B: `summary_omits_party_list_votes` (17 votes). The API municipal summary is itself inconsistent by the same 17 votes, so the station is verified against the official IECA municipal results, which are consistent (157,981 voters). |

With the duplicate entry removed, 1990 coverage is verified: the Andalusia-wide
count (6,659) is the 6,651 stations plus one CERA table per province, the same
pattern as 2018 and 2022, where official physical-table counts confirm it.

## Official results check

The Junta Electoral de Andalucía publishes the official results of each
election in BOJA, by province: electorate, voters, null, blank and party-list
votes, and the votes of each party list. They come from the proclamation
records of the provincial electoral boards (escrutinio general), not from the
SIEL. `references.json` holds them, transcribed with the issue and page, for
the elections where they settle a flagged station; `andalucia_siel.official`
compares them with the province's stations plus its CERA record. Figures are
never changed: only the status is settled, and `official_check` gives the
evidence.

| Status | Rule | Stations |
|---|---|---|
| `official_zero` | Zero votes and no count, and either every official party-list figure of the province equals the source's sum, or the publication gives every party list and their sum differs from the source's, in either direction, by less than 5% of the zero-vote stations' electorate. The official count holds no votes for the station: zero is the official figure. | 36: 1986 (28), 2015 (2), 2018 (2), 2022 (4) |
| `official_confirmed` | Only problem: more voters than electors; and the province's official electorate, voters, null, blank and party-list votes equal the source's sums exactly, this station included. | 1: Almería 2004, district 7, section 0003, station A (553 electors, 562 voters) |

| Election | Province | Zero-vote stations | Their electorate | Official − source party-list votes | Identical party figures | Settled |
|---|---|---:|---:|---:|---|---|
| 2022 | Sevilla | 4 | 2,527 | 0 | 5 of 5 (lists with seats) | yes |
| 2018 | Sevilla | 2 | 1,114 | 0 | 5 of 5 (lists with seats) | yes |
| 2015 | Sevilla | 2 | 1,085 | 0 | 16 of 16 | yes |
| 1986 | Cádiz | 16 | 11,701 | −63 | 0 of 10 | yes |
| 1986 | Sevilla | 8 | 5,902 | −10 | 5 of 10 | yes |
| 1986 | Granada | 2 | 798 | 0 | 11 of 11 | yes |
| 1986 | Huelva | 1 | 566 | 0 | 8 of 10 | yes |
| 1986 | Córdoba | 1 | 429 | +5 | 1 of 10 | yes |
| 1986 | Málaga | 4 | 4,081 | −1,100 | 0 of 10 | **no** |

In Málaga 1986 the official results hold 7,898 voters and 12,042 electors
fewer than the source: it is a different count, so it proves nothing about the
four stations and they stay flagged.

The party-list votes are compared, not the voters, because some printed totals
do not match their own party figures: Sevilla 2015 (981,506 printed, the lists
add up to 984,821, as in the source), Granada 1986 (393,382 and 397,360, as in
the source) and Córdoba 1986 (414,396 and 416,515).

Why these stations recorded no votes (not opened, a lost record, an annulled
vote) is not published; only the provincial electoral boards can say.

Sources: BOJA núm. 78 of 9 August 1986, núm. 62 of 30 March 2004, núm. 71 of
15 April 2015, núm. 248 of 26 December 2018 and núm. 132 of 12 July 2022,
through the [results memoirs of the Parliament of
Andalusia](https://www.parlamentodeandalucia.es/memoria-de-resultados-electorales).
The 1986 and 2004 issues are scans, read by hand and checked with OCR.

## What remains

These cannot be resolved from the source, because no independent figure exists
to tell which value is right. They stay flagged.

| Election | Stations | Issue |
|---|---|---|
| 1982 | 7 | More voters than electors. The section and municipal aggregates are plain sums of the same stations, and the official 1982 province totals come from another count, so they cannot arbitrate either. In Écija (district 1, section 0004, station A) voters are exactly twice the electorate: the pattern fits two stations' votes recorded as one. |
| 1982 | 8 CERA records | HTTP 500 on every attempt. No other API route has them (the `axml` routes only convert a posted object; per-party distributions list municipalities only; no hidden municipality code exists). The 1982 province totals come from a different count than the stations, so CERA cannot be derived as province minus stations. |
| 1986 | 4 | Zero votes and no count, in Málaga (Archidona, Fuengirola and two in Marbella). Every aggregate of the source is the sum of the other stations, and the official province results come from a different count (see above). |
| 1990 | 183 | Party-list votes do not add up to the summary. The municipal aggregates of 1990 come partly from a different count (143 municipalities whose stations are all consistent still differ), so they only arbitrate where they confirm half of the station's own data. The IECA's official municipal results equal these aggregates, so they add no new information, and the official province results in BOJA (núm. 69 of 14 August 1990) differ from the stations in almost every party list. |

## Source note on 1982

In 1982 the stations add up exactly to the municipal aggregates, but not to the
province aggregates, which come from another count: in Sevilla the stations
hold 16,683 more PSOE-A votes than the province total, while in Málaga the
province has about 55,000 more voters than its stations. The station figures
are published as the source gives them.

The IECA publishes the same 1982 province totals as the API. Its residual
row, *municipio sin especificar* (province total minus its municipalities),
is negative in five of the eight provinces (for example, -31,780 party-list
votes in Sevilla), so it is not the CERA vote. No official source checked
gives the 1982 CERA records.

## Official cross-check

The IECA's Sistema de Información Multiterritorial de Andalucía (SIMA)
publishes official municipal results of every election since 1982, sourced
from the Consejería responsible for elections, down to the municipality (it has
no section or station level):
[participation](https://www.juntadeandalucia.es/institutodeestadisticaycartografia/badea/operaciones/consulta/anual/22636?CodOper=b3_151&codConsulta=22636)
and [votes per list](https://www.juntadeandalucia.es/institutodeestadisticaycartografia/badea/operaciones/consulta/anual/22639?CodOper=b3_151&codConsulta=22639).
In 1982-2022 its party-list, blank and null votes equal the API municipal
aggregates in every municipality but four (Sevilla 1990, Málaga 1996 and two
in 2012); 2026 differs in 49 municipalities, which the IECA marks as
provisional. Electorate and abstention differ elsewhere because the IECA
counts CERA electors in some years. The IECA therefore confirms the
municipal layer. Where the API municipal summary is internally inconsistent
(only Córdoba 2018 in all 13 elections), the IECA figure is stored in
`references.json` and used as the target instead.

## Per-party distributions

`/v1/escrutinio/partido/*` returns one party's votes in every municipality of a
province. On the 1982-2026 archive these responses repeat the municipal counts
exactly (48,309 of 48,309 comparable figures), take about 45 seconds each, and
caused all 734 timeouts of the v1 edition. `siel archive` therefore fetches the
elected deputies (`/v1/celectos`) but skips the distributions unless
`--party-distributions` is given.

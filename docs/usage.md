# Usage guide

Every command of the `siel` tool. For an overview, see the
[README](../README.md). `siel <command> --help` lists every option.

## Glossary

Files and columns use English names. Names that come from the SIEL API itself
are kept inside the raw responses:

| SIEL term | Meaning |
|---|---|
| `fconvocatoria` | Election, as `YYYYMM` (e.g. `202605` = May 2026) |
| `tconvocatoria` | Election type (`5` = Parliament of Andalusia, `1` = referendum) |
| `mesa` | Polling station |
| `seccion`, `distrito`, `municipio`, `provincia` | Census section, district, municipality, province |
| `resumen` | Turnout summary (electorate, voters, blank and null votes…) |
| `escrutinio` | Vote count per party list (`candidatura`) |
| `CERA`, `rausentes` | Votes cast by Spanish residents abroad |

## Commands

| Command | Network | What it does |
|---|---|---|
| `siel elections` | yes | Lists the elections the API offers |
| `siel archive` | yes | Downloads results into the archive, then exports them |
| `siel export` | no | Writes the data files of each election from the archive |
| `siel package` | no | Builds a data release: ZIPs, catalog, checksums and data guide |
| `siel status` | no | Summarises what the archive holds |
| `siel mcp` | first use | Serves the published results to AI assistants: see [MCP server](mcp.md) |

`--data` (default `./data`) is the archive folder for every command but
`elections` and `mcp`, and `--election YYYYMM` (repeatable) narrows a command to some
elections.

## Archiving

```sh
siel elections                    # Parliament elections (--type referendum or all)
siel archive                      # every Parliament election
siel archive --election 202605    # one election
siel archive --type all           # Parliament elections and referendums
```

`siel archive` walks the territorial tree of each election (Andalusia,
province, municipality, district, census section, polling station) and stores
every response, successful or not, in `<data>/archive.sqlite3` with its request
URL, parameters, time and SHA-256. Responses are kept exactly as received.

It then fetches the elected deputies, retries once every failure that may be
transient (timeouts, network errors, HTTP 429 and 5xx), and exports each
election to `<data>/exports/` (skip this with `--no-export`).

**Resuming.** Every run resumes: finished elections are skipped and responses
already in the archive are not requested again. A stop with Ctrl-C or SIGTERM
saves what was fetched and exits with code 130. To request the failures again,
add `--retry-failed`. To discover elections published after the first run, add
`--refresh`.

**A small live test.** `siel archive --election 202605 --province 4` archives one
province (Almería) of one election. Its export is marked as a partial archive.

**Rate and safety limits.**

| Option | Default | Meaning |
|---|---|---|
| `--workers` | 6 | Concurrent requests |
| `--max-rps` | 6 | Maximum requests per second |
| `--timeout` | 120 | Read timeout per request, in seconds |
| `--retries` | 2 | Immediate retries per request, with exponential backoff |
| `--reserve-gib` | 2 | Stop cleanly when free disk space falls below this |

The client honours `Retry-After` on HTTP 429 and 503 and does not retry
permanent errors such as 404. TLS verification is always on.

**Per-party distributions.** The API's `/v1/escrutinio/partido/*` endpoints
repeat the municipal counts party by party (on the 1982–2026 archive, every one
of 48,309 comparable figures is identical) and take about 45 seconds per
request. They are skipped unless you pass `--party-distributions`.

A full Parliament archive (13 elections) takes about 535,000 requests; the
per-party distributions add some 132,000 more. With them, the archive is about
1 GB.

## Exporting

```sh
siel export                              # every archived election, into <data>/exports
siel export --election 199603 --output out
siel export --no-corrections             # the source figures exactly as published
```

The export runs offline and overwrites the files of the elections it writes.
See [output files and data quality](data-quality.md) for the files and columns,
and [corrections](corrections.md) for what `--no-corrections` turns off.

## Packaging a release

```sh
siel package --output release --edition 2026-12-20 --site docs
```

Builds, in a new empty folder, one ZIP per election, a ZIP with every election,
a light package per election for the [MCP server](mcp.md), `catalog.json`,
`SHA256SUMS.txt` and the data guide (`README.md`, `REUSE.md`).
`--site` also writes the download page (`index.html`) and the catalog, ready
for GitHub Pages. Given the same archive, edition and version name, the files
are byte-identical. See [publishing a release](releasing.md).

## Status

```sh
siel status
```

Prints, for each archived election, its polling stations, responses, failed
responses and finished phases (`core`, then `elected` or `parties`; `core:4`
means only province 4 was archived).

## Running on a server

[`deploy/siel-archive.service`](../deploy/siel-archive.service) is a hardened
systemd unit that runs `siel archive --type all` with low CPU and I/O priority
and restarts it after a failure. Exit code 130 counts as a clean stop, so
`systemctl stop` followed by `systemctl start` resumes where it left off.
Adapt the paths and user to your server.

## Exit codes

| Code | Meaning |
|---|---|
| 0 | Done |
| 1 | Error: bad option, source unavailable, unexpected API specification, or not enough disk space |
| 2 | No command given |
| 130 | Stopped by the user or SIGTERM; run again to resume |

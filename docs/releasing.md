# Publishing a data release

Data files are published as **GitHub Releases**, never committed to Git. GitHub
Pages serves the download page from `docs/` on `main`.

## 1. Bring the archive up to date

```sh
siel archive --refresh --retry-failed
siel status
```

Check that every election reports its phases as finished and read the coverage
line that `siel archive` prints for each one.

## 2. Build the release

```sh
siel package --output release-2026-12-20 --edition 2026-12-20 --site docs
```

This writes into a new, empty folder:

| File | Contents |
|---|---|
| `andalusia-parliament-YYYYMM.zip` | One election: its data files plus `README.md` and `REUSE.md` |
| `andalusia-parliament-YYYYMM-mcp.zip` | The light package that the [MCP server](mcp.md) downloads: the wide table, the seats (`seats.json`) and `REUSE.md` |
| `andalusia-parliament-1982-2026.zip` | Every election, with the same guide |
| `catalog.json` | Edition, figures, quality counts, corrections, size, SHA-256 and URL of each ZIP |
| `SHA256SUMS.txt` | SHA-256 of every other file in the folder |
| `README.md`, `REUSE.md` | The data guide and the reuse conditions, also inside every ZIP |

With `--site docs` it also writes the download page, `docs/index.html` in English
and `docs/es/index.html` in Spanish, `docs/catalog.json` and `docs/sitemap.xml`.
Set the new edition in `CITATION.cff` too.
Every figure in the guide and on the page is computed from the exports.

The release name defaults to `data-<edition>`; change it with
`--version-name`. The download URLs in the catalog and page point to
`https://github.com/jesusmgodoy/andalucia-siel-api/releases/download/<version>/`,
so build with the same name as the tag you will create.

Builds are reproducible: with the same archive, edition and version name, every
file is byte-identical. Timestamps inside the ZIPs and gzip files are fixed,
entries are sorted, and the export's `generated_at` is the edition date.

## 3. Check it

```sh
cd release-2026-12-20
sha256sum --check SHA256SUMS.txt     # on macOS: shasum -a 256 -c SHA256SUMS.txt
```

Open `docs/index.html` in a browser, and unzip one election to read its
`README.md` and `manifest.json`.

## 4. Publish

Create the release with the ZIPs, the catalog and the checksums:

```sh
gh release create data-2026-12-20 release-2026-12-20/*.zip \
  release-2026-12-20/catalog.json release-2026-12-20/SHA256SUMS.txt \
  --title "Data edition 2026-12-20" --notes-file release-2026-12-20/README.md
```

Then commit the new `docs/index.html`, `docs/es/index.html`, `docs/catalog.json`,
`docs/sitemap.xml` and `CITATION.cff` to `main`.

## Editions

Never replace the files of a published release. To publish corrections or new
elections, build a new edition with a new date and keep the earlier ones, so
that every citation of a release URL stays valid. The previous edition remains
`datos-2026-10-21-v1` (v1 format, Spanish file names).

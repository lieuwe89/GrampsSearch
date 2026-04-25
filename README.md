# GrampsSearch

Find missing genealogical data for people in your GRAMPS database by
searching Dutch archive APIs, then merge approved candidate fields
back into the database with full source citations.

GrampsSearch is a GRAMPS plugin that scans every person missing a
birth or death event, queries three public Dutch genealogy APIs in
parallel, ranks candidate matches, and shows per-field merge
checkboxes so you stay in control of what lands in your database.

## Features

- **Batch scan** — On open, walks every person missing a birth or
  death event, queries all enabled sources, and streams the top 5
  ranked candidates per person into a master tree.
- **Three Dutch archive sources (built-in, no credentials required)**:
  - [Open Archieven](https://www.openarchieven.nl/) — nationwide
    aggregate of Dutch civil registry records
  - [AlleGroningers](https://www.allegroningers.nl/) — Groningen
    province genealogical records (Memorix backend)
  - [GenealogieOnline](https://www.genealogieonline.nl/) — public
    JSON search of user-submitted trees
- **Year-windowed search** — Candidates are narrowed server-side to
  a plausible lifespan around the known date (`birth ±10/+100`,
  `death -105/+10`) to cut noise and cost.
- **Dutch name parser** — Handles tussenvoegsels (`van`, `de`,
  `van der`, …), comma-reordered archive forms
  (`Bloemersma, Jan van`), patronymics (`Jansz`, `Janszoon`), and
  parenthesised aliases. Matcher strips leading particles on both
  sides before comparing surnames.
- **Configurable matcher** — Name, birth year, death year, and
  place are combined with a weighted score (0.5 / 0.2 / 0.2 / 0.1);
  missing slots are excluded and the remaining weights are
  renormalised, so people with only a name still get a fair score.
- **Per-field merge** — Selecting a candidate opens a detail grid
  with a checkbox per field (birth date, birth place, death date,
  death place). Defaults: tick when the candidate has data and the
  local record is empty; you override freely. Merges write only the
  ticked fields as a single atomic transaction with a Source +
  Citation containing the archive detail URL.
- **Pre-merge validation** — Candidates that are chronologically
  impossible (e.g. death before birth, child born after father's
  death) are dropped at scan time. Remaining candidates have any
  plausibility warnings shown inline in the merge dialog with
  per-row icons; the Merge button is gated on configurable severity
  thresholds.
- **Clickable source URL** — Each candidate row renders its archive
  detail page as a link; one click opens the record in your
  default browser for verification.
- **SQLite response cache** — API responses are cached on disk
  (`~/Library/Application Support/gramps/gramps60/grampssearch_cache.db`)
  with a 30-day TTL. Reopening the scan re-uses cached rows, so
  iterating on match thresholds costs nothing in HTTP.
- **Preferences** — Toggle each source, enable/disable the cache
  and debug log, and pick the cache TTL from a Settings dialog.
- **macOS SSL fallback** — GRAMPS's bundled macOS Python sometimes
  ships without trusted CA roots; the plugin auto-discovers
  `certifi`, common system CA bundles, or (last resort) disables
  verification so the scan does not silently fail.

## Requirements

- GRAMPS 6.0 or later
- Python 3 (bundled with GRAMPS)
- Network access to openarch.nl, webservices.memorix.nl, and
  www.genealogieonline.nl

No pip packages are required; the plugin runs on the stdlib only.

## Installation

### Manual

1. Download `grampssearch-<version>.zip` from the [releases page](https://github.com/lieuwe89/GrampsSearch/releases).
2. Unzip to your GRAMPS plugins folder:
   - Linux: `~/.gramps/gramps60/plugins/`
   - macOS: `~/Library/Application Support/gramps/gramps60/plugins/`
   - Windows: `%APPDATA%\gramps\gramps60\plugins\`
3. Restart GRAMPS.

### Addon Manager

1. In GRAMPS, open **Tools → Plugin Manager**.
2. Click **Install from file**.
3. Select the downloaded `.zip` file.
4. Restart GRAMPS when prompted.

## Usage

Open the tool via **Tools → Utilities → GrampsSearch**.

The scan starts automatically — every person missing a birth or
death event is queried against each enabled source. Progress is
shown in a progress bar with a Cancel button.

Results populate into a tree:

- **Parent rows** are local people (GRAMPS ID, name, known
  birth/death).
- **Child rows** are the top 5 ranked candidates per person
  (source, name, candidate dates/places, score).

Click a candidate to open the per-field merge grid beneath the
tree. Each row is `[checkbox] [field] [local value] [candidate
value]`. Tick the fields you want to import and click **Merge**.
The write is a single GRAMPS database transaction; only ticked
fields are touched, and every change carries a Source + Citation
pointing back to the archive's detail URL.

Click the archive URL link in the detail grid to open the record
in your browser and double-check before merging.

### Settings

Click **Settings…** in the button row to open the preferences
dialog. Options:

- **Cache API responses on disk** — enable/disable the SQLite
  response cache (on by default).
- **Cache TTL (days)** — stale cache rows are ignored and
  rewritten on the next scan (1–365, default 30).
- **Write debug log** — toggles `~/Documents/grampssearch-debug.log`
  (on by default; useful when tuning match thresholds).
- **Sources** — per-source on/off for Open Archieven,
  AlleGroningers, and GenealogieOnline.

Settings apply on the **next** scan; reopen the tool window to
pick up source changes.

Click **Clear API cache** to wipe the SQLite file (useful when
an archive updates its data and you want a fresh pull).

## How matching works

Each candidate is scored against the local person with four
weighted similarity components:

| Component | Weight | Metric |
|-----------|--------|--------|
| Name      | 0.5    | difflib `SequenceMatcher` on given name + surname (surnames compared after stripping leading tussenvoegsels on both sides) |
| Birth year | 0.2   | 1.0 within ±3 years, linear decay to 0 at ±6 years |
| Death year | 0.2   | same as birth year |
| Place     | 0.1    | difflib ratio on either birth or death place (whichever scores higher) |

Components where the local record has no data are dropped and the
remaining weights are renormalised. Default acceptance threshold
is **0.55** — candidates below this are discarded server-side (in
`matcher.filter_and_rank`) before they ever reach the UI.

## Known limitations

- **AlleGroningers date field** indexes every deed type under
  `search_i_datum`. For people known by birth year only, the year
  window will often return death-register entries for the same
  person (and that's fine — the matcher still scores them on name
  + place). If you scan a person who has a death year but no
  birth year, the window is biased toward their own death deeds.
- **GenealogieOnline year filter is client-side.** The endpoint
  exposes no year parameter, so the connector fetches up to 3
  pages (45 records) and drops rows whose `geb_jaar`/`ovl_jaar`
  fall outside the window. Records with no year on the source
  pass through.
- **Non-comma compound surnames are ambiguous.** Plain-form
  `Jan Alberda van Bloemersma` resolves to given `Jan Alberda`,
  tussen `van`, surname `Bloemersma`. Comma-form
  `Alberda van Bloemersma, Jan` is handled correctly because the
  surname unit is authoritative. See [names.py](names.py) for
  the full rule set.

## License

GPL v2 or later (same as GRAMPS).

## See also

- [ARCHITECTURE.md](ARCHITECTURE.md) — module structure, data
  flow, and key design decisions.
- [CONTRIBUTING.md](CONTRIBUTING.md) — local dev setup,
  sync/test loop, and how to add a new archive connector.
- [GrampsClean](https://github.com/lieuwe89/GrampsClean) — sibling
  plugin for data quality auditing (islands, impossibilities,
  missing-data, prefix corrector).

# GrampsSearch Architecture

## Overview

GrampsSearch is a GRAMPS 6.0 tool plugin that pairs a GTK 3 batch
scan UI with a small set of HTTP connectors to Dutch genealogy
archives. The runtime flow is:

1. Walk every person missing a birth or death event.
2. For each person, query all enabled connectors in parallel
   (threaded scan worker).
3. Rank returned candidates with a weighted similarity score.
4. Stream the top-N candidates into a master `TreeStore`.
5. On user confirmation, merge ticked fields back into the GRAMPS
   database in a single atomic transaction with source citation.

The plugin is self-contained — no pip dependencies, stdlib only.
GRAMPS already ships GTK 3 bindings, so no extra install beyond
dropping the plugin into the addons folder.

## Module structure

```
GrampsSearch/
├── grampssearch.gpr.py   Plugin registration (status=STABLE, v0.2.0)
├── __init__.py           Package marker
├── tool.py               GrampsSearchTool — builds ManagedWindow + SearchBox
├── db.py                 GrampsDb — read helpers + merge_fields() txn writer
├── matcher.py            filter_and_rank — difflib + year proximity scorer
├── names.py              parse_name — Dutch tussenvoegsel / patronymic splitter
├── prefs.py              Config key registration + PreferencesDialog
├── ui.py                 SearchBox — scan worker, TreeStore, merge grid
├── validation.py         Pre-merge genealogical impossibility checks
├── api/
│   ├── __init__.py       Re-exports all connectors
│   ├── base.py           BaseConnector, ExternalPerson, SSL context
│   ├── cache.py          CachedConnector (SQLite-backed)
│   ├── open_archieven.py OpenArchievenClient (public JSON)
│   ├── alle_groningers.py AlleGroningersClient (Memorix REST)
│   └── genealogie_online.py GenealogieOnlineClient (public JSON)
└── tests/
    ├── test_matcher.py   37 cases, stdlib unittest
    └── test_names.py     28 cases, stdlib unittest
```

## Core entry points

### `grampssearch.gpr.py`

Plugin registration. Declares `TOOL_MODE_GUI`, `status=STABLE`, and
points GRAMPS at `tool.py:GrampsSearchTool` / `GrampsSearchOptions`.

> **GRAMPS loader quirk:** GRAMPS loads `fname` (`tool.py`) as a
> *top-level* module, not as part of a package. Sibling imports
> (`from db import GrampsDb`) work only after `tool.py` prepends
> its own directory to `sys.path`. Relative imports (`from .db`)
> would fail. Connector modules that import `names` use a
> try/except fallback to support both load contexts.

### `tool.py`

`GrampsSearchTool` extends both `tool.Tool` and `ManagedWindow`.
On instantiation it:

1. Wraps `self.db` in a `GrampsDb` helper.
2. Builds the connector list via `_build_connectors()`, reading
   `prefs.get_enabled_sources()` and optionally wrapping each
   connector in a `CachedConnector`.
3. Builds the GTK window, embedding a single `SearchBox` widget
   initialised with the list of people missing events.

## Data access

### `db.py` — `GrampsDb`

Read helpers:
- `iter_people_missing_core_events()` — yields every `Person`
  whose `get_birth_ref()` or `get_death_ref()` is `None`.
- `person_summary(person)` — returns a flat dict consumed by the
  matcher and UI: `gramps_id`, `handle`, `given`, `surname`,
  `gender`, `birth`/`death` summaries with date tuples and place
  names.

Write helper:
- `merge_fields(person, selected, source_title)` — single `DbTxn`
  that creates or updates birth/death events, ensures the `Place`
  exists (dedup by exact name match), and attaches a `Source` +
  `Citation` with the archive detail URL in the citation's page
  field. Only fields present in `selected` are touched, so
  per-field merges land as partial updates.

## Analysis pipeline

### `matcher.py`

Pure stdlib. `score_candidate(local, candidate)` returns a
`MatchScore` dataclass with `total`, `name`, `birth`, `death`,
`place` components.

Weights: name 0.5, birth year 0.2, death year 0.2, place 0.1.
Slots whose local field is absent are excluded; remaining weights
are renormalised so the `total` stays comparable across people
with partial data (which is the norm — the tool only ever
processes people *missing* events).

Year proximity is a piecewise-linear function: 1.0 within ±3
years, linear decay to 0 at ±6 years.

Surname similarity uses `_sim_surname` which calls
`names.strip_tussenvoegsel` on both sides before comparing, so
`van der Berg` vs `Berg` scores 1.0 instead of the ~0.4 raw
difflib would give.

`filter_and_rank(local, candidates, min_score=0.55)` returns the
list sorted by total descending, with candidates below the
threshold dropped.

### `names.py`

Dutch name splitter. `parse_name(full) -> NameParts` handles:

- Tussenvoegsels: `van`, `de`, `der`, `den`, `ten`, `ter`, `te`,
  `'t`, `op`, `in`, `aan`, `bij`, `onder`, `uit`, `la`, `le`,
  `du`, `des`, `von`, `zu`, … Compound runs (`van der`, `in 't`)
  fall out per-token.
- Comma-reordered archive form: `Bloemersma, Jan van` and
  `Alberda van Bloemersma, Jan` (compound surname preserved
  because the left side is authoritative in comma form).
- Parenthesised aliases: `Jan (Johannes) de Vries`.
- Trailing patronymics: `Jansz`, `Janszoon`, `Jansz.`, `Jansdr`,
  `Jansd`.
- Solo `Given Patronymic` (pre-1811): surname="", given=first
  token, patronymic set.

`strip_tussenvoegsel(surname_text) -> (tussen, core)` is a
surname-only split used by the matcher and by AlleGroningers'
`_normalize`, where the raw `geslachtsnaam` field sometimes
bakes the particle into the surname.

Limitation: plain (non-comma) compound surnames like
`Jan Alberda van Bloemersma` are ambiguous without a given-name
dictionary. Archives we care about give us either comma form or
separate fields, so in practice the plain-form case is rare.

### `validation.py`

Pre-merge genealogical impossibility checks. The rule engine
(`_before`, `_overlaps`, `run_rules`, `run_rules_subset`) is a
vendored copy of GrampsClean v0.4 `tab_impossibilities.py`; the
header comment marks the sync point so future drift is a one-line
diff. Two public entry points:

- `validate_candidate(local, cand, thresholds)` — called by the
  scan worker after `filter_and_rank`. Drops candidates with any
  Error finding (rules R01, R07, R08, R09).
- `validate_merge(local, selected, neighborhood, thresholds)` —
  called live from the merge dialog (on each checkbox toggle) and
  once more defensively before commit. Runs rules R01, R02,
  R07–R13.

Both build a synthetic `{"persons": ..., "families": ...}`
snapshot shaped exactly like GrampsClean's. R03/R04 (duplicate
events), R14 (overlapping marriages), and R15 (circular ancestry)
are out of scope: the per-field merge UI prevents duplicates by
construction, and R14/R15 require a full-DB scan covered by
GrampsClean's standalone audit.

### UI — `ui.py`

`SearchBox` is a `Gtk.Box` that owns:

- The master `Gtk.TreeStore` (person = parent, candidates =
  children).
- A progress bar + Cancel button.
- A per-field detail grid beneath the tree.
- The scan `threading.Thread` and a `_cancel` `threading.Event`.

Scan flow (`_start_scan` → `_scan_worker`):

1. Pick up the `_year_window(local)` plausible-lifespan bounds
   (`birth ±10/+100` / `death -105/+10`).
2. For each enabled connector, call
   `connector.search(given, surname, year_from, year_to)`.
3. Merge and dedupe the results by `(source, source_id)`.
4. Rank via `matcher.filter_and_rank`, keep top `TOP_N` (=5).
5. Post the rows back to the main thread via `GLib.idle_add`.

Per-field merge (`_rebuild_detail` + `_on_merge`):

- Selection re-runs `db.person_summary(person)` for a fresh
  local snapshot (cheap, main-thread).
- Builds a `Gtk.Grid`: `[checkbox] [field name] [local value]
  [candidate value]`. Default: tick when the candidate has data
  and the local field is empty.
- `_on_merge` reads checkbox state, builds the `selected` dict,
  and calls `db.merge_fields`. If no checkboxes are ticked the
  status label reports "Nothing ticked" without writing.

## Connectors

### `api/base.py`

`BaseConnector.search(given, surname, year_from, year_to)` is the
protocol. All connectors return `List[ExternalPerson]` with a
normalised shape:

```python
@dataclass
class ExternalPerson:
    source: str
    source_id: str
    given: str = ""
    surname: str = ""
    birth_date: Optional[str] = None
    birth_place: str = ""
    death_date: Optional[str] = None
    death_place: str = ""
    detail_url: str = ""
    raw: dict = field(default_factory=dict)
```

`_SSL_CTX` is a module-level `ssl.SSLContext` built by
`_build_ssl_context()`, which tries in order:

1. `certifi.where()` if `certifi` is installed.
2. Common CA bundle paths (`/etc/ssl/cert.pem`,
   `/private/etc/ssl/cert.pem`, Homebrew paths, …).
3. Unverified context as a last resort (logged to stdout so
   scans don't silently succeed against a MITM).

This exists because GRAMPS's bundled macOS Python sometimes
ships without trusted CA roots — every `urlopen` would otherwise
fail with `CERTIFICATE_VERIFY_FAILED`.

### `api/open_archieven.py`

Public JSON, no key. Endpoint:
`https://api.openarch.nl/1.0/records/search.json`. Each response
doc is one person×event; we dispatch the Dutch `eventtype`
(`geboorte`/`overlijden`/…) onto birth/death fields. Year bounds
forward as `eventYearFrom` / `eventYearTo`.

### `api/alle_groningers.py`

Memorix Genealogy backend. Public API key embedded in the
website source:
`https://webservices.memorix.nl/genealogy/person`.

Year filter uses Solr range syntax on `search_i_datum`, an
integer field storing dates as `YYYYMMDD`:

```
fq=search_i_datum:[YYYY0101 TO YYYY1231]
```

Open-ended ranges use Solr wildcard `*`. Field name was
confirmed by intercepting `allegroningers.nl`'s own `/filters`
XHR — the response-level `datum` key is not a Solr-queryable
field.

### `api/genealogie_online.py`

Public JSON search at
`https://www.genealogieonline.nl/zoeken/index.php?output=json`.
No auth headers, no API key. The endpoint has no year parameter,
so the connector fetches up to 3 pages (45 records) and filters
client-side on `geb_jaar` / `ovl_jaar` when present.

Note: the site returns HTTP 404 for the default Python-urllib
user agent; we set a browser-style UA (`GrampsSearch/1.0`) to
work around this.

### `api/cache.py` — `CachedConnector`

Wraps any `BaseConnector` with a persistent SQLite cache.

- **Storage:** `~/Library/Application Support/gramps/gramps60/grampssearch_cache.db`
- **Key:** `source|given_norm|surname_norm|year_from|year_to`
  (names lowercased + stripped).
- **Value:** JSON-encoded list of `ExternalPerson.as_dict()`
  rows.
- **TTL:** 30 days by default (configurable in prefs). Stale
  rows are ignored and overwritten on next miss.
- **Threading:** a fresh `sqlite3.connect` per call with a 5s
  timeout. The scan bottleneck is HTTP, not SQLite open; a
  shared connection would invite locking contention under
  concurrent scan workers.
- **Logging:** `[cache] HIT` / `[cache] MISS` lines written to
  `~/Documents/grampssearch-debug.log` (same file `ui._log`
  uses).

`clear_cache()` helper deletes the file; the UI exposes it
via a **Clear API cache** button.

## Preferences (`prefs.py`)

Config keys are registered at import time under the
`grampssearch.` namespace so GRAMPS persists them across
sessions:

| Key | Type | Default |
|-----|------|---------|
| `grampssearch.cache_enabled` | bool | True |
| `grampssearch.cache_ttl_days` | int | 30 |
| `grampssearch.debug_log_enabled` | bool | True |
| `grampssearch.use_openarchieven` | bool | True |
| `grampssearch.use_allegroningers` | bool | True |
| `grampssearch.use_genealogieonline` | bool | True |
| `grampssearch.validation.block_errors` | bool | True |
| `grampssearch.validation.warn_warnings` | bool | True |
| `grampssearch.validation.father_postdeath_years` | int | 1 |
| `grampssearch.validation.mother_min_age` | int | 12 |
| `grampssearch.validation.father_min_age` | int | 13 |
| `grampssearch.validation.mother_max_age` | int | 60 |
| `grampssearch.validation.father_max_age` | int | 90 |

Helpers (`get_cache_enabled`, `get_cache_ttl_seconds`,
`get_debug_log_enabled`, `get_enabled_sources`) return the live
value.

`PreferencesDialog` is a modal `Gtk.Dialog` opened from the
**Settings…** button in `SearchBox`. Changes apply on next
scan; source-list changes require closing and reopening the
tool window (because `_build_connectors` runs once per open).

## Data flow end-to-end

1. **User opens GrampsSearch** → `tool.GrampsSearchTool`
   instantiates, builds connectors, creates `SearchBox`.
2. **SearchBox auto-scan** — `_start_scan` enumerates people
   lacking birth or death events, spins up a worker thread.
3. **Worker per person:**
   - Get plausible-lifespan window via `_year_window(local)`.
   - Call every `connector.search(given, surname, year_from,
     year_to)` sequentially inside the worker.
   - Rank with `filter_and_rank`, then drop chronologically
     impossible candidates via `validate_candidate`.
   - Post `(person, local, ranked, idx, total)` to the main
     thread via `GLib.idle_add(_append_results, …)`.
4. **Main thread `_append_results`** — adds a parent row for the
   person and up to `TOP_N` child rows for candidates.
5. **User selects a candidate** — `_on_row_selected` re-runs
   `person_summary`, builds the per-field detail grid with
   smart default checkbox state, and `_revalidate` runs against
   the merge snapshot to populate the banner + per-row icons.
6. **User toggles a checkbox** — `_revalidate` re-runs; banner,
   icons, and Merge button sensitivity update live.
7. **User clicks Merge** — `_on_merge` assembles a `selected`
   dict, runs a final defensive `validate_merge`, gates on
   `block_errors` / `warn_warnings` prefs, then calls
   `db.merge_fields` and updates the status label.
8. **User closes window** — scan thread is cancelled via
   `_cancel` event; `SearchBox` is destroyed.

## Logging

`ui._log` and `cache._log` both append to
`~/Documents/grampssearch-debug.log`. The UI log truncates the
file at the start of every scan; the cache log is append-only
during a scan. Debug logging can be disabled in prefs.

Per-person log entries include:
- Raw API hit counts per connector.
- First 3 raw candidates (for smoke-testing connector shape).
- Top 3 ranked candidates with weight breakdown (total, name,
  birth, death, place) — useful when tuning the acceptance
  threshold or weights.

## Testing

Stdlib `unittest`, no GRAMPS dependency:

```bash
cd GrampsSearch
python3 -m unittest discover tests -v
```

Current coverage:

- `test_matcher.py` (37 cases): year proximity edge cases,
  threshold behaviour, renormalisation when local fields are
  missing, tussenvoegsel-aware surname similarity.
- `test_names.py` (28 cases): plain / comma / patronymic
  combinations, compound surnames, Dutch particles, alias
  parens, solo-given pre-1811 form.

Connectors have no automated tests — they're exercised against
live endpoints during development. A smoke test lives in the
README commands section.

## Key design decisions

1. **No pip dependencies.** GRAMPS ships a bundled Python; a
   zero-install plugin drops in for any user. All third-party
   HTTP goes through stdlib `urllib.request`.
2. **Per-field merge, not whole-record merge.** The candidate
   set is noisy — wrong name but right event, or right dates
   but wrong spelling. Checkbox-per-field forces the user to
   confirm each piece of data individually.
3. **Citations on every merge.** Every field written includes
   the archive URL on the citation's page field, so provenance
   is never lost.
4. **Cache by normalised key.** Names are lowercased and
   stripped before hashing; `Jan Janssen` and `jan  janssen`
   share a cache row.
5. **Year window in addition to year filter.** The connector
   sees the plausible lifespan (`birth ±10/+100`) so we get
   candidate death deeds *and* birth deeds in one query,
   without triggering false-negatives on people dated by a
   single event.
6. **Top-N per person, not global top-N.** Every person gets
   a chance to show up in the tree — we don't let one well-
   documented person flood the result set.

## Performance

Typical numbers on a laptop against a 500-person database:

- First scan: ~1s per person (HTTP-bound, 3 connectors × ~300ms).
- Second scan of same people: ~10ms per person (cache hit).
- Memory: tree grows linearly with candidate count; for 500
  people × 5 candidates = 2500 rows, held in memory, well
  under 50 MB.

## Dependencies

- GRAMPS 6.0 (GTK 3, `gramps.gen.lib`, `gramps.gen.db.DbTxn`,
  `gramps.gui.managedwindow.ManagedWindow`, `gramps.gen.config`).
- Python 3 stdlib (`sqlite3`, `urllib`, `json`, `ssl`,
  `threading`, `dataclasses`, `difflib`, `re`).
- No pip packages. `certifi` is probed but not required.

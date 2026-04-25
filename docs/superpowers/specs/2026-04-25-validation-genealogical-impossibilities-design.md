# Genealogical Impossibility Validation in GrampsSearch — Design

**Date:** 2026-04-25
**Status:** Approved (brainstorm complete, plan pending)
**Target version:** 0.5.0

## Problem

GrampsSearch currently merges external archive data into the GRAMPS database
without checking whether the proposed change is genealogically possible.
Users can introduce death-before-birth events, children born after their
father's death, implausibly young or old parents, and similar impossibilities
just by ticking a checkbox. The sibling plugin GrampsClean detects these
classes of problem after the fact, but by then the data is already merged
and a citation is attached.

## Goal

Catch genealogical impossibilities at two points before they enter the
database:

1. At candidate rank time, drop candidates that are chronologically
   impossible relative to the local person and their already-known
   relatives.
2. At merge time, surface remaining issues inline in the merge dialog and
   gate the Merge button on configurable severity thresholds.

The implementation must reuse the rule definitions already shipping in
GrampsClean v0.4 so the two plugins stay consistent.

## Non-goals

- No full-database scan per merge. The cost would dominate the user-facing
  flow and GrampsClean already covers full-DB audits.
- No detection of duplicate birth/death events (R03/R04). The existing
  per-field merge UI defaults to ticking only empty fields, which prevents
  duplicates by construction.
- No overlapping marriages (R14) or circular ancestry (R15). Both require
  a full-DB snapshot and neither is exposed by single-merge data.
- No auto-correction or suggested fixes. The validator flags; the user
  decides.

## Decisions log

The decisions below were locked during brainstorming and drive the
implementation.

| Q | Decision | Rationale |
|---|---|---|
| Q1 | Pre-merge per-candidate (A) + pre-scan filter (C) | Two cheap checkpoints; no full-DB rescan |
| Q2 | Per-severity prefs toggle (D) | Default block Errors, warn Warnings, both user-overridable |
| Q3 | Vendor copy from GrampsClean v0.4 (D) | Header-comment sync marker; extract to shared package later if both plugins co-evolve |
| Q4 | Pre-scan rules a+b+c, drop on Error (C) | Errors-only at rank time; warnings reserved for merge dialog |
| Q5 | Banner + per-row icons + live re-validate on toggle (C) | Two info channels; honest Merge-button state |
| Q6 | Independent prefs in GrampsSearch Settings dialog (D) | Decouples plugins; avoids cross-plugin key drift |
| Q7 | Subject + imported relatives vs subject + vs existing DB relatives (C) | Uses data already collected for merge; no extra lookups |

## Architecture

One new module — `validation.py` — wrapping a vendored copy of the rule
engine from GrampsClean v0.4 `tab_impossibilities.py`. The engine remains
pure Python and operates on a synthetic snapshot dictionary in the same
shape `tab_impossibilities.run_rules` consumes.

Two public functions:

| Function | Called from | Snapshot scope |
|---|---|---|
| `validate_candidate(local, cand, thresholds)` | scan worker after `filter_and_rank` | one synthetic person fusing `local` + `cand` |
| `validate_merge(local, selected, neighborhood, thresholds)` | merge dialog (live) and just before commit | subject + existing relatives + imported relatives + new spouse family |

`local` is the dict produced by `db.GrampsDb.person_summary`. `cand` is an
`ExternalPerson`. `selected` is the dict already passed to
`db.merge_fields`. `neighborhood` is `local`'s relatives (parents,
spouses, children) — already populated by `person_summary`.

## Modules and changes

### New: `validation.py`

```
# Synced from GrampsClean v0.4 tab_impossibilities.py — keep in step.
```

Exports:

- `_extract_year(text) -> int|None` — regex `\b(\d{3,4})\b`, first match.
  Tolerates `"circa 1850"`, `"~1750"`, `"abt. 1700"`, ranges
  (`"1820–1825"` returns 1820), empty / None.
- `_before(a, b)` — verbatim from GrampsClean.
- `_overlaps(f1, f2)` — verbatim from GrampsClean. Unused for the
  validate-merge entry point but kept for future use and to minimise
  drift from upstream.
- `_synthesize_snapshot_candidate(local, cand)` — single-person
  snapshot.
- `_synthesize_snapshot_merge(local, selected, neighborhood)` —
  multi-person snapshot, see snapshot section below.
- `run_rules_subset(snapshot, thresholds, rule_ids)` — gated copy of
  GrampsClean `run_rules`; only emits findings whose `rule_id` is in
  `rule_ids`.
- `validate_candidate(local, cand, thresholds)` — runs
  `{R01, R07, R08, R09}` on the candidate snapshot, returns finding
  list. R12/R13 are intentionally excluded: candidates carry no
  marriage data, so the rules could never fire here, and including
  them would mislead future readers.
- `validate_merge(local, selected, neighborhood, thresholds)` — runs
  `{R01, R02, R07, R08, R09, R10, R11, R12, R13}` on the merge snapshot.

### Synthetic snapshot shape

Synthetic handles use stable string prefixes so the UI mapping layer can
recover the source row:

- `"local"` — subject person
- `"local_father"`, `"local_mother"` — already in DB
- `"local_spouse_<i>"`, `"local_child_<i>"` — already in DB
- `"new_father"`, `"new_mother"`, `"new_spouse"`, `"new_child_<i>"` —
  imported from the merge

A synthetic family with handle `"local_marriage"` joins `"local"` to
`"new_spouse"` when the merge imports a spouse, holding the
`marriage_date` if supplied. Children imported alongside a spouse hang
off this family; otherwise they hang off the existing first family.

### Finding shape

Extends the GrampsClean shape with one new key:

```python
{
  "rule_id": "R07",
  "rule_name": "Child born before parent",
  "severity": "Error",
  "detail": "Child born 1820, mother born 1830",
  "field": "birth" | "death" | "father" | "mother" | "spouse" | "child:<i>" | None,
}
```

`field` is set by the synthesizer based on which synthetic-handle row
generated the finding, and lets `_revalidate` highlight the correct
checkbox row.

### Modified: `prefs.py`

Register seven new keys under `grampssearch.validation.`:

| Key | Type | Default |
|---|---|---|
| `block_errors` | bool | True |
| `warn_warnings` | bool | True |
| `father_postdeath_years` | int | 1 |
| `mother_min_age` | int | 12 |
| `father_min_age` | int | 13 |
| `mother_max_age` | int | 60 |
| `father_max_age` | int | 90 |

Helpers:

- `get_validation_thresholds()` returns a dict with the five threshold
  keys named exactly as GrampsClean's `run_rules` expects.
- `get_validation_behavior()` returns `(block_errors: bool,
  warn_warnings: bool)`.

`PreferencesDialog` gets a new collapsed `Gtk.Expander` labelled
"Validation" beneath the existing settings, containing two checkboxes
and five `Gtk.SpinButton`s.

### Modified: `db.py`

`GrampsDb.person_summary` already returns parent/spouse/child summaries
but only `children` carry a `birth` year. Extend `_person_name_summary`
to optionally return `birth_year` and `death_year`, and update the
parent and spouse callers to populate them. One extra
`get_event_from_handle` per relative — cheap and main-thread.

### Modified: `ui.py SearchBox`

- `_scan_worker`: after `filter_and_rank`, call
  `validate_candidate(local, cand, thresholds)` for each candidate.
  Drop candidates with any Error finding. Log dropped count per person
  to the existing debug log via `_log("[validate] dropped N
  candidates for person X")`.
- New attribute `self._validation_banner` — a `Gtk.Label` with
  `set_use_markup(True)`, packed above the detail grid.
- `_rebuild_detail`:
  - Add an icon column at grid column 0 (`Gtk.Image` placeholder per
    row).
  - After grid built, call `_revalidate()`.
  - Each per-field checkbox connects `"toggled"` to
    `self._on_field_toggled`.
- `_on_field_toggled` calls `_revalidate()`.
- `_revalidate()`:
  1. Read current checkbox states; build the same `selected` dict
     `_on_merge` would.
  2. Call `validate_merge(local, selected, neighborhood, thresholds)`.
  3. Update the banner: bold-prefixed summary (`<b>2 issues:</b>
     ...`) coloured red for Error, orange for Warning.
  4. For each finding, look up its `field` in a row-map populated
     during grid construction and set the appropriate stock icon
     (`dialog-error` / `dialog-warning`) with a tooltip carrying the
     finding's `detail`.
  5. Set Merge button sensitivity =
     `not (block_errors and any_errors)`.
- `_on_merge`:
  - Re-run `validate_merge` defensively as a final pass.
  - If Errors and `block_errors`, set status label, do not commit.
  - If Warnings and `warn_warnings`, show a `Gtk.MessageDialog`
    listing the warnings with Cancel / Merge anyway.
  - Otherwise commit unchanged via `db.merge_fields`.

## Data flow end-to-end

1. **User opens GrampsSearch** — unchanged.
2. **Scan worker per person** — connectors run, candidates ranked, then
   `validate_candidate` filters Errors out (NEW).
3. **Tree populates** — only chronologically-plausible candidates appear.
4. **User selects a candidate** — `_rebuild_detail` builds the grid then
   calls `_revalidate` (NEW). Banner and icons reflect current ticked
   state.
5. **User toggles a checkbox** — `_revalidate` re-runs (NEW). Banner /
   icons / Merge sensitivity update live.
6. **User clicks Merge** — final `validate_merge` (NEW). Behavior gated
   by `block_errors` / `warn_warnings` prefs.
7. **`db.merge_fields` commits** — unchanged.

## Error handling

`validation.py` is pure Python and not expected to raise. Call sites in
`ui.py` and `_scan_worker` wrap the calls in `try/except Exception` and
on failure log to the debug file then skip validation for that
candidate or merge — the tool degrades to the current behavior rather
than blocking the user.

`_extract_year` returns None for any unparseable input. Rules that
receive None dates already short-circuit cleanly in the GrampsClean
engine — verified during the vendor copy.

## Testing

`tests/test_validation.py` — stdlib `unittest`, no GRAMPS dependency.
Mirrors the structure of the existing `test_matcher.py` and
`test_names.py`.

Cases:

- `test_year_extraction` — `"1850"`, `"circa 1850"`, `"~1750"`,
  `"1820–1825"`, `""`, `None`, `"abt. 1700"`.
- `test_validate_candidate_self_chronology` — candidate with death
  before birth → R01.
- `test_validate_candidate_local_birth_vs_cand_death` — local birth
  1900, cand death 1850 → R01.
- `test_validate_candidate_father_postdeath` — local has father died
  1840, candidate proposes subject birth 1850 → R08.
- `test_validate_candidate_excludes_warnings` — local mother born
  1830, cand proposes subject birth 1840 → R10 Warning is **not** in
  the candidate-stage findings.
- `test_validate_candidate_passes_clean` — plausible candidate →
  empty list.
- `test_validate_merge_imported_father_death_vs_subject_birth` —
  selected.family.father with death 1820, subject birth 1850 → R08.
- `test_validate_merge_imported_spouse_age_at_marriage` — imported
  spouse born 1850, marriage 1855 → R12.
- `test_validate_merge_imported_child_after_subject_death` — subject
  death 1830, imported child born 1840 → R09.
- `test_validate_merge_warning_finding_field_set` — assert `field`
  key is set correctly per finding.
- `test_thresholds_override_default` — `mother_max_age=80` allows a
  75yo mother.
- `test_finding_field_mapping` — birth / death / father / mother /
  spouse / child:N strings produced.

Manual UAT (after sync to plugins folder + GRAMPS restart):

1. Scan a person; verify dropped-candidate count appears in debug log.
2. Open candidate with no issues → no banner, Merge enabled.
3. Open candidate with Error → red banner, red icon next to violating
   row, Merge greyed.
4. Toggle the violating checkbox off → banner clears, Merge re-enabled.
5. Open candidate with Warning only → orange banner, Merge enabled,
   click Merge → confirm dialog.
6. Settings → Validation expander → uncheck "Block on Errors" →
   reopen, Error candidates now mergeable with confirm.
7. Threshold spinbuttons persist across GRAMPS restart.
8. Family-import cases: tick imported father with death year before
   subject birth → flag.

## Rollout

- Single PR, version bump 0.4.1 → 0.5.0.
- README "Features" gains a bullet describing pre-merge validation.
- ARCHITECTURE.md gains a `### validation.py` subsection and a new
  step in the data-flow numbered list.
- Debug log gets `[validate]` lines mirroring the existing `[cache]`
  style.

## Open questions

None — all design questions resolved during brainstorming.

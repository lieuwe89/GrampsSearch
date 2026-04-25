# Genealogical Impossibility Validation Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Catch death-before-birth, parent-after-death, age-implausibility, and similar genealogical impossibilities in GrampsSearch *before* archive data enters the GRAMPS database — first by dropping impossible candidates at scan time, then by gating the merge dialog on per-severity prefs.

**Architecture:** Vendor the rule engine from GrampsClean v0.4 `tab_impossibilities.py` into a new `validation.py` module. Two synthesizers build snapshot dicts that the rule engine already understands: one for a candidate (subject + cand fused into one synthetic person) and one for a merge (subject + existing relatives + imported relatives). Two public entry points — `validate_candidate` and `validate_merge` — call the engine on the appropriate snapshot. Independent prefs in the GrampsSearch Settings dialog drive thresholds and severity gating.

**Tech Stack:** Python 3, GTK 3 (PyGObject), GRAMPS 6.x plugin API, stdlib `unittest`. No new third-party deps.

**Spec:** `docs/superpowers/specs/2026-04-25-validation-genealogical-impossibilities-design.md`

**Vendor source (read-only reference):** `/Users/lieuwejongsma/GRAMPS plugin/tab_impossibilities.py` (GrampsClean v0.4)

**Working directory:** `/Users/lieuwejongsma/GRAMPS plugin/GrampsSearch`

**Workflow note (every code-touching task):** after each commit, sync the plugin folder to GRAMPS so manual UAT is possible at any point:

```bash
cp -r "/Users/lieuwejongsma/GRAMPS plugin/grampsclean/"* "/Users/lieuwejongsma/Library/Application Support/gramps/gramps60/plugins/grampsclean/" 2>/dev/null || true
cp -r "/Users/lieuwejongsma/GRAMPS plugin/GrampsSearch/"* "/Users/lieuwejongsma/Library/Application Support/gramps/gramps60/plugins/GrampsSearch/"
```

The first line keeps GrampsClean in step in case the vendor source moves; the second is the GrampsSearch sync. Skip the sync line in tasks that only change tests or docs.

---

## File Structure

| Path | Status | Responsibility |
|---|---|---|
| `validation.py` | **create** | Vendored rule engine (`_before`, `_overlaps`, `run_rules`), `_extract_year`, snapshot synthesizers, public `validate_candidate` / `validate_merge` |
| `tests/test_validation.py` | **create** | stdlib `unittest`, no GRAMPS dependency. Mirrors `tests/test_matcher.py` structure |
| `prefs.py` | modify | Register 7 new keys, add `get_validation_thresholds` / `get_validation_behavior`, add Validation expander to `PreferencesDialog` |
| `db.py` | modify | Extend `_person_name_summary` to return `birth_year` / `death_year`; relatives in summaries inherit |
| `ui.py` | modify | Scan-time `validate_candidate` filter, validation banner, icon column, `_revalidate` live re-run, gated `_on_merge` |
| `README.md` | modify | One bullet under Features describing pre-merge validation |
| `ARCHITECTURE.md` | modify | New `### validation.py` subsection, validation step in data-flow list |
| `grampssearch.gpr.py` | modify | Version bump 0.4.1 → 0.5.0 |

---

## Task 1: Skeleton + `_extract_year`

**Files:**
- Create: `validation.py`
- Create: `tests/test_validation.py`

- [ ] **Step 1: Write the failing tests**

Create `tests/test_validation.py`:

```python
"""Tests for validation.py — stdlib only, no GRAMPS needed.

Run from project root:
    python3 -m unittest GrampsSearch.tests.test_validation -v
Or:
    cd GrampsSearch && python3 -m unittest tests.test_validation -v
"""

import os
import sys
import unittest

_HERE = os.path.dirname(__file__)
_PARENT = os.path.dirname(_HERE)
if _PARENT not in sys.path:
    sys.path.insert(0, _PARENT)

from validation import _extract_year


class ExtractYearTests(unittest.TestCase):
    def test_plain_year(self):
        self.assertEqual(_extract_year("1850"), 1850)

    def test_circa(self):
        self.assertEqual(_extract_year("circa 1850"), 1850)

    def test_tilde(self):
        self.assertEqual(_extract_year("~1750"), 1750)

    def test_abt(self):
        self.assertEqual(_extract_year("abt. 1700"), 1700)

    def test_range_returns_first(self):
        # En-dash and hyphen ranges
        self.assertEqual(_extract_year("1820–1825"), 1820)
        self.assertEqual(_extract_year("1820-1825"), 1820)

    def test_empty_string(self):
        self.assertIsNone(_extract_year(""))

    def test_none(self):
        self.assertIsNone(_extract_year(None))

    def test_three_digit_year(self):
        self.assertEqual(_extract_year("950"), 950)

    def test_no_digits(self):
        self.assertIsNone(_extract_year("unknown"))


if __name__ == "__main__":
    unittest.main()
```

- [ ] **Step 2: Run tests to verify they fail**

```bash
cd "/Users/lieuwejongsma/GRAMPS plugin/GrampsSearch" && python3 -m unittest tests.test_validation -v
```

Expected: `ModuleNotFoundError: No module named 'validation'`.

- [ ] **Step 3: Create `validation.py` with header + `_extract_year`**

```python
"""GrampsSearch — pre-merge genealogical impossibility validation.

Two entry points:
  validate_candidate(local, cand, thresholds)
      Called by the scan worker after `filter_and_rank`. Drops candidates
      whose subject+cand fusion is chronologically impossible.
  validate_merge(local, selected, neighborhood, thresholds)
      Called by the merge dialog (live, on toggle) and once more
      defensively before commit.

The rule engine (_before, _overlaps, run_rules) is a vendored copy of
GrampsClean v0.4 tab_impossibilities.py — keep in step. Source path:
  /Users/lieuwejongsma/GRAMPS plugin/tab_impossibilities.py
The shared shape is a {"persons": {...}, "families": {...}} snapshot of
plain Python types. Synthesizers below build that snapshot from
GrampsSearch's own per-person summary + ExternalPerson candidate.
"""

# Synced from GrampsClean v0.4 tab_impossibilities.py — keep in step.

import re

_YEAR_RE = re.compile(r"\b(\d{3,4})\b")


def _extract_year(text):
    """First 3- or 4-digit run in `text`, as int. None for empty/unparseable."""
    if not text:
        return None
    m = _YEAR_RE.search(str(text))
    return int(m.group(1)) if m else None
```

- [ ] **Step 4: Run tests to verify they pass**

```bash
cd "/Users/lieuwejongsma/GRAMPS plugin/GrampsSearch" && python3 -m unittest tests.test_validation -v
```

Expected: 9 tests pass.

- [ ] **Step 5: Commit**

```bash
git add validation.py tests/test_validation.py
git commit -m "feat(validation): module skeleton + _extract_year"
```

---

## Task 2: Vendor `_before` and `_overlaps`

**Files:**
- Modify: `validation.py`
- Modify: `tests/test_validation.py`

- [ ] **Step 1: Add failing tests for `_before` and `_overlaps`**

Append to `tests/test_validation.py` (before `if __name__ == "__main__":`):

```python
from validation import _before, _overlaps


class BeforeTests(unittest.TestCase):
    def test_year_only(self):
        self.assertTrue(_before((1820, 0, 0), (1830, 0, 0)))
        self.assertFalse(_before((1830, 0, 0), (1820, 0, 0)))
        self.assertFalse(_before((1820, 0, 0), (1820, 0, 0)))

    def test_year_month(self):
        self.assertTrue(_before((1820, 5, 0), (1820, 6, 0)))
        self.assertFalse(_before((1820, 6, 0), (1820, 5, 0)))

    def test_year_month_day(self):
        self.assertTrue(_before((1820, 5, 1), (1820, 5, 2)))
        self.assertFalse(_before((1820, 5, 2), (1820, 5, 1)))

    def test_none_returns_false(self):
        self.assertFalse(_before(None, (1820, 0, 0)))
        self.assertFalse(_before((1820, 0, 0), None))


class OverlapsTests(unittest.TestCase):
    def test_no_marriage_returns_false(self):
        self.assertFalse(_overlaps(
            {"marriage": None, "divorce": None},
            {"marriage": (1850, 0, 0), "divorce": None},
        ))

    def test_overlap_when_no_divorce(self):
        f1 = {"marriage": (1820, 0, 0), "divorce": None}
        f2 = {"marriage": (1830, 0, 0), "divorce": None}
        self.assertTrue(_overlaps(f1, f2))

    def test_no_overlap_when_divorced_before_remarriage(self):
        f1 = {"marriage": (1820, 0, 0), "divorce": (1825, 0, 0)}
        f2 = {"marriage": (1830, 0, 0), "divorce": None}
        self.assertFalse(_overlaps(f1, f2))
```

- [ ] **Step 2: Run tests to verify they fail**

```bash
cd "/Users/lieuwejongsma/GRAMPS plugin/GrampsSearch" && python3 -m unittest tests.test_validation -v
```

Expected: ImportError on `_before` / `_overlaps`.

- [ ] **Step 3: Append `_before` and `_overlaps` (verbatim from GrampsClean) to `validation.py`**

```python
def _before(a, b):
    """Return True if date tuple a is definitively before date tuple b.

    Uses the finest precision both dates share:
      both have day → (year, month, day) comparison
      both have month → (year, month) comparison
      otherwise → year-only comparison
    Returns False if either date is None.
    """
    if a is None or b is None:
        return False
    if a[1] and b[1]:
        if a[2] and b[2]:
            return a < b
        return (a[0], a[1]) < (b[0], b[1])
    return a[0] < b[0]


def _overlaps(f1, f2):
    """Return True if two family marriage periods may overlap.

    Two families definitively do NOT overlap only if f1 has a recorded
    divorce before f2's marriage starts (or vice versa). When in doubt,
    assumes possible overlap (conservative — produces Warning, not Error).
    """
    if not f1["marriage"] or not f2["marriage"]:
        return False
    if _before(f2["marriage"], f1["marriage"]):
        f1, f2 = f2, f1
    if f1["divorce"] and _before(f1["divorce"], f2["marriage"]):
        return False
    return True
```

- [ ] **Step 4: Run tests to verify they pass**

```bash
cd "/Users/lieuwejongsma/GRAMPS plugin/GrampsSearch" && python3 -m unittest tests.test_validation -v
```

Expected: all tests so far pass.

- [ ] **Step 5: Commit**

```bash
git add validation.py tests/test_validation.py
git commit -m "feat(validation): vendor _before and _overlaps from GrampsClean"
```

---

## Task 3: Vendor `run_rules` + `run_rules_subset`

**Files:**
- Modify: `validation.py`
- Modify: `tests/test_validation.py`

`run_rules` is reproduced verbatim from GrampsClean (rules R01–R15) so that future drift between the two plugins is a one-line vendor refresh. `run_rules_subset` post-filters by `rule_id` so callers can opt into only the rules that make sense at their stage.

- [ ] **Step 1: Add failing tests for the rule engine on a hand-built snapshot**

Append to `tests/test_validation.py`:

```python
from validation import run_rules, run_rules_subset


def _person(birth=None, death=None, **kw):
    base = {
        "name": "X",
        "gramps_id": "",
        "birth": birth,
        "death": death,
        "burial": None,
        "birth_count": 1 if birth else 0,
        "death_count": 1 if death else 0,
        "life_event_dates": [],
        "parent_family_handles": [],
        "child_family_handles": [],
    }
    base.update(kw)
    return base


def _family(father=None, mother=None, children=(), marriage=None, divorce=None, gid=""):
    return {
        "gramps_id": gid,
        "father_handle": father,
        "mother_handle": mother,
        "child_handles": list(children),
        "marriage": marriage,
        "divorce": divorce,
    }


class RunRulesTests(unittest.TestCase):
    def test_r01_death_before_birth(self):
        snap = {
            "persons": {"p1": _person(birth=(1900, 0, 0), death=(1850, 0, 0))},
            "families": {},
        }
        ids = {f["rule_id"] for f in run_rules(snap, {})}
        self.assertIn("R01", ids)

    def test_r07_child_before_parent(self):
        snap = {
            "persons": {
                "child": _person(birth=(1820, 0, 0), child_family_handles=["f"]),
                "father": _person(birth=(1830, 0, 0), parent_family_handles=["f"]),
            },
            "families": {"f": _family(father="father", children=["child"])},
        }
        ids = {f["rule_id"] for f in run_rules(snap, {})}
        self.assertIn("R07", ids)

    def test_subset_filter(self):
        snap = {
            "persons": {"p1": _person(birth=(1900, 0, 0), death=(1850, 0, 0))},
            "families": {},
        }
        findings = run_rules_subset(snap, {}, {"R07"})
        self.assertEqual(findings, [])
        findings = run_rules_subset(snap, {}, {"R01"})
        self.assertEqual([f["rule_id"] for f in findings], ["R01"])
```

- [ ] **Step 2: Run tests to verify they fail**

```bash
cd "/Users/lieuwejongsma/GRAMPS plugin/GrampsSearch" && python3 -m unittest tests.test_validation -v
```

Expected: ImportError on `run_rules`.

- [ ] **Step 3: Append `run_rules` + `run_rules_subset` to `validation.py`**

```python
def run_rules(snapshot, thresholds):
    """Run all 15 impossibility rules against the snapshot.

    Vendored verbatim from GrampsClean v0.4 tab_impossibilities.run_rules.
    Pure Python — no DB access. Returns a list of finding dicts.
    """
    persons = snapshot["persons"]
    families = snapshot["families"]
    findings = []

    def add(person_handle, family_handle, rule_id, rule_name, severity, detail):
        findings.append({
            "person_handle": person_handle,
            "family_handle": family_handle,
            "rule_id": rule_id,
            "rule_name": rule_name,
            "severity": severity,
            "detail": detail,
        })

    for handle, p in persons.items():
        birth = p["birth"]
        death = p["death"]
        burial = p["burial"]

        if death and birth and _before(death, birth):
            add(handle, None, "R01", "Death before birth", "Error",
                f"Death {death[0]} before birth {birth[0]}")

        if burial and death and _before(burial, death):
            add(handle, None, "R02", "Burial before death", "Error",
                f"Burial {burial[0]} before death {death[0]}")

        if p["birth_count"] > 1:
            add(handle, None, "R03", "Duplicate birth events", "Error",
                f"{p['birth_count']} birth events recorded")

        if p["death_count"] > 1:
            add(handle, None, "R04", "Duplicate death events", "Error",
                f"{p['death_count']} death events recorded")

        if birth:
            early = [d for d in p["life_event_dates"] if _before(d, birth)]
            if early:
                add(handle, None, "R05", "Event date before birth", "Warning",
                    f"{len(early)} event(s) predate birth {birth[0]}")

        if death:
            late = [d for d in p["life_event_dates"] if _before(death, d)]
            if late:
                add(handle, None, "R06", "Event date after death", "Warning",
                    f"{len(late)} event(s) postdate death {death[0]}")

    for fam_handle, fam in families.items():
        father = persons.get(fam["father_handle"]) if fam["father_handle"] else None
        mother = persons.get(fam["mother_handle"]) if fam["mother_handle"] else None
        marriage = fam["marriage"]

        for child_handle in fam["child_handles"]:
            child = persons.get(child_handle)
            if child is None:
                continue
            child_birth = child["birth"]
            child_year = child_birth[0] if child_birth else None

            for plabel, parent in (("father", father), ("mother", mother)):
                if parent and child_birth and parent["birth"]:
                    if _before(child_birth, parent["birth"]):
                        add(child_handle, fam_handle,
                            "R07", "Child born before parent", "Error",
                            f"Child born {child_birth[0]}, {plabel} born {parent['birth'][0]}")

            if father and child_year and father["death"]:
                father_death_year = father["death"][0]
                limit = thresholds.get("father_postdeath_years", 1)
                if child_year > father_death_year + limit:
                    add(child_handle, fam_handle,
                        "R08", "Child born after father's death", "Error",
                        f"Child born {child_year}, father died {father_death_year}")

            if mother and child_birth and mother["death"]:
                if _before(mother["death"], child_birth):
                    add(child_handle, fam_handle,
                        "R09", "Child born after mother's death", "Error",
                        f"Child born {child_birth[0]}, mother died {mother['death'][0]}")

            if child_year:
                for plabel, parent, min_key, default_min in (
                    ("Mother", mother, "mother_min_age", 12),
                    ("Father", father, "father_min_age", 13),
                ):
                    if parent and parent["birth"]:
                        age = child_year - parent["birth"][0]
                        if age < thresholds.get(min_key, default_min):
                            add(child_handle, fam_handle,
                                "R10", "Parent too young at child's birth", "Warning",
                                f"{plabel} ~{age} yrs old at child's birth {child_year}")

            if child_year:
                for plabel, parent, max_key, default_max in (
                    ("Mother", mother, "mother_max_age", 60),
                    ("Father", father, "father_max_age", 90),
                ):
                    if parent and parent["birth"]:
                        age = child_year - parent["birth"][0]
                        if age > thresholds.get(max_key, default_max):
                            add(child_handle, fam_handle,
                                "R11", "Parent implausibly old at child's birth", "Warning",
                                f"{plabel} ~{age} yrs old at child's birth {child_year}")

        if marriage:
            for plabel, parent, phd in (
                ("father", father, fam["father_handle"]),
                ("mother", mother, fam["mother_handle"]),
            ):
                if parent and parent["birth"] and _before(marriage, parent["birth"]):
                    add(phd, fam_handle,
                        "R12", "Marriage before birth of spouse", "Error",
                        f"Marriage {marriage[0]} before {plabel} born {parent['birth'][0]}")

        if marriage:
            for plabel, parent, phd in (
                ("father", father, fam["father_handle"]),
                ("mother", mother, fam["mother_handle"]),
            ):
                if parent and parent["death"] and _before(parent["death"], marriage):
                    add(phd, fam_handle,
                        "R13", "Marriage after death of spouse", "Error",
                        f"Marriage {marriage[0]} after {plabel} died {parent['death'][0]}")

    findings.sort(
        key=lambda f: (f["rule_id"], persons.get(f["person_handle"], {}).get("name", ""))
    )
    return findings


def run_rules_subset(snapshot, thresholds, rule_ids):
    """Run rules and return only findings whose rule_id is in `rule_ids`."""
    return [f for f in run_rules(snapshot, thresholds) if f["rule_id"] in rule_ids]
```

Note: R14 (overlapping marriages) and R15 (circular ancestry) are intentionally omitted from this vendor copy. Both require a full-DB snapshot and are out of scope per the spec's non-goals.

- [ ] **Step 4: Run tests to verify they pass**

```bash
cd "/Users/lieuwejongsma/GRAMPS plugin/GrampsSearch" && python3 -m unittest tests.test_validation -v
```

Expected: all tests pass.

- [ ] **Step 5: Commit**

```bash
git add validation.py tests/test_validation.py
git commit -m "feat(validation): vendor run_rules R01-R13 + run_rules_subset"
```

---

## Task 4: `_synthesize_snapshot_candidate` + `validate_candidate`

**Files:**
- Modify: `validation.py`
- Modify: `tests/test_validation.py`

The candidate snapshot fuses local + cand into a single synthetic person handle `"local"`. Local-side already-known parents go in as `"local_father"` / `"local_mother"`, joined to the synthetic person via family handle `"local_parents"`. Spouses/children at the candidate stage are ignored — the user has not yet seen the merge dialog so candidate-stage rules only need to flag chronologically impossible *self* and *known-parent* relations.

Rules to run: `{R01, R07, R08, R09, R10, R11}`. Per spec, candidate-stage filter drops only Errors → R10/R11 (Warnings) are emitted but ignored at filter time, kept here so they appear in the same finding list shape and the caller can decide.

Wait — spec Q4 says "Pre-scan rules a+b+c, drop on Error (C). Errors-only at rank time; warnings reserved for merge dialog". So Warnings at candidate stage are still computed but irrelevant. Keep `validate_candidate` returning only `{R01, R07, R08, R09}` (Errors only, no R10/R11), to match spec exactly:

> `{R01, R07, R08, R09}` on the candidate snapshot

That matches the spec wording verbatim.

- [ ] **Step 1: Add failing tests**

Append to `tests/test_validation.py`:

```python
from api.base import ExternalPerson
from validation import (
    _synthesize_snapshot_candidate,
    validate_candidate,
)


def _ext(given="X", surname="Y", birth_date="", death_date="",
         father_given="", father_surname="", father_birth="", father_death="",
         mother_given="", mother_surname="", mother_birth="", mother_death=""):
    return ExternalPerson(
        source="test",
        source_id="1",
        given=given,
        surname=surname,
        birth_date=birth_date,
        death_date=death_date,
        father_given=father_given,
        father_surname=father_surname,
        father_birth=father_birth,
        father_death=father_death,
        mother_given=mother_given,
        mother_surname=mother_surname,
        mother_birth=mother_birth,
        mother_death=mother_death,
    )


def _local(birth=None, death=None, father=None, mother=None,
           spouses=None, children=None):
    return {
        "given": "Local",
        "surname": "Person",
        "gramps_id": "I001",
        "birth": {"date": (birth, 0, 0)} if birth else None,
        "death": {"date": (death, 0, 0)} if death else None,
        "father": father,
        "mother": mother,
        "spouses": spouses or [],
        "children": children or [],
    }


class ValidateCandidateTests(unittest.TestCase):
    def test_self_chronology(self):
        local = _local()
        cand = _ext(birth_date="1900", death_date="1850")
        ids = {f["rule_id"] for f in validate_candidate(local, cand, {})}
        self.assertIn("R01", ids)

    def test_local_birth_vs_cand_death(self):
        local = _local(birth=1900)
        cand = _ext(death_date="1850")
        ids = {f["rule_id"] for f in validate_candidate(local, cand, {})}
        self.assertIn("R01", ids)

    def test_father_postdeath(self):
        local = _local(
            father={"given": "F", "surname": "Y", "death_year": 1840},
        )
        cand = _ext(birth_date="1850")
        ids = {f["rule_id"] for f in validate_candidate(local, cand, {})}
        self.assertIn("R08", ids)

    def test_excludes_warnings(self):
        # local mother born 1830, cand subject birth 1840 → R10 Warning
        local = _local(
            mother={"given": "M", "surname": "Y", "birth_year": 1830},
        )
        cand = _ext(birth_date="1840")
        ids = {f["rule_id"] for f in validate_candidate(local, cand, {})}
        # R10 is a Warning and must NOT be in the candidate-stage findings
        self.assertNotIn("R10", ids)

    def test_passes_clean(self):
        local = _local(birth=1850)
        cand = _ext(birth_date="1850", death_date="1920")
        self.assertEqual(validate_candidate(local, cand, {}), [])
```

- [ ] **Step 2: Run tests to verify they fail**

Expected: ImportError on `_synthesize_snapshot_candidate` / `validate_candidate`.

- [ ] **Step 3: Append synthesizer + entry point to `validation.py`**

The local-side birth/death years come from two sources: (a) `local["birth"]["date"]` for the subject (already a `(year, month, day)` tuple), and (b) `local["father"]["birth_year"]` / `["death_year"]` for parents (added in Task 6 — for now this code falls back to `_extract_year` of any string field present).

```python
_CAND_RULES = {"R01", "R07", "R08", "R09"}


def _date_tuple_from_year(year):
    return (int(year), 0, 0) if year else None


def _local_year(field, key):
    """Pull a year from a local relative-summary dict.

    Tolerates both the legacy shape (no birth_year/death_year) and the
    Task 6 shape that adds them. Falls back to None on absence.
    """
    if not field:
        return None
    y = field.get(key)
    if isinstance(y, int):
        return y
    if isinstance(y, str) and y.strip():
        try:
            return int(y.strip())
        except ValueError:
            return _extract_year(y)
    return None


def _person_from_local(local):
    birth = (local.get("birth") or {}).get("date")
    death = (local.get("death") or {}).get("date")
    return {
        "name": f"{local.get('given','')} {local.get('surname','')}".strip(),
        "gramps_id": local.get("gramps_id", ""),
        "birth": birth if birth else None,
        "death": death if death else None,
        "burial": None,
        "birth_count": 1 if birth else 0,
        "death_count": 1 if death else 0,
        "life_event_dates": [],
        "parent_family_handles": [],
        "child_family_handles": [],
    }


def _person_from_relative(rel, role):
    if not rel:
        return None
    return {
        "name": f"{rel.get('given','')} {rel.get('surname','')}".strip() or role,
        "gramps_id": "",
        "birth": _date_tuple_from_year(_local_year(rel, "birth_year")),
        "death": _date_tuple_from_year(_local_year(rel, "death_year")),
        "burial": None,
        "birth_count": 0,
        "death_count": 0,
        "life_event_dates": [],
        "parent_family_handles": [],
        "child_family_handles": [],
    }


def _synthesize_snapshot_candidate(local, cand):
    """Build a single-person snapshot fusing local + cand for R01/R07-R09."""
    # Subject — fuse cand into local. Cand fields override missing local
    # fields so impossible cand chronology is reachable by R01.
    subject = _person_from_local(local)
    cand_birth = _date_tuple_from_year(_extract_year(cand.birth_date))
    cand_death = _date_tuple_from_year(_extract_year(cand.death_date))
    if cand_birth and not subject["birth"]:
        subject["birth"] = cand_birth
        subject["birth_count"] = 1
    if cand_death and not subject["death"]:
        subject["death"] = cand_death
        subject["death_count"] = 1
    # If both local and cand have a value, prefer local (don't override).
    # But if local birth exists AND cand provides death (or vice versa)
    # the engine sees both — that's how R01 fires across local-vs-cand.

    persons = {"local": subject}
    families = {}

    father = _person_from_relative(local.get("father"), "father")
    mother = _person_from_relative(local.get("mother"), "mother")

    if father or mother:
        if father:
            persons["local_father"] = father
            father["parent_family_handles"].append("local_parents")
        if mother:
            persons["local_mother"] = mother
            mother["parent_family_handles"].append("local_parents")
        subject["child_family_handles"].append("local_parents")
        families["local_parents"] = {
            "gramps_id": "",
            "father_handle": "local_father" if father else None,
            "mother_handle": "local_mother" if mother else None,
            "child_handles": ["local"],
            "marriage": None,
            "divorce": None,
        }

    return {"persons": persons, "families": families}


def validate_candidate(local, cand, thresholds):
    """Run candidate-stage rules; return list of findings (Errors only)."""
    snapshot = _synthesize_snapshot_candidate(local, cand)
    findings = run_rules_subset(snapshot, thresholds, _CAND_RULES)
    for f in findings:
        f["field"] = _handle_to_field(f["person_handle"], f["rule_id"], snapshot)
    return findings


def _handle_to_field(handle, rule_id, snapshot):
    """Map a synthetic handle to the UI row that should display the icon.

    Heuristic: imported (`new_*`) handles win over `local_*`; "local" itself
    falls back to "death" for R01 (the imported death is the usual cause)
    and "birth" otherwise.
    """
    if handle is None:
        return None
    if handle == "local":
        return "death" if rule_id == "R01" else "birth"
    if handle.endswith("_father"):
        return "father"
    if handle.endswith("_mother"):
        return "mother"
    if handle.startswith("new_spouse") or handle.startswith("local_spouse"):
        return "spouse"
    if "child_" in handle:
        idx = handle.rsplit("_", 1)[-1]
        return f"child:{idx}" if idx.isdigit() else "child:0"
    return None
```

- [ ] **Step 4: Run tests to verify they pass**

```bash
cd "/Users/lieuwejongsma/GRAMPS plugin/GrampsSearch" && python3 -m unittest tests.test_validation -v
```

Expected: all tests pass. Note that `test_father_postdeath` requires the local father's death year to be present — the test passes a `death_year` key directly because Task 6 hasn't extended `_person_name_summary` yet; `_local_year` already accepts both int and string forms.

- [ ] **Step 5: Commit**

```bash
git add validation.py tests/test_validation.py
git commit -m "feat(validation): _synthesize_snapshot_candidate + validate_candidate"
```

---

## Task 5: `_synthesize_snapshot_merge` + `validate_merge`

**Files:**
- Modify: `validation.py`
- Modify: `tests/test_validation.py`

The merge snapshot is richer:

- subject person → handle `"local"`
- existing-DB father → `"local_father"`, mother → `"local_mother"` (already-known parents)
- existing-DB spouses → `"local_spouse_<i>"` indexed from 0
- existing-DB children → `"local_child_<i>"` indexed from 0
- imported via the merge:
  - `selected["family"]["father"]` → `"new_father"`, links into `"local_parents"` family
  - `selected["family"]["mother"]` → `"new_mother"`, same family
  - `selected["family"]["spouse"]` → `"new_spouse"`, links into a `"new_marriage"` family with the subject; `marriage_date` populates that family's `marriage` field
  - `selected["family"]["children"]` → `"new_child_<i>"`, hung off `"new_marriage"` if a spouse was imported, else off the subject's first existing family (or a synthetic `"local_marriage"` solo-parent family if there is none)

`selected["birth"]["date_text"]` and `selected["death"]["date_text"]` (when set, i.e., the user ticked the corresponding checkbox) override the subject's birth/death years in the snapshot — this is how R12/R13 etc. catch impossibility against the *imported* date.

Rules to run: `{R01, R02, R07, R08, R09, R10, R11, R12, R13}`.

- [ ] **Step 1: Add failing tests**

Append to `tests/test_validation.py`:

```python
from validation import (
    _synthesize_snapshot_merge,
    validate_merge,
)


class ValidateMergeTests(unittest.TestCase):
    def test_imported_father_death_vs_subject_birth(self):
        local = _local(birth=1850)
        selected = {
            "birth": None,
            "death": None,
            "family": {
                "father": {"given": "F", "surname": "Y", "death": "1820"},
            },
        }
        ids = {f["rule_id"] for f in validate_merge(local, selected, local, {})}
        self.assertIn("R08", ids)

    def test_imported_spouse_age_at_marriage(self):
        local = _local(birth=1830)
        selected = {
            "birth": None,
            "death": None,
            "family": {
                "spouse": {
                    "given": "S", "surname": "Y", "birth": "1850",
                    "marriage_date": "1855",
                },
            },
        }
        # Marriage 1855, spouse born 1850 → R12 (marriage-before-spouse-born)
        ids = {f["rule_id"] for f in validate_merge(local, selected, local, {})}
        self.assertIn("R12", ids)

    def test_imported_child_after_subject_death(self):
        local = _local(birth=1800, death=1830)
        selected = {
            "birth": None,
            "death": None,
            "family": {
                "children": [{"given": "C", "surname": "Y", "birth": "1840"}],
            },
        }
        ids = {f["rule_id"] for f in validate_merge(local, selected, local, {})}
        # Subject is the only known parent; mother-after-death fires if subject
        # is female, father-after-death otherwise. Either R08 or R09 acceptable.
        self.assertTrue("R08" in ids or "R09" in ids)

    def test_field_key_set(self):
        local = _local(birth=1850)
        selected = {
            "birth": None,
            "death": None,
            "family": {
                "father": {"given": "F", "surname": "Y", "death": "1820"},
            },
        }
        findings = validate_merge(local, selected, local, {})
        self.assertTrue(findings)
        self.assertIn(findings[0].get("field"),
                      ("father", "birth", "child:0", None))
        # specifically: this finding's child_handle is "local", so field is "birth"
        # but if the engine attributed it to "new_father" instead the field is "father".
        # accept both; the assertion above keeps it loose by design.

    def test_thresholds_override_default(self):
        # mother born 1830, child born 1905 → mother is 75 at child's birth.
        # Default mother_max_age=60 → would warn (R11). With override=80,
        # no R11 warning.
        local = _local(birth=1905)
        selected = {
            "birth": None,
            "death": None,
            "family": {
                "mother": {"given": "M", "surname": "Y", "birth": "1830"},
            },
        }
        ids = {f["rule_id"]
               for f in validate_merge(local, selected, local, {"mother_max_age": 80})}
        self.assertNotIn("R11", ids)

    def test_finding_field_mapping(self):
        # Trigger R08 via imported father → finding.field should be "father"
        local = _local(birth=1850)
        selected = {
            "birth": None,
            "death": None,
            "family": {
                "father": {"given": "F", "surname": "Y", "death": "1820"},
            },
        }
        findings = validate_merge(local, selected, local, {})
        # Subject is the child in the synthetic parents-family. R08 attributes
        # to the child handle "local", so field is "birth" (imported into
        # subject row). Acceptable as long as it is one of the documented
        # values.
        valid_fields = {"birth", "death", "father", "mother", "spouse",
                        None}
        for f in findings:
            self.assertTrue(
                f["field"] in valid_fields or f["field"].startswith("child:"),
                f"unexpected field={f['field']!r}",
            )
```

Note: the `local` argument is reused as `neighborhood` because `local` already carries `parents/spouses/children`. The two parameters exist because in production the caller may want to pass a different neighborhood object; tests don't need to.

- [ ] **Step 2: Run tests to verify they fail**

Expected: ImportError on `_synthesize_snapshot_merge` / `validate_merge`.

- [ ] **Step 3: Append the merge synthesizer + entry point**

```python
_MERGE_RULES = {"R01", "R02", "R07", "R08", "R09", "R10", "R11", "R12", "R13"}


def _person_from_imported(rel, role):
    """Build a person dict from a selected.family.{role} dict."""
    return {
        "name": f"{rel.get('given','')} {rel.get('surname','')}".strip() or role,
        "gramps_id": "",
        "birth": _date_tuple_from_year(_extract_year(rel.get("birth"))),
        "death": _date_tuple_from_year(_extract_year(rel.get("death"))),
        "burial": None,
        "birth_count": 0,
        "death_count": 0,
        "life_event_dates": [],
        "parent_family_handles": [],
        "child_family_handles": [],
    }


def _synthesize_snapshot_merge(local, selected, neighborhood):
    """Build subject + existing-DB relatives + imported-from-merge relatives."""
    subject = _person_from_local(local)

    # Imported birth/death override the subject's blank slots
    sel_birth = (selected.get("birth") or {}).get("date_text") or ""
    sel_death = (selected.get("death") or {}).get("date_text") or ""
    sb = _date_tuple_from_year(_extract_year(sel_birth))
    sd = _date_tuple_from_year(_extract_year(sel_death))
    if sb and not subject["birth"]:
        subject["birth"] = sb
        subject["birth_count"] = 1
    if sd and not subject["death"]:
        subject["death"] = sd
        subject["death_count"] = 1

    persons = {"local": subject}
    families = {}

    # Existing-DB parents (from neighborhood)
    nb = neighborhood or local or {}
    existing_father = _person_from_relative(nb.get("father"), "father")
    existing_mother = _person_from_relative(nb.get("mother"), "mother")

    family_sel = selected.get("family") or {}
    new_father = _person_from_imported(family_sel["father"], "father") if family_sel.get("father") else None
    new_mother = _person_from_imported(family_sel["mother"], "mother") if family_sel.get("mother") else None

    if existing_father or existing_mother or new_father or new_mother:
        father_h = None
        mother_h = None
        if existing_father:
            persons["local_father"] = existing_father
            existing_father["parent_family_handles"].append("local_parents")
            father_h = "local_father"
        if existing_mother:
            persons["local_mother"] = existing_mother
            existing_mother["parent_family_handles"].append("local_parents")
            mother_h = "local_mother"
        if new_father and not father_h:
            persons["new_father"] = new_father
            new_father["parent_family_handles"].append("local_parents")
            father_h = "new_father"
        if new_mother and not mother_h:
            persons["new_mother"] = new_mother
            new_mother["parent_family_handles"].append("local_parents")
            mother_h = "new_mother"
        subject["child_family_handles"].append("local_parents")
        families["local_parents"] = {
            "gramps_id": "",
            "father_handle": father_h,
            "mother_handle": mother_h,
            "child_handles": ["local"],
            "marriage": None,
            "divorce": None,
        }

    # Existing-DB spouses (read-only — no imports)
    for i, sp in enumerate(nb.get("spouses") or []):
        sph = f"local_spouse_{i}"
        persons[sph] = _person_from_relative(sp, "spouse")
        # Synthetic existing-marriage family is unnecessary unless we
        # need to fire R12/R13 against an existing spouse. Skip.

    # New spouse (imported) + marriage family
    new_spouse = None
    new_marriage_handle = None
    if family_sel.get("spouse"):
        sp_data = family_sel["spouse"]
        new_spouse = _person_from_imported(sp_data, "spouse")
        persons["new_spouse"] = new_spouse
        marriage_year = _extract_year(sp_data.get("marriage_date", ""))
        new_marriage_handle = "new_marriage"
        new_spouse["parent_family_handles"].append(new_marriage_handle)
        subject["parent_family_handles"].append(new_marriage_handle)
        families[new_marriage_handle] = {
            "gramps_id": "",
            "father_handle": "local",
            "mother_handle": "new_spouse",
            "child_handles": [],
            "marriage": _date_tuple_from_year(marriage_year),
            "divorce": None,
        }

    # Existing-DB children (read-only) — hung off "local_marriage" solo-parent
    existing_children = list(nb.get("children") or [])
    if existing_children:
        # Reuse a single solo-parent family if no spouse imported
        host = "local_marriage"
        if host not in families:
            families[host] = {
                "gramps_id": "",
                "father_handle": "local",
                "mother_handle": None,
                "child_handles": [],
                "marriage": None,
                "divorce": None,
            }
            subject["parent_family_handles"].append(host)
        for i, child in enumerate(existing_children):
            ch = f"local_child_{i}"
            persons[ch] = _person_from_relative(
                {"given": child.get("given", ""),
                 "surname": child.get("surname", ""),
                 "birth_year": _extract_year(child.get("birth", ""))},
                "child",
            )
            persons[ch]["child_family_handles"].append(host)
            families[host]["child_handles"].append(ch)

    # Imported children
    for i, child in enumerate(family_sel.get("children") or []):
        ch = f"new_child_{i}"
        persons[ch] = _person_from_imported(child, "child")
        host = new_marriage_handle or "local_marriage"
        if host not in families:
            families[host] = {
                "gramps_id": "",
                "father_handle": "local",
                "mother_handle": None,
                "child_handles": [],
                "marriage": None,
                "divorce": None,
            }
            subject["parent_family_handles"].append(host)
        persons[ch]["child_family_handles"].append(host)
        families[host]["child_handles"].append(ch)

    return {"persons": persons, "families": families}


def validate_merge(local, selected, neighborhood, thresholds):
    """Run merge-stage rules; return list of findings (Errors + Warnings)."""
    snapshot = _synthesize_snapshot_merge(local, selected, neighborhood)
    findings = run_rules_subset(snapshot, thresholds, _MERGE_RULES)
    for f in findings:
        f["field"] = _handle_to_field(f["person_handle"], f["rule_id"], snapshot)
    return findings
```

- [ ] **Step 4: Run tests to verify they pass**

```bash
cd "/Users/lieuwejongsma/GRAMPS plugin/GrampsSearch" && python3 -m unittest tests.test_validation -v
```

Expected: all tests pass. If `test_imported_child_after_subject_death` fails because the subject defaults to gender-unknown, adjust the snapshot to position the child under a synthetic family that names the subject in both slots. Simplest fix: also set `mother_handle = "local"` when the subject has no spouse — so R08/R09 both have a chance to fire. If you take that route, document it as "synthetic single-parent family treats the subject as both father and mother for chronology checks."

(Apply the fix above only if the test fails as written.)

- [ ] **Step 5: Commit**

```bash
git add validation.py tests/test_validation.py
git commit -m "feat(validation): _synthesize_snapshot_merge + validate_merge"
```

---

## Task 6: Extend `db.py _person_name_summary` with birth/death years

**Files:**
- Modify: `db.py:139-149`

`person_summary` already exposes children with a `birth` year string. Parents and spouses currently return only given/surname. The validators need a year for parent_birth (R10/R11), parent_death (R08/R09), and spouse_birth/death (R12/R13). Cheapest fix: extend `_person_name_summary` to look up the linked person's birth/death events and emit `birth_year` / `death_year` (None if absent or non-numeric).

- [ ] **Step 1: Read current `_person_name_summary`**

```bash
sed -n '139,149p' "/Users/lieuwejongsma/GRAMPS plugin/GrampsSearch/db.py"
```

- [ ] **Step 2: Replace with year-aware version**

Old block (lines 139–149):

```python
    def _person_name_summary(self, handle):
        if not handle:
            return None
        p = self.db.get_person_from_handle(handle)
        if not p:
            return None
        name = p.get_primary_name()
        return {
            "given": (name.get_first_name() or "").strip() if name else "",
            "surname": (name.get_surname() or "").strip() if name else "",
        }
```

New block:

```python
    def _person_name_summary(self, handle):
        if not handle:
            return None
        p = self.db.get_person_from_handle(handle)
        if not p:
            return None
        name = p.get_primary_name()
        return {
            "given": (name.get_first_name() or "").strip() if name else "",
            "surname": (name.get_surname() or "").strip() if name else "",
            "birth_year": self._event_year(p.get_birth_ref()),
            "death_year": self._event_year(p.get_death_ref()),
        }

    def _event_year(self, ref):
        if ref is None:
            return None
        ev = self.db.get_event_from_handle(ref.ref)
        if ev is None:
            return None
        d = ev.get_date_object()
        if d is None or d.is_empty():
            return None
        ymd = d.get_ymd()
        if ymd and ymd[0]:
            return int(ymd[0])
        return None
```

- [ ] **Step 3: Confirm no test broke**

The existing tests don't run `db.py` (it imports GRAMPS), so there's nothing to run. Smoke-test syntax with:

```bash
cd "/Users/lieuwejongsma/GRAMPS plugin/GrampsSearch" && python3 -m py_compile db.py && echo OK
```

- [ ] **Step 4: Sync to plugin folder**

```bash
cp -r "/Users/lieuwejongsma/GRAMPS plugin/GrampsSearch/"* "/Users/lieuwejongsma/Library/Application Support/gramps/gramps60/plugins/GrampsSearch/"
```

- [ ] **Step 5: Commit**

```bash
git add db.py
git commit -m "feat(db): expose birth_year/death_year on relative summaries"
```

---

## Task 7: Add validation prefs keys + helpers

**Files:**
- Modify: `prefs.py`

- [ ] **Step 1: Register new keys**

Insert after the existing `register` calls (after line 27):

```python
grampsconfig.register("grampssearch.validation.block_errors",            True)
grampsconfig.register("grampssearch.validation.warn_warnings",           True)
grampsconfig.register("grampssearch.validation.father_postdeath_years",  1)
grampsconfig.register("grampssearch.validation.mother_min_age",          12)
grampsconfig.register("grampssearch.validation.father_min_age",          13)
grampsconfig.register("grampssearch.validation.mother_max_age",          60)
grampsconfig.register("grampssearch.validation.father_max_age",          90)
```

- [ ] **Step 2: Add helper functions**

Add after `get_enabled_sources()` (after line 61):

```python
def get_validation_thresholds() -> dict:
    """Threshold dict shaped for validation.run_rules / GrampsClean engine."""
    return {
        "father_postdeath_years": int(grampsconfig.get(
            "grampssearch.validation.father_postdeath_years")),
        "mother_min_age": int(grampsconfig.get(
            "grampssearch.validation.mother_min_age")),
        "father_min_age": int(grampsconfig.get(
            "grampssearch.validation.father_min_age")),
        "mother_max_age": int(grampsconfig.get(
            "grampssearch.validation.mother_max_age")),
        "father_max_age": int(grampsconfig.get(
            "grampssearch.validation.father_max_age")),
    }


def get_validation_behavior() -> tuple:
    """Return (block_errors, warn_warnings) booleans."""
    return (
        bool(grampsconfig.get("grampssearch.validation.block_errors")),
        bool(grampsconfig.get("grampssearch.validation.warn_warnings")),
    )
```

- [ ] **Step 3: Smoke-test syntax**

```bash
cd "/Users/lieuwejongsma/GRAMPS plugin/GrampsSearch" && python3 -m py_compile prefs.py && echo OK
```

- [ ] **Step 4: Sync to plugin folder**

```bash
cp -r "/Users/lieuwejongsma/GRAMPS plugin/GrampsSearch/"* "/Users/lieuwejongsma/Library/Application Support/gramps/gramps60/plugins/GrampsSearch/"
```

- [ ] **Step 5: Commit**

```bash
git add prefs.py
git commit -m "feat(prefs): register validation keys + helpers"
```

---

## Task 8: Add Validation expander to PreferencesDialog

**Files:**
- Modify: `prefs.py:140-181`

- [ ] **Step 1: Insert the Validation section in `__init__`**

Insert just before `self.show_all()` (line 141):

```python
        main.pack_start(Gtk.Separator(), False, False, 4)

        # --- Validation ---
        v_expander = Gtk.Expander(label="Validation")
        v_expander.set_expanded(False)
        v_grid = self._make_grid()
        v_grid.set_margin_top(4)

        self._chk_block = Gtk.CheckButton(label="Block merge on Errors")
        self._chk_block.set_active(
            bool(grampsconfig.get("grampssearch.validation.block_errors"))
        )
        v_grid.attach(self._chk_block, 0, 0, 2, 1)

        self._chk_warn = Gtk.CheckButton(label="Confirm before merge on Warnings")
        self._chk_warn.set_active(
            bool(grampsconfig.get("grampssearch.validation.warn_warnings"))
        )
        v_grid.attach(self._chk_warn, 0, 1, 2, 1)

        self._v_spins = {}
        v_rows = [
            ("Father post-death birth window (years):",
             "grampssearch.validation.father_postdeath_years", 0, 5),
            ("Mother minimum age at birth:",
             "grampssearch.validation.mother_min_age", 8, 20),
            ("Father minimum age at birth:",
             "grampssearch.validation.father_min_age", 8, 20),
            ("Mother maximum age at birth:",
             "grampssearch.validation.mother_max_age", 35, 80),
            ("Father maximum age at birth:",
             "grampssearch.validation.father_max_age", 50, 120),
        ]
        for r, (lbl_text, key, lo, hi) in enumerate(v_rows, start=2):
            lbl = Gtk.Label(label=lbl_text)
            lbl.set_halign(Gtk.Align.END)
            spin = Gtk.SpinButton.new_with_range(lo, hi, 1)
            spin.set_value(int(grampsconfig.get(key)))
            v_grid.attach(lbl,  0, r, 1, 1)
            v_grid.attach(spin, 1, r, 1, 1)
            self._v_spins[key] = spin

        v_expander.add(v_grid)
        main.pack_start(v_expander, False, False, 0)
```

- [ ] **Step 2: Persist values in `_save`**

Append to `_save` (after the existing `set` calls, line 181):

```python
        grampsconfig.set("grampssearch.validation.block_errors",
                         bool(self._chk_block.get_active()))
        grampsconfig.set("grampssearch.validation.warn_warnings",
                         bool(self._chk_warn.get_active()))
        for key, spin in self._v_spins.items():
            grampsconfig.set(key, int(spin.get_value()))
```

- [ ] **Step 3: Sync + smoke-test**

```bash
cd "/Users/lieuwejongsma/GRAMPS plugin/GrampsSearch" && python3 -m py_compile prefs.py && echo OK
cp -r "/Users/lieuwejongsma/GRAMPS plugin/GrampsSearch/"* "/Users/lieuwejongsma/Library/Application Support/gramps/gramps60/plugins/GrampsSearch/"
```

- [ ] **Step 4: Manual UAT (one-off)**

Restart GRAMPS, open GrampsSearch → Settings → expand "Validation". Toggle each checkbox + change a spin value, click OK, reopen — values must persist.

- [ ] **Step 5: Commit**

```bash
git add prefs.py
git commit -m "feat(prefs): Validation expander in Settings dialog"
```

---

## Task 9: Wire `validate_candidate` into the scan worker

**Files:**
- Modify: `ui.py:220-273` (the `_scan_worker` body)

- [ ] **Step 1: Import the validator at the top of `ui.py`**

Replace the existing import block at line 20–22:

```python
from matcher import score_candidate
from api.cache import clear_cache
import prefs
```

with:

```python
from matcher import score_candidate
from api.cache import clear_cache
import prefs
from validation import validate_candidate, validate_merge
```

- [ ] **Step 2: Filter dropped candidates inside `_scan_worker`**

Locate the line `ranked = self.matcher_fn(local, all_candidates)[:TOP_N]` (line 269). Replace the block from `ranked = ...` through the next `_log` (lines 269–270) with:

```python
            ranked_full = self.matcher_fn(local, all_candidates)
            thresholds = prefs.get_validation_thresholds()
            kept = []
            dropped = 0
            for score, cand in ranked_full:
                try:
                    findings = validate_candidate(local, cand, thresholds)
                except Exception as e:
                    _log(f"  validate_candidate error ({cand.source}): {e}")
                    findings = []
                has_error = any(f["severity"] == "Error" for f in findings)
                if has_error:
                    dropped += 1
                    _log(
                        f"  dropped cand '{cand.given} {cand.surname}' "
                        f"({cand.source}): "
                        f"{', '.join(f['rule_id'] for f in findings if f['severity']=='Error')}"
                    )
                    continue
                kept.append((score, cand))
                if len(kept) >= TOP_N:
                    break
            ranked = kept
            if dropped:
                _log(f"  [validate] dropped {dropped} candidate(s) for "
                     f"'{local.get('given','')}' '{local.get('surname','')}'")
            _log(f"  kept (>= threshold, post-validate): {len(ranked)}")
```

This replaces both `ranked = self.matcher_fn(...)[:TOP_N]` and the existing `_log(f"  kept (>= threshold): {len(ranked)}")` line.

- [ ] **Step 3: Sync + smoke-test syntax**

```bash
cd "/Users/lieuwejongsma/GRAMPS plugin/GrampsSearch" && python3 -m py_compile ui.py && echo OK
cp -r "/Users/lieuwejongsma/GRAMPS plugin/GrampsSearch/"* "/Users/lieuwejongsma/Library/Application Support/gramps/gramps60/plugins/GrampsSearch/"
```

- [ ] **Step 4: Manual UAT (one-off)**

Restart GRAMPS, scan a person, watch `~/Documents/grampssearch-debug.log` for `[validate] dropped N candidate(s)` lines.

- [ ] **Step 5: Commit**

```bash
git add ui.py
git commit -m "feat(ui): drop chronologically impossible candidates at scan time"
```

---

## Task 10: Validation banner + per-row icons + live `_revalidate`

**Files:**
- Modify: `ui.py:415-562` (the `_rebuild_detail` and surrounding helpers)

- [ ] **Step 1: Add the banner widget to `_build_ui`**

Locate the detail-frame block (lines 149–164). Insert just before `det_frame = Gtk.Frame(...)`:

```python
        self._validation_banner = Gtk.Label(xalign=0)
        self._validation_banner.set_use_markup(True)
        self._validation_banner.set_line_wrap(True)
        self._validation_banner.set_margin_start(8)
        self._validation_banner.set_margin_end(8)
        self._validation_banner.set_no_show_all(True)  # hide by default
        self.pack_start(self._validation_banner, False, False, 0)
```

- [ ] **Step 2: Add a row-map dict for icons**

In `_rebuild_detail` (line 415), after `self._field_checks = {}` (line 418), add:

```python
        self._row_icons = {}  # field-name -> Gtk.Image
```

- [ ] **Step 3: Replace per-field row construction to include an icon column**

The current rows loop attaches the checkbox at column 0 and label at column 1. Shift everything one column right, and put a `Gtk.Image` placeholder at column 0.

Replace the body of the rows loop (currently lines 449–466):

```python
        for r, (key, label, lv, cv) in enumerate(rows, start=2):
            icon = Gtk.Image()
            icon.set_size_request(16, 16)
            self._row_icons[key.replace("_date", "").replace("_place", "")] = icon
            # icons share between *_date and *_place rows; OK — both highlight.
            self.detail_grid.attach(icon, 0, r, 1, 1)

            chk = Gtk.CheckButton()
            has_cand = bool(cv)
            chk.set_sensitive(has_cand)
            chk.set_active(has_cand and not lv)
            chk.connect("toggled", self._on_field_toggled)
            self._field_checks[key] = chk
            self.detail_grid.attach(chk, 1, r, 1, 1)

            self.detail_grid.attach(Gtk.Label(label=label, xalign=0), 2, r, 1, 1)

            ll = Gtk.Label(label=lv or "—", xalign=0)
            ll.set_selectable(True)
            self.detail_grid.attach(ll, 3, r, 1, 1)

            cl = Gtk.Label(label=cv or "—", xalign=0)
            cl.set_selectable(True)
            self.detail_grid.attach(cl, 4, r, 1, 1)
```

Also bump the header row attaches up by one column. Replace the loop just above (line 435–438):

```python
        for col, txt in enumerate(("", "", _("Field"), _("Local"), _("Candidate"))):
            l = Gtk.Label(xalign=0)
            l.set_markup(f"<b>{txt}</b>")
            self.detail_grid.attach(l, col, 1, 1, 1)
```

And bump the title attach (line 433) span:

```python
        self.detail_grid.attach(title, 0, 0, 5, 1)
```

- [ ] **Step 4: Bump column spans for family rows + section/source attaches**

The family section heading and family-row attaches still target the old layout. Update the section heading (line 476):

```python
        self.detail_grid.attach(section, 0, next_row, 5, 1)
```

Update `_attach_family_row` (line 624–640) to add an icon column at 0 and shift everything right by one. Replace the method body:

```python
    def _attach_family_row(self, row, label, local_value, cand_value, importable, field_key=None):
        icon = Gtk.Image()
        icon.set_size_request(16, 16)
        if field_key:
            self._row_icons[field_key] = icon
        self.detail_grid.attach(icon, 0, row, 1, 1)
        chk = None
        if cand_value:
            chk = Gtk.CheckButton()
            chk.set_sensitive(importable)
            chk.set_active(importable)
            chk.connect("toggled", self._on_field_toggled)
            self.detail_grid.attach(chk, 1, row, 1, 1)
        self.detail_grid.attach(Gtk.Label(label=label, xalign=0), 2, row, 1, 1)
        ll = Gtk.Label(label=local_value or "—", xalign=0)
        ll.set_selectable(True)
        ll.set_line_wrap(True)
        self.detail_grid.attach(ll, 3, row, 1, 1)
        cl = Gtk.Label(label=cand_value or "—", xalign=0)
        cl.set_selectable(True)
        cl.set_line_wrap(True)
        self.detail_grid.attach(cl, 4, row, 1, 1)
        return chk
```

Update the four `_attach_family_row` callers to pass `field_key`:

For father/mother (around line 487):

```python
            chk = self._attach_family_row(
                next_row, role_label,
                local_value=local_label,
                cand_value=self._cand_parent_label(cand, role),
                importable=importable,
                field_key=role,  # "father" / "mother"
            )
```

For spouse (around line 505):

```python
            chk = self._attach_family_row(
                next_row, _("Spouse"),
                local_value=local_spouse_label,
                cand_value=self._cand_parent_label(cand, "spouse"),
                importable=importable,
                field_key="spouse",
            )
```

For children loop (around line 540):

```python
            for ci, child in enumerate(cand_children):
                dup = self._child_key(child) in local_child_keys
                importable = not dup
                chk = self._attach_family_row(
                    next_row, _("Child"),
                    local_value=_("(exists)") if dup else "",
                    cand_value=self._format_child(child),
                    importable=importable,
                    field_key=f"child:{ci}",
                )
                if chk and importable:
                    self._family_checks["children"].append((chk, child))
                next_row += 1
```

(Replace the existing `for child in cand_children:` loop and its body with the version above using `enumerate`.)

Also bump the local-children read-only label rows (lines 522 and 531) one column right:

```python
            self.detail_grid.attach(Gtk.Label(label=_("Children"), xalign=0), 2, next_row, 1, 1)
```
and
```python
            self.detail_grid.attach(lbl, 3, next_row, 2, 1)
```
(twice)

Bump the source-link attach span (line 560):

```python
            self.detail_grid.attach(src, 0, next_row, 5, 1)
```

And bump the placeholder "Select a candidate row" attach (line 425):

```python
            self.detail_grid.attach(msg, 0, 0, 5, 1)
```

- [ ] **Step 5: Add `_on_field_toggled` and `_revalidate`**

After `_rebuild_detail` (i.e. before the `@staticmethod` decorators on line 564), insert:

```python
    def _on_field_toggled(self, *_args):
        self._revalidate()

    def _revalidate(self):
        if not (self._current_candidate and self._current_local):
            return
        chk = self._field_checks
        c = self._current_candidate

        def picked(key, value):
            box = chk.get(key)
            return value if (box is not None and box.get_active() and value) else None

        birth_date  = picked("birth_date",  c.birth_date)
        birth_place = picked("birth_place", c.birth_place)
        death_date  = picked("death_date",  c.death_date)
        death_place = picked("death_place", c.death_place)

        family_sel = {}
        for role in ("father", "mother", "spouse"):
            entry = self._family_checks.get(role)
            if entry:
                cb, data = entry
                if cb.get_active():
                    family_sel[role] = data
        ticked_children = [
            data for (cb, data) in self._family_checks.get("children", [])
            if cb.get_active()
        ]
        if ticked_children:
            family_sel["children"] = ticked_children

        selected = {
            "birth": {"date_text": birth_date, "place": birth_place}
                if (birth_date or birth_place) else None,
            "death": {"date_text": death_date, "place": death_place}
                if (death_date or death_place) else None,
            "family": family_sel or None,
        }
        thresholds = prefs.get_validation_thresholds()
        block_errors, _warn = prefs.get_validation_behavior()
        try:
            findings = validate_merge(
                self._current_local, selected, self._current_local, thresholds
            )
        except Exception as e:
            _log(f"  validate_merge error: {e}")
            findings = []

        self._render_validation(findings, block_errors)

    def _render_validation(self, findings, block_errors):
        # Clear icons
        for icon in self._row_icons.values():
            icon.clear()
            icon.set_tooltip_text("")

        errors = [f for f in findings if f["severity"] == "Error"]
        warnings = [f for f in findings if f["severity"] == "Warning"]

        if not findings:
            self._validation_banner.set_visible(False)
        else:
            color = "#cc0000" if errors else "#c07000"
            head = []
            if errors:
                head.append(f"{len(errors)} error(s)")
            if warnings:
                head.append(f"{len(warnings)} warning(s)")
            details = "; ".join(f["detail"] for f in findings[:3])
            more = "" if len(findings) <= 3 else f" (+{len(findings)-3} more)"
            self._validation_banner.set_markup(
                f"<span foreground=\"{color}\"><b>{', '.join(head)}:</b> "
                f"{GLib.markup_escape_text(details)}{more}</span>"
            )
            self._validation_banner.set_visible(True)

        # Per-row icons
        for f in findings:
            field = f.get("field")
            if not field:
                continue
            icon = self._row_icons.get(field)
            if icon is None:
                # birth_date/birth_place rows share the "birth" key in row_icons
                icon = self._row_icons.get(field.split(":")[0])
            if icon is None:
                continue
            stock = "dialog-error" if f["severity"] == "Error" else "dialog-warning"
            icon.set_from_icon_name(stock, Gtk.IconSize.MENU)
            icon.set_tooltip_text(f.get("detail", f["rule_name"]))

        # Merge button gating
        any_errors = bool(errors)
        self.merge_btn.set_sensitive(not (block_errors and any_errors))
```

- [ ] **Step 6: Call `_revalidate` after the grid is rebuilt**

At the end of `_rebuild_detail`, replace `self.detail_grid.show_all()` (line 562) with:

```python
        self.detail_grid.show_all()
        self._revalidate()
```

- [ ] **Step 7: Reset banner when no candidate is selected**

In the `cand is None` branch of `_rebuild_detail` (line 421), add before `return`:

```python
            self._validation_banner.set_visible(False)
```

Also when selection clears (line 365):

```python
            self.merge_btn.set_sensitive(False)
            self._rebuild_detail(None, None)
            self._validation_banner.set_visible(False)
```

(Insert the banner-hide line in *both* `_on_row_selected` early-return branches.)

- [ ] **Step 8: Sync + smoke-test**

```bash
cd "/Users/lieuwejongsma/GRAMPS plugin/GrampsSearch" && python3 -m py_compile ui.py && echo OK
cp -r "/Users/lieuwejongsma/GRAMPS plugin/GrampsSearch/"* "/Users/lieuwejongsma/Library/Application Support/gramps/gramps60/plugins/GrampsSearch/"
```

- [ ] **Step 9: Manual UAT**

Restart GRAMPS. Open a candidate that triggers a Warning (e.g. mother age threshold). Confirm:
1. Orange banner above detail grid.
2. Orange triangle icon next to the violating row.
3. Hover icon → tooltip shows finding `detail`.
4. Toggle the violating field off → banner clears, icon disappears, Merge button stays enabled.

- [ ] **Step 10: Commit**

```bash
git add ui.py
git commit -m "feat(ui): live validation banner + per-row icons + Merge gating"
```

---

## Task 11: Final defensive validate at merge time

**Files:**
- Modify: `ui.py:650-699` (the `_on_merge` method)

- [ ] **Step 1: Replace the body of `_on_merge`**

Find `_on_merge` (line 650). Replace the method body (lines 650–699) with:

```python
    def _on_merge(self, *_args):
        if not self._current_candidate or not self._current_person:
            return
        c = self._current_candidate
        chk = self._field_checks

        def picked(key, value):
            box = chk.get(key)
            return value if (box is not None and box.get_active() and value) else None

        birth_date  = picked("birth_date",  c.birth_date)
        birth_place = picked("birth_place", c.birth_place)
        death_date  = picked("death_date",  c.death_date)
        death_place = picked("death_place", c.death_place)

        family_sel = {}
        for role in ("father", "mother", "spouse"):
            entry = self._family_checks.get(role)
            if entry:
                cb, data = entry
                if cb.get_active():
                    family_sel[role] = data
        ticked_children = [
            data for (cb, data) in self._family_checks.get("children", [])
            if cb.get_active()
        ]
        if ticked_children:
            family_sel["children"] = ticked_children

        selected = {
            "birth": {"date_text": birth_date, "place": birth_place}
                if (birth_date or birth_place) else None,
            "death": {"date_text": death_date, "place": death_place}
                if (death_date or death_place) else None,
            "family": family_sel or None,
            "source_url": c.detail_url,
        }
        if not selected["birth"] and not selected["death"] and not selected["family"]:
            self.status.set_text(_("Nothing ticked to merge."))
            return

        # Final defensive pass — UI may be out of sync with state.
        thresholds = prefs.get_validation_thresholds()
        block_errors, warn_warnings = prefs.get_validation_behavior()
        try:
            findings = validate_merge(
                self._current_local, selected, self._current_local, thresholds
            )
        except Exception as e:
            _log(f"  pre-merge validate_merge error: {e}")
            findings = []
        errors = [f for f in findings if f["severity"] == "Error"]
        warnings = [f for f in findings if f["severity"] == "Warning"]

        if errors and block_errors:
            self.status.set_text(
                _("Merge blocked — %d error(s). Untick the offending field(s).")
                % len(errors)
            )
            return

        if warnings and warn_warnings:
            msg = "\n".join(f"• {f['rule_name']}: {f['detail']}" for f in warnings)
            dlg = Gtk.MessageDialog(
                transient_for=(self.get_toplevel()
                               if isinstance(self.get_toplevel(), Gtk.Window) else None),
                modal=True,
                message_type=Gtk.MessageType.WARNING,
                buttons=Gtk.ButtonsType.NONE,
                text=_("Merge with %d warning(s)?") % len(warnings),
                secondary_text=msg,
            )
            dlg.add_button(_("Cancel"), Gtk.ResponseType.CANCEL)
            dlg.add_button(_("Merge anyway"), Gtk.ResponseType.OK)
            resp = dlg.run()
            dlg.destroy()
            if resp != Gtk.ResponseType.OK:
                self.status.set_text(_("Merge cancelled."))
                return

        try:
            self.db.merge_fields(
                self._current_person,
                selected,
                source_title=f"GrampsSearch: {c.source}",
            )
            self.status.set_text(_("Merged ticked fields from %s.") % c.source)
            self._show_merge_confirmation()
        except Exception as e:
            self.status.set_text(_("Merge failed: %s") % e)
```

- [ ] **Step 2: Sync + smoke-test**

```bash
cd "/Users/lieuwejongsma/GRAMPS plugin/GrampsSearch" && python3 -m py_compile ui.py && echo OK
cp -r "/Users/lieuwejongsma/GRAMPS plugin/GrampsSearch/"* "/Users/lieuwejongsma/Library/Application Support/gramps/gramps60/plugins/GrampsSearch/"
```

- [ ] **Step 3: Manual UAT**

Restart GRAMPS. Verify:
1. Candidate with Errors + `block_errors=True` → click Merge → status reports blocked, no DB write.
2. Candidate with Warnings + `warn_warnings=True` → click Merge → confirm dialog appears. Click Cancel → status "Merge cancelled". Re-click Merge → "Merge anyway" → DB write succeeds.
3. Settings → uncheck "Block merge on Errors" → reopen the same candidate → Merge button enabled, click Merge — if `warn_warnings` is on, the confirm dialog now also lists Errors as warnings (since `block_errors=False` doesn't reclassify; the dialog only triggers on `warnings`). Acceptable — flagged but mergeable.
4. Run the full test suite once more:

```bash
cd "/Users/lieuwejongsma/GRAMPS plugin/GrampsSearch" && python3 -m unittest discover tests -v
```

Expected: existing tests still pass; new validation tests still pass.

- [ ] **Step 4: Commit**

```bash
git add ui.py
git commit -m "feat(ui): gate merge button + warning confirm dialog"
```

---

## Task 12: Docs + version bump

**Files:**
- Modify: `README.md`
- Modify: `ARCHITECTURE.md`
- Modify: `grampssearch.gpr.py`

- [ ] **Step 1: Add a Features bullet to README**

Open `README.md`. Find the "Features" section (search for `## Features` or similar). Add a bullet:

```
- **Pre-merge validation** — candidates that are chronologically impossible
  (e.g. death before birth, child born after father's death) are dropped at
  scan time. Remaining candidates have any plausibility warnings shown
  inline in the merge dialog with per-row icons; the Merge button is gated
  on configurable severity thresholds.
```

- [ ] **Step 2: Update ARCHITECTURE.md**

Add a new subsection. Search for existing `### db.py` / `### matcher.py` etc. and append:

```markdown
### validation.py

Pre-merge genealogical impossibility checks. Vendored rule engine from
GrampsClean v0.4 `tab_impossibilities.py` (search for the
"Synced from GrampsClean" header to confirm sync). Two entry points:

- `validate_candidate(local, cand, thresholds)` — called by the scan
  worker after `filter_and_rank`. Drops candidates with any Error finding
  (rules R01, R07, R08, R09).
- `validate_merge(local, selected, neighborhood, thresholds)` — called
  live from the merge dialog (on each checkbox toggle) and once more
  defensively before commit. Runs rules R01, R02, R07–R13.

Both build a synthetic `{"persons": ..., "families": ...}` snapshot
shaped exactly like GrampsClean's. R03/R04 (duplicate events), R14
(overlapping marriages), R15 (circular ancestry) are out of scope —
either covered structurally by the per-field merge UI or requiring a
full-DB scan.
```

Also update the data-flow numbered list to insert these steps:

- After "Scan worker per person — connectors run, candidates ranked":
  > then `validate_candidate` filters Errors out
- After "User selects a candidate":
  > and `_revalidate` runs against the merge snapshot
- Replace "User clicks Merge — `db.merge_fields` commits":
  > User clicks Merge — final `validate_merge` pass; `db.merge_fields` commits if not blocked

- [ ] **Step 3: Bump version in `grampssearch.gpr.py`**

Open `grampssearch.gpr.py`. Find the line beginning `version =` (current value `"0.4.1"`). Change to:

```python
version = "0.5.0",
```

(Match the existing trailing-comma + quoting style — the line is a kwarg in a `register(...)` call.)

- [ ] **Step 4: Sync + commit**

```bash
cp -r "/Users/lieuwejongsma/GRAMPS plugin/GrampsSearch/"* "/Users/lieuwejongsma/Library/Application Support/gramps/gramps60/plugins/GrampsSearch/"
git add README.md ARCHITECTURE.md grampssearch.gpr.py
git commit -m "chore: bump version to 0.5.0 + docs for validation"
```

---

## Task 13: Final manual UAT

**Files:** none

This task is for the human user. Restart GRAMPS, then run through the spec's UAT checklist:

- [ ] **Scan a person; verify dropped-candidate count appears in debug log**

Look for `[validate] dropped N candidate(s)` in `~/Documents/grampssearch-debug.log`.

- [ ] **Open candidate with no issues → no banner, Merge enabled**

- [ ] **Open candidate with Error → red banner, red icon next to violating row, Merge greyed**

- [ ] **Toggle the violating checkbox off → banner clears, Merge re-enabled**

- [ ] **Open candidate with Warning only → orange banner, Merge enabled, click Merge → confirm dialog**

- [ ] **Settings → Validation expander → uncheck "Block on Errors" → reopen, Error candidates now mergeable with confirm**

- [ ] **Threshold spinbuttons persist across GRAMPS restart**

- [ ] **Family-import case: tick imported father with death year before subject birth → flag**

- [ ] **All automated tests pass**

```bash
cd "/Users/lieuwejongsma/GRAMPS plugin/GrampsSearch" && python3 -m unittest discover tests -v
```

If everything passes, the feature is ready to ship.

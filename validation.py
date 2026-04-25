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
    divorce before f2's marriage starts (or vice versa).  When in doubt,
    assumes possible overlap (conservative — produces Warning, not Error).
    """
    if not f1["marriage"] or not f2["marriage"]:
        return False  # can't determine overlap without marriage dates

    # Put the earlier marriage first
    if _before(f2["marriage"], f1["marriage"]):
        f1, f2 = f2, f1

    # f1 is earlier. If f1 has a divorce before f2 married, no overlap.
    if f1["divorce"] and _before(f1["divorce"], f2["marriage"]):
        return False

    return True

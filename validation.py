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

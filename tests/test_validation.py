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

from validation import _extract_year, _before, _overlaps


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

    def test_mixed_precision_falls_back_to_year_only(self):
        # When precision tiers don't match, fall back to year-only comparison.
        # Same year + finer precision on one side → conservative False.
        self.assertFalse(_before((1820, 5, 0), (1820, 5, 15)))
        self.assertFalse(_before((1820, 5, 15), (1820, 0, 0)))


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

    def test_swap_normalizes_marriage_order(self):
        # f1 marries later than f2; swap inside _overlaps must put f2 first.
        # f2 (1820) divorces 1825; f1 marries 1830 → no overlap after swap.
        f1 = {"marriage": (1830, 0, 0), "divorce": None}
        f2 = {"marriage": (1820, 0, 0), "divorce": (1825, 0, 0)}
        self.assertFalse(_overlaps(f1, f2))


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


if __name__ == "__main__":
    unittest.main()

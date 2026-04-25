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

    def test_imported_spouse_marriage_before_birth(self):
        # Marriage 1855, spouse born 1860 → R12 (marriage before birth of spouse).
        local = _local(birth=1830)
        selected = {
            "birth": None,
            "death": None,
            "family": {
                "spouse": {
                    "given": "S", "surname": "Y", "birth": "1860",
                    "marriage_date": "1855",
                },
            },
        }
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
        # Trigger R08 via imported father → finding.field should be one of the
        # documented values.
        local = _local(birth=1850)
        selected = {
            "birth": None,
            "death": None,
            "family": {
                "father": {"given": "F", "surname": "Y", "death": "1820"},
            },
        }
        findings = validate_merge(local, selected, local, {})
        valid_fields = {"birth", "death", "father", "mother", "spouse", None}
        for f in findings:
            self.assertTrue(
                f["field"] in valid_fields or f["field"].startswith("child:"),
                f"unexpected field={f['field']!r}",
            )


class PlaceOnlyDateTests(unittest.TestCase):
    """Regression: GRAMPS events with only a place set yield (0, 0, 0). The
    validator must treat that as no date, not as year zero."""

    def _local_with_place_only_dates(self, birth_year=None, death_year=None):
        # Mirror what db._event_summary used to return for place-only events:
        # date=(0, 0, 0) instead of None. Both shapes must be handled.
        local = {
            "given": "Local",
            "surname": "Person",
            "gramps_id": "I001",
            "birth": {"date": (birth_year, 0, 0) if birth_year else (0, 0, 0)},
            "death": {"date": (death_year, 0, 0) if death_year else (0, 0, 0)},
            "father": None,
            "mother": None,
            "spouses": [],
            "children": [],
        }
        return local

    def test_zero_year_local_birth_and_death_no_r01(self):
        # Both local birth and death are place-only → no R01 should fire.
        local = self._local_with_place_only_dates()
        cand = _ext(birth_date="1657", death_date="1700")
        ids = {f["rule_id"] for f in validate_candidate(local, cand, {})}
        self.assertNotIn("R01", ids)

    def test_zero_year_subject_death_does_not_trigger_child_after_death(self):
        # Subject birth=1657, death=(0,0,0) (place only). Imported child
        # born 1689 → R09 must NOT fire because death is unknown.
        local = self._local_with_place_only_dates(birth_year=1657)
        selected = {
            "birth": None,
            "death": None,
            "family": {
                "children": [{"given": "C", "surname": "Y", "birth": "1689"}],
            },
        }
        ids = {f["rule_id"] for f in validate_merge(local, selected, local, {})}
        self.assertNotIn("R09", ids)
        self.assertNotIn("R08", ids)


if __name__ == "__main__":
    unittest.main()

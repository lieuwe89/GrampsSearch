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

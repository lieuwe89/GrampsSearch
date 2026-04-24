"""Tests for api.genealogie_online — fetch_details microdata scraping.

Network-free: pre-seed HTML into the per-instance cache.
"""

import os
import sys
import unittest

_HERE = os.path.dirname(__file__)
_PARENT = os.path.dirname(_HERE)
if _PARENT not in sys.path:
    sys.path.insert(0, _PARENT)

from api.base import ExternalPerson
from api.genealogie_online import GenealogieOnlineClient


HTML_PARENTS_AND_SPOUSE = """
<html><body>
<div itemprop="parent" itemscope itemtype="http://schema.org/Person">
  <meta itemprop="gender" content="male"/>
  <meta itemprop="name" content="Louis WICHERS"/>
  <meta itemprop="givenName" content="Louis"/>
  <meta itemprop="familyName" content="WICHERS"/>
</div>
<div itemprop="parent" itemscope itemtype="http://schema.org/Person">
  <meta itemprop="gender" content="female"/>
  <meta itemprop="name" content="Quirina TERSIER"/>
  <meta itemprop="givenName" content="Quirina"/>
  <meta itemprop="familyName" content="TERSIER"/>
</div>
<div itemprop="spouse" itemscope itemtype="http://schema.org/Person">
  <meta itemprop="gender" content="male"/>
  <meta itemprop="givenName" content="Johan"/>
  <meta itemprop="familyName" content="BENING"/>
</div>
</body></html>
"""

HTML_WITH_CHILDREN = """
<html><body>
<div itemprop="parent" itemscope itemtype="http://schema.org/Person">
  <meta itemprop="gender" content="male"/>
  <meta itemprop="givenName" content="Piet"/>
  <meta itemprop="familyName" content="Vries"/>
</div>
<div itemprop="children" itemscope itemtype="http://schema.org/Person">
  <meta itemprop="givenName" content="Jan"/>
  <meta itemprop="familyName" content="Vries"/>
</div>
<div itemprop="children" itemscope itemtype="http://schema.org/Person">
  <meta itemprop="givenName" content="Klaas"/>
  <meta itemprop="familyName" content="Vries"/>
</div>
</body></html>
"""


def _cand(url="https://www.genealogieonline.nl/stamboom-test/I1.php"):
    return ExternalPerson(
        source="genealogieonline",
        source_id="1",
        detail_url=url,
    )


class FetchDetailsTest(unittest.TestCase):

    def test_parents_and_spouse(self):
        c = GenealogieOnlineClient()
        cand = _cand()
        c._detail_cache[cand.detail_url] = HTML_PARENTS_AND_SPOUSE
        c.fetch_details(cand)
        self.assertEqual(cand.father_given, "Louis")
        self.assertEqual(cand.father_surname, "WICHERS")
        self.assertEqual(cand.mother_given, "Quirina")
        self.assertEqual(cand.mother_surname, "TERSIER")
        self.assertEqual(cand.spouse_given, "Johan")
        self.assertEqual(cand.spouse_surname, "BENING")
        self.assertTrue(cand.details_fetched)

    def test_children(self):
        c = GenealogieOnlineClient()
        cand = _cand(url="https://www.genealogieonline.nl/stamboom-test/I2.php")
        c._detail_cache[cand.detail_url] = HTML_WITH_CHILDREN
        c.fetch_details(cand)
        self.assertEqual(len(cand.children), 2)
        self.assertEqual(cand.children[0]["given"], "Jan")
        self.assertEqual(cand.children[1]["given"], "Klaas")

    def test_missing_url_skips(self):
        c = GenealogieOnlineClient()
        cand = ExternalPerson(source="genealogieonline", source_id="x")
        c.fetch_details(cand)
        self.assertTrue(cand.details_fetched)
        self.assertEqual(cand.father_given, "")

    def test_idempotent(self):
        c = GenealogieOnlineClient()
        cand = _cand()
        cand.details_fetched = True
        c.fetch_details(cand)
        # No cache hit attempted; no exception.
        self.assertEqual(cand.father_given, "")


if __name__ == "__main__":
    unittest.main()

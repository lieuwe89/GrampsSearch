"""Tests for api.alle_groningers — role-aware date attribution,
leeftijd derivation, and sibling-based parent extraction.

Network-free: synthetic rec dicts, no real HTTP.
"""

import os
import sys
import unittest

_HERE = os.path.dirname(__file__)
_PARENT = os.path.dirname(_HERE)
if _PARENT not in sys.path:
    sys.path.insert(0, _PARENT)

from api.alle_groningers import AlleGroningersClient


def _rec(entity_type, voornaam="", geslachtsnaam="", datum=None, plaats="",
         leeftijd="", deed_id=""):
    return {
        "entity_type": entity_type,
        "deed_id": deed_id,
        "entity_uuid": "uuid-" + entity_type,
        "metadata": {
            "voornaam": voornaam,
            "geslachtsnaam": geslachtsnaam,
            "datum": datum,
            "plaats": plaats,
            "leeftijd": leeftijd,
            "deed_type_title": "",
        },
    }


class RoleOfTest(unittest.TestCase):

    def test_kind(self):
        self.assertEqual(AlleGroningersClient._role_of({"entity_type": "bs_g_kind"}), "kind")

    def test_marriage_parent_role(self):
        self.assertEqual(
            AlleGroningersClient._role_of({"entity_type": "bs_h_vaderbruidegom"}),
            "vaderbruidegom",
        )

    def test_empty(self):
        self.assertEqual(AlleGroningersClient._role_of({}), "")


class DeriveBirthYearTest(unittest.TestCase):

    def test_years(self):
        self.assertEqual(
            AlleGroningersClient._derive_birth_year("33 jaar", "1855-07-05"),
            "1822",
        )

    def test_sub_year_keeps_deed_year(self):
        # Weeks / days / months → subject born in same year as deed.
        self.assertEqual(
            AlleGroningersClient._derive_birth_year("13 weken", "1880-03-01"),
            "1880",
        )

    def test_empty_returns_none(self):
        self.assertIsNone(AlleGroningersClient._derive_birth_year("", "1855"))

    def test_no_deed_date(self):
        self.assertIsNone(AlleGroningersClient._derive_birth_year("33 jaar", ""))

    def test_unparseable_age(self):
        self.assertIsNone(
            AlleGroningersClient._derive_birth_year("onbekend", "1855")
        )


class NormalizeDateAttributionTest(unittest.TestCase):

    def setUp(self):
        self.c = AlleGroningersClient()

    def test_kind_gets_birth(self):
        rec = _rec("bs_g_kind", "Klaas", "Hansen",
                   datum="1862-04-15", plaats="Leermens")
        p = self.c._normalize(rec, by_deed={})
        self.assertEqual(p.birth_date, "1862-04-15")
        self.assertEqual(p.birth_place, "Leermens")
        self.assertIsNone(p.death_date)

    def test_overledene_gets_death(self):
        rec = _rec("bs_o_overledene", "Jan", "Vries",
                   datum="1920-11-03", plaats="Groningen")
        p = self.c._normalize(rec, by_deed={})
        self.assertEqual(p.death_date, "1920-11-03")
        self.assertEqual(p.death_place, "Groningen")
        self.assertIsNone(p.birth_date)

    def test_vader_does_not_get_birth_date_from_deed(self):
        # Father appearing in child's baptism — deed date is child's, not his.
        rec = _rec("dtb_d_vader", "Gijsbert", "Walrich",
                   datum="1678-12-10", plaats="Groningen")
        p = self.c._normalize(rec, by_deed={})
        self.assertIsNone(p.birth_date)
        self.assertEqual(p.birth_place, "")
        self.assertIsNone(p.death_date)

    def test_vader_with_leeftijd_derives_birth_year(self):
        rec = _rec("bs_g_vader", "Jan", "Vries",
                   datum="1855-07-05", leeftijd="33 jaar")
        p = self.c._normalize(rec, by_deed={})
        self.assertEqual(p.birth_date, "1822")
        # Place still empty — parent's birth place isn't the deed place.
        self.assertEqual(p.birth_place, "")

    def test_bride_gets_no_deed_date(self):
        # Marriage deed date is wedding date, not birth/death.
        rec = _rec("bs_h_bruid", "Anna", "Knuit",
                   datum="1870-06-12", leeftijd="")
        p = self.c._normalize(rec, by_deed={})
        self.assertIsNone(p.birth_date)
        self.assertIsNone(p.death_date)

    def test_bride_with_leeftijd_derives_birth(self):
        rec = _rec("bs_h_bruid", "Anna", "Knuit",
                   datum="1870-06-12", leeftijd="47 jaar")
        p = self.c._normalize(rec, by_deed={})
        self.assertEqual(p.birth_date, "1823")


class ParentsFromSiblingsTest(unittest.TestCase):

    def setUp(self):
        self.c = AlleGroningersClient()

    def test_kind_gets_vader_moeder(self):
        child = _rec("bs_g_kind", "Klaas", "Hansen", deed_id="D1")
        father = _rec("bs_g_vader", "Jakob", "Hansen", deed_id="D1")
        mother = _rec("bs_g_moeder", "Geertruida", "Werkman", deed_id="D1")
        by_deed = {"D1": [child, father, mother]}
        p = self.c._normalize(child, by_deed)
        self.assertEqual(p.father_given, "Jakob")
        self.assertEqual(p.father_surname, "Hansen")
        self.assertEqual(p.mother_given, "Geertruida")
        self.assertEqual(p.mother_surname, "Werkman")

    def test_bruid_uses_role_specific_parent(self):
        bride = _rec("bs_h_bruid", "Anna", "Knuit", deed_id="M1")
        # Generic vader/moeder should NOT match for bruid — must be the
        # bruid-specific roles.
        groom_father = _rec("bs_h_vaderbruidegom", "Menne", "Vries", deed_id="M1")
        bride_father = _rec("bs_h_vaderbruid", "Jacobus", "Knuit", deed_id="M1")
        bride_mother = _rec("bs_h_moederbruid", "Anna", "Brinker", deed_id="M1")
        by_deed = {"M1": [bride, groom_father, bride_father, bride_mother]}
        p = self.c._normalize(bride, by_deed)
        self.assertEqual(p.father_given, "Jacobus")
        self.assertEqual(p.father_surname, "Knuit")
        self.assertEqual(p.mother_given, "Anna")
        self.assertEqual(p.mother_surname, "Brinker")

    def test_vader_row_gets_no_parents(self):
        # Non-subject rows never receive parents (they'd be grandparents).
        father_rec = _rec("bs_g_vader", "Jakob", "Hansen", deed_id="D2")
        child = _rec("bs_g_kind", "Klaas", "Hansen", deed_id="D2")
        by_deed = {"D2": [father_rec, child]}
        p = self.c._normalize(father_rec, by_deed)
        self.assertEqual(p.father_given, "")
        self.assertEqual(p.father_surname, "")


class SpouseFromSiblingsTest(unittest.TestCase):

    def setUp(self):
        self.c = AlleGroningersClient()

    def test_bride_gets_groom(self):
        bride = _rec("bs_h_bruid", "Anna", "Knuit", deed_id="M1")
        groom = _rec("bs_h_bruidegom", "Jan", "Vries", deed_id="M1")
        by_deed = {"M1": [bride, groom]}
        p = self.c._normalize(bride, by_deed)
        self.assertEqual(p.spouse_given, "Jan")
        self.assertEqual(p.spouse_surname, "Vries")

    def test_groom_gets_bride(self):
        bride = _rec("bs_h_bruid", "Anna", "Knuit", deed_id="M1")
        groom = _rec("bs_h_bruidegom", "Jan", "Vries", deed_id="M1")
        by_deed = {"M1": [bride, groom]}
        p = self.c._normalize(groom, by_deed)
        self.assertEqual(p.spouse_given, "Anna")
        self.assertEqual(p.spouse_surname, "Knuit")

    def test_non_marriage_no_spouse(self):
        child = _rec("bs_g_kind", "Klaas", "Hansen", deed_id="D1")
        p = self.c._normalize(child, by_deed={"D1": [child]})
        self.assertEqual(p.spouse_given, "")
        self.assertEqual(p.spouse_surname, "")


if __name__ == "__main__":
    unittest.main()

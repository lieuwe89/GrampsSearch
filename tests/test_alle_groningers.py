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


class ParentSubjectFamilyTest(unittest.TestCase):
    """When the name-search hit is itself a parent role (vader/moeder/
    vaderbruid/...), the deed exposes the *other* parent as spouse and
    the matching child row as their child.
    """

    def setUp(self):
        self.c = AlleGroningersClient()

    def test_vader_gets_moeder_as_spouse_and_kind_as_child(self):
        father = _rec("bs_g_vader", "Jakob", "Hansen",
                      datum="1862-04-15", deed_id="D1")
        mother = _rec("bs_g_moeder", "Geertruida", "Werkman", deed_id="D1")
        child = _rec("bs_g_kind", "Klaas", "Hansen",
                     datum="1862-04-15", plaats="Leermens", deed_id="D1")
        by_deed = {"D1": [father, mother, child]}
        p = self.c._normalize(father, by_deed)
        self.assertEqual(p.spouse_given, "Geertruida")
        self.assertEqual(p.spouse_surname, "Werkman")
        self.assertEqual(len(p.children), 1)
        self.assertEqual(p.children[0]["given"], "Klaas")
        self.assertEqual(p.children[0]["surname"], "Hansen")
        # Birth deed date is the kind's birth, so inherit it.
        self.assertEqual(p.children[0]["birth"], "1862-04-15")
        # Grandparents aren't in the deed.
        self.assertEqual(p.father_given, "")
        self.assertEqual(p.mother_given, "")

    def test_moeder_gets_vader_as_spouse(self):
        father = _rec("bs_g_vader", "Jakob", "Hansen", deed_id="D1")
        mother = _rec("bs_g_moeder", "Geertruida", "Werkman", deed_id="D1")
        child = _rec("bs_g_kind", "Klaas", "Hansen", deed_id="D1")
        by_deed = {"D1": [father, mother, child]}
        p = self.c._normalize(mother, by_deed)
        self.assertEqual(p.spouse_given, "Jakob")
        self.assertEqual(p.spouse_surname, "Hansen")
        self.assertEqual(len(p.children), 1)
        self.assertEqual(p.children[0]["given"], "Klaas")

    def test_vaderbruid_gets_moederbruid_and_bruid(self):
        # Marriage deed with both parent pairs + bride + groom.
        bride = _rec("bs_h_bruid", "Anna", "Knuit", deed_id="M1")
        groom = _rec("bs_h_bruidegom", "Jan", "Vries", deed_id="M1")
        vb = _rec("bs_h_vaderbruid", "Jacobus", "Knuit", deed_id="M1")
        mb = _rec("bs_h_moederbruid", "Anna", "Brinker", deed_id="M1")
        vg = _rec("bs_h_vaderbruidegom", "Menne", "Vries", deed_id="M1")
        mg = _rec("bs_h_moederbruidegom", "Trijntje", "Bos", deed_id="M1")
        by_deed = {"M1": [bride, groom, vb, mb, vg, mg]}

        p = self.c._normalize(vb, by_deed)
        self.assertEqual(p.spouse_given, "Anna")
        self.assertEqual(p.spouse_surname, "Brinker")
        # Only the bride is his child — groom is son-in-law, groom's
        # parents are co-in-laws, not children.
        self.assertEqual(len(p.children), 1)
        self.assertEqual(p.children[0]["given"], "Anna")
        self.assertEqual(p.children[0]["surname"], "Knuit")
        # Marriage-deed date is NOT the bride's birth date.
        self.assertEqual(p.children[0]["birth"], "")

    def test_vaderbruidegom_gets_moederbruidegom_and_bruidegom(self):
        bride = _rec("bs_h_bruid", "Anna", "Knuit", deed_id="M1")
        groom = _rec("bs_h_bruidegom", "Jan", "Vries", deed_id="M1")
        vg = _rec("bs_h_vaderbruidegom", "Menne", "Vries", deed_id="M1")
        mg = _rec("bs_h_moederbruidegom", "Trijntje", "Bos", deed_id="M1")
        by_deed = {"M1": [bride, groom, vg, mg]}
        p = self.c._normalize(vg, by_deed)
        self.assertEqual(p.spouse_given, "Trijntje")
        self.assertEqual(p.spouse_surname, "Bos")
        self.assertEqual(len(p.children), 1)
        self.assertEqual(p.children[0]["given"], "Jan")
        self.assertEqual(p.children[0]["surname"], "Vries")

    def test_kind_subject_still_has_no_children(self):
        # Non-parent subjects don't have children in their own deed.
        child = _rec("bs_g_kind", "Klaas", "Hansen", deed_id="D1")
        father = _rec("bs_g_vader", "Jakob", "Hansen", deed_id="D1")
        p = self.c._normalize(child, {"D1": [child, father]})
        self.assertEqual(p.children, [])

    def test_vader_without_kind_yields_no_children(self):
        father = _rec("bs_g_vader", "Jakob", "Hansen", deed_id="D1")
        mother = _rec("bs_g_moeder", "Geertruida", "Werkman", deed_id="D1")
        p = self.c._normalize(father, {"D1": [father, mother]})
        self.assertEqual(p.children, [])
        # Spouse still present.
        self.assertEqual(p.spouse_given, "Geertruida")


class Phase2EventsTest(unittest.TestCase):
    """Phase 2: parent/spouse birth years derived from leeftijd, and
    marriage date/place inherited when the deed is a marriage deed.
    """

    def setUp(self):
        self.c = AlleGroningersClient()

    def test_kind_gets_parent_birth_years_from_leeftijd(self):
        child = _rec("bs_g_kind", "Klaas", "Hansen",
                     datum="1862-04-15", deed_id="D1")
        father = _rec("bs_g_vader", "Jakob", "Hansen",
                      datum="1862-04-15", leeftijd="40 jaar", deed_id="D1")
        mother = _rec("bs_g_moeder", "Geertruida", "Werkman",
                      datum="1862-04-15", leeftijd="37 jaar", deed_id="D1")
        by_deed = {"D1": [child, father, mother]}
        p = self.c._normalize(child, by_deed)
        self.assertEqual(p.father_birth, "1822")
        self.assertEqual(p.mother_birth, "1825")
        # No death data on birth deeds.
        self.assertEqual(p.father_death, "")

    def test_no_leeftijd_leaves_birth_empty(self):
        child = _rec("bs_g_kind", "Klaas", "Hansen",
                     datum="1862-04-15", deed_id="D1")
        father = _rec("bs_g_vader", "Jakob", "Hansen", deed_id="D1")
        by_deed = {"D1": [child, father]}
        p = self.c._normalize(child, by_deed)
        self.assertEqual(p.father_birth, "")

    def test_bruid_gets_marriage_and_spouse_birth(self):
        bride = _rec("bs_h_bruid", "Anna", "Knuit",
                     datum="1870-06-12", plaats="Groningen",
                     leeftijd="47 jaar", deed_id="M1")
        groom = _rec("bs_h_bruidegom", "Jan", "Vries",
                     datum="1870-06-12", leeftijd="50 jaar", deed_id="M1")
        by_deed = {"M1": [bride, groom]}
        p = self.c._normalize(bride, by_deed)
        self.assertEqual(p.marriage_date, "1870-06-12")
        self.assertEqual(p.marriage_place, "Groningen")
        self.assertEqual(p.spouse_birth, "1820")

    def test_kind_subject_has_no_marriage(self):
        # Birth deed — marriage fields must stay empty.
        child = _rec("bs_g_kind", "Klaas", "Hansen",
                     datum="1862-04-15", plaats="Leermens", deed_id="D1")
        p = self.c._normalize(child, {"D1": [child]})
        self.assertEqual(p.marriage_date, "")
        self.assertEqual(p.marriage_place, "")

    def test_vaderbruid_marriage_fields_stay_empty(self):
        # Parent-of-bride subject: the deed event is their child's
        # wedding, not theirs.
        vb = _rec("bs_h_vaderbruid", "Jacobus", "Knuit",
                  datum="1870-06-12", plaats="Groningen", deed_id="M1")
        mb = _rec("bs_h_moederbruid", "Anna", "Brinker",
                  datum="1870-06-12", leeftijd="65 jaar", deed_id="M1")
        bride = _rec("bs_h_bruid", "Anna", "Knuit", deed_id="M1")
        by_deed = {"M1": [vb, mb, bride]}
        p = self.c._normalize(vb, by_deed)
        self.assertEqual(p.marriage_date, "")
        self.assertEqual(p.marriage_place, "")
        # Spouse birth still derivable from moederbruid's leeftijd.
        self.assertEqual(p.spouse_birth, "1805")


if __name__ == "__main__":
    unittest.main()

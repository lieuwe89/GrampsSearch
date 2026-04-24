"""Tests for api.open_archieven — focus on `fetch_details` A2A parsing.

Network-free: synthetic show.json payloads via a cache pre-seed.
"""

import os
import sys
import unittest

_HERE = os.path.dirname(__file__)
_PARENT = os.path.dirname(_HERE)
if _PARENT not in sys.path:
    sys.path.insert(0, _PARENT)

from api.base import ExternalPerson
from api.open_archieven import OpenArchievenClient


def _date_block(y, m=0, d=0):
    return {
        "a2a_Year": {"a2a_Year": str(y)},
        "a2a_Month": {"a2a_Month": str(m)} if m else {},
        "a2a_Day": {"a2a_Day": str(d)} if d else {},
    }


def _person(pid, first, last, birth=None, death=None):
    p = {
        "pid": pid,
        "a2a_PersonName": {
            "a2a_PersonNameFirstName": {"a2a_PersonNameFirstName": first},
            "a2a_PersonNameLastName": {"a2a_PersonNameLastName": last},
        },
    }
    if birth:
        p["a2a_BirthDate"] = _date_block(*birth)
    if death:
        p["a2a_DeathDate"] = _date_block(*death)
    return p


def _event(date=None, place=""):
    ev = {}
    if date:
        ev["a2a_EventDate"] = _date_block(*date)
    if place:
        ev["a2a_EventPlace"] = {"a2a_Place": place}
    return ev


def _rel(pid, rtype):
    return {
        "a2a_PersonKeyRef": {"a2a_PersonKeyRef": pid},
        "a2a_RelationType": {"a2a_RelationType": rtype},
    }


class FetchDetailsBirthTest(unittest.TestCase):

    def test_kind_gets_father_mother(self):
        client = OpenArchievenClient()
        subject = "Person:SUBJ"
        record = {
            "a2a_Person": [
                _person(subject, "Helena", "Wichers"),
                _person("Person:DAD", "Edzard", "Wichers"),
                _person("Person:MOM", "Susanna", "Kluppel"),
            ],
            "a2a_RelationEP": [
                _rel(subject, "Kind"),
                _rel("Person:DAD", "Vader"),
                _rel("Person:MOM", "Moeder"),
            ],
        }
        client._detail_cache[("raa", "abc")] = record

        cand = ExternalPerson(
            source="openarchieven",
            source_id="abc",
            given="Helena",
            surname="Wichers",
            raw={
                "archive_code": "raa",
                "identifier": "abc",
                "pid": subject,
            },
        )
        client.fetch_details(cand)
        self.assertTrue(cand.details_fetched)
        self.assertEqual(cand.father_given, "Edzard")
        self.assertEqual(cand.father_surname, "Wichers")
        self.assertEqual(cand.mother_given, "Susanna")
        self.assertEqual(cand.mother_surname, "Kluppel")


class FetchDetailsMarriageTest(unittest.TestCase):

    def test_bride_gets_groom_as_spouse(self):
        client = OpenArchievenClient()
        subject = "Person:BRIDE"
        record = {
            "a2a_Person": [
                _person(subject, "Anna", "Knuit"),
                _person("Person:GROOM", "Jan", "Vries"),
            ],
            "a2a_RelationEP": [
                _rel(subject, "Bruid"),
                _rel("Person:GROOM", "Bruidegom"),
            ],
        }
        client._detail_cache[("gra", "m1")] = record

        cand = ExternalPerson(
            source="openarchieven",
            source_id="m1",
            given="Anna",
            surname="Knuit",
            raw={
                "archive_code": "gra",
                "identifier": "m1",
                "pid": subject,
            },
        )
        client.fetch_details(cand)
        self.assertEqual(cand.spouse_given, "Jan")
        self.assertEqual(cand.spouse_surname, "Vries")


class FetchDetailsChildrenTest(unittest.TestCase):

    def test_parent_role_collects_children(self):
        # Subject is 'Moeder' in a birth deed — the Kind record is their child.
        client = OpenArchievenClient()
        subject = "Person:MOM"
        record = {
            "a2a_Person": [
                _person(subject, "Susanna", "Kluppel"),
                _person("Person:KID", "Helena", "Wichers", birth=(1856, 2, 17)),
            ],
            "a2a_RelationEP": [
                _rel(subject, "Moeder"),
                _rel("Person:KID", "Kind"),
            ],
        }
        client._detail_cache[("raa", "abc")] = record

        cand = ExternalPerson(
            source="openarchieven",
            source_id="abc",
            given="Susanna",
            surname="Kluppel",
            raw={
                "archive_code": "raa",
                "identifier": "abc",
                "pid": subject,
            },
        )
        client.fetch_details(cand)
        self.assertEqual(len(cand.children), 1)
        kid = cand.children[0]
        self.assertEqual(kid["given"], "Helena")
        self.assertEqual(kid["surname"], "Wichers")
        self.assertEqual(kid["birth"], "1856-02-17")


class FetchDetailsParentSubjectTest(unittest.TestCase):
    """Subject is 'Vader' or 'Moeder' in a child's deed.

    The co-parent must be the subject's spouse — NOT a second mother/father.
    'Kind' rows are the subject's children. Regression: previously the
    code blindly mapped any 'moeder' role to mother_given, so the spouse
    surfaced as the subject's own mother.
    """

    def test_father_subject_spouse_is_mother_role(self):
        client = OpenArchievenClient()
        subject = "Person:DAD"
        record = {
            "a2a_Person": [
                _person(subject, "Jan Herman", "Gerlacius"),
                _person("Person:MOM", "Anna Clasina", "Bout"),
                _person("Person:KID", "Anna Adriana Sophia", "Gerlacius",
                        birth=(1820, 5, 3)),
            ],
            "a2a_RelationEP": [
                _rel(subject, "Vader"),
                _rel("Person:MOM", "Moeder"),
                _rel("Person:KID", "Kind"),
            ],
        }
        client._detail_cache[("elo", "abc")] = record
        cand = ExternalPerson(
            source="openarchieven",
            source_id="abc",
            given="Jan Herman",
            surname="Gerlacius",
            raw={"archive_code": "elo", "identifier": "abc", "pid": subject},
        )
        client.fetch_details(cand)
        self.assertEqual(cand.spouse_given, "Anna Clasina")
        self.assertEqual(cand.spouse_surname, "Bout")
        self.assertEqual(cand.father_given, "")
        self.assertEqual(cand.father_surname, "")
        self.assertEqual(cand.mother_given, "")
        self.assertEqual(cand.mother_surname, "")
        self.assertEqual(len(cand.children), 1)
        self.assertEqual(cand.children[0]["given"], "Anna Adriana Sophia")
        self.assertEqual(cand.children[0]["surname"], "Gerlacius")

    def test_mother_subject_spouse_is_father_role(self):
        client = OpenArchievenClient()
        subject = "Person:MOM"
        record = {
            "a2a_Person": [
                _person(subject, "Anna", "Bout"),
                _person("Person:DAD", "Jan", "Gerlacius"),
                _person("Person:KID", "Helena", "Gerlacius"),
            ],
            "a2a_RelationEP": [
                _rel(subject, "Moeder"),
                _rel("Person:DAD", "Vader"),
                _rel("Person:KID", "Kind"),
            ],
        }
        client._detail_cache[("elo", "xy")] = record
        cand = ExternalPerson(
            source="openarchieven",
            source_id="xy",
            raw={"archive_code": "elo", "identifier": "xy", "pid": subject},
        )
        client.fetch_details(cand)
        self.assertEqual(cand.spouse_given, "Jan")
        self.assertEqual(cand.spouse_surname, "Gerlacius")
        self.assertEqual(cand.mother_given, "")
        self.assertEqual(cand.father_given, "")
        self.assertEqual(len(cand.children), 1)

    def test_kind_siblings_are_ignored(self):
        """Other 'Kind' rows in the subject's own birth deed are siblings,
        not subject's children. Must not land in cand.children."""
        client = OpenArchievenClient()
        subject = "Person:KID"
        record = {
            "a2a_Person": [
                _person(subject, "Helena", "Gerlacius"),
                _person("Person:SIB", "Piet", "Gerlacius"),
                _person("Person:DAD", "Jan", "Gerlacius"),
            ],
            "a2a_RelationEP": [
                _rel(subject, "Kind"),
                _rel("Person:SIB", "Kind"),
                _rel("Person:DAD", "Vader"),
            ],
        }
        client._detail_cache[("elo", "z")] = record
        cand = ExternalPerson(
            source="openarchieven",
            source_id="z",
            raw={"archive_code": "elo", "identifier": "z", "pid": subject},
        )
        client.fetch_details(cand)
        self.assertEqual(cand.father_given, "Jan")
        self.assertEqual(cand.children, [])


class FetchDetailsGuardsTest(unittest.TestCase):

    def test_missing_pid_skips(self):
        client = OpenArchievenClient()
        cand = ExternalPerson(
            source="openarchieven",
            source_id="x",
            raw={"archive_code": "raa", "identifier": "x"},
        )
        client.fetch_details(cand)
        self.assertTrue(cand.details_fetched)
        self.assertEqual(cand.father_given, "")

    def test_idempotent(self):
        client = OpenArchievenClient()
        cand = ExternalPerson(
            source="openarchieven",
            source_id="x",
            details_fetched=True,
            raw={},
        )
        client.fetch_details(cand)
        # No cache miss — nothing fetched, nothing changed.
        self.assertTrue(cand.details_fetched)


class FetchDetailsPhase2EventsTest(unittest.TestCase):
    """A2A records often carry life-event dates per person and an event
    block at the deed level. Phase 2 pulls parent/spouse birth+death
    dates and, for marriage deeds, the event date/place.
    """

    def test_parent_birth_death_populated(self):
        client = OpenArchievenClient()
        subject = "Person:SUBJ"
        record = {
            "a2a_Person": [
                _person(subject, "Helena", "Wichers"),
                _person("Person:DAD", "Edzard", "Wichers",
                        birth=(1820, 6, 3), death=(1890, 12, 1)),
                _person("Person:MOM", "Susanna", "Kluppel",
                        birth=(1825,), death=(1895, 4, 0)),
            ],
            "a2a_RelationEP": [
                _rel(subject, "Kind"),
                _rel("Person:DAD", "Vader"),
                _rel("Person:MOM", "Moeder"),
            ],
        }
        client._detail_cache[("raa", "abc")] = record
        cand = ExternalPerson(
            source="openarchieven", source_id="abc",
            raw={"archive_code": "raa", "identifier": "abc", "pid": subject},
        )
        client.fetch_details(cand)
        self.assertEqual(cand.father_birth, "1820-06-03")
        self.assertEqual(cand.father_death, "1890-12-01")
        self.assertEqual(cand.mother_birth, "1825")
        self.assertEqual(cand.mother_death, "1895-04")

    def test_marriage_event_populates_for_bruid(self):
        client = OpenArchievenClient()
        subject = "Person:BRIDE"
        record = {
            "a2a_Event": _event(date=(1870, 6, 12), place="Groningen"),
            "a2a_Person": [
                _person(subject, "Anna", "Knuit"),
                _person("Person:GROOM", "Jan", "Vries",
                        birth=(1843, 2, 10), death=(1910, 9, 9)),
            ],
            "a2a_RelationEP": [
                _rel(subject, "Bruid"),
                _rel("Person:GROOM", "Bruidegom"),
            ],
        }
        client._detail_cache[("gra", "m1")] = record
        cand = ExternalPerson(
            source="openarchieven", source_id="m1",
            raw={"archive_code": "gra", "identifier": "m1", "pid": subject},
        )
        client.fetch_details(cand)
        self.assertEqual(cand.marriage_date, "1870-06-12")
        self.assertEqual(cand.marriage_place, "Groningen")
        self.assertEqual(cand.spouse_birth, "1843-02-10")
        self.assertEqual(cand.spouse_death, "1910-09-09")

    def test_marriage_fields_empty_for_kind_subject(self):
        # Deed is a birth deed; event date here is the subject's birth,
        # not a marriage — must not bleed into marriage_date.
        client = OpenArchievenClient()
        subject = "Person:KID"
        record = {
            "a2a_Event": _event(date=(1856, 2, 17), place="Leermens"),
            "a2a_Person": [
                _person(subject, "Klaas", "Hansen"),
                _person("Person:DAD", "Jakob", "Hansen"),
            ],
            "a2a_RelationEP": [
                _rel(subject, "Kind"),
                _rel("Person:DAD", "Vader"),
            ],
        }
        client._detail_cache[("raa", "b")] = record
        cand = ExternalPerson(
            source="openarchieven", source_id="b",
            raw={"archive_code": "raa", "identifier": "b", "pid": subject},
        )
        client.fetch_details(cand)
        self.assertEqual(cand.marriage_date, "")
        self.assertEqual(cand.marriage_place, "")

    def test_missing_per_person_dates_leave_fields_empty(self):
        # Vanilla record with no per-person dates — fields stay empty,
        # no crash.
        client = OpenArchievenClient()
        subject = "Person:S"
        record = {
            "a2a_Person": [
                _person(subject, "A", "B"),
                _person("Person:DAD", "C", "D"),
            ],
            "a2a_RelationEP": [
                _rel(subject, "Kind"),
                _rel("Person:DAD", "Vader"),
            ],
        }
        client._detail_cache[("x", "y")] = record
        cand = ExternalPerson(
            source="openarchieven", source_id="y",
            raw={"archive_code": "x", "identifier": "y", "pid": subject},
        )
        client.fetch_details(cand)
        self.assertEqual(cand.father_birth, "")
        self.assertEqual(cand.father_death, "")


class NormalizeRelationTypeTest(unittest.TestCase):
    """Search-doc role gate: eventdate only belongs to the subject's
    own life event when they play the protagonist role for that event.
    """

    def _search_rec(self, **overrides):
        rec = {
            "pid": "Person:X",
            "identifier": "id1",
            "personname": "Jan Jansen",
            "eventdate": {"year": 1900, "month": 5, "day": 1},
            "eventplace": ["Groningen"],
        }
        rec.update(overrides)
        return rec

    def test_vader_in_geboorte_does_not_inherit_child_birth(self):
        client = OpenArchievenClient()
        rec = self._search_rec(eventtype="Geboorte", relationtype="Vader")
        cand = client._normalize(rec)
        self.assertIsNone(cand.birth_date)
        self.assertEqual(cand.birth_place, "")

    def test_vader_in_overlijden_does_not_inherit_child_death(self):
        client = OpenArchievenClient()
        rec = self._search_rec(eventtype="Overlijden", relationtype="Vader")
        cand = client._normalize(rec)
        self.assertIsNone(cand.death_date)
        self.assertEqual(cand.death_place, "")

    def test_kind_in_geboorte_gets_birth(self):
        client = OpenArchievenClient()
        rec = self._search_rec(eventtype="Geboorte", relationtype="Kind")
        cand = client._normalize(rec)
        self.assertEqual(cand.birth_date, "1900-05-01")
        self.assertEqual(cand.birth_place, "Groningen")

    def test_overledene_in_overlijden_gets_death(self):
        client = OpenArchievenClient()
        rec = self._search_rec(eventtype="Overlijden", relationtype="Overledene")
        cand = client._normalize(rec)
        self.assertEqual(cand.death_date, "1900-05-01")
        self.assertEqual(cand.death_place, "Groningen")

    def test_missing_relationtype_falls_back_to_eventtype(self):
        client = OpenArchievenClient()
        rec = self._search_rec(eventtype="Geboorte")
        cand = client._normalize(rec)
        self.assertEqual(cand.birth_date, "1900-05-01")

    def test_bruidegom_in_huwelijk_leaves_birth_death_empty(self):
        client = OpenArchievenClient()
        rec = self._search_rec(eventtype="Huwelijk", relationtype="Bruidegom")
        cand = client._normalize(rec)
        self.assertIsNone(cand.birth_date)
        self.assertIsNone(cand.death_date)


if __name__ == "__main__":
    unittest.main()

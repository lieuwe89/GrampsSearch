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


def _person(pid, first, last, birth=None):
    p = {
        "pid": pid,
        "a2a_PersonName": {
            "a2a_PersonNameFirstName": {"a2a_PersonNameFirstName": first},
            "a2a_PersonNameLastName": {"a2a_PersonNameLastName": last},
        },
    }
    if birth:
        y, m, d = birth
        p["a2a_BirthDate"] = {
            "a2a_Year": {"a2a_Year": str(y)},
            "a2a_Month": {"a2a_Month": str(m)} if m else {},
            "a2a_Day": {"a2a_Day": str(d)} if d else {},
        }
    return p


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


if __name__ == "__main__":
    unittest.main()

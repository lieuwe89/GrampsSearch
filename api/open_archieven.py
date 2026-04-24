"""Open Archieven (openarch.nl) connector.

Public API, no key. Each doc is one person×event; we dispatch
Dutch `eventtype` values onto birth/death fields. If the event is
neither, we return the record with date/place empty so the matcher
can still score on name.
"""

from typing import List, Optional
from .base import BaseConnector, ExternalPerson, ConnectorError

try:
    from names import parse_name  # top-level when GRAMPS loads tool.py
except ImportError:
    from ..names import parse_name  # package-relative when run as a package


BIRTH_EVENTS = ("geboorte", "doop", "birth", "baptism")
DEATH_EVENTS = ("overlijden", "begraven", "death", "burial")


PARTNER_ROLES = {"partner", "echtgenoot", "echtgenote", "weduwe", "weduwnaar"}

# Roles where the subject is the protagonist of the event — i.e. the
# event date belongs to them. Empty string tolerates archives that
# don't expose relationtype at all (fall back to eventtype alone).
BIRTH_SUBJECT_ROLES = frozenset({"kind", "dopeling", "geboren", ""})
DEATH_SUBJECT_ROLES = frozenset({"overledene", "begravene", ""})


class OpenArchievenClient(BaseConnector):
    source_name = "openarchieven"
    base_url = "https://api.openarch.nl/1.0/records/search.json"
    show_url = "https://api.openarch.nl/1.0/records/show.json"

    def __init__(self):
        # Per-instance cache keyed by (archive_code, identifier). Full
        # `show.json` bodies are ~5 KB; N candidates × 1 fetch each on
        # first selection. Skipped once `details_fetched` is set.
        self._detail_cache = {}

    def search(
        self,
        given: str,
        surname: str,
        year_from: Optional[int] = None,
        year_to: Optional[int] = None,
    ) -> List[ExternalPerson]:
        params = {
            "name": f"{given} {surname}".strip(),
            "eventYearFrom": year_from,
            "eventYearTo": year_to,
            "start": 0,
            "number": 20,
            "lang": "nl",
        }
        url = f"{self.base_url}?{self._qs(params)}"
        data = self._get_json(url)
        return [self._normalize(rec) for rec in data.get("response", {}).get("docs", [])]

    # ------------------------------------------------------------------
    # Detail fetch
    # ------------------------------------------------------------------

    def fetch_details(self, person: ExternalPerson) -> ExternalPerson:
        """Pull parents, spouse, children from `show.json`.

        Search docs only expose the subject's name + event. The A2A
        detail record lists every person in the deed plus
        `a2a_RelationEP` role links. We find the subject via its pid,
        then walk the relations to classify other persons in the deed.
        """
        if person.details_fetched:
            return person
        raw = person.raw or {}
        archive = raw.get("archive_code") or ""
        identifier = raw.get("identifier") or ""
        subject_pid = raw.get("pid") or ""
        if not (archive and identifier and subject_pid):
            person.details_fetched = True
            return person

        key = (archive, identifier)
        record = self._detail_cache.get(key)
        if record is None:
            url = f"{self.show_url}?{self._qs({'archive': archive, 'identifier': identifier, 'lang': 'nl'})}"
            try:
                body = self._get_json(url)
            except ConnectorError:
                person.details_fetched = True
                return person
            record = body[0] if isinstance(body, list) and body else body
            self._detail_cache[key] = record or {}

        self._apply_a2a(person, record, subject_pid)
        person.details_fetched = True
        return person

    @staticmethod
    def _apply_a2a(person: ExternalPerson, record: dict, subject_pid: str):
        persons = record.get("a2a_Person") or []
        relations = record.get("a2a_RelationEP") or []
        if not isinstance(persons, list):
            persons = [persons]
        if not isinstance(relations, list):
            relations = [relations]

        by_pid = {}
        for p in persons:
            pid = p.get("pid") or ""
            if pid:
                by_pid[pid] = p

        def norm(s):
            return (s or "").strip().lower()

        roles_by_pid = {}
        subject_role = ""
        for rel in relations:
            pid = (rel.get("a2a_PersonKeyRef") or {}).get("a2a_PersonKeyRef")
            rtype = norm((rel.get("a2a_RelationType") or {}).get("a2a_RelationType", ""))
            if not pid:
                continue
            roles_by_pid[pid] = rtype
            if pid == subject_pid:
                subject_role = rtype

        # Role interpretation is relative to the subject, not absolute:
        #   - Subject 'kind' (birth/baptism/death of subject):
        #     vader/moeder = subject's parents, other 'kind' = siblings (skip).
        #   - Subject 'vader'/'moeder' (parent in a child's deed):
        #     the *other* parent role = spouse; 'kind' rows = subject's children.
        #     vader/moeder is NOT the subject's own parent here — that would
        #     turn the co-parent into a grandparent.
        #   - Subject 'bruid'/'bruidegom' (marriage):
        #     opposite role = spouse. A2A here doesn't disambiguate whose
        #     parents 'vader'/'moeder' belong to, so skip parents.
        #   - Subject 'overledene'/'begravene' (death/burial):
        #     vader/moeder = parents; partner-style role = spouse.
        father_pid = mother_pid = spouse_pid = None
        child_pids = []

        if subject_role == "kind":
            for pid, rt in roles_by_pid.items():
                if pid == subject_pid:
                    continue
                if rt == "vader" and not father_pid:
                    father_pid = pid
                elif rt == "moeder" and not mother_pid:
                    mother_pid = pid
        elif subject_role in ("vader", "moeder"):
            other_parent = "moeder" if subject_role == "vader" else "vader"
            for pid, rt in roles_by_pid.items():
                if pid == subject_pid:
                    continue
                if rt == other_parent and not spouse_pid:
                    spouse_pid = pid
                elif rt == "kind":
                    child_pids.append(pid)
        elif subject_role in ("bruid", "bruidegom"):
            opposite = "bruidegom" if subject_role == "bruid" else "bruid"
            for pid, rt in roles_by_pid.items():
                if pid == subject_pid:
                    continue
                if rt == opposite and not spouse_pid:
                    spouse_pid = pid
        elif subject_role in ("overledene", "begravene"):
            for pid, rt in roles_by_pid.items():
                if pid == subject_pid:
                    continue
                if rt == "vader" and not father_pid:
                    father_pid = pid
                elif rt == "moeder" and not mother_pid:
                    mother_pid = pid
                elif rt in PARTNER_ROLES and not spouse_pid:
                    spouse_pid = pid

        fg, fs = _name_of(by_pid.get(father_pid))
        mg, ms = _name_of(by_pid.get(mother_pid))
        sg, ss = _name_of(by_pid.get(spouse_pid))
        person.father_given = person.father_given or fg
        person.father_surname = person.father_surname or fs
        person.mother_given = person.mother_given or mg
        person.mother_surname = person.mother_surname or ms
        person.spouse_given = person.spouse_given or sg
        person.spouse_surname = person.spouse_surname or ss

        # Phase 2: per-related-person birth/death dates when the A2A
        # record carries them. A2A always keeps each person's own
        # life-event dates distinct from the deed event, so using the
        # per-person blocks is correct regardless of which role they
        # played in this deed.
        person.father_birth = person.father_birth or _birth_date_of(by_pid.get(father_pid))
        person.father_death = person.father_death or _death_date_of(by_pid.get(father_pid))
        person.mother_birth = person.mother_birth or _birth_date_of(by_pid.get(mother_pid))
        person.mother_death = person.mother_death or _death_date_of(by_pid.get(mother_pid))
        person.spouse_birth = person.spouse_birth or _birth_date_of(by_pid.get(spouse_pid))
        person.spouse_death = person.spouse_death or _death_date_of(by_pid.get(spouse_pid))

        # Marriage event: only meaningful when subject is bruid/bruidegom,
        # because that's when the deed event *is* the marriage. Other
        # subjects (kind / overledene / vader / moeder) have their own
        # event type (birth / death / child's birth) in the same slot.
        if subject_role in ("bruid", "bruidegom"):
            mdate, mplace = _event_date_place(record)
            person.marriage_date = person.marriage_date or mdate
            person.marriage_place = person.marriage_place or mplace

        kids = []
        for cpid in child_pids:
            cg, cs = _name_of(by_pid.get(cpid))
            if cg or cs:
                kids.append({
                    "given": cg,
                    "surname": cs,
                    "birth": _birth_date_of(by_pid.get(cpid)),
                })
        if kids:
            person.children = kids

    # ------------------------------------------------------------------

    def _normalize(self, rec: dict) -> ExternalPerson:
        name = (rec.get("personname") or "").strip()
        parts = parse_name(name)
        given = parts.given
        surname = parts.surname

        date = self._fmt_date(rec.get("eventdate"))
        places = rec.get("eventplace") or []
        place = places[0] if places else ""
        eventtype = (rec.get("eventtype") or "").lower()
        relationtype = (rec.get("relationtype") or "").strip().lower()

        is_birth = any(w in eventtype for w in BIRTH_EVENTS)
        is_death = any(w in eventtype for w in DEATH_EVENTS)
        subject_owns_birth = relationtype in BIRTH_SUBJECT_ROLES
        subject_owns_death = relationtype in DEATH_SUBJECT_ROLES

        birth_date = date if (is_birth and subject_owns_birth) else None
        birth_place = place if birth_date else ""
        death_date = date if (is_death and subject_owns_death) else None
        death_place = place if death_date else ""

        father_g, father_s = self._extract_parent(rec, "father")
        mother_g, mother_s = self._extract_parent(rec, "mother")

        return ExternalPerson(
            source=self.source_name,
            source_id=rec.get("identifier", "") or rec.get("pid", ""),
            given=given,
            surname=surname,
            birth_date=birth_date,
            birth_place=birth_place,
            death_date=death_date,
            death_place=death_place,
            detail_url=rec.get("url", "") or "",
            father_given=father_g,
            father_surname=father_s,
            mother_given=mother_g,
            mother_surname=mother_s,
            raw=rec,
        )

    @staticmethod
    def _extract_parent(rec: dict, role: str):
        """Best-effort parent name extraction. Role: 'father' or 'mother'.

        OpenArchieven search docs vary by record type. Try split given/
        surname fields first, then a combined name field. Returns
        ("", "") if nothing is present.
        """
        g = (
            rec.get(f"{role}_firstname")
            or rec.get(f"{role}_first_name")
            or rec.get(f"{role}_givenname")
            or rec.get(f"person_{role}_firstname")
            or ""
        ).strip()
        s = (
            rec.get(f"{role}_lastname")
            or rec.get(f"{role}_last_name")
            or rec.get(f"{role}_surname")
            or rec.get(f"person_{role}_lastname")
            or ""
        ).strip()
        if g or s:
            return g, s
        full = (
            rec.get(f"{role}_name")
            or rec.get(f"{role}name")
            or rec.get(f"person_{role}_name")
            or ""
        ).strip()
        if full:
            p = parse_name(full)
            return p.given, p.full_surname()
        return "", ""

    @staticmethod
    def _fmt_date_a2a(d):
        if not isinstance(d, dict):
            return ""
        y = (d.get("a2a_Year") or {}).get("a2a_Year") or ""
        m = (d.get("a2a_Month") or {}).get("a2a_Month") or ""
        day = (d.get("a2a_Day") or {}).get("a2a_Day") or ""
        try:
            y = int(y) if y else 0
            m = int(m) if m else 0
            day = int(day) if day else 0
        except (ValueError, TypeError):
            return ""
        if not y:
            return ""
        if m and day:
            return f"{y:04d}-{m:02d}-{day:02d}"
        if m:
            return f"{y:04d}-{m:02d}"
        return f"{y:04d}"

    @staticmethod
    def _fmt_date(d):
        if not isinstance(d, dict):
            return None
        y = d.get("year")
        if not y:
            return None
        m = d.get("month") or 0
        day = d.get("day") or 0
        if m and day:
            return f"{y:04d}-{m:02d}-{day:02d}"
        if m:
            return f"{y:04d}-{m:02d}"
        return f"{y:04d}"


def _name_of(a2a_person):
    if not a2a_person:
        return "", ""
    name = a2a_person.get("a2a_PersonName") or {}
    g = (name.get("a2a_PersonNameFirstName") or {}).get("a2a_PersonNameFirstName", "") or ""
    s = (name.get("a2a_PersonNameLastName") or {}).get("a2a_PersonNameLastName", "") or ""
    return g.strip(), s.strip()


def _birth_date_of(a2a_person):
    if not a2a_person:
        return ""
    return OpenArchievenClient._fmt_date_a2a(a2a_person.get("a2a_BirthDate"))


def _death_date_of(a2a_person):
    if not a2a_person:
        return ""
    return OpenArchievenClient._fmt_date_a2a(a2a_person.get("a2a_DeathDate"))


def _event_date_place(record):
    """Pull the deed event's date + place from an A2A record.

    A2A nests the top-level event under `a2a_Event`. Structure varies
    by archive — event date follows the same nested year/month/day
    shape as `a2a_BirthDate`; place is usually a string under
    `a2a_EventPlace` > `a2a_Place`. Returns ("", "") if neither present.
    """
    if not isinstance(record, dict):
        return "", ""
    event = record.get("a2a_Event") or {}
    if isinstance(event, list):
        event = event[0] if event else {}
    if not isinstance(event, dict):
        return "", ""
    date = OpenArchievenClient._fmt_date_a2a(event.get("a2a_EventDate")) or ""
    place_block = event.get("a2a_EventPlace") or {}
    if isinstance(place_block, dict):
        place = (place_block.get("a2a_Place") or "")
        if isinstance(place, dict):
            place = place.get("a2a_Place") or ""
    else:
        place = ""
    return date, (place.strip() if isinstance(place, str) else "")

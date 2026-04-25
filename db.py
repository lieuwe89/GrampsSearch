"""GrampsSearch — database access layer.

Read helpers for extracting person data to send to APIs, and write
helpers for merging approved external data back into the GRAMPS db.
"""

from gramps.gen.const import GRAMPS_LOCALE as glocale
from gramps.gen.lib import (
    ChildRef,
    Citation,
    Date,
    Event,
    EventRef,
    EventType,
    Family,
    Name,
    Person,
    Place,
    PlaceName,
    Source,
    Surname,
)
from gramps.gen.db import DbTxn

_ = glocale.translation.gettext


class GrampsDb:
    def __init__(self, db):
        self.db = db

    # ------------------------------------------------------------------
    # Read
    # ------------------------------------------------------------------

    def get_active_person(self, uistate):
        handle = uistate.get_active("Person") if uistate else None
        if not handle:
            return None
        return self.db.get_person_from_handle(handle)

    def iter_people_missing_core_events(self):
        """Yield Person objects lacking a birth OR a death event reference."""
        for handle in self.db.get_person_handles():
            person = self.db.get_person_from_handle(handle)
            if not person:
                continue
            if person.get_birth_ref() is None or person.get_death_ref() is None:
                yield person

    def person_summary(self, person):
        """Return dict of core fields consumed by the matcher/UI."""
        name = person.get_primary_name()
        given = (name.get_first_name() or "").strip()
        surname = (name.get_surname() or "").strip()
        father, mother = self._parents_of(person)
        spouses, children = self._spouse_and_children(person)
        return {
            "gramps_id": person.get_gramps_id() or "",
            "handle": person.handle,
            "given": given,
            "surname": surname,
            "gender": person.get_gender(),
            "birth": self._event_summary(person.get_birth_ref()),
            "death": self._event_summary(person.get_death_ref()),
            "father": father,
            "mother": mother,
            "spouses": spouses,
            "children": children,
        }

    def _spouse_and_children(self, person):
        """Return (spouses, children) drawn from the person's own families.

        spouses: list of {given, surname} — the other parent in each family.
        children: list of {given, surname, birth_year}, deduped by handle.
        """
        spouses, children = [], []
        seen_spouse, seen_child = set(), set()
        for fam_handle in person.get_family_handle_list() or []:
            fam = self.db.get_family_from_handle(fam_handle)
            if not fam:
                continue
            father_h = fam.get_father_handle()
            mother_h = fam.get_mother_handle()
            other = None
            if father_h and father_h != person.handle:
                other = father_h
            elif mother_h and mother_h != person.handle:
                other = mother_h
            if other and other not in seen_spouse:
                seen_spouse.add(other)
                s = self._person_name_summary(other)
                if s:
                    spouses.append(s)
            for ref in fam.get_child_ref_list() or []:
                h = ref.ref
                if not h or h in seen_child:
                    continue
                seen_child.add(h)
                child_person = self.db.get_person_from_handle(h)
                if not child_person:
                    continue
                cname = child_person.get_primary_name()
                birth_year = ""
                birth_ref = child_person.get_birth_ref()
                if birth_ref:
                    ev = self.db.get_event_from_handle(birth_ref.ref)
                    if ev:
                        d = ev.get_date_object()
                        if d and not d.is_empty():
                            ymd = d.get_ymd()
                            if ymd and ymd[0]:
                                birth_year = str(ymd[0])
                children.append({
                    "given": (cname.get_first_name() or "").strip() if cname else "",
                    "surname": (cname.get_surname() or "").strip() if cname else "",
                    "birth": birth_year,
                })
        return spouses, children

    def _parents_of(self, person):
        """Return (father, mother) dicts with given/surname, or (None, None).

        Uses the main (preferred) parents family. Either parent may be
        None if the family has only one recorded parent.
        """
        fam_handle = person.get_main_parents_family_handle()
        if not fam_handle:
            return None, None
        family = self.db.get_family_from_handle(fam_handle)
        if not family:
            return None, None
        return (
            self._person_name_summary(family.get_father_handle()),
            self._person_name_summary(family.get_mother_handle()),
        )

    def _person_name_summary(self, handle):
        if not handle:
            return None
        p = self.db.get_person_from_handle(handle)
        if not p:
            return None
        name = p.get_primary_name()
        return {
            "given": (name.get_first_name() or "").strip() if name else "",
            "surname": (name.get_surname() or "").strip() if name else "",
            "birth_year": self._event_year(p.get_birth_ref()),
            "death_year": self._event_year(p.get_death_ref()),
        }

    def _event_year(self, ref):
        if ref is None:
            return None
        ev = self.db.get_event_from_handle(ref.ref)
        if ev is None:
            return None
        d = ev.get_date_object()
        if d is None or d.is_empty():
            return None
        ymd = d.get_ymd()
        if ymd and ymd[0]:
            return int(ymd[0])
        return None

    def _event_summary(self, ref):
        if ref is None:
            return None
        event = self.db.get_event_from_handle(ref.ref)
        if not event:
            return None
        d = event.get_date_object()
        ymd = d.get_ymd() if d and not d.is_empty() else None
        # An event with only a place (no year) yields (0, 0, 0); treat as no date.
        if ymd and not ymd[0]:
            ymd = None
        return {
            "date": ymd,
            "date_text": d.get_text() if d else "",
            "place": self._place_name(event.get_place_handle()),
        }

    def _place_name(self, place_handle):
        if not place_handle:
            return ""
        place = self.db.get_place_from_handle(place_handle)
        if not place:
            return ""
        return place.get_name().get_value() if place.get_name() else ""

    # ------------------------------------------------------------------
    # Write
    # ------------------------------------------------------------------

    def merge_fields(self, person, selected, source_title="External archive"):
        """Apply approved external fields to `person`.

        `selected` dict with optional keys:
          - birth: {"date_text": str|None, "place": str|None}
          - death: {"date_text": str|None, "place": str|None}
          - names: [{"given": str, "surname": str}]
          - family: {
                "father":  {"given","surname"} | None,
                "mother":  {"given","surname"} | None,
                "spouse":  {"given","surname"} | None,
                "children": [{"given","surname","birth"?}],
            }
          - source_url: str
        """
        with DbTxn(_("GrampsSearch merge"), self.db) as trans:
            citation_handle = self._ensure_citation(
                trans, source_title, selected.get("source_url", "")
            )

            if selected.get("birth"):
                self._set_event(trans, person, EventType.BIRTH, selected["birth"], citation_handle)
            if selected.get("death"):
                self._set_event(trans, person, EventType.DEATH, selected["death"], citation_handle)

            for alt in selected.get("names", []) or []:
                self._add_alternate_name(person, alt)

            self._import_family(trans, person, selected.get("family") or {}, citation_handle)

            self.db.commit_person(person, trans)

    def _set_event(self, trans, person, etype, data, citation_handle):
        if etype == EventType.BIRTH:
            ref = person.get_birth_ref()
            set_ref = person.set_birth_ref
        else:
            ref = person.get_death_ref()
            set_ref = person.set_death_ref

        if ref is None:
            event = Event()
            event.set_type(EventType(etype))
            self._apply_event_data(trans, event, data, citation_handle)
            self.db.add_event(event, trans)
            new_ref = EventRef()
            new_ref.ref = event.handle
            set_ref(new_ref)
        else:
            event = self.db.get_event_from_handle(ref.ref)
            self._apply_event_data(trans, event, data, citation_handle)
            self.db.commit_event(event, trans)

    def _apply_event_data(self, trans, event, data, citation_handle):
        if data.get("date_text"):
            d = Date()
            d.set_as_text(data["date_text"])
            event.set_date_object(d)
        if data.get("place"):
            place_handle = self._ensure_place(trans, data["place"])
            event.set_place_handle(place_handle)
        if citation_handle:
            event.add_citation(citation_handle)

    def _ensure_place(self, trans, name):
        for handle in self.db.get_place_handles():
            p = self.db.get_place_from_handle(handle)
            if p and p.get_name() and p.get_name().get_value() == name:
                return handle
        place = Place()
        pname = PlaceName()
        pname.set_value(name)
        place.set_name(pname)
        self.db.add_place(place, trans)
        return place.handle

    def _ensure_citation(self, trans, source_title, source_url):
        source = None
        for handle in self.db.get_source_handles():
            s = self.db.get_source_from_handle(handle)
            if s and s.get_title() == source_title:
                source = s
                break
        if source is None:
            source = Source()
            source.set_title(source_title)
            self.db.add_source(source, trans)

        citation = Citation()
        citation.set_reference_handle(source.handle)
        if source_url:
            citation.set_page(source_url)
        self.db.add_citation(citation, trans)
        return citation.handle

    def _add_alternate_name(self, person, alt):
        n = Name()
        n.set_first_name(alt.get("given", ""))
        surname = Surname()
        surname.set_surname(alt.get("surname", ""))
        n.add_surname(surname)
        person.add_alternate_name(n)

    # ------------------------------------------------------------------
    # Family import (parents / spouse / children)
    # ------------------------------------------------------------------

    def _import_family(self, trans, person, family_sel, citation_handle):
        """Create ticked relatives as new Person records and link via Family."""
        father_d = family_sel.get("father")
        mother_d = family_sel.get("mother")
        spouse_d = family_sel.get("spouse")
        children_d = family_sel.get("children") or []

        father_p = self._create_related_person(trans, "father", father_d, citation_handle) if father_d else None
        mother_p = self._create_related_person(trans, "mother", mother_d, citation_handle) if mother_d else None
        if father_p or mother_p:
            self._link_parents(
                trans,
                person,
                father_handle=father_p.handle if father_p else None,
                mother_handle=mother_p.handle if mother_p else None,
            )

        spouse_family_handle = None
        if spouse_d:
            spouse_p = self._create_related_person(trans, "spouse", spouse_d, citation_handle)
            fam = self._link_spouse(trans, person, spouse_p)
            spouse_family_handle = fam.handle
            m_date = spouse_d.get("marriage_date", "")
            m_place = spouse_d.get("marriage_place", "")
            if m_date or m_place:
                self._add_family_event(
                    trans, fam, EventType.MARRIAGE, m_date, m_place, citation_handle
                )

        for child_d in children_d:
            child_p = self._create_related_person(trans, "child", child_d, citation_handle)
            self._link_child(trans, person, child_p, spouse_family_handle)

    def _create_related_person(self, trans, role, data, citation_handle):
        """Create new Person with primary name, optional birth event, citation."""
        p = Person()
        n = Name()
        n.set_first_name(data.get("given", "") or "")
        sn = Surname()
        sn.set_surname(data.get("surname", "") or "")
        n.add_surname(sn)
        p.set_primary_name(n)
        if role == "father":
            p.set_gender(Person.MALE)
        elif role == "mother":
            p.set_gender(Person.FEMALE)
        else:
            p.set_gender(Person.UNKNOWN)
        if citation_handle:
            p.add_citation(citation_handle)
        self.db.add_person(p, trans)

        birth_text = data.get("birth") or data.get("birth_date")
        if birth_text:
            ev = Event()
            ev.set_type(EventType(EventType.BIRTH))
            d = Date()
            d.set_as_text(birth_text)
            ev.set_date_object(d)
            if citation_handle:
                ev.add_citation(citation_handle)
            self.db.add_event(ev, trans)
            ref = EventRef()
            ref.ref = ev.handle
            p.set_birth_ref(ref)

        death_text = data.get("death") or data.get("death_date")
        if death_text:
            ev = Event()
            ev.set_type(EventType(EventType.DEATH))
            d = Date()
            d.set_as_text(death_text)
            ev.set_date_object(d)
            if citation_handle:
                ev.add_citation(citation_handle)
            self.db.add_event(ev, trans)
            ref = EventRef()
            ref.ref = ev.handle
            p.set_death_ref(ref)

        self.db.commit_person(p, trans)
        return p

    def _add_family_event(self, trans, family, etype, date_text, place_text, citation_handle):
        ev = Event()
        ev.set_type(EventType(etype))
        if date_text:
            d = Date()
            d.set_as_text(date_text)
            ev.set_date_object(d)
        if place_text:
            ph = self._ensure_place(trans, place_text)
            ev.set_place_handle(ph)
        if citation_handle:
            ev.add_citation(citation_handle)
        self.db.add_event(ev, trans)
        ref = EventRef()
        ref.ref = ev.handle
        family.add_event_ref(ref)
        self.db.commit_family(family, trans)

    def _link_parents(self, trans, person, father_handle=None, mother_handle=None):
        """Attach father/mother to person's main-parents family (creating it if absent)."""
        fam_h = person.get_main_parents_family_handle()
        if fam_h:
            family = self.db.get_family_from_handle(fam_h)
        else:
            family = Family()
            self.db.add_family(family, trans)
            cref = ChildRef()
            cref.ref = person.handle
            family.add_child_ref(cref)
            person.add_parent_family_handle(family.handle)

        if father_handle and not family.get_father_handle():
            family.set_father_handle(father_handle)
            father = self.db.get_person_from_handle(father_handle)
            father.add_family_handle(family.handle)
            self.db.commit_person(father, trans)
        if mother_handle and not family.get_mother_handle():
            family.set_mother_handle(mother_handle)
            mother = self.db.get_person_from_handle(mother_handle)
            mother.add_family_handle(family.handle)
            self.db.commit_person(mother, trans)

        self.db.commit_family(family, trans)

    def _link_spouse(self, trans, person, spouse_person):
        """Create new Family linking `person` and `spouse_person`."""
        family = Family()
        self.db.add_family(family, trans)
        if person.get_gender() == Person.FEMALE:
            family.set_mother_handle(person.handle)
            family.set_father_handle(spouse_person.handle)
        else:
            family.set_father_handle(person.handle)
            family.set_mother_handle(spouse_person.handle)
        person.add_family_handle(family.handle)
        spouse_person.add_family_handle(family.handle)
        self.db.commit_family(family, trans)
        self.db.commit_person(spouse_person, trans)
        return family

    def _link_child(self, trans, person, child_person, preferred_family_handle=None):
        """Add child to person's family. Prefer spouse family; else first existing; else create solo."""
        fam_h = preferred_family_handle
        if not fam_h:
            fam_handles = person.get_family_handle_list() or []
            fam_h = fam_handles[0] if fam_handles else None
        if fam_h:
            family = self.db.get_family_from_handle(fam_h)
        else:
            family = Family()
            if person.get_gender() == Person.FEMALE:
                family.set_mother_handle(person.handle)
            else:
                family.set_father_handle(person.handle)
            self.db.add_family(family, trans)
            person.add_family_handle(family.handle)

        cref = ChildRef()
        cref.ref = child_person.handle
        family.add_child_ref(cref)
        child_person.add_parent_family_handle(family.handle)

        self.db.commit_family(family, trans)
        self.db.commit_person(child_person, trans)

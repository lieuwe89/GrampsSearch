"""AlleGroningers.nl connector — Memorix Genealogy backend.

API key is public (embedded in site source). Endpoint confirmed
against obsidian note `Groninger Archieven API.md`.

Event-date attribution is role-aware: the deed's `datum` refers to
the event itself (birth, death, marriage, baptism, burial), so only
the subject of that event should inherit it as their own birth or
death. Parents appearing in a child's birth deed get no date from
the deed itself; if the record includes `leeftijd` (age at event)
we derive an approximate birth year instead.
"""

import re
from typing import List, Optional
from .base import BaseConnector, ExternalPerson

try:
    from names import parse_name, strip_tussenvoegsel
except ImportError:
    from ..names import parse_name, strip_tussenvoegsel


# Role is the trailing token of `entity_type` (e.g. `bs_g_kind` → "kind",
# `bs_h_vaderbruid` → "vaderbruid"). Marriage-deed parents use glued
# role-specific tokens (`vaderbruid`, `moederbruidegom`) rather than
# the plain `vader`/`moeder` used in birth/death deeds.
#
# Parent roles are also subjects: when the name-search hit is a father
# or mother, siblings-in-deed include the child (their kid) and the
# other parent (their spouse). Grandparents aren't in the deed, so
# parent-subject rows get no father/mother.
SUBJECT_ROLES = frozenset({
    "kind", "overledene", "begravene", "bruid", "bruidegom",
    "vader", "moeder",
    "vaderbruid", "moederbruid",
    "vaderbruidegom", "moederbruidegom",
})

# Per-subject lookup of which sibling roles are this subject's parents.
# Parent-subject rows (vader/moeder/...) are intentionally absent — their
# parents would be grandparents, not present in the deed.
PARENT_ROLES_FOR_SUBJECT = {
    "kind":       ("vader", "moeder"),
    "overledene": ("vader", "moeder"),
    "begravene":  ("vader", "moeder"),
    "bruid":      ("vaderbruid", "moederbruid"),
    "bruidegom":  ("vaderbruidegom", "moederbruidegom"),
}

# Spouse role in the same deed. For bride/groom the partner is spouse.
# For parent-subjects the opposite-gender parent role is the spouse:
# birth/death deed → vader ↔ moeder; marriage deed → each parent-pair
# is a couple (vaderbruid ↔ moederbruid, vaderbruidegom ↔ moederbruidegom).
SPOUSE_ROLE_FOR_SUBJECT = {
    "bruid":           "bruidegom",
    "bruidegom":       "bruid",
    "vader":           "moeder",
    "moeder":          "vader",
    "vaderbruid":      "moederbruid",
    "moederbruid":     "vaderbruid",
    "vaderbruidegom":  "moederbruidegom",
    "moederbruidegom": "vaderbruidegom",
}

# For parent-subject rows, which child roles in the same deed are
# this subject's children. Birth/death deed: the `kind` is their child.
# Marriage deed: only the matching bride or groom is their child —
# the other side's bride/groom is a child-in-law, not a child.
CHILD_ROLES_FOR_SUBJECT = {
    "vader":           ("kind",),
    "moeder":          ("kind",),
    "vaderbruid":      ("bruid",),
    "moederbruid":     ("bruid",),
    "vaderbruidegom":  ("bruidegom",),
    "moederbruidegom": ("bruidegom",),
}

# Subjects whose deed *is* their birth event (civil birth, baptism).
BIRTH_SUBJECTS = frozenset({"kind"})
# Subjects whose deed *is* their death event (civil death, burial).
DEATH_SUBJECTS = frozenset({"overledene", "begravene"})
# Subjects whose deed *is* their marriage event. Parents of bride/groom
# in the same deed were marrying off their child, not themselves, so
# their own wedding date isn't in this record.
MARRIAGE_SUBJECTS = frozenset({"bruid", "bruidegom"})

# Age parsing — Memorix writes `leeftijd` as "33 jaar", "13 weken",
# "3 maanden", "10 dagen", sometimes abbreviated or with punctuation.
_AGE_YEAR_RE = re.compile(r"(\d+)\s*(?:jaar|jaren|j\.?|yr)", re.IGNORECASE)
_AGE_SUB_YEAR_RE = re.compile(
    r"\d+\s*(?:week|weken|wk|dag|dagen|d\.|maand|maanden|mnd|month)",
    re.IGNORECASE,
)


class AlleGroningersClient(BaseConnector):
    source_name = "allegroningers"
    base_url = "https://webservices.memorix.nl/genealogy/person"
    api_key = "6976bb7e-0c61-4f03-bf5b-df645d5fd086"
    # AG site is an Angular SPA. Routes registered: /persons (list),
    # /deeds/:id?person=. There is no /persons/:id — unmatched paths
    # fall through to otherwise("/not-found"). Link to the deed and
    # highlight the person via the `person` query param; the site's
    # picIdFilter matches the person row whose `id` equals that value.
    detail_url_tmpl = (
        "https://www.allegroningers.nl/zoeken-op-naam/deeds/{deed_id}?person={person_id}"
    )

    def __init__(self):
        # Per-instance sibling cache keyed by deed_id. The /person query
        # with `fq=deed_id:X` returns all persons in a deed, which lets
        # us find parent rows that aren't in the main name-search result.
        self._sibling_cache = {}

    def search(
        self,
        given: str,
        surname: str,
        year_from: Optional[int] = None,
        year_to: Optional[int] = None,
    ) -> List[ExternalPerson]:
        q = f"{given} {surname}".strip()
        params = {
            "apiKey": self.api_key,
            "q": q,
            "rows": 25,
        }
        fq = self._year_fq(year_from, year_to)
        if fq:
            params["fq"] = fq
        url = f"{self.base_url}?{self._qs(params)}"
        data = self._get_json(url)
        persons = data.get("person", [])

        # Fetch siblings (father, mother, ...) for subject-role rows.
        # Memorix name-search only returns rows matching the queried
        # name, so parent rows in the same deed must be pulled by
        # deed_id. Skipped for non-subject roles (father / mother / etc.)
        # because those rows' parents would be grandparents, not useful.
        by_deed = {}
        for rec in persons:
            if self._role_of(rec) not in SUBJECT_ROLES:
                continue
            did = rec.get("deed_id")
            if not did or did in by_deed:
                continue
            by_deed[did] = self._fetch_deed_persons(did)

        return [self._normalize(rec, by_deed) for rec in persons]

    def _fetch_deed_persons(self, deed_id: str) -> List[dict]:
        cached = self._sibling_cache.get(deed_id)
        if cached is not None:
            return cached
        params = {
            "apiKey": self.api_key,
            "fq": f"deed_id:{deed_id}",
            "rows": 20,
        }
        url = f"{self.base_url}?{self._qs(params)}"
        try:
            data = self._get_json(url)
        except Exception:
            data = {}
        persons = data.get("person", []) or []
        self._sibling_cache[deed_id] = persons
        return persons

    @staticmethod
    def _year_fq(year_from: Optional[int], year_to: Optional[int]) -> Optional[str]:
        # Memorix indexes the event date as YYYYMMDD in `search_i_datum`
        # (integer). Bounds use 0101 / 1231 to cover whole years; open
        # ends use Solr wildcard `*`. Field name confirmed by intercepting
        # allegroningers.nl's own `/filters` call.
        if not year_from and not year_to:
            return None
        lo = f"{int(year_from):04d}0101" if year_from else "*"
        hi = f"{int(year_to):04d}1231" if year_to else "*"
        return f"search_i_datum:[{lo} TO {hi}]"

    def _normalize(self, rec: dict, by_deed: dict) -> ExternalPerson:
        meta = rec.get("metadata", {}) or {}

        # Prefer explicit fields when present; fall back to display name.
        given = (meta.get("voornaam") or "").strip()
        surname = (meta.get("geslachtsnaam") or meta.get("achternaam") or "").strip()
        if surname:
            # Memorix sometimes bakes the tussenvoegsel into the surname
            # field ("van der Berg") — normalise to core surname so the
            # matcher scores against an equivalent local surname.
            _, surname = strip_tussenvoegsel(surname)
        if not given and not surname:
            display = (meta.get("person_display_name") or "").strip()
            parts = parse_name(display)
            given = parts.given
            surname = parts.surname

        role = self._role_of(rec)
        event_date = meta.get("datum")
        event_place = meta.get("plaats", "") or ""

        birth_date = None
        birth_place = ""
        death_date = None
        death_place = ""

        if role in BIRTH_SUBJECTS:
            birth_date = event_date
            birth_place = event_place
        elif role in DEATH_SUBJECTS:
            death_date = event_date
            death_place = event_place
        # Other roles (parents, witnesses, bride, groom): the event
        # isn't theirs, so leave date + place empty. birth_date may be
        # filled below via the `leeftijd` age-at-event shortcut.

        if not birth_date:
            derived = self._derive_birth_year(meta.get("leeftijd", ""), event_date)
            if derived:
                birth_date = derived

        father_g, father_s, mother_g, mother_s = self._parents_from_siblings(
            rec, by_deed
        )
        spouse_g, spouse_s = self._spouse_from_siblings(rec, by_deed)
        children = self._children_from_siblings(rec, by_deed)
        father_birth, mother_birth = self._parent_birth_years_from_siblings(
            rec, by_deed
        )
        spouse_birth = self._spouse_birth_year_from_siblings(rec, by_deed)
        # AG deeds don't expose parent/spouse death dates (a parent in a
        # birth/death/marriage deed isn't dying in that deed), so the
        # {father,mother,spouse}_death fields stay empty here.
        marriage_date = event_date if role in MARRIAGE_SUBJECTS else ""
        marriage_place = event_place if role in MARRIAGE_SUBJECTS else ""

        uuid = rec.get("entity_uuid", "")
        person_id = str(rec.get("id") or "")
        deed_id = rec.get("deed_id") or ""
        detail_url = (
            self.detail_url_tmpl.format(deed_id=deed_id, person_id=person_id)
            if deed_id and person_id
            else ""
        )
        return ExternalPerson(
            source=self.source_name,
            source_id=uuid or person_id,
            given=given,
            surname=surname,
            birth_date=birth_date,
            birth_place=birth_place,
            death_date=death_date,
            death_place=death_place,
            detail_url=detail_url,
            father_given=father_g,
            father_surname=father_s,
            mother_given=mother_g,
            mother_surname=mother_s,
            spouse_given=spouse_g,
            spouse_surname=spouse_s,
            father_birth=father_birth,
            mother_birth=mother_birth,
            spouse_birth=spouse_birth,
            marriage_date=marriage_date or "",
            marriage_place=marriage_place,
            # Non-parent subjects (kind/overledene/bruid/bruidegom) don't
            # have their own children in this deed — grandparents show up
            # only in the grandchild's deed and a reverse query isn't
            # cheap. Parent-subjects (vader/moeder/...) do: the matching
            # kind / bruid / bruidegom row in the deed is their child.
            children=children,
            details_fetched=True,
            raw=rec,
        )

    @staticmethod
    def _role_of(rec: dict) -> str:
        """Trailing role token from entity_type ('vader', 'kind', ...)."""
        et = (rec.get("entity_type") or "").lower()
        if not et:
            return ""
        return et.rsplit("_", 1)[-1]

    @classmethod
    def _parents_from_siblings(cls, rec: dict, by_deed: dict):
        """For a subject row, look up the father + mother rows sharing
        the same deed_id. Parent-role names depend on subject role:
        birth/death deeds use plain 'vader'/'moeder', marriage deeds
        use 'vaderbruid'/'moederbruid' vs 'vaderbruidegom'/'moederbruidegom'.
        Returns (father_given, father_surname, mother_given, mother_surname).
        """
        role = cls._role_of(rec)
        parent_roles = PARENT_ROLES_FOR_SUBJECT.get(role)
        if not parent_roles:
            return "", "", "", ""
        father_role, mother_role = parent_roles
        deed_id = rec.get("deed_id")
        if not deed_id:
            return "", "", "", ""
        siblings = by_deed.get(deed_id, []) if by_deed else []

        father_g = father_s = mother_g = mother_s = ""
        for sib in siblings:
            if sib is rec:
                continue
            sib_role = cls._role_of(sib)
            sm = sib.get("metadata", {}) or {}
            g = (sm.get("voornaam") or "").strip()
            s = (sm.get("geslachtsnaam") or sm.get("achternaam") or "").strip()
            if s:
                _, s = strip_tussenvoegsel(s)
            if sib_role == father_role and not father_g and not father_s:
                father_g, father_s = g, s
            elif sib_role == mother_role and not mother_g and not mother_s:
                mother_g, mother_s = g, s
        return father_g, father_s, mother_g, mother_s

    @classmethod
    def _spouse_from_siblings(cls, rec: dict, by_deed: dict):
        """Opposite-role partner in the same deed. Bride/groom → partner;
        vader ↔ moeder on a birth/death deed; parent-of-bride ↔ parent-of-bride
        (and parent-of-groom pair likewise) on a marriage deed.
        Non-matching subjects return empty.
        """
        role = cls._role_of(rec)
        spouse_role = SPOUSE_ROLE_FOR_SUBJECT.get(role)
        if not spouse_role:
            return "", ""
        deed_id = rec.get("deed_id")
        if not deed_id:
            return "", ""
        siblings = by_deed.get(deed_id, []) if by_deed else []
        for sib in siblings:
            if sib is rec:
                continue
            if cls._role_of(sib) != spouse_role:
                continue
            sm = sib.get("metadata", {}) or {}
            g = (sm.get("voornaam") or "").strip()
            s = (sm.get("geslachtsnaam") or sm.get("achternaam") or "").strip()
            if s:
                _, s = strip_tussenvoegsel(s)
            return g, s
        return "", ""

    @classmethod
    def _children_from_siblings(cls, rec: dict, by_deed: dict):
        """For parent-subject rows, child rows in the same deed that are
        this subject's own children. Birth/death deed: `kind`. Marriage
        deed: bride or groom (whichever matches the parent role's side).
        Non-parent subjects return an empty list.
        """
        role = cls._role_of(rec)
        child_roles = CHILD_ROLES_FOR_SUBJECT.get(role)
        if not child_roles:
            return []
        deed_id = rec.get("deed_id")
        if not deed_id:
            return []
        siblings = by_deed.get(deed_id, []) if by_deed else []
        event_date = (rec.get("metadata", {}) or {}).get("datum") or ""
        children = []
        for sib in siblings:
            if sib is rec:
                continue
            if cls._role_of(sib) not in child_roles:
                continue
            sm = sib.get("metadata", {}) or {}
            g = (sm.get("voornaam") or "").strip()
            s = (sm.get("geslachtsnaam") or sm.get("achternaam") or "").strip()
            if s:
                _, s = strip_tussenvoegsel(s)
            if not g and not s:
                continue
            # Only kind rows inherit the deed date as their birth; the
            # bride/groom's deed date is their marriage, not their birth.
            birth = event_date if cls._role_of(sib) == "kind" else ""
            children.append({"given": g, "surname": s, "birth": birth})
        return children

    @classmethod
    def _parent_birth_years_from_siblings(cls, rec: dict, by_deed: dict):
        """Derive father/mother birth years from their sibling rows'
        `leeftijd` + the deed date. Returns ("", "") when the record
        has no sibling fetch or the parent rows lack leeftijd.
        """
        role = cls._role_of(rec)
        parent_roles = PARENT_ROLES_FOR_SUBJECT.get(role)
        if not parent_roles:
            return "", ""
        father_role, mother_role = parent_roles
        deed_id = rec.get("deed_id")
        if not deed_id:
            return "", ""
        siblings = by_deed.get(deed_id, []) if by_deed else []
        event_date = (rec.get("metadata", {}) or {}).get("datum") or ""
        father_birth = mother_birth = ""
        for sib in siblings:
            if sib is rec:
                continue
            sib_role = cls._role_of(sib)
            if sib_role not in (father_role, mother_role):
                continue
            sm = sib.get("metadata", {}) or {}
            derived = cls._derive_birth_year(sm.get("leeftijd", ""), event_date)
            if not derived:
                continue
            if sib_role == father_role and not father_birth:
                father_birth = derived
            elif sib_role == mother_role and not mother_birth:
                mother_birth = derived
        return father_birth, mother_birth

    @classmethod
    def _spouse_birth_year_from_siblings(cls, rec: dict, by_deed: dict):
        """Derive spouse birth year from the opposite-role sibling's
        `leeftijd` + deed date. Returns "" when unavailable.
        """
        role = cls._role_of(rec)
        spouse_role = SPOUSE_ROLE_FOR_SUBJECT.get(role)
        if not spouse_role:
            return ""
        deed_id = rec.get("deed_id")
        if not deed_id:
            return ""
        siblings = by_deed.get(deed_id, []) if by_deed else []
        event_date = (rec.get("metadata", {}) or {}).get("datum") or ""
        for sib in siblings:
            if sib is rec or cls._role_of(sib) != spouse_role:
                continue
            sm = sib.get("metadata", {}) or {}
            derived = cls._derive_birth_year(sm.get("leeftijd", ""), event_date)
            if derived:
                return derived
        return ""

    @staticmethod
    def _derive_birth_year(leeftijd, event_date):
        """Approximate birth year from age-at-event + deed date.

        'leeftijd' is Memorix's age field. 'event_date' is YYYY[-MM-DD].
        Returns a 4-digit year string (matches the matcher's year
        extractor) or None.
        """
        if not leeftijd or not event_date:
            return None
        try:
            year = int(str(event_date)[:4])
        except (ValueError, TypeError):
            return None
        m = _AGE_YEAR_RE.search(str(leeftijd))
        if m:
            return str(year - int(m.group(1)))
        if _AGE_SUB_YEAR_RE.search(str(leeftijd)):
            return str(year)
        return None

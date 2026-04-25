"""GrampsSearch — pre-merge genealogical impossibility validation.

The rule engine (`_before`, `_overlaps`, `run_rules`, `run_rules_subset`)
is a vendored copy of GrampsClean v0.4 `tab_impossibilities.py` — keep in
step. Source path:
  /Users/lieuwejongsma/GRAMPS plugin/tab_impossibilities.py

Two public entry points (one per stage):
  validate_candidate(local, cand, thresholds)
      Called by the scan worker after `filter_and_rank`. Drops candidates
      whose subject+cand fusion is chronologically impossible.
  validate_merge(local, selected, neighborhood, thresholds)
      Called by the merge dialog (live, on toggle) and once more
      defensively before commit.

Both entry points build a `{"persons": {...}, "families": {...}}` snapshot
of plain Python types in the shape `run_rules` expects, then post-process
findings with a `field` key for the UI mapping layer.
"""

# Synced from GrampsClean v0.4 tab_impossibilities.py — keep in step.

import re

_YEAR_RE = re.compile(r"\b(\d{3,4})\b")


def _extract_year(text):
    """First 3- or 4-digit run in `text`, as int. None for empty/unparseable."""
    if not text:
        return None
    m = _YEAR_RE.search(str(text))
    return int(m.group(1)) if m else None


def _before(a, b):
    """Return True if date tuple a is definitively before date tuple b.

    Uses the finest precision both dates share:
      both have day → (year, month, day) comparison
      both have month → (year, month) comparison
      otherwise → year-only comparison
    Returns False if either date is None.
    """
    if a is None or b is None:
        return False
    if a[1] and b[1]:
        if a[2] and b[2]:
            return a < b
        return (a[0], a[1]) < (b[0], b[1])
    return a[0] < b[0]


def _overlaps(f1, f2):
    """Return True if two family marriage periods may overlap.

    Two families definitively do NOT overlap only if f1 has a recorded
    divorce before f2's marriage starts (or vice versa).  When in doubt,
    assumes possible overlap (conservative — produces Warning, not Error).
    """
    if not f1["marriage"] or not f2["marriage"]:
        return False  # can't determine overlap without marriage dates

    # Put the earlier marriage first
    if _before(f2["marriage"], f1["marriage"]):
        f1, f2 = f2, f1

    # f1 is earlier. If f1 has a divorce before f2 married, no overlap.
    if f1["divorce"] and _before(f1["divorce"], f2["marriage"]):
        return False

    return True


def run_rules(snapshot, thresholds):
    """Run all 15 impossibility rules against the snapshot.

    Vendored verbatim from GrampsClean v0.4 tab_impossibilities.run_rules.
    Pure Python — no DB access. Returns a list of finding dicts.
    """
    persons = snapshot["persons"]
    families = snapshot["families"]
    findings = []

    def add(person_handle, family_handle, rule_id, rule_name, severity, detail):
        findings.append({
            "person_handle": person_handle,
            "family_handle": family_handle,
            "rule_id": rule_id,
            "rule_name": rule_name,
            "severity": severity,
            "detail": detail,
        })

    for handle, p in persons.items():
        birth = p["birth"]
        death = p["death"]
        burial = p["burial"]

        if death and birth and _before(death, birth):
            add(handle, None, "R01", "Death before birth", "Error",
                f"Death {death[0]} before birth {birth[0]}")

        if burial and death and _before(burial, death):
            add(handle, None, "R02", "Burial before death", "Error",
                f"Burial {burial[0]} before death {death[0]}")

        if p["birth_count"] > 1:
            add(handle, None, "R03", "Duplicate birth events", "Error",
                f"{p['birth_count']} birth events recorded")

        if p["death_count"] > 1:
            add(handle, None, "R04", "Duplicate death events", "Error",
                f"{p['death_count']} death events recorded")

        if birth:
            early = [d for d in p["life_event_dates"] if _before(d, birth)]
            if early:
                add(handle, None, "R05", "Event date before birth", "Warning",
                    f"{len(early)} event(s) predate birth {birth[0]}")

        if death:
            late = [d for d in p["life_event_dates"] if _before(death, d)]
            if late:
                add(handle, None, "R06", "Event date after death", "Warning",
                    f"{len(late)} event(s) postdate death {death[0]}")

    for fam_handle, fam in families.items():
        father = persons.get(fam["father_handle"]) if fam["father_handle"] else None
        mother = persons.get(fam["mother_handle"]) if fam["mother_handle"] else None
        marriage = fam["marriage"]

        for child_handle in fam["child_handles"]:
            child = persons.get(child_handle)
            if child is None:
                continue
            child_birth = child["birth"]
            child_year = child_birth[0] if child_birth else None

            for plabel, parent in (("father", father), ("mother", mother)):
                if parent and child_birth and parent["birth"]:
                    if _before(child_birth, parent["birth"]):
                        add(child_handle, fam_handle,
                            "R07", "Child born before parent", "Error",
                            f"Child born {child_birth[0]}, {plabel} born {parent['birth'][0]}")

            if father and child_year and father["death"]:
                father_death_year = father["death"][0]
                limit = thresholds.get("father_postdeath_years", 1)
                if child_year > father_death_year + limit:
                    add(child_handle, fam_handle,
                        "R08", "Child born after father's death", "Error",
                        f"Child born {child_year}, father died {father_death_year}")

            if mother and child_birth and mother["death"]:
                if _before(mother["death"], child_birth):
                    add(child_handle, fam_handle,
                        "R09", "Child born after mother's death", "Error",
                        f"Child born {child_birth[0]}, mother died {mother['death'][0]}")

            if child_year:
                for plabel, parent, min_key, default_min in (
                    ("Mother", mother, "mother_min_age", 12),
                    ("Father", father, "father_min_age", 13),
                ):
                    if parent and parent["birth"]:
                        age = child_year - parent["birth"][0]
                        if age < thresholds.get(min_key, default_min):
                            add(child_handle, fam_handle,
                                "R10", "Parent too young at child's birth", "Warning",
                                f"{plabel} ~{age} yrs old at child's birth {child_year}")

            if child_year:
                for plabel, parent, max_key, default_max in (
                    ("Mother", mother, "mother_max_age", 60),
                    ("Father", father, "father_max_age", 90),
                ):
                    if parent and parent["birth"]:
                        age = child_year - parent["birth"][0]
                        if age > thresholds.get(max_key, default_max):
                            add(child_handle, fam_handle,
                                "R11", "Parent implausibly old at child's birth", "Warning",
                                f"{plabel} ~{age} yrs old at child's birth {child_year}")

        if marriage:
            for plabel, parent, phd in (
                ("father", father, fam["father_handle"]),
                ("mother", mother, fam["mother_handle"]),
            ):
                if parent and parent["birth"] and _before(marriage, parent["birth"]):
                    add(phd, fam_handle,
                        "R12", "Marriage before birth of spouse", "Error",
                        f"Marriage {marriage[0]} before {plabel} born {parent['birth'][0]}")

        if marriage:
            for plabel, parent, phd in (
                ("father", father, fam["father_handle"]),
                ("mother", mother, fam["mother_handle"]),
            ):
                if parent and parent["death"] and _before(parent["death"], marriage):
                    add(phd, fam_handle,
                        "R13", "Marriage after death of spouse", "Error",
                        f"Marriage {marriage[0]} after {plabel} died {parent['death'][0]}")

    findings.sort(
        key=lambda f: (f["rule_id"], persons.get(f["person_handle"], {}).get("name", ""))
    )
    return findings


def run_rules_subset(snapshot, thresholds, rule_ids):
    """Run rules and return only findings whose rule_id is in `rule_ids`."""
    return [f for f in run_rules(snapshot, thresholds) if f["rule_id"] in rule_ids]


_CAND_RULES = {"R01", "R07", "R08", "R09"}


def _date_tuple_from_year(year):
    """Convert a year (int / int-string) to a date tuple `(year, 0, 0)`, or None."""
    return (int(year), 0, 0) if year else None


def _local_year(field, key):
    """Pull a year from a local relative-summary dict.

    Tolerates both the legacy shape (no birth_year/death_year) and the
    Task 6 shape that adds them. Falls back to None on absence.
    """
    if not field:
        return None
    y = field.get(key)
    if isinstance(y, int):
        return y
    if isinstance(y, str) and y.strip():
        try:
            return int(y.strip())
        except ValueError:
            return _extract_year(y)
    return None


def _person_from_local(local):
    """Snapshot person dict for the subject, built from db.person_summary output."""
    birth = (local.get("birth") or {}).get("date")
    death = (local.get("death") or {}).get("date")
    # An event with only a place yields a (0, 0, 0) tuple. Treat as no date so
    # the rule engine doesn't compare against year zero.
    if birth and not birth[0]:
        birth = None
    if death and not death[0]:
        death = None
    return {
        "name": f"{local.get('given','')} {local.get('surname','')}".strip(),
        "gramps_id": local.get("gramps_id", ""),
        "birth": birth if birth else None,
        "death": death if death else None,
        "burial": None,
        "birth_count": 1 if birth else 0,
        "death_count": 1 if death else 0,
        "life_event_dates": [],
        "parent_family_handles": [],
        "child_family_handles": [],
    }


def _person_from_relative(rel, role):
    """Snapshot person dict for an already-known relative (parent, spouse, child).

    `rel` is the `_person_name_summary` shape: `{given, surname, birth_year?, death_year?}`.
    """
    if not rel:
        return None
    return {
        "name": f"{rel.get('given','')} {rel.get('surname','')}".strip() or role,
        "gramps_id": "",
        "birth": _date_tuple_from_year(_local_year(rel, "birth_year")),
        "death": _date_tuple_from_year(_local_year(rel, "death_year")),
        "burial": None,
        "birth_count": 0,
        "death_count": 0,
        "life_event_dates": [],
        "parent_family_handles": [],
        "child_family_handles": [],
    }


def _synthesize_snapshot_candidate(local, cand):
    """Build a single-person snapshot fusing local + cand for R01/R07-R09."""
    subject = _person_from_local(local)
    cand_birth = _date_tuple_from_year(_extract_year(cand.birth_date))
    cand_death = _date_tuple_from_year(_extract_year(cand.death_date))
    if cand_birth and not subject["birth"]:
        subject["birth"] = cand_birth
        subject["birth_count"] = 1
    if cand_death and not subject["death"]:
        subject["death"] = cand_death
        subject["death_count"] = 1

    persons = {"local": subject}
    families = {}

    father = _person_from_relative(local.get("father"), "father")
    mother = _person_from_relative(local.get("mother"), "mother")

    if father or mother:
        if father:
            persons["local_father"] = father
            father["parent_family_handles"].append("local_parents")
        if mother:
            persons["local_mother"] = mother
            mother["parent_family_handles"].append("local_parents")
        subject["child_family_handles"].append("local_parents")
        families["local_parents"] = {
            "gramps_id": "",
            "father_handle": "local_father" if father else None,
            "mother_handle": "local_mother" if mother else None,
            "child_handles": ["local"],
            "marriage": None,
            "divorce": None,
        }

    return {"persons": persons, "families": families}


def validate_candidate(local, cand, thresholds):
    """Run candidate-stage rules; return list of findings (Errors only)."""
    snapshot = _synthesize_snapshot_candidate(local, cand)
    findings = run_rules_subset(snapshot, thresholds, _CAND_RULES)
    for f in findings:
        f["field"] = _handle_to_field(f["person_handle"], f["rule_id"], snapshot)
    return findings


def _handle_to_field(handle, rule_id, snapshot):
    """Map a synthetic handle to the UI row that should display the icon.

    Heuristic: imported (`new_*`) handles win over `local_*`; "local" itself
    falls back to "death" for R01 (the imported death is the usual cause)
    and "birth" otherwise.
    """
    if handle is None:
        return None
    if handle == "local":
        return "death" if rule_id == "R01" else "birth"
    if handle.endswith("_father"):
        return "father"
    if handle.endswith("_mother"):
        return "mother"
    if handle.startswith("new_spouse") or handle.startswith("local_spouse"):
        return "spouse"
    if "child_" in handle:
        idx = handle.rsplit("_", 1)[-1]
        return f"child:{idx}" if idx.isdigit() else "child:0"
    return None


_MERGE_RULES = {"R01", "R02", "R07", "R08", "R09", "R10", "R11", "R12", "R13"}


def _person_from_imported(rel, role):
    """Snapshot person dict from a `selected.family.<role>` import dict.

    `rel` shape: `{given, surname, birth?, death?, marriage_date?, marriage_place?}`
    where birth/death are date-text strings extracted by the connectors.
    """
    return {
        "name": f"{rel.get('given','')} {rel.get('surname','')}".strip() or role,
        "gramps_id": "",
        "birth": _date_tuple_from_year(_extract_year(rel.get("birth"))),
        "death": _date_tuple_from_year(_extract_year(rel.get("death"))),
        "burial": None,
        "birth_count": 0,
        "death_count": 0,
        "life_event_dates": [],
        "parent_family_handles": [],
        "child_family_handles": [],
    }


def _synthesize_snapshot_merge(local, selected, neighborhood):
    """Build subject + existing-DB relatives + imported-from-merge relatives."""
    subject = _person_from_local(local)

    # Imported birth/death override the subject's blank slots
    sel_birth = (selected.get("birth") or {}).get("date_text") or ""
    sel_death = (selected.get("death") or {}).get("date_text") or ""
    sb = _date_tuple_from_year(_extract_year(sel_birth))
    sd = _date_tuple_from_year(_extract_year(sel_death))
    if sb and not subject["birth"]:
        subject["birth"] = sb
        subject["birth_count"] = 1
    if sd and not subject["death"]:
        subject["death"] = sd
        subject["death_count"] = 1

    persons = {"local": subject}
    families = {}

    # Existing-DB parents (from neighborhood)
    nb = neighborhood or local or {}
    existing_father = _person_from_relative(nb.get("father"), "father")
    existing_mother = _person_from_relative(nb.get("mother"), "mother")

    family_sel = selected.get("family") or {}
    new_father = _person_from_imported(family_sel["father"], "father") if family_sel.get("father") else None
    new_mother = _person_from_imported(family_sel["mother"], "mother") if family_sel.get("mother") else None

    if existing_father or existing_mother or new_father or new_mother:
        father_h = None
        mother_h = None
        if existing_father:
            persons["local_father"] = existing_father
            existing_father["parent_family_handles"].append("local_parents")
            father_h = "local_father"
        if existing_mother:
            persons["local_mother"] = existing_mother
            existing_mother["parent_family_handles"].append("local_parents")
            mother_h = "local_mother"
        if new_father and not father_h:
            persons["new_father"] = new_father
            new_father["parent_family_handles"].append("local_parents")
            father_h = "new_father"
        if new_mother and not mother_h:
            persons["new_mother"] = new_mother
            new_mother["parent_family_handles"].append("local_parents")
            mother_h = "new_mother"
        subject["child_family_handles"].append("local_parents")
        families["local_parents"] = {
            "gramps_id": "",
            "father_handle": father_h,
            "mother_handle": mother_h,
            "child_handles": ["local"],
            "marriage": None,
            "divorce": None,
        }

    # Existing-DB spouses (read-only — no imports)
    for i, sp in enumerate(nb.get("spouses") or []):
        sph = f"local_spouse_{i}"
        persons[sph] = _person_from_relative(sp, "spouse")

    # New spouse (imported) + marriage family
    new_spouse = None
    new_marriage_handle = None
    if family_sel.get("spouse"):
        sp_data = family_sel["spouse"]
        new_spouse = _person_from_imported(sp_data, "spouse")
        persons["new_spouse"] = new_spouse
        marriage_year = _extract_year(sp_data.get("marriage_date", ""))
        new_marriage_handle = "new_marriage"
        new_spouse["parent_family_handles"].append(new_marriage_handle)
        subject["parent_family_handles"].append(new_marriage_handle)
        families[new_marriage_handle] = {
            "gramps_id": "",
            "father_handle": "local",
            "mother_handle": "new_spouse",
            "child_handles": [],
            "marriage": _date_tuple_from_year(marriage_year),
            "divorce": None,
        }

    # Existing-DB children (read-only) — hung off "local_marriage" solo-parent
    existing_children = list(nb.get("children") or [])
    if existing_children:
        host = "local_marriage"
        if host not in families:
            families[host] = {
                "gramps_id": "",
                "father_handle": "local",
                "mother_handle": None,
                "child_handles": [],
                "marriage": None,
                "divorce": None,
            }
            subject["parent_family_handles"].append(host)
        for i, child in enumerate(existing_children):
            ch = f"local_child_{i}"
            persons[ch] = _person_from_relative(
                {"given": child.get("given", ""),
                 "surname": child.get("surname", ""),
                 "birth_year": _extract_year(child.get("birth", ""))},
                "child",
            )
            persons[ch]["child_family_handles"].append(host)
            families[host]["child_handles"].append(ch)

    # Imported children
    for i, child in enumerate(family_sel.get("children") or []):
        ch = f"new_child_{i}"
        persons[ch] = _person_from_imported(child, "child")
        host = new_marriage_handle or "local_marriage"
        if host not in families:
            families[host] = {
                "gramps_id": "",
                "father_handle": "local",
                "mother_handle": None,
                "child_handles": [],
                "marriage": None,
                "divorce": None,
            }
            subject["parent_family_handles"].append(host)
        persons[ch]["child_family_handles"].append(host)
        families[host]["child_handles"].append(ch)

    return {"persons": persons, "families": families}


def validate_merge(local, selected, neighborhood, thresholds):
    """Run merge-stage rules; return list of findings (Errors + Warnings)."""
    snapshot = _synthesize_snapshot_merge(local, selected, neighborhood)
    findings = run_rules_subset(snapshot, thresholds, _MERGE_RULES)
    for f in findings:
        f["field"] = _handle_to_field(f["person_handle"], f["rule_id"], snapshot)
    return findings

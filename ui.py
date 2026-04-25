"""Batch search view: scan all filtered people, present master tree.

Scans the supplied person list once on a background thread, polling
all connectors per person and collecting top-N ranked candidates.
Results stream into a TreeStore where each local person is a parent
row and candidates are children. User selects a candidate row and
clicks Merge to write fields into that person.
"""

import os
import threading
from datetime import datetime

import gi
gi.require_version("Gtk", "3.0")
from gi.repository import Gtk, GLib

from gramps.gen.const import GRAMPS_LOCALE as glocale

from matcher import score_candidate
from api.cache import clear_cache
import prefs
from validation import validate_candidate, validate_merge

_ = glocale.translation.gettext

TOP_N = 5  # candidates kept per person
DEBUG_LOG = os.path.expanduser("~/Documents/grampssearch-debug.log")


def _log(msg):
    if not prefs.get_debug_log_enabled():
        return
    try:
        with open(DEBUG_LOG, "a", encoding="utf-8") as f:
            f.write(f"{datetime.now().strftime('%H:%M:%S')} {msg}\n")
    except Exception:
        pass
    print(msg)


def _year_window(local):
    """Plausible-lifespan (from, to) window to narrow the API search.

    `person_summary` stores dates as `(year, month, day)` tuples (or None).
    Birth year known  -> [birth-10, birth+100]: covers own birth + death.
    Only death known  -> [death-105, death+10]: covers births preceding.
    Neither           -> (None, None) — no server-side filter.
    """
    birth = (local.get("birth") or {}).get("date")
    if birth and birth[0]:
        y = int(birth[0])
        return (y - 10, y + 100)
    death = (local.get("death") or {}).get("date")
    if death and death[0]:
        y = int(death[0])
        return (y - 105, y + 10)
    return (None, None)


class SearchBox(Gtk.Box):
    def __init__(self, db, matcher_fn, connectors, person_iter):
        super().__init__(orientation=Gtk.Orientation.VERTICAL, spacing=6)
        self.db = db
        self.matcher_fn = matcher_fn
        self.connectors = connectors
        self.connectors_by_source = {
            getattr(c, "source_name", ""): c for c in connectors
        }
        self.people = list(person_iter)
        # Pre-compute on main thread — GRAMPS' SQLite connection rejects
        # cross-thread access, so the scan worker must not hit the DB.
        self.summaries = []
        for p in self.people:
            try:
                self.summaries.append(self.db.person_summary(p))
            except Exception as e:
                print(f"[GrampsSearch] pre-scan person_summary failed: {e}")
                self.summaries.append(None)

        self._cancel = threading.Event()
        self._scan_thread = None
        self._matches_count = 0
        self._people_with_matches = 0
        self._current_candidate = None
        self._current_person = None
        self._current_local = None
        self._field_checks = {}
        self._family_checks = {"father": None, "mother": None, "spouse": None, "children": []}

        self._build_ui()
        self._start_scan()

    # ------------------------------------------------------------------
    # UI construction
    # ------------------------------------------------------------------

    def _build_ui(self):
        header = Gtk.Label(xalign=0)
        header.set_markup(
            f"<b>{_('Batch search — scanning people missing birth or death data.')}</b>"
        )
        header.set_margin_start(8)
        header.set_margin_top(8)
        self.pack_start(header, False, False, 0)

        # Progress + status row
        prog_row = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=6)
        prog_row.set_margin_start(8)
        prog_row.set_margin_end(8)
        self.progress = Gtk.ProgressBar()
        self.progress.set_show_text(True)
        prog_row.pack_start(self.progress, True, True, 0)
        self.cancel_btn = Gtk.Button(label=_("Cancel"))
        self.cancel_btn.connect("clicked", self._on_cancel)
        prog_row.pack_end(self.cancel_btn, False, False, 0)
        self.pack_start(prog_row, False, False, 0)

        # Master tree:
        #   cols: score, source, name, birth, death, gramps_id
        #   data: person_obj, candidate_obj
        self.store = Gtk.TreeStore(
            str,     # score (parent: blank, child: rounded)
            str,     # source
            str,     # name
            str,     # birth
            str,     # death
            str,     # gramps_id
            object,  # person_obj   (parent only)
            object,  # candidate_obj (child only)
        )
        tree = Gtk.TreeView(model=self.store)
        tree.set_headers_clickable(True)
        for i, title in enumerate([
            _("Score"), _("Source"), _("Name"), _("Birth"), _("Death"), _("ID"),
        ]):
            col = Gtk.TreeViewColumn(title, Gtk.CellRendererText(), text=i)
            col.set_resizable(True)
            col.set_sort_column_id(i)
            tree.append_column(col)
        tree.get_selection().connect("changed", self._on_row_selected)
        sw = Gtk.ScrolledWindow()
        sw.set_policy(Gtk.PolicyType.AUTOMATIC, Gtk.PolicyType.AUTOMATIC)
        sw.add(tree)
        sw.set_margin_start(8)
        sw.set_margin_end(8)
        self.pack_start(sw, True, True, 0)
        self.tree = tree

        # Detail / per-field merge grid
        self.detail_grid = Gtk.Grid(column_spacing=16, row_spacing=4)
        self.detail_grid.set_margin_start(8)
        self.detail_grid.set_margin_end(8)
        self.detail_grid.set_margin_top(4)
        self.detail_grid.set_margin_bottom(4)
        self._validation_banner = Gtk.Label(xalign=0)
        self._validation_banner.set_use_markup(True)
        self._validation_banner.set_line_wrap(True)
        self._validation_banner.set_margin_start(8)
        self._validation_banner.set_margin_end(8)
        self._validation_banner.set_no_show_all(True)
        self.pack_start(self._validation_banner, False, False, 0)

        det_sw = Gtk.ScrolledWindow()
        det_sw.set_policy(Gtk.PolicyType.AUTOMATIC, Gtk.PolicyType.AUTOMATIC)
        det_sw.set_min_content_height(140)
        det_sw.add(self.detail_grid)
        det_frame = Gtk.Frame(label=_("Field-level merge — tick fields to apply"))
        det_frame.add(det_sw)
        det_frame.set_margin_start(8)
        det_frame.set_margin_end(8)
        self.pack_start(det_frame, False, True, 0)
        self._rebuild_detail(None, None)

        # Status + buttons
        self.status = Gtk.Label(xalign=0)
        self.status.set_margin_start(8)
        self.pack_start(self.status, False, False, 0)

        btns = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=6)
        btns.set_margin_start(8)
        btns.set_margin_end(8)
        btns.set_margin_bottom(8)
        self.settings_btn = Gtk.Button(label=_("Settings…"))
        self.settings_btn.set_tooltip_text(
            _("Cache, logging, enabled sources, and GenealogieOnline credentials.")
        )
        self.settings_btn.connect("clicked", self._on_settings)
        btns.pack_start(self.settings_btn, False, False, 0)
        self.clear_cache_btn = Gtk.Button(label=_("Clear API cache"))
        self.clear_cache_btn.set_tooltip_text(
            _("Delete the on-disk response cache. Next scan will re-fetch.")
        )
        self.clear_cache_btn.connect("clicked", self._on_clear_cache)
        btns.pack_start(self.clear_cache_btn, False, False, 0)
        self.merge_btn = Gtk.Button(label=_("Merge selected candidate"))
        self.merge_btn.connect("clicked", self._on_merge)
        self.merge_btn.set_sensitive(False)
        btns.pack_end(self.merge_btn, False, False, 0)
        self.pack_start(btns, False, False, 0)

    # ------------------------------------------------------------------
    # Scan worker
    # ------------------------------------------------------------------

    def _start_scan(self):
        total = len(self.people)
        if total == 0:
            self.status.set_text(_("No people missing core data."))
            self.progress.set_fraction(1.0)
            self.progress.set_text(_("Done"))
            self.cancel_btn.set_sensitive(False)
            return
        self.status.set_text(_("Starting scan of %d people…") % total)
        if prefs.get_debug_log_enabled():
            try:
                with open(DEBUG_LOG, "w", encoding="utf-8") as f:
                    f.write(f"=== GrampsSearch scan start {datetime.now().isoformat()} ===\n")
                    f.write(f"connectors: {[c.source_name for c in self.connectors]}\n")
                    f.write(f"people queued: {total}\n\n")
            except Exception as e:
                print(f"[GrampsSearch] could not init debug log: {e}")
            _log(f"DEBUG_LOG path: {DEBUG_LOG}")
        self._scan_thread = threading.Thread(
            target=self._scan_worker, args=(total,), daemon=True
        )
        self._scan_thread.start()

    def _scan_worker(self, total):
        for idx, person in enumerate(self.people, 1):
            if self._cancel.is_set():
                GLib.idle_add(self._on_scan_done, idx - 1, total, True)
                return
            local = self.summaries[idx - 1]
            if local is None:
                GLib.idle_add(self._update_progress, idx, total, None)
                continue

            year_from, year_to = _year_window(local)
            _log(
                f"--- person {idx}/{total}: '{local.get('given','')}' "
                f"'{local.get('surname','')}' (id={local.get('gramps_id','')}) "
                f"year_window=[{year_from},{year_to}]"
            )
            all_candidates = []
            for c in self.connectors:
                if self._cancel.is_set():
                    break
                try:
                    hits = c.search(
                        local["given"],
                        local["surname"],
                        year_from=year_from,
                        year_to=year_to,
                    )
                    _log(f"  {c.source_name}: {len(hits)} hits")
                    for h in hits[:3]:
                        _log(
                            f"    - '{h.given}' '{h.surname}' "
                            f"b={h.birth_date or '-'} d={h.death_date or '-'}"
                        )
                    all_candidates.extend(hits)
                except Exception as e:
                    _log(f"  {c.source_name} FAILED: {e}")
            if self._cancel.is_set():
                GLib.idle_add(self._on_scan_done, idx - 1, total, True)
                return

            scored_all = [(score_candidate(local, c), c) for c in all_candidates]
            scored_all.sort(key=lambda x: x[0].total, reverse=True)
            for s, c in scored_all[:3]:
                _log(
                    f"  scored: total={s.total:.3f} name={s.name:.2f} "
                    f"b={s.birth:.2f} d={s.death:.2f} p={s.place:.2f} "
                    f"-> '{c.given}' '{c.surname}'"
                )

            ranked_full = self.matcher_fn(local, all_candidates)
            thresholds = prefs.get_validation_thresholds()
            kept = []
            dropped = 0
            for score, cand in ranked_full:
                try:
                    findings = validate_candidate(local, cand, thresholds)
                except Exception as e:
                    _log(f"  validate_candidate error ({cand.source}): {e}")
                    findings = []
                has_error = any(f["severity"] == "Error" for f in findings)
                if has_error:
                    dropped += 1
                    _log(
                        f"  dropped cand '{cand.given} {cand.surname}' "
                        f"({cand.source}): "
                        f"{', '.join(f['rule_id'] for f in findings if f['severity']=='Error')}"
                    )
                    continue
                kept.append((score, cand))
                if len(kept) >= TOP_N:
                    break
            ranked = kept
            if dropped:
                _log(f"  [validate] dropped {dropped} candidate(s) for "
                     f"'{local.get('given','')}' '{local.get('surname','')}'")
            _log(f"  kept (>= threshold, post-validate): {len(ranked)}")
            GLib.idle_add(self._append_results, person, local, ranked, idx, total)

        GLib.idle_add(self._on_scan_done, total, total, False)

    def _append_results(self, person, local, ranked, idx, total):
        if ranked:
            parent_label = f"{local['surname']}, {local['given']}".strip(", ").strip()
            local_birth = (local.get("birth") or {}).get("date_text") or "—"
            local_death = (local.get("death") or {}).get("date_text") or "—"
            parent_iter = self.store.append(None, [
                "", "", parent_label, local_birth, local_death,
                local.get("gramps_id", ""), person, None,
            ])
            for score, cand in ranked:
                self.store.append(parent_iter, [
                    f"{score.total:.3f}",
                    cand.source,
                    f"{cand.given} {cand.surname}".strip(),
                    cand.birth_date or "",
                    cand.death_date or "",
                    "",
                    None,
                    cand,
                ])
            self._matches_count += len(ranked)
            self._people_with_matches += 1
        self._update_progress(idx, total, local)
        return False

    def _update_progress(self, idx, total, local):
        frac = idx / total if total else 1.0
        self.progress.set_fraction(frac)
        name_hint = ""
        if local:
            name_hint = f" — {local.get('surname','')}, {local.get('given','')}".rstrip(", ")
        self.progress.set_text(f"{idx} / {total}{name_hint}")
        self.status.set_text(
            _("Scanned %(i)d / %(n)d. %(m)d candidate(s) across %(p)d person(s).")
            % {"i": idx, "n": total, "m": self._matches_count, "p": self._people_with_matches}
        )
        return False

    def _on_scan_done(self, scanned, total, cancelled):
        self.cancel_btn.set_sensitive(False)
        if cancelled:
            self.cancel_btn.set_label(_("Cancelled"))
            self.status.set_text(
                _("Cancelled at %(i)d / %(n)d. %(m)d candidate(s) across %(p)d person(s).")
                % {"i": scanned, "n": total,
                   "m": self._matches_count, "p": self._people_with_matches}
            )
        else:
            self.cancel_btn.set_label(_("Done"))
            self.progress.set_fraction(1.0)
            self.progress.set_text(_("Done"))
            self.status.set_text(
                _("Scan complete. %(m)d candidate(s) across %(p)d person(s).")
                % {"m": self._matches_count, "p": self._people_with_matches}
            )
        return False

    def _on_cancel(self, *_args):
        self._cancel.set()
        self.cancel_btn.set_sensitive(False)
        self.cancel_btn.set_label(_("Cancelling…"))

    def _on_clear_cache(self, *_args):
        clear_cache()
        self.status.set_text(
            _("API cache cleared — next scan will re-fetch from the archives.")
        )

    def _on_settings(self, *_args):
        parent = self.get_toplevel()
        dlg = prefs.PreferencesDialog(parent=parent if isinstance(parent, Gtk.Window) else None)
        try:
            dlg.run()
        finally:
            dlg.destroy()
        self.status.set_text(
            _("Settings saved — source/TTL changes take effect on next scan.")
        )

    # ------------------------------------------------------------------
    # Selection + merge
    # ------------------------------------------------------------------

    def _on_row_selected(self, selection):
        model, it = selection.get_selected()
        if not it:
            self._current_candidate = None
            self._current_person = None
            self._current_local = None
            self.merge_btn.set_sensitive(False)
            self._rebuild_detail(None, None)
            return

        cand = model.get_value(it, 7)
        if cand is None:
            self._current_candidate = None
            self._current_person = None
            self._current_local = None
            self.merge_btn.set_sensitive(False)
            self._rebuild_detail(None, None)
            return

        parent_it = model.iter_parent(it)
        person = model.get_value(parent_it, 6) if parent_it else None
        if person is None:
            self.merge_btn.set_sensitive(False)
            return

        try:
            local = self.db.person_summary(person)
        except Exception as e:
            local = {}
            print(f"[GrampsSearch] person_summary on selection failed: {e}")

        self._current_candidate = cand
        self._current_person = person
        self._current_local = local
        self.merge_btn.set_sensitive(True)
        self._fetch_candidate_details(cand)
        self._rebuild_detail(local, cand)

    def _fetch_candidate_details(self, cand):
        """Ask the connector for parents/spouse/children on selection.

        No-op once `details_fetched` is set, so re-selecting the same
        row is free. Failures are swallowed — detail panel just shows
        whatever the search already populated.
        """
        if getattr(cand, "details_fetched", False):
            return
        connector = self.connectors_by_source.get(cand.source)
        if connector is None:
            cand.details_fetched = True
            return
        try:
            connector.fetch_details(cand)
        except Exception as e:
            _log(f"  fetch_details({cand.source}) failed: {e}")
            cand.details_fetched = True

    def _rebuild_detail(self, local, cand):
        for child in self.detail_grid.get_children():
            self.detail_grid.remove(child)
        self._field_checks = {}
        self._family_checks = {"father": None, "mother": None, "spouse": None, "children": []}
        self._row_icons = {}

        if cand is None:
            msg = Gtk.Label(
                label=_("Select a candidate row to merge."), xalign=0
            )
            self.detail_grid.attach(msg, 0, 0, 5, 1)
            self.detail_grid.show_all()
            self._validation_banner.set_visible(False)
            return

        title = Gtk.Label(xalign=0)
        title.set_markup(
            f"<b>{cand.surname}, {cand.given}</b>   [{cand.source}]"
        )
        self.detail_grid.attach(title, 0, 0, 5, 1)

        for col, txt in enumerate(("", "", _("Field"), _("Local"), _("Candidate"))):
            l = Gtk.Label(xalign=0)
            l.set_markup(f"<b>{txt}</b>")
            self.detail_grid.attach(l, col, 1, 1, 1)

        local = local or {}
        local_birth = local.get("birth") or {}
        local_death = local.get("death") or {}
        rows = [
            ("birth_date",  _("Birth date"),  local_birth.get("date_text", ""), cand.birth_date  or ""),
            ("birth_place", _("Birth place"), local_birth.get("place", ""),     cand.birth_place or ""),
            ("death_date",  _("Death date"),  local_death.get("date_text", ""), cand.death_date  or ""),
            ("death_place", _("Death place"), local_death.get("place", ""),     cand.death_place or ""),
        ]
        for r, (key, label, lv, cv) in enumerate(rows, start=2):
            icon = Gtk.Image()
            icon.set_size_request(16, 16)
            # birth_date + birth_place share the "birth" icon slot; same for death.
            self._row_icons[key.replace("_date", "").replace("_place", "")] = icon
            self.detail_grid.attach(icon, 0, r, 1, 1)

            chk = Gtk.CheckButton()
            has_cand = bool(cv)
            chk.set_sensitive(has_cand)
            # Default: tick when candidate has data and local is empty.
            chk.set_active(has_cand and not lv)
            chk.connect("toggled", self._on_field_toggled)
            self._field_checks[key] = chk
            self.detail_grid.attach(chk, 1, r, 1, 1)

            self.detail_grid.attach(Gtk.Label(label=label, xalign=0), 2, r, 1, 1)

            ll = Gtk.Label(label=lv or "—", xalign=0)
            ll.set_selectable(True)
            self.detail_grid.attach(ll, 3, r, 1, 1)

            cl = Gtk.Label(label=cv or "—", xalign=0)
            cl.set_selectable(True)
            self.detail_grid.attach(cl, 4, r, 1, 1)

        # Family section — tick boxes import the candidate's relatives
        # as new Person records linked via Family. Rows also render when
        # only the local side has data (read-only identity confirmation).
        next_row = len(rows) + 2
        section = Gtk.Label(xalign=0)
        section.set_markup(
            f"<i>{_('Family — tick to import as new people')}</i>"
        )
        self.detail_grid.attach(section, 0, next_row, 5, 1)
        next_row += 1

        # Father / Mother
        for role, role_label in (("father", _("Father")), ("mother", _("Mother"))):
            cand_data = self._cand_relative_data(cand, role)
            local_side = local.get(role)
            local_label = self._parent_label(local_side)
            if not (cand_data or local_label):
                continue
            importable = bool(cand_data) and not local_side
            chk = self._attach_family_row(
                next_row, role_label,
                local_value=local_label,
                cand_value=self._cand_parent_label(cand, role),
                importable=importable,
                field_key=role,
            )
            if chk and importable:
                self._family_checks[role] = (chk, cand_data)
            next_row += 1

        # Spouse — importable when candidate has one and local has none
        cand_spouse = self._cand_relative_data(cand, "spouse")
        local_spouses = local.get("spouses") or []
        local_spouse_label = "; ".join(
            self._parent_label(s) for s in local_spouses if s
        )
        if cand_spouse or local_spouse_label:
            importable = bool(cand_spouse) and not local_spouse_label
            chk = self._attach_family_row(
                next_row, _("Spouse"),
                local_value=local_spouse_label,
                cand_value=self._cand_parent_label(cand, "spouse"),
                importable=importable,
                field_key="spouse",
            )
            if chk and importable:
                self._family_checks["spouse"] = (chk, cand_spouse)
            next_row += 1

        # Children — one tickable row per candidate child; duplicates
        # (same given+surname) render disabled.
        cand_children = list(getattr(cand, "children", None) or [])
        local_children = local.get("children") or []
        local_child_keys = {self._child_key(c) for c in local_children}
        if local_children and not cand_children:
            ll_text = "; ".join(self._format_child(c) for c in local_children)
            self.detail_grid.attach(Gtk.Label(label=_("Children"), xalign=0), 2, next_row, 1, 1)
            lbl = Gtk.Label(label=ll_text, xalign=0)
            lbl.set_selectable(True)
            lbl.set_line_wrap(True)
            self.detail_grid.attach(lbl, 3, next_row, 2, 1)
            next_row += 1
        else:
            if local_children and cand_children:
                ll_text = "; ".join(self._format_child(c) for c in local_children)
                self.detail_grid.attach(Gtk.Label(label=_("Local children"), xalign=0), 2, next_row, 1, 1)
                lbl = Gtk.Label(label=ll_text, xalign=0)
                lbl.set_selectable(True)
                lbl.set_line_wrap(True)
                self.detail_grid.attach(lbl, 3, next_row, 2, 1)
                next_row += 1
            for ci, child in enumerate(cand_children):
                dup = self._child_key(child) in local_child_keys
                importable = not dup
                chk = self._attach_family_row(
                    next_row, _("Child"),
                    local_value=_("(exists)") if dup else "",
                    cand_value=self._format_child(child),
                    importable=importable,
                    field_key=f"child:{ci}",
                )
                if chk and importable:
                    self._family_checks["children"].append((chk, child))
                next_row += 1

        if cand.detail_url:
            src = Gtk.Label(xalign=0)
            esc = GLib.markup_escape_text(cand.detail_url)
            src.set_markup(
                f"<i>{_('Source')}:</i> <a href=\"{esc}\">{esc}</a>"
            )
            src.set_selectable(True)
            src.set_line_wrap(True)
            src.set_track_visited_links(True)
            src.set_tooltip_text(_("Open in browser"))
            self.detail_grid.attach(src, 0, next_row, 5, 1)

        self.detail_grid.show_all()
        self._revalidate()

    def _on_field_toggled(self, *_args):
        self._revalidate()

    def _revalidate(self):
        if not (self._current_candidate and self._current_local):
            return
        chk = self._field_checks
        c = self._current_candidate

        def picked(key, value):
            box = chk.get(key)
            return value if (box is not None and box.get_active() and value) else None

        birth_date  = picked("birth_date",  c.birth_date)
        birth_place = picked("birth_place", c.birth_place)
        death_date  = picked("death_date",  c.death_date)
        death_place = picked("death_place", c.death_place)

        family_sel = {}
        for role in ("father", "mother", "spouse"):
            entry = self._family_checks.get(role)
            if entry:
                cb, data = entry
                if cb.get_active():
                    family_sel[role] = data
        ticked_children = [
            data for (cb, data) in self._family_checks.get("children", [])
            if cb.get_active()
        ]
        if ticked_children:
            family_sel["children"] = ticked_children

        selected = {
            "birth": {"date_text": birth_date, "place": birth_place}
                if (birth_date or birth_place) else None,
            "death": {"date_text": death_date, "place": death_place}
                if (death_date or death_place) else None,
            "family": family_sel or None,
        }
        thresholds = prefs.get_validation_thresholds()
        block_errors, _warn = prefs.get_validation_behavior()
        try:
            findings = validate_merge(
                self._current_local, selected, self._current_local, thresholds
            )
        except Exception as e:
            _log(f"  validate_merge error: {e}")
            findings = []

        self._render_validation(findings, block_errors)

    def _render_validation(self, findings, block_errors):
        for icon in self._row_icons.values():
            icon.clear()
            icon.set_tooltip_text("")

        errors = [f for f in findings if f["severity"] == "Error"]
        warnings = [f for f in findings if f["severity"] == "Warning"]

        if not findings:
            self._validation_banner.set_visible(False)
        else:
            color = "#cc0000" if errors else "#c07000"
            head = []
            if errors:
                head.append(f"{len(errors)} error(s)")
            if warnings:
                head.append(f"{len(warnings)} warning(s)")
            details = "; ".join(f["detail"] for f in findings[:3])
            more = "" if len(findings) <= 3 else f" (+{len(findings)-3} more)"
            self._validation_banner.set_markup(
                f"<span foreground=\"{color}\"><b>{', '.join(head)}:</b> "
                f"{GLib.markup_escape_text(details)}{more}</span>"
            )
            self._validation_banner.set_visible(True)

        for f in findings:
            field = f.get("field")
            if not field:
                continue
            icon = self._row_icons.get(field)
            if icon is None:
                icon = self._row_icons.get(field.split(":")[0])
            if icon is None:
                continue
            stock = "dialog-error" if f["severity"] == "Error" else "dialog-warning"
            icon.set_from_icon_name(stock, Gtk.IconSize.MENU)
            icon.set_tooltip_text(f.get("detail", f["rule_name"]))

        any_errors = bool(errors)
        self.merge_btn.set_sensitive(not (block_errors and any_errors))

    @staticmethod
    def _parent_label(parent):
        if not parent:
            return ""
        g = (parent.get("given") or "").strip()
        s = (parent.get("surname") or "").strip()
        return f"{g} {s}".strip()

    @staticmethod
    def _cand_parent_label(cand, role):
        g = (getattr(cand, f"{role}_given", "") or "").strip()
        s = (getattr(cand, f"{role}_surname", "") or "").strip()
        base = f"{g} {s}".strip()
        parts = []
        birth = (getattr(cand, f"{role}_birth", "") or "").strip()
        death = (getattr(cand, f"{role}_death", "") or "").strip()
        if birth:
            parts.append(f"b. {birth}")
        if death:
            parts.append(f"d. {death}")
        if role == "spouse":
            mdate = (getattr(cand, "marriage_date", "") or "").strip()
            mplace = (getattr(cand, "marriage_place", "") or "").strip()
            m = " ".join(x for x in (mdate, mplace) if x)
            if m:
                parts.append(f"m. {m}")
        if not parts:
            return base
        extra = ", ".join(parts)
        return f"{base} ({extra})" if base else f"({extra})"

    @staticmethod
    def _cand_relative_data(cand, role):
        g = (getattr(cand, f"{role}_given", "") or "").strip()
        s = (getattr(cand, f"{role}_surname", "") or "").strip()
        if not g and not s:
            return None
        data = {"given": g, "surname": s}
        birth = (getattr(cand, f"{role}_birth", "") or "").strip()
        death = (getattr(cand, f"{role}_death", "") or "").strip()
        if birth:
            data["birth"] = birth
        if death:
            data["death"] = death
        if role == "spouse":
            mdate = (getattr(cand, "marriage_date", "") or "").strip()
            mplace = (getattr(cand, "marriage_place", "") or "").strip()
            if mdate:
                data["marriage_date"] = mdate
            if mplace:
                data["marriage_place"] = mplace
        return data

    @staticmethod
    def _child_key(c):
        return (
            (c.get("given") or "").strip().lower(),
            (c.get("surname") or "").strip().lower(),
        )

    def _attach_family_row(self, row, label, local_value, cand_value, importable, field_key=None):
        icon = Gtk.Image()
        icon.set_size_request(16, 16)
        if field_key:
            self._row_icons[field_key] = icon
        self.detail_grid.attach(icon, 0, row, 1, 1)
        chk = None
        if cand_value:
            chk = Gtk.CheckButton()
            chk.set_sensitive(importable)
            chk.set_active(importable)
            chk.connect("toggled", self._on_field_toggled)
            self.detail_grid.attach(chk, 1, row, 1, 1)
        self.detail_grid.attach(Gtk.Label(label=label, xalign=0), 2, row, 1, 1)
        ll = Gtk.Label(label=local_value or "—", xalign=0)
        ll.set_selectable(True)
        ll.set_line_wrap(True)
        self.detail_grid.attach(ll, 3, row, 1, 1)
        cl = Gtk.Label(label=cand_value or "—", xalign=0)
        cl.set_selectable(True)
        cl.set_line_wrap(True)
        self.detail_grid.attach(cl, 4, row, 1, 1)
        return chk

    @staticmethod
    def _format_child(c):
        g = (c.get("given") or "").strip()
        s = (c.get("surname") or "").strip()
        label = f"{g} {s}".strip() or "—"
        birth = (c.get("birth") or "").strip()
        return f"{label} ({birth})" if birth else label

    def _on_merge(self, *_args):
        if not self._current_candidate or not self._current_person:
            return
        c = self._current_candidate
        chk = self._field_checks

        def picked(key, value):
            box = chk.get(key)
            return value if (box is not None and box.get_active() and value) else None

        birth_date  = picked("birth_date",  c.birth_date)
        birth_place = picked("birth_place", c.birth_place)
        death_date  = picked("death_date",  c.death_date)
        death_place = picked("death_place", c.death_place)

        family_sel = {}
        for role in ("father", "mother", "spouse"):
            entry = self._family_checks.get(role)
            if entry:
                cb, data = entry
                if cb.get_active():
                    family_sel[role] = data
        ticked_children = [
            data for (cb, data) in self._family_checks.get("children", [])
            if cb.get_active()
        ]
        if ticked_children:
            family_sel["children"] = ticked_children

        selected = {
            "birth": {"date_text": birth_date, "place": birth_place}
                if (birth_date or birth_place) else None,
            "death": {"date_text": death_date, "place": death_place}
                if (death_date or death_place) else None,
            "family": family_sel or None,
            "source_url": c.detail_url,
        }
        if not selected["birth"] and not selected["death"] and not selected["family"]:
            self.status.set_text(_("Nothing ticked to merge."))
            return

        thresholds = prefs.get_validation_thresholds()
        block_errors, warn_warnings = prefs.get_validation_behavior()
        try:
            findings = validate_merge(
                self._current_local, selected, self._current_local, thresholds
            )
        except Exception as e:
            _log(f"  pre-merge validate_merge error: {e}")
            findings = []
        errors = [f for f in findings if f["severity"] == "Error"]
        warnings = [f for f in findings if f["severity"] == "Warning"]

        if errors and block_errors:
            self.status.set_text(
                _("Merge blocked — %d error(s). Untick the offending field(s).")
                % len(errors)
            )
            return

        if warnings and warn_warnings:
            msg = "\n".join(f"• {f['rule_name']}: {f['detail']}" for f in warnings)
            dlg = Gtk.MessageDialog(
                transient_for=(self.get_toplevel()
                               if isinstance(self.get_toplevel(), Gtk.Window) else None),
                modal=True,
                message_type=Gtk.MessageType.WARNING,
                buttons=Gtk.ButtonsType.NONE,
                text=_("Merge with %d warning(s)?") % len(warnings),
                secondary_text=msg,
            )
            dlg.add_button(_("Cancel"), Gtk.ResponseType.CANCEL)
            dlg.add_button(_("Merge anyway"), Gtk.ResponseType.OK)
            resp = dlg.run()
            dlg.destroy()
            if resp != Gtk.ResponseType.OK:
                self.status.set_text(_("Merge cancelled."))
                return

        try:
            self.db.merge_fields(
                self._current_person,
                selected,
                source_title=f"GrampsSearch: {c.source}",
            )
            self.status.set_text(_("Merged ticked fields from %s.") % c.source)
            self._show_merge_confirmation()
        except Exception as e:
            self.status.set_text(_("Merge failed: %s") % e)

    def _show_merge_confirmation(self):
        """Disable merge button and show confirmation label for 2 seconds."""
        self.merge_btn.set_sensitive(False)
        original_label = self.merge_btn.get_label()
        self.merge_btn.set_label(_("✓ Merged"))
        GLib.timeout_add(2000, self._reset_merge_btn, original_label)

    def _reset_merge_btn(self, original_label):
        """Reset merge button to original state."""
        self.merge_btn.set_label(original_label)
        if self._current_candidate and self._current_person:
            self.merge_btn.set_sensitive(True)
        return False

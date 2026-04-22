# Contributing to GrampsSearch

## Development setup

### Prerequisites

- GRAMPS 6.0 installed
- Python 3 (bundled with GRAMPS)
- A text editor or IDE

### Clone and sync loop

GRAMPS loads plugins from its own user data directory, not from
this repo. The dev loop is "edit → sync → restart GRAMPS".

1. Clone:
   ```bash
   git clone https://github.com/lieuwe89/GrampsSearch.git
   cd GrampsSearch
   ```

2. After modifying any file, sync the plugin directory:

   **macOS:**
   ```bash
   rm -rf __pycache__ api/__pycache__
   mkdir -p "$HOME/Library/Application Support/gramps/gramps60/plugins/grampssearch"
   cp -r ./* "$HOME/Library/Application Support/gramps/gramps60/plugins/grampssearch/"
   ```

   **Linux:**
   ```bash
   rm -rf __pycache__ api/__pycache__
   mkdir -p ~/.gramps/gramps60/plugins/grampssearch
   cp -r ./* ~/.gramps/gramps60/plugins/grampssearch/
   ```

   **Windows (PowerShell):**
   ```powershell
   Remove-Item -Recurse -Force __pycache__, api/__pycache__ -ErrorAction SilentlyContinue
   New-Item -ItemType Directory -Force "$env:APPDATA\gramps\gramps60\plugins\grampssearch"
   Copy-Item -Recurse -Force ./* "$env:APPDATA\gramps\gramps60\plugins\grampssearch"
   ```

3. **Restart GRAMPS.** Reloading is not enough — the plugin
   registry caches `.gpr.py` on startup.

> **Never use a symlink.** GRAMPS's `os.walk` does not follow
> symlinks; the plugin will be invisible to the registry.
>
> **Clear `__pycache__` on every sync.** Stale `.pyc` files
> shadow the fresh `.py` files and cause mystifying import
> errors.

## Testing

### Unit tests

Pure stdlib `unittest`, no GRAMPS needed. Run from the repo root:

```bash
python3 -m unittest discover tests -v
```

Current suites:
- `tests/test_matcher.py` — 37 cases
- `tests/test_names.py` — 28 cases

Add new cases when you change scoring weights, add a new
tussenvoegsel, or discover an archive record the parser
mishandles.

### Connector smoke tests

Connectors have no automated tests — they're exercised against
live endpoints. Quick curl probes:

```bash
curl -s "https://api.openarch.nl/1.0/records/search.json?name=Janssen&number=3&lang=nl" | python3 -m json.tool | head -40
curl -s "https://webservices.memorix.nl/genealogy/person?apiKey=6976bb7e-0c61-4f03-bf5b-df645d5fd086&q=Janssen&rows=3" | python3 -m json.tool | head -40
curl -s "https://www.genealogieonline.nl/zoeken/index.php?q=Janssen&output=json" -A "GrampsSearch/1.0" | python3 -m json.tool | head -40
```

Python-level smoke:

```bash
cd GrampsSearch
python3 -c "
from api.alle_groningers import AlleGroningersClient
for p in AlleGroningersClient().search('Jan', 'Janssen', 1840, 1860)[:3]:
    print(p.given, p.surname, p.birth_date, p.death_date, p.detail_url)
"
```

### Manual UI testing

Open a GRAMPS database with at least a few people missing birth
or death events. Open the tool via **Tools → Utilities →
GrampsSearch**.

Checklist:

- [ ] Progress bar advances, Cancel stops the scan.
- [ ] Tree populates with parent rows (people) and up to 5
      child rows (candidates) each.
- [ ] Selecting a candidate opens the detail grid.
- [ ] Default checkbox state: ticked when candidate has data
      and local is empty.
- [ ] Clicking the archive URL opens the record in your
      browser.
- [ ] **Merge** writes only the ticked fields; the status
      label reflects success or "Nothing ticked".
- [ ] Every merged event has a Source + Citation with the URL
      on the citation page.
- [ ] Reopening the tool re-uses cached results (look for
      `[cache] HIT` lines in `~/Documents/grampssearch-debug.log`).
- [ ] Preferences dialog: toggling sources + cache state
      persists across GRAMPS restarts.

### Syntax check

```bash
python3 -m py_compile *.py api/*.py
```

## Code style

- PEP 8 where it makes sense; readability wins over dogma.
- Meaningful names (`candidate`, `local`, `given`, `surname`),
  not `c`, `l`, `g`, `s`.
- Short functions. Most are <50 lines; the UI module has a few
  longer builders — that's fine.
- Docstrings on public classes and module entry points.
  One-line descriptions for helpers are enough.
- Comments for the *why*, not the *what*. Inline `# TODO` only
  if a follow-up is actually planned — otherwise delete.

## Adding a new archive connector

1. Subclass `BaseConnector` in a new module under `api/`:

   ```python
   # api/my_archive.py
   from typing import List, Optional
   from .base import BaseConnector, ExternalPerson


   class MyArchiveClient(BaseConnector):
       source_name = "myarchive"
       base_url = "https://example.org/api/search"

       def search(
           self,
           given: str,
           surname: str,
           year_from: Optional[int] = None,
           year_to: Optional[int] = None,
       ) -> List[ExternalPerson]:
           params = {"name": f"{given} {surname}".strip()}
           # … forward year bounds in whatever form the endpoint accepts
           url = f"{self.base_url}?{self._qs(params)}"
           data = self._get_json(url)
           return [self._normalize(rec) for rec in data.get("results", [])]

       def _normalize(self, rec: dict) -> ExternalPerson:
           return ExternalPerson(
               source=self.source_name,
               source_id=rec["id"],
               given=rec.get("firstname", ""),
               surname=rec.get("lastname", ""),
               birth_date=rec.get("birth"),
               birth_place=rec.get("birthplace", ""),
               death_date=rec.get("death"),
               death_place=rec.get("deathplace", ""),
               detail_url=rec.get("url", ""),
               raw=rec,
           )
   ```

2. Re-export in `api/__init__.py`.

3. Register a prefs toggle and a source constant in `prefs.py`:

   ```python
   grampsconfig.register("grampssearch.use_myarchive", True)
   SOURCE_MYARCHIVE = "myarchive"
   # … add to get_enabled_sources()
   ```

4. Wire it into `tool._build_connectors`:

   ```python
   if prefs.SOURCE_MYARCHIVE in enabled:
       raw.append(MyArchiveClient())
   ```

5. Add a checkbox to `PreferencesDialog` in `prefs.py`.

6. Update `README.md` and `ARCHITECTURE.md`.

### Connector guidelines

- **Always normalise to `ExternalPerson`.** The matcher doesn't
  care about source shape; downstream code only sees the dataclass.
- **Return whatever you have.** If only birth year is available,
  set `birth_date="1875"` and leave `death_date=None`. The
  matcher handles partial data.
- **Set `detail_url` whenever possible.** It's the citation
  page field and the clickable verification link in the UI.
- **Honour `year_from` / `year_to`.** If the endpoint has no
  year parameter, filter client-side. If the endpoint uses a
  different granularity (range vs. exact), document it in a
  module docstring.
- **Use `self._get_json(url)`** rather than calling `urllib`
  directly — it wraps the shared SSL context and surfaces
  clean `ConnectorError` on failure.
- **Never bake a private API key into the source.** If an
  endpoint genuinely needs credentials, persist them via
  GRAMPS config (see `prefs.py`) and read them at call time.

## Releasing a new version

Per-push version bump + tag is automated in local dev via a
git-push hook; the steps if you're doing it by hand:

1. Bump `version="X.Y.Z"` in `grampssearch.gpr.py`.
2. Commit:
   ```bash
   git add grampssearch.gpr.py
   git commit -m "version: bump to X.Y.Z"
   ```
3. Annotated tag:
   ```bash
   git tag -a vX.Y.Z -m "Release X.Y.Z"
   ```
4. Push:
   ```bash
   git push origin main --tags
   ```
5. Package the zip (optional, for GitHub Releases):
   ```bash
   bash package.sh
   ```

Zip name is `grampssearch-X.Y.Z.zip`; upload on the Releases
page.

## Troubleshooting

**Plugin not visible after sync.** Check `~/Documents/grampssearch-debug.log`
for import errors. Common cause: stale `__pycache__`. Clear it
and re-sync.

**Every API call errors with `CERTIFICATE_VERIFY_FAILED`.**
GRAMPS's bundled Python has no CA bundle. `api/base._build_ssl_context()`
probes `certifi` then `/etc/ssl/cert.pem` — install one or the
other, or accept the unverified fallback. See the SSL fallback
notes in [ARCHITECTURE.md](ARCHITECTURE.md).

**Scan returns no candidates for obvious matches.** Check
`~/Documents/grampssearch-debug.log` — the per-person block
logs raw hit counts plus top-3 scored candidates with weights.
If the raw hit count is 0, the query is the issue (connector-
specific); if raw hits are present but scores are below 0.55,
the matcher threshold or the name parser is the issue.

**Merge succeeds but the UI doesn't refresh.** Switch tabs or
close and reopen the tool — the batch view reads the person
snapshot from `TreeStore`, not from the live db; a re-scan
picks up the new state.

## Questions?

- Architecture detail: [ARCHITECTURE.md](ARCHITECTURE.md)
- GRAMPS plugin dev docs: https://gramps-project.org/wiki/index.php/Addon_development
- Sibling plugin: [GrampsClean](https://github.com/lieuwe89/GrampsClean)

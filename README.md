# School Class Scheduling and Academic Management System

## Overview

This Group 4 Data Structures and Algorithms course project is a Windows desktop scheduling system composed of two Python/Tkinter applications over one shared SQLite database:

- **Admin 1** manages departments, programs, professors, professor assignments, rooms, and curriculum subjects.
- **Admin 2** creates and imports timetable entries, checks professor/section/room conflicts, filters schedules, and exports professor PDFs or a printable HTML table.

The project demonstrates relational data structures, slotted dataclasses, lists, tuples, dictionaries, sets, interval-overlap testing, indexed candidate filtering, transactional writes, and explicit time/space complexity analysis. It does **not** claim constant-time database operations: SQLite query cost depends on the chosen query plan and data distribution.

### Current release status

| Item | Verified status |
|---|---|
| Platform | Windows 10/11, AMD64 |
| Python build runtime | CPython 3.12.14 |
| Applications | `release/ui-update/Admin1.exe`, `release/ui-update/Admin2.exe` |
| Authentication | First-run local password setup; PBKDF2-HMAC-SHA256; no embedded default password |
| Database concurrency | WAL journal mode and 15-second busy timeout for file databases |
| XLSX protection | `defusedxml` DTD/entity/external-reference rejection and 20 MB per-part decompression limit |
| Automated tests | Admin 1: 72 run (71 passed, 1 expected skip); Admin 2: 77 passed; authentication: 11 passed |
| Release date | 2026-11-17 |

## Setup & Dependencies

### Hardware/Software Requirements

- Windows 10 or Windows 11, 64-bit
- Python 3.11 or newer for source use; Python 3.12.14 is the verified build runtime
- Tkinter and SQLite support in the Python installation
- Permission to write the local application-data directory and the configured database folder
- Microsoft Excel is **not** required; XLSX files are processed as ZIP archives and XML is parsed with pinned `defusedxml`

### Key Packages

Runtime packages are pinned in [`requirements.txt`](requirements.txt):

- `fpdf2==2.9.0` — Admin 2 PDF generation
- `fonttools==4.68.0` — `fpdf2` dependency
- `Pillow==13.0.0` — `fpdf2` image dependency
- `defusedxml==0.7.1` — rejects DTDs, entities, and external XML references in XLSX parts

Windows packaging packages are pinned in [`requirements-build.txt`](requirements-build.txt), including `PyInstaller==6.22.3`.

### Source setup

```powershell
cd <repository-root>
python -m venv .venv
.\.venv\Scripts\Activate.ps1
python -m pip install --upgrade pip
python -m pip install -r requirements.txt
python -c "import tkinter, sqlite3, fpdf; print('Runtime dependencies available')"
```

### Build setup

Use a clean Python 3.12.14 environment for the verified Windows build:

```powershell
python -m pip install -r requirements-build.txt
python -m pip check
```

The build specifications are path-portable and explicitly disable UPX, so output does not depend on whether UPX happens to be installed.

## Architecture & Data Flow

```text
┌────────────────────────────────────────────────────────────────────┐
│ Entry/access layer                                                 │
│ admin1/scheduling.py ─ authentication.py ─ admin2/scheduling.py   │
└───────────────┬──────────────────────────────┬─────────────────────┘
                │                              │
       ┌────────▼────────┐            ┌────────▼────────┐
       │ Admin 1 UI      │            │ Admin 2 UI      │
       │ Reference data  │            │ Timetable flow  │
       │ Curriculum I/O  │            │ XLSX/PDF/HTML   │
       └────────┬────────┘            └────────┬────────┘
                └──────────────┬───────────────┘
                               ▼
              ┌────────────────────────────────────┐
              │ Shared domain/persistence package  │
              │ Database, models, themes, XLSX     │
              │ security, conflict rules           │
              └──────────────────┬─────────────────┘
                                 ▼
                       ┌───────────────────┐
                       │ SQLite database   │
                       │ WAL + busy timeout│
                       └───────────────────┘
```

Admin 2 imports the `Database`, domain models, and shared theme from Admin 1 through `admin2/admin2_app/shared.py`, keeping persistence and conflict rules in one implementation.

### Core workflow

1. Launch Admin 1 or Admin 2.
2. On the first launch of each application, create that application's local administrator password.
3. Use Admin 1 to create departments, programs, professors, professor-program assignments, rooms, and curricula.
4. Use Admin 2 to compose or import schedule entries.
5. The database retrieves plausible same-day/time/resource conflicts; Python applies the exact conflict predicate.
6. Manual add/edit operations may explicitly override a warning; XLSX imports skip overlapping rows.
7. Accepted workbook rows are written as one transaction—write failure saves none of the batch.
8. Export a selected professor's PDF or all currently visible schedules as printable HTML.

### Relational data model

| Table | Purpose / key relationships |
|---|---|
| `departments` | Unique department code and name |
| `programs` | Belongs to a department; unique within that department |
| `professors` | Belongs to a department |
| `professor_programs` | Many-to-many professor/program assignment |
| `curricula` | Subject by program, year, and semester |
| `rooms` | Unique building/floor/room tuple |
| `schedules` | Timetable ledger with department/program/professor/room text and minute intervals |
| `settings` | Theme and configured database path |

Reference tables use foreign keys with cascading deletes where defined. The schedule ledger intentionally stores display text rather than foreign-key IDs. To reduce stale references, writes revalidate program/professor names whenever reference data exists, and program/professor/subject mutations explicitly propagate to matching schedule rows.

### Database locations

- **Source run:** `admin1/scheduling_system/scheduling.db`
- **Packaged run:** `%LOCALAPPDATA%\Admin1\scheduling.db`
- **Custom location:** selected in either application's Settings dialog and persisted in `settings`

When selecting a new empty folder, the current database is preserved with SQLite's online-backup API, validated with `PRAGMA integrity_check`, and atomically installed at the destination. This includes committed WAL pages. Selecting a folder that already has `scheduling.db` adopts that existing database rather than overwriting it.

### Schedule-conflict algorithm

Two entries conflict when they occur on the same day, their half-open intervals overlap, and they share a protected resource:

```python
overlaps = (
    first.start_minutes < second.end_minutes
    and second.start_minutes < first.end_minutes
)
```

Protected resources are:

- the same professor after trim/case normalization;
- the same section tuple `(department, program, year, semester)`; or
- the same non-empty room, with compatible building/floor values.

An empty building or floor is treated as a wildcard for an imported room name. Half-open intervals mean `9:00–10:00` and `10:00–11:00` do not overlap.

Conflict evaluation has two stages:

1. Indexed SQL candidate filtering by day, interval, and possible resource match.
2. Exact Python filtering through `Database.schedules_conflict()`.

## Usage & API Reference

### Run Admin 1

```powershell
python admin1\scheduling.py
```

Use Admin 1 to:

- create and edit departments/programs;
- create professors and assign them to programs;
- create buildings/floors/rooms;
- add/edit subjects;
- import/export curriculum XLSX workbooks;
- switch themes or database locations.

### Run Admin 2

```powershell
python admin2\scheduling.py
```

Use Admin 2 to:

- select a department, program, professor, day, time, room, subject, and type;
- review live professor/section/room overlap warnings;
- add, edit, or delete timetable entries;
- import schedule workbooks;
- filter the schedule by day, AM/PM, professor, program, or type;
- export a selected professor's tabulated PDF;
- export visible rows as a browser-printable HTML table.

### First-run authentication

There are no default passwords in source or in either executable.

1. Start each application.
2. Its first-run dialog fixes the username to `admin1` or `admin2`.
3. Create and confirm a password with at least 12 characters.
4. The application stores only a random salt and PBKDF2-HMAC-SHA256 digest (600,000 iterations).

Credential files are outside the executable and database:

```text
%LOCALAPPDATA%\SchoolScheduling\credentials\admin1.json
%LOCALAPPDATA%\SchoolScheduling\credentials\admin2.json
```

Five failed attempts impose a 30-second in-memory lockout. Credentials are local access gates, not institutional identity management: there is no central account recovery, per-person audit identity, or SSO integration.

To reset a forgotten password, close the application, remove only that application's credential JSON file, relaunch it, and complete first-run setup again. Removing a credential file does not delete the scheduling database.

### Curriculum workbook format

The first worksheet's first row must include one or more columns such as:

```text
1ST YEAR 1ST SEM | 1ST YEAR 2ND SEM | ... | 4TH YEAR 2ND SEM
```

Subjects appear below their period header. Both inline and shared-string cells are supported. Admin 1's exported workbook round-trips through the same reader.

### Schedule workbook format

Required headers:

```text
PROGRAM | PROFESSOR (or PROF) | DAY | TIME | SUBJECT | SUBJECT TYPE
```

Optional headers:

```text
ROOM | YEAR
```

Accepted examples:

- Types: `LEC`, `LECTURE`, `LAB`, `LABORATORY`
- Times: `7:00AM-1:00PM`, `9:00 AM – 10:30 AM`, `07:00-14:30`
- Days: Monday through Sunday, case-insensitive

If Admin 1 reference data exists, unresolved program/professor rows are skipped. If the database has no reference data, workbook values can bootstrap schedule rows. Valid non-overlapping rows are staged and committed together; an insertion failure rolls back the whole accepted batch.

### Database API examples

```python
from pathlib import Path
from scheduling_system.database import Database
from scheduling_system.models import Schedule

with_database = Database(Path("example.db"))
try:
    entry = Schedule(
        department="COE",
        program="BS CpE",
        subject="CPE212 - Data Structures",
        subject_type="Lecture",
        professor="Professor Name",
        day="Monday",
        start_minutes=420,
        end_minutes=540,
        year="2nd Year",
        semester="1st Sem",
        room="IL-402",
    )
    conflicts = with_database.conflicting_schedules(entry)
    if not conflicts:
        with_database.add_schedule(entry)
finally:
    with_database.close()
```

### Testing

From this directory, run all three suites and print a combined result:

```bash
bash run_tests.sh
```

To use a specific Python interpreter, set `PYTHON`:

```bash
PYTHON=/path/to/python bash run_tests.sh
```

When run from WSL, the script prefers Windows `python.exe` if `python` is unavailable, so Tkinter-based tests use the Windows Python installation.

The runner executes Admin 1, Admin 2, and authentication tests together. On the verified test set, its summary is **159 passed, 1 skipped**.

Verified on 2026-11-17:

| Suite | Result |
|---|---:|
| Admin 1 | 72 run; 71 passed; 1 intentionally superseded fullscreen test skipped |
| Admin 2 | 77 passed |
| Authentication | 11 passed |

Tk may print harmless `ttk::ThemeChanged` teardown messages after a test destroys a root window. The XLSX entity fixtures may print a duplicate ZIP-member warning because they intentionally replace `xl/workbook.xml` with a hostile test part.

### Build Windows executables

The verified Python 3.12.14 runtime on this workstation is:

```text
C:\Users\Justeen\.cache\codex-runtimes\codex-primary-runtime\dependencies\python\python.exe
```

From the repository root:

```powershell
$Root = (Get-Location).Path
$Python = 'C:\Users\Justeen\.cache\codex-runtimes\codex-primary-runtime\dependencies\python\python.exe'

& $Python -m pip install -r requirements-build.txt
& $Python -m pip check

$env:PYTHONHASHSEED = '0'
$env:PYTHONDONTWRITEBYTECODE = '1'
$env:SOURCE_DATE_EPOCH = (git show -s --format=%ct HEAD).Trim()

& $Python -m PyInstaller --noconfirm --clean `
  --distpath "$Root\release\ui-update" `
  --workpath "$Root\build\ui-update\Admin1" `
  "$Root\build\Admin1.spec"

& $Python -m PyInstaller --noconfirm --clean `
  --distpath "$Root\release\ui-update" `
  --workpath "$Root\build\ui-update\Admin2" `
  "$Root\build\Admin2.spec"
```

The specs provide:

- one-file, windowed AMD64 executables;
- the shared calendar icon as executable and runtime data;
- the tracked seed database at `admin1/scheduling.db`;
- Admin 1/Admin 2 import paths;
- explicit `upx=False`;
- path resolution relative to the repository root.

Expected outputs:

```text
release/ui-update/Admin1.exe
release/ui-update/Admin2.exe
```

### Release artifacts

Checksums below identify the 2026-11-17 security/reliability build. They are calculated after the final build and smoke checks.

| Artifact | Bytes | SHA-256 |
|---|---:|---|
| `Admin1.exe` | 13,873,458 | `bc96629195e509070b88c315694cfb4c800ebb53129aba00b80d4056d5aba671` |
| `Admin2.exe` | 42,105,355 | `43a8e7aae96cbcef816f36b95d3101d6b0e29ea1cae097be29fd7f02b2157cf8` |

The executables are unsigned Windows GUI binaries. Windows SmartScreen may therefore show an unknown-publisher warning. Future signed releases must be checksummed **after** signing because signing changes the file bytes.

## Error Handling & Edge Cases

### Authentication

- Missing credential: opens first-run setup; the fixed username stays readable with a dark background and light text, including while disabled.
- Corrupt/unsupported credential: fails closed and shows the credential path; it does not silently replace the record.
- Password shorter than 12 characters or mismatched confirmation: setup remains open.
- Five failed attempts: login is disabled for 30 seconds.
- There is no default or recovery password embedded in source or binaries.

### Workbook security and validation

Both XLSX readers:

- reject non-ZIP input;
- limit each parsed XML part to 20 MB before and during decompression;
- reject DTDs, entities, and external references through `defusedxml`, independent of XML byte encoding;
- reject `<!DOCTYPE` and `<!ENTITY` before `ElementTree` parsing;
- never extract archive members to disk, preventing ZIP path traversal;
- reject invalid relationships, bad shared-string indexes, unrecognized headers, and empty data.

The 20 MB limit is per parsed XML member, not total workbook size. This protects application memory without preventing normal curriculum/schedule files.

### SQLite concurrency and durability

- File-backed databases use `PRAGMA journal_mode=WAL`.
- Each connection uses a 15-second SQLite/busy timeout.
- Foreign-key enforcement is enabled per connection.
- Completed curriculum migrations do not reacquire a write lock on every startup.
- Batch imports use a single transaction.
- First-time department/program/curriculum creation is one transaction.
- Moving to a new folder uses online backup, integrity validation, and atomic no-clobber installation.
- If a target database already exists, the application adopts it instead of overwriting it.

WAL improves same-machine reader/writer concurrency; it does not turn SQLite into a multi-user server. Avoid placing the live database on filesystems that do not correctly support SQLite locking, and keep verified backups for institutional use.

### Reference integrity

- Program/professor references and professor-program assignments are revalidated inside the same `BEGIN IMMEDIATE` transaction as each schedule write.
- Cross-department professor assignments are supported through the `professor_programs` mapping.
- Renames propagate case-insensitively to unambiguous legacy schedule rows; ambiguous blank-department rows are left unchanged for manual reconciliation.
- Subject edits cascade to schedule rows with the same program/department/year/semester/old subject.
- Deleting a room is blocked while schedules reference it.
- Noncanonical curriculum periods are retained rather than crashing the UI loader.
- Manual overlap override remains intentional and advisory; accepted conflicts can exist.

### Export safety

- Schedule cell values and active filter summaries are HTML-escaped.
- HTML files are opened via resolved file URIs.
- PDF text is converted safely for built-in Latin-1 fonts, and PDF filenames are sanitized.

### Known limitations and next priorities

- Credentials are per-application, local-device gates rather than named institutional users.
- The activity log is in memory and is cleared when Admin 2 closes.
- The database has no academic-year/term entity; semesters are current-term text values.
- Manual conflict overrides are not persisted as separately flagged/audited decisions.
- There is no one-click backup/restore UI yet; database relocation preserves data but is not a backup history.
- Schedule rows remain denormalized text instead of foreign keys.
- Same-workbook pending conflict comparison is `O(B² · L)` in the worst case.
- Per-program/year weekly grids, per-room occupancy exports, and batch all-professor PDFs remain roadmap items.

## Performance Algorithms and Complexity

| Operation | Approach | Complexity |
|---|---|---:|
| Exact pair conflict | Day + half-open interval + resource rules | `O(L)` |
| Python conflict post-filter | Exact predicate over `K` SQL candidates | `O(K · L)` |
| Parent/child reconstruction | One JOIN + dictionary grouping | `O(R)` expected after fetch |
| Curriculum duplicate validation | Set of composite keys | `O(C · L)` expected |
| Full ordered schedule load | SQL order + object materialization | up to `O(N log N)` when sorting |
| Same-workbook overlap checks | Scan accepted pending entries | `O(B² · L)` worst case |
| XLSX traversal | ZIP/XML traversal + maps/lists | `O(X)` |

Symbols: `N` stored schedules, `K` conflict candidates, `R` joined rows, `C` curriculum subjects, `B` valid import candidates, `X` parsed workbook cells, and `L` relevant text length. SQL phases remain planner/data dependent.

The latest recorded benchmark was measured on 2026-11-06 with Python 3.12.14 and SQLite 3.53.1. At 5,000 schedules, this machine measured an 84.914 ms full schedule load, 2.106 ms conflicting lookup, and 0.400 ms no-conflict lookup. These are machine/dataset observations, not guarantees.

```powershell
python benchmark_performance.py --sizes 100 500 1000 5000 --repeats 10
```

## Project Layout

```text
school/
├── admin1/
│   ├── scheduling.py
│   ├── scheduling.db                 # tracked release seed
│   ├── scheduling_system/
│   │   ├── appicon.py
│   │   ├── assets/app.ico
│   │   ├── curriculum.py
│   │   ├── database.py
│   │   ├── models.py
│   │   ├── theme.py
│   │   ├── ui.py
│   │   └── workbook_security.py
│   └── test_*.py
├── admin2/
│   ├── scheduling.py
│   ├── admin2_app/
│   │   ├── professor_pdf.py
│   │   ├── schedule_import.py
│   │   ├── shared.py
│   │   └── ui.py
│   └── test_*.py
├── authentication.py
├── test_authentication.py
├── benchmark_performance.py
├── build/
│   ├── Admin1.spec
│   └── Admin2.spec
├── requirements.txt
├── requirements-build.txt
├── release/ui-update/
│   ├── Admin1.exe
│   └── Admin2.exe
├── CHANGELOG.md
└── README.md
```

Generated `__pycache__`, PyInstaller work files, and `.mimosa` scan state are not application architecture or distribution contents.

## Changelog

See [`CHANGELOG.md`](CHANGELOG.md) for dated changes, verification evidence, package versions, and release hashes.

## Course Context

**Group 4 — Data Structures and Algorithms course project**

This system demonstrates how course concepts map to a complete desktop application: half-open interval comparison, relational joins/indexes, dictionaries for grouping, sets for uniqueness, lists and tuples for ordered/composite data, transactional mutation, and explicit complexity analysis backed by a measured benchmark.

# School Class Scheduling and Academic Management System

> A Group 4 Data Structures and Algorithms course project: two Python/Tkinter desktop applications backed by a shared SQLite database for academic reference data, curriculum management, timetable creation, and schedule-conflict analysis.

## Quick facts

| Item | Current project fact |
|---|---|
| Applications | **Admin 1** for reference data and curricula; **Admin 2** for timetable operations |
| Language and UI | Python with Tkinter/ttk |
| Persistence | SQLite (`scheduling.db`) |
| Core DSA focus | Relational modeling, slotted dataclasses, lists, tuples, dictionaries, sets, interval-overlap testing, candidate filtering, and single-pass grouping |
| Conflict resources | Professor, student section, and room/location |
| Time model | Integer minutes since midnight and half-open intervals `[start, end)` |
| Import/export | `.xlsx` curriculum and schedule import; per-professor tabulated PDF export; filtered HTML schedule export for browser printing |
| Current Windows release | `release/ui-update/Admin1.exe` and `release/ui-update/Admin2.exe` |
| Latest measured benchmark | 2026-11-06; 100 to 5,000 schedules; results documented below |
| Latest verified tests | Admin 1: 50 run, 49 passed, 1 intentionally superseded test skipped; Admin 2: 59 passed (37 + 22, 2026-11-08); standalone Admin 1 smoke checks passed |

## Table of contents

- [Core workflow](#core-workflow)
- [Data structures used](#data-structures-used)
- [Schedule-conflict algorithm](#schedule-conflict-algorithm)
- [Performance algorithms and complexity](#performance-algorithms-and-complexity)
- [Measured benchmark](#measured-benchmark)
- [Architecture and data model](#architecture-and-data-model)
- [Important features and reliability behavior](#important-features-and-reliability-behavior)
- [Testing and critical evaluation](#testing-and-critical-evaluation)
- [Credentials and security](#credentials-and-security)
- [Requirements](#requirements)
- [Installation](#installation)
- [Running from source](#running-from-source)
- [Building Windows executables](#building-windows-executables)
- [Release distribution](#release-distribution)
- [Project layout](#project-layout)
- [Changelog](#changelog)
- [Course context](#course-context)

---

## Core workflow

The two applications separate **data preparation** from **timetable operation** while using the same persistence and domain layers.

1. **Authenticate.** Launch Admin 1 or Admin 2 and sign in with that application's configured local account.
2. **Prepare institutional data in Admin 1.** Create departments, programs, professors, professor-to-program assignments, buildings/floors/rooms, and curriculum subjects.
3. **Enter or import curricula.** Curriculum workbooks map subjects into first- through fourth-year, first- and second-semester lists. A first import can also create its owning department and program in an empty database.
4. **Compose a timetable entry in Admin 2.** Select department, program, professor, day, time, room, year/semester subject, and subject type.
5. **Evaluate conflicts.** Admin 2 queries plausible rows and then applies the full professor, section, and room rules. A complete manual entry displays a live overlap warning.
6. **Decide how to proceed.** A user may cancel a conflicting manual add/edit or explicitly override the warning and save it. Conflict detection is therefore advisory for manual work, not an unconditional database constraint.
7. **Handle batch imports conservatively.** Schedule imports validate each row and **skip** invalid rows and overlaps; they do not offer the manual override path. They also compare a row with earlier accepted rows from the same import.
8. **Review and present the timetable.** Filter schedules by day, AM/PM, professor, program, or subject type, then export them: pick a professor in the export modal to generate a tabulated PDF of that professor's weekly schedule, or export all visible rows to HTML and print them from the browser.

```mermaid
flowchart LR
    A[Admin 1: reference data] --> B[(Shared SQLite database)]
    C[Admin 1: curriculum import/edit] --> B
    B --> D[Admin 2: build or import schedule]
    D --> E[SQL candidate filtering]
    E --> F[Exact conflict predicate]
    F -->|No overlap| G[Save]
    F -->|Manual overlap| H{User confirms?}
    H -->|Yes| G
    H -->|No| I[Cancel]
    F -->|Import overlap| J[Skip row and log]
    G --> K[Filter, export PDF per professor or HTML]
```

---

## Data structures used

The project uses data structures at both the SQLite and Python layers.

### 1. Relational tables and indexes

SQLite stores durable data in normalized reference tables and a scheduling ledger:

- `departments` owns `programs`.
- `professors` belongs to a department.
- `professor_programs` is a many-to-many link between professors and programs.
- `curricula` owns subject entries by program, year, and semester.
- `rooms` identifies a room by building, floor, and room name.
- `schedules` stores each timetable assignment, including copied department, program, professor, and room text.
- `settings` stores the selected theme and configured database path.

Seven explicit lookup indexes support schedule time windows, professor/day access, section lookup, parent-child relations, curricula, and room locations. Indexes improve eligible query plans, but they do not make every query constant-time; actual SQLite cost depends on the query plan and data distribution.

### 2. Slotted dataclasses

`Department`, `Professor`, and `Schedule` are `@dataclass(slots=True)` models. Their fields provide named domain records without a per-instance `__dict__`.

- `Department.programs` is a list of program names.
- `Professor.programs` is a list of `(department_code, program_name)` tuples.
- `Schedule` stores time as `start_minutes` and `end_minutes`, avoiding repeated parsing during comparisons.

### 3. Lists and tuples

Lists preserve ordered results for departments, professors, programs, subjects, imported rows, and schedules. Tuples provide stable composite values such as:

- `(department, program, year, semester)` for a student section;
- `(building, floor, room)` for a physical location;
- `(year, semester, subject)` for curriculum duplicate detection.

### 4. Dictionaries as grouping maps

A single SQL `JOIN` returns flattened rows. Python dictionaries then group those rows into one parent object with a child list. This replaces a parent query followed by one child query per parent.

### 5. Sets for uniqueness checks

Curriculum replacement keeps a set of previously observed `(year, semester, subject)` keys. Membership checks identify duplicates before the existing curriculum is deleted and replaced.

### 6. Pending-import list

Admin 2 keeps accepted rows from the current schedule import in a `pending` list. Each next row is checked both against stored schedules and against this list, so two overlapping rows in one workbook cannot both be accepted.

---

## Schedule-conflict algorithm

### Conflict definition

Two schedules conflict only when all of the following are true:

1. They occur on the same day.
2. Their half-open time intervals overlap.
3. They share at least one protected resource:
   - the same professor, compared case-insensitively after trimming;
   - the same section tuple `(department, program, year, semester)`; or
   - the same non-empty room name, with compatible building and floor metadata.

For room matching, an empty building or floor acts as a wildcard. This allows an imported row that names a room but omits location metadata to match a stored room with the same name. If both rows specify a building or floor, those values must match case-insensitively.

### Half-open interval rule

The project models class time as `[start, end)`. Therefore:

- `9:00–10:00` and `9:30–10:30` overlap;
- `9:00–10:00` and `10:00–11:00` do **not** overlap.

#### Code snapshot: exact half-open predicate

```python
overlaps = (
    first.start_minutes < second.end_minutes
    and second.start_minutes < first.end_minutes
)
```

This boundary rule prevents back-to-back classes from being reported as conflicts. The complete implementation is in [`Database.schedules_conflict()`](admin1/scheduling_system/database.py#L555-L576).

### Two-stage evaluation

Conflict detection deliberately separates broad retrieval from exact domain logic:

1. **SQL candidate filtering** restricts rows to the same day, an overlapping time window, and at least one possible professor/section/room match.
2. **Python exact filtering** reconstructs `Schedule` objects and applies `schedules_conflict()`, including room building/floor wildcard behavior.

This design avoids materializing every schedule for each check while keeping the complete business rule in one reusable predicate.

### Manual work versus imports

| Operation             | Conflict behavior                                                                     |
| --------------------- | ------------------------------------------------------------------------------------- |
| Manual add            | Warns, shows matching entries, and allows an explicit **Add anyway** decision         |
| Manual edit           | Warns, excludes the row being edited, and allows an explicit **Save anyway** decision |
| Excel schedule import | Skips overlapping rows and records the reason in the activity log                     |

---

## Performance algorithms and complexity

### Complexity notation

| Symbol | Meaning                                                                |
| ------ | ---------------------------------------------------------------------- |
| `N`    | Total stored schedules                                                 |
| `K`    | Rows returned as conflict candidates                                   |
| `R`    | Rows returned by a parent-child `JOIN`                                 |
| `P`    | Number of parent objects produced                                      |
| `C`    | Subjects in a curriculum replacement                                   |
| `M`    | Curriculum rows eligible for migration                                 |
| `X`    | Parsed workbook cells or XML values                                    |
| `B`    | Valid candidate rows in one schedule import                            |
| `L`    | Maximum relevant text length for hashing, normalization, or comparison |

Big-O statements below describe the implemented algorithms. SQLite query execution is planner- and data-dependent, so database operations are not labeled as constant-time.

### 1. SQL candidate filtering plus exact conflict checks

#### Code snapshot: abbreviated SQL candidate filter

```sql
SELECT department, program, subject, subject_type, professor, day,
       start_minutes, end_minutes, year, semester, room, id,
       room_building, room_floor
FROM schedules
WHERE day = ?
  AND start_minutes < ?
  AND end_minutes > ?
  AND (
      lower(trim(professor)) = ?
      OR (department = ? AND program = ? AND year = ? AND semester = ?)
      OR (? != '' AND lower(trim(room)) = ?)
  )
-- optional: AND id != ?
```

The query is followed by `Schedule(*row)` construction and the exact predicate. See [`Database.conflicting_schedules()`](admin1/scheduling_system/database.py#L578-L623). The schema includes:

- `idx_schedules_day_time(day, start_minutes, end_minutes)`;
- `idx_schedules_prof_dept_day(professor, department, day)`;
- `idx_schedules_section(program, department, year, semester)`.

**Complexity.** The Python post-filter is `O(K · L)` time and `O(K)` additional object/list space. The SQL phase depends on SQLite's selected plan. A conservative worst case is a scan over `N` rows plus candidate ordering, rather than constant time. Candidate filtering is valuable because only matching rows proceed to Python, but its benefit varies with selectivity.

The in-memory conflict predicate performs a fixed number of field operations; accounting for string normalization and equality, it is `O(L)` time with `O(L)` temporary normalized-string space.

### 2. Single `JOIN` plus dictionary grouping

Departments/programs and professors/program assignments are loaded with one relational query per loader. `LEFT JOIN` preserves a parent that has no child rows. See [`load_departments()` and `load_professors()`](admin1/scheduling_system/database.py#L153-L219).

#### Code snapshot: abbreviated `JOIN` and dictionary grouping

```python
rows = connection.execute(
    """
    SELECT d.code, d.name, p.name
    FROM departments d
    LEFT JOIN programs p ON p.department_id = d.id
    ORDER BY d.code, p.id
    """
).fetchall()

departments = {}
for code, name, program_name in rows:
    if code not in departments:
        departments[code] = Department(code, name, [])
    if program_name is not None:
        departments[code].programs.append(program_name)

result = list(departments.values())
```

**Complexity.** Once rows are fetched, dictionary grouping is `O(R)` expected time because dictionary lookup is amortized `O(1)`. Output and grouping storage are `O(P + R)` when child entries are included. SQL join and ordering cost remains dependent on SQLite's plan and indexes. The main structural improvement is reducing the Python-side parent/child loading pattern from `1 + P` SQL executions to one SQL execution per loader.

### Database statement-count comparison

The chart below visualizes the eliminated N+1 pattern. It compares the **number of SQL statements**, not total runtime: the legacy loader used `1 + P` statements, while the current loader uses one JOIN statement and still performs data-dependent database work plus an `O(R)` Python grouping pass.

![Legacy N+1 versus one JOIN statement|700](docs/images/complexity_chart.svg)

### 3. Set-based duplicate validation

#### Code snapshot: exact validation pattern, abbreviated record construction

```python
records = []
seen: set[tuple[str, str, str]] = set()

for year, semesters in curriculum.items():
    for semester, subjects in semesters.items():
        for subject in subjects:
            key = (year, semester, subject)
            if key in seen:
                raise ValueError(
                    f"'{subject}' appears more than once in {year} {semester}"
                )
            seen.add(key)
            records.append((program_id, year, semester, subject, ...))
```

**Complexity.** Expected validation time is `O(C · L)` because tuple strings must be hashed and, on a match, compared. The set and prepared records require `O(C)` entries. Validation occurs before the transactional delete and `executemany()` replacement. See [`Database.replace_curriculum()`](admin1/scheduling_system/database.py#L375-L417).

### 4. Bulk curriculum migration

At schema initialization, legacy curriculum rows with a null `subject_code` are split with one SQL statement rather than a Python loop issuing one update per row. The implementation is in [`Database._create_schema()`](admin1/scheduling_system/database.py#L105-L140).

#### Code snapshot: exact bulk migration

```sql
UPDATE curricula
SET subject_code = CASE
        WHEN instr(subject, ' - ') > 0
        THEN substr(subject, 1, instr(subject, ' - ') - 1)
        ELSE ''
    END,
    subject_name = CASE
        WHEN instr(subject, ' - ') > 0
        THEN substr(subject, instr(subject, ' - ') + 3)
        ELSE subject
    END
WHERE subject_code IS NULL
```

**Complexity.** The database examines eligible rows and performs string searches/copies, giving `O(M · L)` work in the relevant rows' text size. It is one set-based SQL statement followed by the schema-initialization commit.

### 5. Ordered full schedule loading

`load_schedules()` fetches all rows, applies a custom day/time/professor/subject `ORDER BY`, and materializes either slotted `Schedule` objects or dictionaries.

**Complexity.** Materialization is `O(N)` time and space after retrieval. If SQLite must sort the result, ordering can add `O(N log N)` time and `O(N)` working space. The exact plan may vary.

### 6. Batch-import conflict checks

For each workbook row, Admin 2 checks the database and then scans already accepted rows in `pending` with the same conflict predicate.

**Complexity.** For `B` valid candidate rows, pending-list comparison is `O(B² · L)` in the worst case. Database-query work is additional and plan-dependent. This is a clear, reliable implementation for the current desktop scale, but it is a future optimization target for very large imports.

### 7. XLSX parsing with indexed lookup structures

Both importers treat `.xlsx` files as ZIP archives and parse workbook XML with the standard library. Relationship IDs are stored in dictionaries, shared strings in indexed lists, worksheet rows as column/value dictionaries, and normalized headers in maps. For `X` parsed cells, traversal and row construction are `O(X)` time and `O(X)` retained row space in the current implementation.

### 8. Slotted model allocation

`@dataclass(slots=True)` removes the usual per-instance dynamic `__dict__` from `Department`, `Professor`, and `Schedule`. This reduces attribute-storage overhead and prevents undeclared attributes, but the project does not claim a measured percentage because no controlled memory benchmark has been recorded.

### Complexity summary

| Operation                         | Implemented approach                                     |                             Time complexity |             Additional space |
| --------------------------------- | -------------------------------------------------------- | ------------------------------------------: | ---------------------------: |
| Exact pairwise conflict predicate | Day check, half-open interval test, three resource rules |                                      `O(L)` |     `O(L)` temporary strings |
| Python conflict post-filter       | Exact predicate over SQL candidates                      |                                  `O(K · L)` |                       `O(K)` |
| Parent-child reconstruction       | One `JOIN`, then dictionary accumulation                 |                 `O(R)` expected after fetch |                   `O(P + R)` |
| Curriculum duplicate validation   | Set membership on composite keys                         |                         `O(C · L)` expected |                       `O(C)` |
| Bulk subject migration            | One SQL `UPDATE` with string functions                   |                                  `O(M · L)` |             SQLite-dependent |
| Full ordered schedule load        | SQL retrieval/order plus object materialization          | up to `O(N log N)` when sorting is required |                       `O(N)` |
| Same-workbook overlap checking    | Compare each accepted row with later candidates          |                      `O(B² · L)` worst case |                       `O(B)` |
| XLSX workbook parsing             | ZIP/XML traversal with dictionary/list lookups           |                                      `O(X)` |                       `O(X)` |
| Slotted domain records            | Fixed declared fields without instance `__dict__`        |                         `O(1)` field access | `O(1)` per fixed-size record |

---

## Measured benchmark

The current benchmark was measured on **2026-11-06** with the repository's `benchmark_performance.py` utility.

### Environment

| Component        | Value                                                                    |
| ---------------- | ------------------------------------------------------------------------ |
| Operating system | Windows 11 Pro 10.0.26300, 64-bit                                        |
| Processor        | Intel Core i5-8250U @ 1.60 GHz                                           |
| Architecture     | AMD64                                                                    |
| Python           | 3.12.14                                                                  |
| SQLite           | 3.53.1                                                                   |
| Repetitions      | 10 for each averaged load operation                                      |
| Conflict checks  | `max(repeats × 10, 50)` = **100 checks** per conflict scenario and scale |

### Method

For each scale, the benchmark creates a temporary SQLite database, then:

1. populates five departments with three programs each, 50 professors, 80 rooms, and the requested schedule count;
2. times population once;
3. averages department, professor, and object-mode schedule loading over 10 repetitions;
4. averages a known-conflict candidate over 100 checks;
5. averages a known-no-conflict candidate over 100 checks.

The no-conflict candidate uses Sunday from 9:00 PM to 10:00 PM with a unique professor and an empty room. Results are elapsed wall-clock milliseconds and should be treated as measurements of this machine and run, not universal guarantees.

### Results

| Schedules | Populate (ms) | Departments (ms) | Professors (ms) | Schedules (ms) | Conflict (ms) | No conflict (ms) |
| --------: | ------------: | ---------------: | --------------: | -------------: | ------------: | ---------------: |
|       100 |         902.5 |            0.300 |           0.497 |          1.314 |         0.330 |            0.219 |
|       500 |        1169.5 |            0.243 |           0.576 |          7.415 |         0.556 |            0.201 |
|     1,000 |        1037.8 |            0.488 |           0.983 |         32.845 |         0.987 |            0.324 |
|     5,000 |        1854.3 |            0.343 |           1.057 |         84.914 |         2.106 |            0.400 |

### Interpretation

- Full schedule loading grows with the number of rows because every schedule is retrieved, ordered, and materialized.
- Conflict timings remain much lower than full schedule loading in this dataset because SQL reduces the rows passed to the exact Python predicate.
- A no-conflict lookup can be especially selective when the chosen day/time/resource values match no rows.
- Population results include fixed reference-data creation and filesystem/SQLite variability, so they are not strictly monotonic across these four independent temporary databases.
- This run does not include a directly measured legacy implementation under the same conditions, so the table reports current timings without a comparative improvement figure.

Run the same benchmark locally with:

```powershell
python benchmark_performance.py --sizes 100 500 1000 5000 --repeats 10
```

---

## Architecture and data model

### Application architecture

```text
┌──────────────────────────────────────────────────────────────────────┐
│                         Entry and access layer                       │
│     admin1/scheduling.py     authentication.py     admin2/scheduling.py │
└───────────────────────┬──────────────────────────────┬───────────────┘
                        │                              │
              ┌─────────▼─────────┐          ┌─────────▼─────────┐
              │ Admin 1 Tkinter UI│          │ Admin 2 Tkinter UI│
              │ Reference data    │          │ Timetable workflow│
              │ Curriculum import │          │ Import/export     │
              └─────────┬─────────┘          └─────────┬─────────┘
                        │                              │
                        └──────────────┬───────────────┘
                                       ▼
                 ┌────────────────────────────────────┐
                 │ Shared domain and persistence layer│
                 │ Database, Department, Professor,   │
                 │ Schedule, themes                    │
                 └──────────────────┬─────────────────┘
                                    ▼
                          ┌──────────────────┐
                          │ SQLite database  │
                          │  scheduling.db   │
                          └──────────────────┘
```

Admin 2 imports the `Database`, model classes, and themes from Admin 1's `scheduling_system` package through `admin2/admin2_app/shared.py`. This keeps conflict rules and persistence behavior shared rather than duplicated.

### Relational model

```mermaid
erDiagram
    DEPARTMENTS ||--o{ PROGRAMS : owns
    DEPARTMENTS ||--o{ PROFESSORS : employs
    PROFESSORS ||--o{ PROFESSOR_PROGRAMS : assigned
    PROGRAMS ||--o{ PROFESSOR_PROGRAMS : includes
    PROGRAMS ||--o{ CURRICULA : defines

    DEPARTMENTS {
        integer id PK
        text code UK
        text name
    }
    PROGRAMS {
        integer id PK
        integer department_id FK
        text name
    }
    PROFESSORS {
        integer id PK
        text name
        integer department_id FK
    }
    PROFESSOR_PROGRAMS {
        integer professor_id PK_FK
        integer program_id PK_FK
    }
    CURRICULA {
        integer id PK
        integer program_id FK
        text year
        text semester
        text subject
        text subject_code
        text subject_name
    }
    ROOMS {
        integer id PK
        text building
        text floor
        text room
    }
    SCHEDULES {
        integer id PK
        text department
        text program
        text year
        text semester
        text subject
        text subject_type
        text professor
        text room
        text room_building
        text room_floor
        text day
        integer start_minutes
        integer end_minutes
    }
    SETTINGS {
        text key PK
        text value
    }
```

Reference tables use foreign keys with cascading deletes where defined. The `schedules` table intentionally stores textual references rather than foreign keys; program/professor renames and deletions are therefore propagated by explicit application queries scoped to the appropriate department.

### Database location

- **From source:** the default database is `admin1/scheduling_system/scheduling.db`.
- **Packaged executable:** the database layer creates or opens `%LOCALAPPDATA%\Admin1\scheduling.db` and copies the bundled seed database there on first use when available.
- **Configurable location:** both applications expose a database-location setting. The selected path is stored in the `settings` table and reopened on later starts when it still exists.

---

## Important features and reliability behavior

### Admin 1: reference data and curriculum

- Responsive card dashboard with no page-level horizontal scrollbar; management actions wrap as the window narrows.
- Create and manage departments, programs, professors, multi-program professor assignments, and rooms grouped by building and floor.
- Import curriculum matrices from `.xlsx` files with columns such as `1ST YEAR 1ST SEM` through `4TH YEAR 2ND SEM`.
- Keep first- and second-semester curriculum lists visible side by side, including at the supported compact 900×600 layout.
- Create the first department/program during the first curriculum import into an empty database.
- Add or edit curriculum subjects with separate subject code and subject name fields.
- Reject malformed workbooks, invalid worksheet relationships, invalid shared-string references, unrecognized layouts, empty curricula, and duplicate curriculum entries.
- Cascade relevant program/professor changes into textual schedule records and delete schedules tied to deleted programs, professors, or departments.
- Persist light/dark theme selection and a configurable database location.

### Admin 2: timetable operations

- Responsive workspace: preview and schedules are side by side on wide screens and stacked in compact mode.
- Adaptive schedule table: eight detailed columns when wide, four combined columns when compact, with vertical scrolling and no page-level horizontal scrollbar.
- Reflow five schedule filters and eight SET actions so controls remain reachable at narrow widths.
- Build schedules from Admin 1's departments, programs, professor assignments, curricula, rooms, and locations.
- Show a live conflict warning after a manual entry becomes complete.
- Add, edit, and delete schedules with confirmation and validation.
- Allow a deliberate manual conflict override while recording that choice in the activity log.
- Import `.xlsx` schedules with required headers for program, professor, day, time, subject, and subject type; room and year are optional.
- Accept `LEC`/`LECTURE` and `LAB`/`LABORATORY`, seven weekday names, 12-hour times, 24-hour times, and several dash characters in time ranges.
- Skip invalid import rows, unresolved references when Admin 1 data exists, stored-data overlaps, and overlaps within the same workbook.
- Permit workbook program/professor values when the database has no reference data yet.
- Filter by day, AM/PM, professor, program, and subject type.
- Export through a centered modal: pick a professor to write a tabulated PDF of that professor's classes (sorted Monday–Sunday then by start time, with department and generated-date header), or keep the full-schedule HTML export.
- HTML-escape exported values, write a filtered HTML table, open it through a resolved file URI, and support printing through the browser.

### Persistence and validation safeguards

- `PRAGMA foreign_keys = ON` is enabled for each database connection.
- Schedule inserts and updates share validation for day, subject type, increasing time range, and required program/subject/professor fields.
- Curriculum replacement uses a transaction: validation and record preparation happen before delete/insert operations.
- Unique constraints protect department codes, department/program pairs, room location triples, professor/program links, and curriculum subject ownership keys.
- UI shutdown cancels pending callbacks before closing the database and destroying the root window.

---

## Testing and critical evaluation

### Current verified status

The main development session verified the following current results:

| Suite/check | Result |
|---|---|
| Admin 1 automated suite | **50 run:** 49 passed, 1 intentionally superseded test skipped |
| Admin 2 automated suite | **53 passed** |
| Standalone Admin 1 smoke test | Passed |

The skipped Admin 1 test is explicitly marked as superseded by the current fullscreen-startup test. Other Tk-dependent tests may skip in environments where a graphical display cannot be initialized.

### Test coverage represented in the repository

The test modules cover areas including:

- schema creation, indexes, CRUD, cascades, and configurable database paths;
- professor and department `JOIN` loaders;
- half-open time boundaries and professor/section/room conflict cases;
- room wildcard behavior and empty-room handling;
- curriculum and schedule workbook parsing and validation;
- bulk subject migration and slotted model definitions;
- schedule add/update/delete cycles;
- Admin 1 and Admin 2 UI behavior, including themes and room workflows.

To rerun the suites from the repository root:

```powershell
python -m unittest discover admin1
python -m unittest discover admin2
```

For the isolated Admin 1 database-location tests:

```powershell
cd admin1
python -B -m unittest test_database_config -v
```

### Critical evaluation

**Strengths**

- Conflict rules have one shared implementation used by manual operations, editing, imports, and tests.
- Half-open intervals correctly handle adjacent classes.
- Candidate filtering limits Python object construction to plausible conflicts instead of loading the entire scheduling table for every check.
- Dictionaries and sets make parent-child reconstruction and duplicate validation explicit and easy to explain in DSA terms.
- SQLite transactions and uniqueness constraints protect several important write paths.
- Workbook parsers fail with readable errors instead of passing malformed data to persistence code.

**Limitations and trade-offs**

- Manual conflict warnings can be overridden. This supports exceptional scheduling decisions but means the database can intentionally contain overlaps.
- Batch schedule import is row-oriented: accepted rows are committed while invalid/conflicting rows are skipped. A workbook can therefore be partially imported.
- Same-workbook overlap detection uses a list scan and has quadratic worst-case comparison cost for large imports.
- The `schedules` ledger stores text references instead of foreign keys, so integrity across renames/deletions depends on explicit application cascades.
- The desktop design uses a local SQLite connection and does not provide multi-user concurrency coordination or a server authorization model.
- Benchmark results are machine- and dataset-specific. They do not establish performance for arbitrary schedules, hardware, concurrent users, or substantially larger databases.
- The static local credential design is suitable for a course demonstration, not production authentication.

---

## Credentials and security

### Default local credentials

| Application | Username | Password | Role                                         |
| ----------- | -------- | -------- | -------------------------------------------- |
| Admin 1     | `admin1` | `group4` | Reference data and curriculum administration |
| Admin 2     | `admin2` | `group4` | Timetable administration                     |

### Security boundary

Authentication is implemented in `authentication.py` with an in-process username/password dictionary. The current implementation:

- stores default passwords in source code;
- compares credentials locally;
- does not hash passwords;
- does not implement password rotation, account lockout, sessions, audit identity, or role checks beyond choosing the matching application login;
- does not encrypt the SQLite database.

Treat the login as a demonstration access gate. Do not use the supplied credentials or authentication design to protect sensitive or production academic data. A production deployment should use hashed credentials or an institutional identity provider, per-user authorization, protected secret storage, database/file access controls, and an auditable security model.

---

## Requirements

### Running from source

- Windows 10 or Windows 11, 64-bit
- Python 3.11 or newer
- A Python installation with Tkinter and SQLite support
- `fpdf2` for Admin 2's professor PDF export (`python -m pip install fpdf2`); no other third-party runtime packages are required

The `.xlsx` readers use the Python standard library (`zipfile` and `xml.etree.ElementTree`) and do not require Microsoft Excel or an Excel Python package.

### Building executables

- PyInstaller, installed separately
- Sufficient permission to create files under `build/` and `release/`

```powershell
python -m pip install pyinstaller
```

---

## Installation

No package installation step is needed for normal source execution.

1. Open PowerShell in the repository root:

   ```powershell
   cd <repository-root>
   ```

2. Confirm Python and Tkinter are available:

   ```powershell
   python --version
   python -c "import tkinter, sqlite3; print('Tkinter and SQLite available')"
   ```

3. Optionally create an isolated environment if you intend to install PyInstaller:

   ```powershell
   python -m venv .venv
   .\.venv\Scripts\Activate.ps1
   python -m pip install --upgrade pip
   python -m pip install pyinstaller
   ```

The applications create or upgrade required tables and indexes when the database layer opens.

---

## Running from source

From the repository root:

### Admin 1

```powershell
python admin1\scheduling.py
```

Use Admin 1 first when creating a structured dataset: define departments/programs, professors, rooms, and curricula.

### Admin 2

```powershell
python admin2\scheduling.py
```

Admin 2 opens the same configured database and uses Admin 1's shared persistence and model package.

---

## Building Windows executables

Run these commands from the repository root after installing PyInstaller.

### Build Admin 1

```powershell
python -m PyInstaller --noconfirm --clean --onefile --windowed `
  --name "Admin1" `
  --distpath "release/ui-update" `
  --workpath "build/ui-update/Admin1" `
  --paths "admin1" `
  --paths "." `
  --add-data "admin1/scheduling.db;scheduling_system" `
  admin1/scheduling.py
```

### Build Admin 2

```powershell
python -m PyInstaller --noconfirm --clean --onefile --windowed `
  --name "Admin2" `
  --distpath "release/ui-update" `
  --workpath "build/ui-update/Admin2" `
  --paths "admin1" `
  --paths "admin2" `
  --paths "." `
  --add-data "admin1/scheduling.db;scheduling_system" `
  admin2/scheduling.py
```

The data-file separator in `--add-data` is `;` on Windows. The build bundles the seed database; writable packaged data is placed under `%LOCALAPPDATA%\Admin1` on first use rather than written into PyInstaller's temporary one-file extraction directory.

---

## Release distribution

The current release folder is:

```text
release/ui-update/
├── Admin1.exe
└── Admin2.exe
```

| Artifact           |             Size | SHA-256                                                            |
| ------------------ | ---------------: | ------------------------------------------------------------------ |
| Admin 1 executable | 13,286,693 bytes | `13adac0730946ccf80e4f291b9c1370d52fd60b7911f90c0e8e79a5584b48220` |
| Admin 2 executable | 41,990,698 bytes | `ae9a72705fd592ecc0913703c56c72cf7ddf81f155fbddf2365cbefc514f83a6` |

Both are windowed Windows executables. The checksums identify the 2026-11-08 `ui-update` artifacts (sidebar navigation, curriculum export, the embedded application icon, Admin 1's `CODE - Name` department list with working program edit, Admin 2's professor PDF export, and hardened workbook XML parsing in both apps — Admin 2 is larger because `fpdf2` bundles Pillow and fonttools). Keep both applications pointed to the same database location when they are expected to share reference and scheduling data.

> **Build portability:** the checked-in `.spec` files contain workstation-specific absolute paths. The relative commands above are the portable documentation path; regenerate or edit the specs before using them from another checkout.

---

## Project layout

```text
school/
├── admin1/
│   ├── scheduling.py                    # Admin 1 entry point
│   ├── scheduling_system/
│   │   ├── curriculum.py                # Curriculum XLSX parser (import + export)
│   │   ├── database.py                  # Schema, persistence, conflicts, migrations
│   │   ├── models.py                    # Slotted domain dataclasses
│   │   ├── theme.py                     # Shared light/dark palettes
│   │   ├── appicon.py                   # Window icon loader (source + frozen)
│   │   ├── assets/app.ico               # Application icon (windows + executables)
│   │   └── ui.py                        # Reference-data and curriculum UI
│   └── test_*.py                        # Admin 1 regression tests
├── admin2/
│   ├── scheduling.py                    # Admin 2 entry point
│   ├── admin2_app/
│   │   ├── schedule_import.py           # Schedule XLSX parser and normalization
│   │   ├── professor_pdf.py             # Tabulated per-professor PDF exporter (fpdf2)
│   │   ├── shared.py                    # Imports shared Admin 1 models/database/themes
│   │   └── ui.py                        # Timetable, conflicts, filters, import/export UI
│   └── test_*.py                        # Admin 2 regression tests
├── authentication.py                    # Local login dialog and credentials
├── benchmark_performance.py              # Reproducible database timing utility
├── build/
│   ├── Admin1.spec
│   └── Admin2.spec
├── release/ui-update/
│   ├── Admin1.exe
│   └── Admin2.exe
├── CHANGELOG.md
└── README.md
```

Generated caches and intermediate build output are not part of the application architecture.

---

## Changelog

See [`CHANGELOG.md`](CHANGELOG.md) for the recorded history of fixes, data-integrity changes, conflict behavior, performance work, tests, and earlier distributions.

---

## Course context

**Group 4 — Data Structures and Algorithms course project**

This project demonstrates how classroom DSA concepts map to a complete desktop system: interval comparisons for conflict detection, dictionaries for grouping, sets for uniqueness, lists and tuples for ordered/composite data, relational joins and indexes for retrieval, and explicit time/space complexity analysis supported by a measured benchmark.

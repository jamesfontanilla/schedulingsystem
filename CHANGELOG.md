# Changelog

This changelog records notable changes and release verification for the scheduling system.

## 2026-11-17 — First-run username contrast fix

- Fixed the disabled username entry in both first-run setup dialogs: its background is now explicitly dark (`#292626`) and its text remains light (`#e8e6e3`). Tk's default disabled background previously rendered a light field behind light text.
- Added a Tk UI regression test that opens both application setup dialogs, checks the real disabled username colors against the password field, and closes without creating credentials.
- Python 3.12.14 authentication suite: **11 tests passed**, including the new contrast regression. No database or credential behavior changed.
- Both Windows executables rebuilt successfully with PyInstaller 6.22.3. Packaged authentication code includes the explicit disabled background and foreground colors.

| Artifact | Size | SHA-256 |
|---|---:|---|
| `release/ui-update/Admin1.exe` | 13,873,458 bytes | `bc96629195e509070b88c315694cfb4c800ebb53129aba00b80d4056d5aba671` |
| `release/ui-update/Admin2.exe` | 42,105,355 bytes | `43a8e7aae96cbcef816f36b95d3101d6b0e29ea1cae097be29fd7f02b2157cf8` |

## 2026-11-17 — Security, concurrency, and data-integrity release

This release remediates the 2026-11-17 security/bug audit and rebuilds both Windows applications from the pinned Python 3.12 toolchain.

### Authentication security

- Removed the compiled plaintext `admin1`/`admin2` default passwords. Each application now opens a first-run setup dialog and requires its administrator to create a password of at least 12 characters.
- Credentials are stored outside the executable at `%LOCALAPPDATA%\SchoolScheduling\credentials\<application>.json` as PBKDF2-HMAC-SHA256 digests with random 16-byte salts and 600,000 iterations; first-run writes use a temporary file and atomic no-clobber installation.
- Credential parsing fails closed for corrupt files, unsupported versions/algorithms, unsafe iteration counts, malformed Base64, short salts, or invalid digest lengths.
- First-run credential creation uses atomic no-clobber installation, so concurrent setup processes cannot silently replace one another's administrator password.

### Workbook and export security

- Added the shared `scheduling_system/workbook_security.py` layer for Admin 1 and Admin 2 XLSX readers.
- Every parsed workbook XML member is rejected before decompression when its declared size exceeds 20 MB and is also read with a 20 MB + 1 bounded stream read.
- DTD/entity handling now uses pinned `defusedxml==0.7.1` with DTD, entity, and external-reference parsing disabled, including for BOM-less UTF-16 and spoofed-encoding payloads.
- Escaped Admin 2's active-filter summary before writing the printable HTML export; schedule cells were already escaped.
- Confirmed no remaining direct `ZipFile.read()` bypass in either workbook importer and no embedded default password in source/build inputs.

### SQLite concurrency and integrity

- File-backed databases now enable WAL journal mode, a 15-second connect/busy timeout, and per-connection foreign-key enforcement.
- The curriculum subject-split migration first checks for an eligible null row; completed databases no longer run an unconditional startup `UPDATE` or acquire its write lock.
- Added `Database.snapshot_to()` using SQLite online backup, `PRAGMA integrity_check`, a destination-side temporary file, and atomic no-clobber installation. Moving either app to a new empty folder now preserves all current data—including committed WAL pages—instead of creating an empty database. Existing or concurrently created target databases are never overwritten.
- Schedule workbook rows are staged, validated, and inserted through `add_schedules()` in one transaction. A validation, lock, or constraint error saves none of the accepted batch.
- First-time department/program/curriculum import is now one transaction, so parse/duplicate/insert failures cannot leave orphan reference rows.

### Reference and correctness fixes

- Schedule writes revalidate program and professor-program assignments inside the same `BEGIN IMMEDIATE` transaction as the write, closing stale-dialog/concurrent-edit orphan creation while retaining workbook bootstrap behavior for a truly empty reference database.
- Cross-department professor assignments are validated and cascaded through `professor_programs`; ambiguous legacy rows with blank departments are intentionally left unchanged rather than being attributed to the wrong department.
- Program/professor rename/delete propagation uses normalized, department/program-scoped matches; unambiguous legacy blank-department rows are migrated, while ambiguous rows are preserved for manual reconciliation.
- Subject renames propagate to matching schedule rows by program, department, year, semester, and old subject.
- Room deletion is blocked inside a `BEGIN IMMEDIATE` transaction while any schedule references that room/location, including legacy whitespace-only location metadata.
- `load_curriculum()` retains unexpected year/semester keys instead of raising `KeyError` and preventing the board from rendering.
- Professor deletion now refuses a model with no database ID instead of reporting a false success.
- Fixed the login's delayed topmost callback so closing the dialog early does not target a destroyed widget.

### Build reproducibility and dependencies

- Added pinned `requirements.txt` for `fpdf2==2.9.0`, `fonttools==4.68.0`, `Pillow==13.0.0`, and `defusedxml==0.7.1`.
- Added pinned `requirements-build.txt` for the runtime packages plus PyInstaller 6.22.3 and its Windows packaging dependencies.
- Converted both PyInstaller specs from workstation-absolute paths to paths derived from `SPECPATH`, retained the seed database and shared icon, and explicitly set `upx=False`.
- Verified the build runtime as CPython 3.12.14 with `fpdf2 2.9.0`, Pillow 13.0.0, fonttools 4.68.0, defusedxml 0.7.1, and PyInstaller 6.22.3; `pip check` reports no broken requirements.

### Regression coverage and verification

- Added authentication tests for hashed round trips, fail-closed credential parsing, minimum password length, local path selection, application allowlisting, and timed lockout.
- Added workbook tests for UTF-16 DTD/entity payloads and oversized XML members in both importers.
- Added tests for WAL/busy timeout and two-connection snapshots, no-op completed migrations, all-or-nothing batch insertion (including forced trigger failure), transactional stale-reference validation, cross-department professor assignments, ambiguous legacy-row preservation, empty-database bootstrap, WAL-safe no-clobber relocation, relocation fault handling, existing-target adoption, SQL-trigger first-import rollback, subject cascades, noncanonical periods, room-reference protection, missing professor IDs, concurrent credential setup, and real filter-to-HTML escaping.
- Automated results before packaging: Admin 1 **72 run / 71 passed / 1 expected skip**; Admin 2 **77 passed**; authentication **10 passed**.
- Windows artifact sizes, SHA-256 values, warning review, and smoke-test results are recorded below after the final build.

### Windows artifacts

| Artifact | Size | SHA-256 |
|---|---:|---|
| `release/ui-update/Admin1.exe` | 13,873,445 bytes | `8780a7d3584e876a51f5626be0409d5c25741101d718cdd3352230b487f304df` |
| `release/ui-update/Admin2.exe` | 42,105,342 bytes | `38f83360a89858195a660b82959ea59c6efc2244939cbc95384a465041f70837` |

Both final files are AMD64 Windows GUI executables and are not Authenticode-signed. PyInstaller archive inspection confirmed the shared icon, 61,440-byte seed database, authentication module, `defusedxml`, shared workbook/database modules, and—inside Admin 2—the professor PDF module and `fpdf` package. Required-module warning review was clean; remaining warnings concern optional/cross-version modules only. Disposable-`LOCALAPPDATA` smoke launches produced responsive `Admin1 Setup` and `Admin2 Setup` windows and were terminated without writing user credentials or touching the user's real database.

## 2026-11-08 — Workbook XML parsing hardened against entity expansion

A pre-commit security scan flagged the XLSX parsers for XML entity expansion (billion-laughs): both `admin1/scheduling_system/curriculum.py` and `admin2/admin2_app/schedule_import.py` parsed workbook parts (`sharedStrings.xml`, `workbook.xml`, relationships, worksheets) straight from the archive with `ElementTree.fromstring`.

### Changes

- Both parsers now parse through a `_safe_fromstring()` helper that rejects any workbook part declaring a DTD or entity (`<!DOCTYPE` / `<!ENTITY`) with the existing ValueError path, before handing the bytes to `ElementTree` — the same rejection treatment as a corrupt workbook. Genuine `.xlsx` parts never declare DTDs, so valid workbooks are unaffected.
- New regression tests in both suites: a workbook whose `xl/workbook.xml` carries an entity DTD is rejected with "declares entities".

### Verification

- admin1: 58 run, 57 passed, 1 intentionally superseded skip; admin2: 60 passed (38 + 22) — Python 3.12.14.
- Both executables rebuilt into `release/ui-update/` with the hardened parsers, smoke-tested, and re-checksummed in the README release table.

## 2026-11-08 — Admin 1 program-edit fix and department list labels

### Changes

- **Program edit now reachable**: a single click on the Programs list triggered a full board rebuild that destroyed and recreated the listbox between the two presses of a double-click, so the Edit/Delete options modal never opened. `_program_changed` now calls a new `_refresh_program_dependents()` that rebuilds only the program-dependent sections (resources and data) and refreshes the Dept./Prog. label, leaving the department/program/professor lists alive.
- **Department list shows `CODE - Name`**: the DEPARTMENTS list renders entries like `COE - Engineering` (previously code-only); `_department_list_selected` maps the display text back to the code.

### Verification

- Admin 1 suite: 57 run, 56 passed, 1 intentionally superseded skip (Python 3.12.14), including a new regression test asserting the program listbox survives a program click and the Dept./Prog. label follows the selection.
- Both executables rebuilt into `release/ui-update/` and smoke-tested; Admin 2's binary is unchanged (byte-identical) because its source did not change in this pass. New Admin 1 checksum recorded in the README release table.

## 2026-11-08 — Admin 2 professor PDF export

Added a per-professor tabulated PDF export to Admin 2.

### Changes

- New module `admin2/admin2_app/professor_pdf.py` (`fpdf2`): `export_professor_pdf` writes a landscape A4 PDF for one professor — header with professor name, department, and generated timestamp; a `Day | Time | Program | Year | Subject | Type | Room` table sorted Monday–Sunday then by start time, with an indigo heading row and striped rows matching the shared theme; latin-1-safe text handling for core PDF fonts.
- Admin 2's `EXPORT` button now opens a centered modal (`export_schedule` in `admin2/admin2_app/ui.py`) listing every professor with their class counts, plus a live search box. Selecting a professor (double-click or `Export PDF`) asks for a save location (default `Professor_Schedule_<Name>.pdf`), writes the PDF, and opens it. A `⭳ All schedules (HTML)` button preserves the previous full-table export, which moved to `_export_full_html` unchanged.
- `export_professor` flows log and notice through the existing activity log/notice bar; PDF write errors are caught and reported without crashing the app.
- New dependency: `fpdf2` (pure-Python). PyInstaller picks it up through normal imports — no spec `hiddenimports` needed for the next rebuild.

### Verification

- `admin2` suite: 59 passed (37 `test_admin2` + 22 `test_schedule_lib`) on both the bundled runtime (Python 3.12.14) and Python 3.13.14; five new tests cover the modal (counts, search, PDF write with `%PDF-` header check, selection guard, zero-class professor) plus row sorting and filename sanitization; the two existing HTML-export tests were retargeted to `_export_full_html`.
- `fpdf2` 2.9.0 installed into both runtimes; sample output rendered and visually checked: `admin2/dist/sample_professor_schedule.pdf`.
- **Executables rebuilt** into `release/ui-update/` from both specs and smoke-tested (each launches and stays up; onefile double-process is normal). Seed-database paths in `build/Admin1.spec`/`build/Admin2.spec` (and the README build commands) updated from the deleted `admin1/scheduling_system/scheduling.db` to the current `admin1/scheduling.db`; Admin 2 is now 42 MB because `fpdf2` bundles Pillow and fonttools. New checksums are recorded in the README release table. Source-run behavior is unchanged: running from source still creates/opens `admin1/scheduling_system/scheduling.db`, and the packaged apps still use `%LOCALAPPDATA%\Admin1\scheduling.db` — the bundled seed is only a first-run template.

## 2026-11-07 — Codebase audit and bug tabulation

A full verification pass (test suites, compile checks, executable smoke tests, and a static audit of all uncommitted work) produced the findings below. Nothing was changed by the audit itself; open items are recorded as candidates for the next fix pass.

### Verification results

| Check                                         | Result                                              |
| --------------------------------------------- | --------------------------------------------------- |
| Compile all modules (`compileall`)            | Passed                                              |
| Standalone Admin 1 smoke tests                | Passed                                              |
| Admin 1 suite                                 | 56 run — 55 passed, 1 intentionally superseded skip |
| Admin 2 suite                                 | 53 passed                                           |
| Both executables launch (with embedded icons) | Passed                                              |
| Historical bug fixes re-verified in code      | 15 / 15 confirmed fixed                             |

### Open findings

| #   | Severity           | Finding                                                                                                                                                                                                                                                     | Location                                                             | Status |
| --- | ------------------ | ----------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- | -------------------------------------------------------------------- | ------ |
| 1   | Bug                | Minimize button is a no-op while the window is fullscreen (the app's default state): `root.iconify` cannot iconify a fullscreen Tk window on Windows, and the old fullscreen-safe workaround in `window_controls.py` was dropped during the sidebar rework. | `admin1/scheduling_system/ui.py:255-256`; `window_controls.py:49-53` | Open   |
| 2   | Bug (minor)        | First-curriculum-import error path dead-ends: the department and program are created before the workbook is parsed, so a failed import leaves the orphan owner behind and retrying inside the same dialog reports the program already exists.               | `admin1/scheduling_system/ui.py:1038-1046`                           | Open   |
| 3   | Risk               | `tk.StringVar`/`ttk.Style` created without an explicit master bind to tkinter's default root; harmless in production but the likely source of the `ttk::ThemeChanged` teardown noise in tests.                                                              | `admin1/scheduling_system/ui.py:62-74, 106`                          | Open   |
| 4   | Risk               | Listboxes have no scrollbars; the PM time list (18 slots) is only partly reachable at the 900×600 minimum, as are long professor lists.                                                                                                                     | `admin1/scheduling_system/ui.py` (all listbox sites)                 | Open   |
| 5   | Risk (test)        | Professor single-click test relies on `event_generate("<<ListboxSelect>>")`, which does not fire widget bindings here, so its guard is vacuous; the real coverage is the `bind(...) == ""` assertion.                                                       | `admin1/test_import_validation.py:309`                               | Open   |
| 6   | Risk (test)        | `test_ui_logic` runs against the production database and hardcodes a professor name, so it fails on any fresh or changed database.                                                                                                                          | `admin1/test_scheduling_system.py:56-79`                             | Open   |
| 7   | Cosmetic           | `window_controls.py` is dead code, but contains the fix for finding 1.                                                                                                                                                                                      | whole file                                                           | Open   |
| 8   | Cosmetic           | The alternate launcher `scheduling_system/main.py` never applies the application icon.                                                                                                                                                                      | `main.py`                                                            | Open   |
| 9   | Cosmetic           | Export filename sanitizes spaces only; other Windows-illegal characters (`/ \ : * ?`) from program names are left intact.                                                                                                                                   | `admin1/scheduling_system/ui.py:882`                                 | Open   |
| 10  | Cosmetic           | `# type: ignore` in `_column` masks a real annotation mismatch (`ttk.Frame` declared, `tk.Frame` passed).                                                                                                                                                   | `ui.py:336`                                                          | Open   |
| 11  | Cosmetic           | `nav_buttons` initialized twice (`__init__` copy is immediately overwritten).                                                                                                                                                                               | `ui.py:83, 276`                                                      | Open   |
| 12  | Cosmetic           | UI calls the private `Database._split_subject` directly.                                                                                                                                                                                                    | `ui.py:669`                                                          | Open   |
| 13  | Cosmetic (Admin 2) | Compact-mode schedule rows combine values with `\n`, but Treeview renders one line per cell (`rowheight=26`), so the second half of each combined cell is clipped. No crash; row data round-trips correctly.                                                | `admin2/admin2_app/ui.py:899-905, 166`                               | Open   |
| 14  | Cosmetic (Admin 2) | `logs_vscroll` is referenced by a `yscrollcommand` lambda before it is assigned; safe through late binding but fragile ordering.                                                                                                                            | `admin2/admin2_app/ui.py:246-249`                                    | Open   |
| 15  | Cosmetic (Admin 2) | The pending resize callback id (`_layout_after_id`) is cancelled in `_close` but not in the root `<Destroy>` path.                                                                                                                                          | `admin2/admin2_app/ui.py:119-122`                                    | Open   |

### Residual notes on verified historical fixes

- HTML export escapes all schedule cell values, but the filter summary line is interpolated unescaped (`admin2/admin2_app/ui.py:1250`); professor/program names could inject markup there.
- A worksheet element missing `r:id` still raises a bare `KeyError` (`curriculum.py:44`, `schedule_import.py:124`); both callers catch `KeyError`, so users see a message, just not the clean wording.

### Historically fixed bugs re-verified (15 / 15)

Room-wildcard conflicts, program/professor cascades, department-scoped professor operations, shared insert/update validation, Sunday support, `LEC` import abbreviation, stale room metadata clearing, HTML escaping, subject-split handling, workbook-relationship errors, database forwarding with stale-path fallback, callback cancellation on close, first-import into an empty database, half-open interval conflicts with edit self-exclusion, and empty-database import acceptance — each confirmed present in current source with tests where applicable.

## 2026-11-07 — Application icons

### Added

- Created a shared multi-size application icon (calendar glyph in the shared slate-indigo palette) at `admin1/scheduling_system/assets/app.ico`.
- Both applications now apply the icon to their windows at startup (`scheduling_system/appicon.py`); login and child windows inherit it from the root.
- Both PyInstaller builds embed the icon in the executables (`icon=` in the build specs) and bundle it so the window icon also works in frozen mode.

### Verification

- Admin 1: 56 tests run, with 55 passing and 1 intentionally superseded test skipped.
- Admin 2: 53 tests passed.
- Rebuilt `release/ui-update/Admin1.exe` and `release/ui-update/Admin2.exe`; launch smoke checks completed successfully and both executables carry the embedded icon.

## 2026-11-07 — Admin 1 department/program selection rework

### Changed

- Removed the department dropdown from the Dept. / Prog. card. The card header now shows the active selection as `CODE | Program` (for example `COE | BS Computer Engineering`).
- Added A–Z filtering: a filter entry narrows both the department list (by code or name) and the program list (by name) as you type; clearing it restores the full lists.
- The card now shows a DEPARTMENTS list beside the PROGRAMS list; clicking a department switches to it (auto-selecting its first program) and clicking a program selects it, with the double-click options modal unchanged.

### Verification

- Admin 1: 56 tests run, with 55 passing and 1 intentionally superseded test skipped. New coverage: A–Z filtering of departments and programs, department switching through the list, and the updated auto-selection assertions.
- Admin 2: 53 tests passed.
- Rebuilt `release/ui-update/Admin1.exe`; launch smoke check completed successfully.

## 2026-11-07 — Admin 1 auto-selection and program-click fix

### Changed

- Admin 1 now auto-selects the first department and its first program on startup (for example COE — BS Computer Engineering) so reference data is visible immediately; the selection persists across refreshes whenever it remains valid.
- Increased data padding: card content padding grew from 10 px to 14 px and the data listbox font from 10 pt to 11 pt for taller, airier rows.

### Fixed

- Selecting a program in the Dept./Prog. list no longer opens the program options modal on a single click; the modal now opens only on double-click, matching the professor list behavior.

### Verification

- Admin 1: 54 tests run, with 53 passing and 1 intentionally superseded test skipped. New coverage: startup auto-selection, single-click selection without a modal, and the double-click options modal.
- Admin 2: 53 tests passed.
- Rebuilt `release/ui-update/Admin1.exe`; launch smoke check completed successfully.

## 2026-11-07 — Admin 1 sidebar navigation update

### Changed

- Restructured Admin 1 from a single card dashboard into a two-pane workbench: a left navigation sidebar and a right panel that shows only the active section's data.
- Grouped the seven data cards into four sidebar sections — Professors & Departments, Time & Day, Rooms & Subjects, and Import & Export — with the active section highlighted and switchable at any time.
- Moved the five "+ add" buttons into the sections where the data lives: `+ Department`, `+ Program`, and `+ Professor` in the people section, and `+ Room` and `+ Subject` in the rooms & subjects section.
- Moved `IMPORT SUBJECT` out of the header into the Import & Export section.
- Added `EXPORT CURRICULUM`: the selected program's curriculum is written to an `.xlsx` workbook (`write_xlsx` in `scheduling_system/curriculum.py`) using the same layout the importer reads, so an exported file round-trips back through `IMPORT SUBJECT` unchanged. A summary line shows the selected program and loaded subject count.
- Simplified the window-level resize logic: the old wide/compact board reflow was replaced by the section layout, which no longer needs breakpoints or page-level scrolling.
- Updated Admin 1 regression coverage: sidebar section-switching behavior replaces the card-grid reflow tests, card lookups now use a named card registry (`SchedulingApp.cards`) instead of child indexes, and new tests cover the export/import round trip and the export guard when no program is selected.

### Verification

- Admin 1: 52 tests run, with 51 passing and 1 intentionally superseded test skipped.
- Admin 2: 53 tests passed.
- Scripted check confirmed each sidebar section shows exactly its own cards and stays inside the viewport at 1280×760 and 900×600.
- Export → import round trip verified programmatically (`write_xlsx` then `read_xlsx` equality).
- Rebuilt `release/ui-update/Admin1.exe` and `release/ui-update/Admin2.exe`; launch smoke checks completed successfully for both executables.

## 2026-11-06 — Responsive UI update

### Changed

- Redesigned the Admin 1 and Admin 2 interfaces to respond to narrower window sizes without page-level horizontal scrolling.
- Applied a shared slate-and-indigo visual palette across both applications and retained persisted theme preferences.
- Made the Admin 2 schedule view adaptive: table columns and filter controls now adjust to the available width while preserving access to scheduling actions and details.
- Refined Admin 1 curriculum card row heights and corrected the layout so both semesters remain visible side by side.
- Updated regression coverage for the responsive layouts, theme behavior, curriculum presentation, and Admin 2 scheduling interface.

### Verification

- Admin 1: 50 tests run, with 49 passing and 1 intentionally superseded test skipped.
- Admin 2: 53 tests passed.
- Standalone application smoke checks passed.
- Rebuilt `release/ui-update/Admin1.exe` and `release/ui-update/Admin2.exe`; launch smoke checks completed successfully for both executables.

### Performance benchmark

A fresh, machine-specific benchmark was run on Windows 11 Pro (build 10.0.26300) with an Intel Core i5-8250U. At 5,000 schedules, the measured mean timings were:

| Operation                                   | Mean time |
| ------------------------------------------- | --------: |
| Load all schedules                          | 84.914 ms |
| Conflict lookup — conflicting candidate     |  2.106 ms |
| Conflict lookup — non-conflicting candidate |  0.400 ms |

These measurements describe this benchmark environment and synthetic dataset; they are not latency guarantees or automated CI thresholds.

## 2026-10-28 — Performance optimization and codebase audit

### Performance and architecture

- Replaced full-table schedule loading during `conflicting_schedules()` with an indexed candidate query filtered by day, overlapping time interval, and professor, cohort, or room criteria. Wildcard room matching remains a final application-level check over the returned candidates. This reduces typical Python-side comparison work from all schedules to the candidate set, but does not make lookup time constant; broad matches can still approach a full scan in the worst case.
- Replaced N+1 queries in `load_departments()` and `load_professors()` with single `LEFT JOIN` queries followed by one-pass Python grouping.
- Added seven indexes for frequently used schedule, professor-program, curriculum, program, and room lookups:
  - `schedules(day, start_minutes, end_minutes)`
  - `schedules(professor, department, day)`
  - `schedules(program, department, year, semester)`
  - `professor_programs(professor_id)`
  - `curricula(program_id, year, semester)`
  - `programs(department_id)`
  - `rooms(building, floor)`
- Replaced the row-by-row curriculum subject-split migration with one set-oriented SQL `UPDATE` using `CASE`, `instr`, and `substr`. The migration still performs row work and uses SQLite's normal transaction and locking behavior; the improvement is fewer application/database round trips.
- Added `slots=True` to the `Schedule`, `Department`, and `Professor` dataclasses and used positional tuple unpacking in `load_schedules()` to reduce per-instance allocation and lookup overhead. No percentage reduction was measured.
- Added `benchmark_performance.py` as a manually run profiling utility for datasets of 100, 500, 1,000, and 5,000 schedules. It reports observations rather than enforcing an automated performance guardrail.

### Audit fixes

- Corrected room-conflict false negatives when building or floor data is absent by treating missing location components as wildcards for rooms with the same name.
- Added cascading foreign keys and explicit cleanup paths to prevent orphaned schedules after program or department deletion.
- Scoped professor updates and deletions to the professor's department.
- Applied the same schedule validation rules to edits and new records.
- Cleared stale room building and floor state in Admin 2 forms.
- Added readable handling for malformed Excel worksheet relationships.
- Added Sunday to the day selector boards.
- Removed redundant program schedule mutation queries.

### Verification and distribution

- Admin 1: 49 tests passed after the performance work; the audit run recorded 42 passing tests.
- Admin 2: 53 tests passed.
- All Python sources compiled successfully during the audit verification.
- The benchmark run recorded at the time reported a 5,000-schedule conflict check below 1 ms and a full load below 30 ms. These are retained as historical, machine-specific observations, not guarantees.
- Built standalone Windows executables for Admin 1 and Admin 2 in `release/optimized-update/`.

## 2026-10-27 — Code audit

### Fixed

- Scoped professor schedule renames and deletions by department so identically named professors in other departments are unaffected.
- Reused one validator for schedule creation and editing, preventing edits from accepting invalid days, types, time ranges, or missing required fields.
- Removed duplicate program schedule mutations.
- Corrected an Admin 1 frame annotation and removed unnecessary Admin 2 `# type: ignore` suppressions.

### Accepted

- `WindowControls._close()` intentionally raises `NotImplementedError` as an abstract contract.

### Verification

- Admin 1: 42 tests passed and 1 display-dependent test was skipped.
- Admin 2: 53 tests passed.
- All Python sources compiled successfully.

## 2026-10-26 — Reliability, import, and authentication update

### Added and changed

- Added demonstration login protection for the two application-specific administrator usernames (the retired plaintext password is redacted).
- Made schedule conflicts distinguish semesters and room locations.
- Preserved room building and floor identity in saved schedules.
- Added validation for schedule day, type, time range, and required fields.
- Added Sunday support consistently across both applications.
- Added `delete_department` and `delete_room` database helpers for complete CRUD management.
- Allowed Admin 1 to import the first curriculum into an empty database by collecting and creating its department and program owner.
- Preserved Admin 2's empty-database import flow while validating imported program and professor references whenever Admin 1 reference data exists.
- Added support for the `LEC` schedule type abbreviation alongside `LECTURE`, `LAB`, and `LABORATORY`.

### Fixed

- Corrected room-conflict false negatives when imported records omit building or floor data; missing values now act as wildcards for the same room name.
- Fixed `_split_subject` so a subject without a `" - "` delimiter is not duplicated when formatted.
- Cleared stale room building and floor selections after adding an Admin 2 schedule.
- Reset the selected professor when switching programs in Admin 2, preventing cross-program assignments.
- Converted malformed curriculum and schedule workbook relationship failures into readable import errors.
- Used `Path.resolve().as_uri()` for exported schedule pages to avoid relative-path errors in `webbrowser.open()`.
- HTML-escaped schedule values in Admin 2 exports.
- Cascaded program and professor renames and deletions to schedule records.
- Cancelled pending Tk notice callbacks during application shutdown.

### Distribution

- Rebuilt Admin 1 with the first-curriculum import flow.
- Built Admin 2 with its interface and the shared Admin 1 database layer bundled.
- A subsequent pair of standalone executables was placed in `release/antigravity-version/`.

## 2025-10-25 — Import error handling

### Fixed

- Invalid or corrupt Excel workbooks now produce readable import errors.
from __future__ import annotations

import csv
import io
import os
import re
import secrets
import sqlite3
import sys
import tempfile
from functools import partial
from pathlib import Path
from typing import Callable
from xml.etree import ElementTree

from nicegui import app, events, ui
from fpdf import FPDFException


MODERN_UI_ROOT = Path(__file__).resolve().parent
SCHOOL_ROOT = MODERN_UI_ROOT.parent
ADMIN1_ROOT = SCHOOL_ROOT / "admin1"
ADMIN2_ROOT = SCHOOL_ROOT / "admin2"
for import_path in (SCHOOL_ROOT, ADMIN1_ROOT, ADMIN2_ROOT):
    if str(import_path) not in sys.path:
        sys.path.insert(0, str(import_path))

from admin2_app.schedule_import import (  # type: ignore[reportMissingImports]  # noqa: E402
    canonical_day,
    canonical_type,
    parse_time,
    parse_time_range,
    read_schedule_xlsx,
)
from admin2_app.professor_pdf import (  # type: ignore[reportMissingImports]  # noqa: E402
    export_professor_pdf,
    professor_pdf_filename,
)
from authentication import (  # noqa: E402
    CredentialError,
    create_credential,
    credential_path,
    verify_credential,
)
from scheduling_system.curriculum import read_xlsx, write_xlsx  # type: ignore[reportMissingImports]  # noqa: E402
from scheduling_system.database import Database  # type: ignore[reportMissingImports]  # noqa: E402
from scheduling_system.models import Department, Professor, Schedule, format_minutes  # type: ignore[reportMissingImports]  # noqa: E402
from authentication import LoginAttemptLimiter  # noqa: E402


database_override = os.environ.get("SCHOOL_MODERN_UI_DB")
if database_override:
    database_path = Path(database_override).expanduser()
    database_path.parent.mkdir(parents=True, exist_ok=True)
    database = Database(database_path)
else:
    database = Database()
DAYS = ("Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday", "Sunday")
YEARS = ("1st Year", "2nd Year", "3rd Year", "4th Year")
SEMESTERS = ("1st Sem", "2nd Sem")
SUBJECT_TYPES = ("Lecture", "Laboratory")
LOGIN_LIMITERS: dict[str, LoginAttemptLimiter] = {}

def setup_page() -> None:
    ui.colors(primary="#2563eb", secondary="#0f172a", accent="#22c55e")
    ui.add_head_html("""
<style>
body { background: #f1f5f9; }
.app-shell { max-width: 1440px; margin: 0 auto; }
.data-card { border: 1px solid #e2e8f0; border-radius: 14px; }
.muted { color: #64748b; }
</style>
""")


def notify_error(error: Exception) -> None:
    ui.notify(str(error), type="negative", close_button=True)


def show_confirmation(message: str, action: Callable[[], None]) -> None:
    dialog = ui.dialog()
    with dialog, ui.card().classes("w-full max-w-md"):
        ui.label("Please confirm").classes("text-lg font-semibold")
        ui.label(message).classes("text-slate-600")
        with ui.row().classes("w-full justify-end"):
            ui.button("Cancel", on_click=dialog.close).props("flat")
            ui.button("Continue", on_click=lambda: (dialog.close(), action()))
    dialog.open()


async def import_temp_file(event: events.UploadEventArguments, suffix: str) -> Path:
    suffix = suffix if suffix.startswith(".") else f".{suffix}"
    if event.file.size() > 20 * 1024 * 1024:
        raise ValueError("The uploaded workbook exceeds the 20 MB limit.")
    content = await event.file.read()
    temporary = tempfile.NamedTemporaryFile(
        mode="wb", suffix=suffix, dir=MODERN_UI_ROOT, delete=False
    )
    try:
        temporary.write(content)
        temporary.close()
    except OSError:
        temporary.close()
        Path(temporary.name).unlink(missing_ok=True)
        raise
    return Path(temporary.name)


async def run_upload(
    event: events.UploadEventArguments,
    suffix: str,
    action: Callable[[Path], None],
) -> None:
    path: Path | None = None
    try:
        if Path(event.file.name).suffix.lower() != suffix.lower():
            raise ValueError(f"Please upload a {suffix} file")
        path = await import_temp_file(event, suffix)
        action(path)
    except (OSError, ValueError, KeyError, sqlite3.Error, ElementTree.ParseError) as error:
        notify_error(error)
    finally:
        if path is not None:
            path.unlink(missing_ok=True)


def current_departments() -> list[Department]:
    return database.load_departments()


def app_header(title: str, application: str) -> None:
    with ui.header().classes("items-center justify-between bg-slate-950 text-white"):
        with ui.row().classes("items-center gap-3"):
            ui.button(icon="school", on_click=lambda: ui.navigate.to("/")).props(
                "flat round color=white"
            )
            ui.label(title).classes("text-lg font-semibold")
        with ui.row().classes("items-center"):
            ui.label(application.upper()).classes("text-xs tracking-widest text-slate-300")
            ui.button("Sign out", on_click=lambda: sign_out(application)).props(
                "flat color=white"
            )


def sign_out(application: str) -> None:
    app.storage.user.pop(f"{application}_authenticated", None)
    ui.navigate.to("/")


def login_page(application: str) -> None:
    app_name = application.title()
    stored_path = credential_path(application)
    setup_required = not stored_path.exists()
    limiter = LOGIN_LIMITERS.setdefault(application, LoginAttemptLimiter())
    with ui.column().classes("w-full min-h-screen items-center justify-center p-6"):
        with ui.card().classes("w-full max-w-md data-card p-7"):
            ui.label("School Scheduling").classes("text-sm font-semibold text-blue-700")
            ui.label(f"{app_name} {'setup' if setup_required else 'login'}").classes(
                "text-2xl font-bold"
            )
            ui.label(
                "Create the administrator password for this area."
                if setup_required else "Sign in with the existing administrator credentials."
            ).classes("muted")
            username = ui.input("Username", value=application).classes("w-full")
            if setup_required:
                username.disable()
            password = ui.input("Password").props("type=password").classes("w-full")
            confirmation = None
            if setup_required:
                confirmation = ui.input("Confirm password").props(
                    "type=password"
                ).classes("w-full")
                ui.label("Use at least 12 characters.").classes("muted text-sm")
            status = ui.label().classes("text-sm text-red-600")

            def submit() -> None:
                remaining = limiter.remaining_seconds()
                if remaining:
                    status.set_text(f"Too many failed attempts. Try again in {remaining} seconds.")
                    return
                try:
                    if setup_required:
                        if confirmation is None or password.value != confirmation.value:
                            raise ValueError("The passwords do not match.")
                        create_credential(application, password.value, stored_path)
                    elif not verify_credential(
                        application, username.value, password.value, stored_path
                    ):
                        remaining = limiter.record_failure()
                        if remaining:
                            status.set_text(
                                f"Too many failed attempts. Try again in {remaining} seconds."
                            )
                        else:
                            status.set_text("Invalid username or password.")
                        password.set_value("")
                        return
                except CredentialError as error:
                    if not setup_required:
                        remaining = limiter.record_failure()
                        if remaining:
                            status.set_text(
                                f"Too many failed attempts. Try again in {remaining} seconds."
                            )
                            return
                    status.set_text(str(error))
                    return
                except (OSError, ValueError) as error:
                    status.set_text(str(error))
                    return
                app.storage.user[f"{application}_authenticated"] = True
                ui.navigate.to(f"/{application}")

            ui.button(
                "Create password" if setup_required else "Sign in",
                on_click=submit,
            ).props("color=primary").classes("w-full")
            ui.button("Back", on_click=lambda: ui.navigate.to("/")).props(
                "flat"
            ).classes("w-full")


def professor_program_options(department_code: str | None = None) -> dict[str, str]:
    result: dict[str, str] = {}
    for department in current_departments():
        if department_code and department.code != department_code:
            continue
        for program in department.programs:
            value = f"{department.code}::{program}"
            result[value] = f"{department.code} - {program}"
    return result


def parse_program_values(values: list[str] | None) -> list[tuple[str, str]]:
    assignments = []
    for value in values or []:
        department, separator, program = value.partition("::")
        if not separator:
            raise ValueError("Invalid program assignment.")
        assignments.append((department, program))
    return assignments


def render_departments() -> None:
    with ui.column().classes("w-full gap-4"):
        ui.label("Departments & programs").classes("text-xl font-semibold")
        ui.label("Manage the reference data shared by both admin areas.").classes("muted")
        code = ui.input("Department code").classes("w-40")
        name = ui.input("Department name").classes("w-full")

        def add_department() -> None:
            try:
                if not code.value.strip() or not name.value.strip():
                    raise ValueError("Department code and name are required.")
                database.add_department(Department(code.value.strip(), name.value.strip()))
                ui.notify("Department added", type="positive")
                ui.navigate.reload()
            except (ValueError, sqlite3.Error) as error:
                notify_error(error)

        ui.button("Add department", icon="add", on_click=add_department)
        department_list = ui.column().classes("w-full gap-3")

        def refresh_departments() -> None:
            department_list.clear()
            with department_list:
                departments = current_departments()
                if not departments:
                    ui.label("No departments have been added yet.").classes("muted")
                for department in departments:
                    with ui.card().classes("w-full data-card"):
                        with ui.row().classes("w-full items-center justify-between"):
                            ui.label(f"{department.code} - {department.name}").classes(
                                "font-semibold"
                            )
                            ui.button(
                                icon="delete",
                                on_click=lambda _, d=department: show_confirmation(
                                    f"Delete department {d.code} and its reference data?",
                                    lambda: delete_department(d.code),
                                ),
                            ).props("flat color=negative")
                        with ui.row().classes("w-full items-end"):
                            new_program = ui.input("New program").classes("flex-grow")

                            def add_program(
                                d: Department = department,
                                field: ui.input = new_program,
                            ) -> None:
                                try:
                                    if not field.value.strip():
                                        raise ValueError("Program name is required.")
                                    database.add_program(d.code, field.value.strip())
                                    ui.notify("Program added", type="positive")
                                    ui.navigate.reload()
                                except (ValueError, sqlite3.Error) as error:
                                    notify_error(error)

                            ui.button("Add program", on_click=add_program)
                        if department.programs:
                            for program in department.programs:
                                with ui.row().classes("w-full items-center justify-between"):
                                    ui.label(program)
                                    ui.button(
                                        "Rename",
                                        on_click=lambda _, d=department, p=program: edit_program(
                                            d.code, p
                                        ),
                                    ).props("flat dense")
                                    ui.button(
                                        "Remove",
                                        on_click=lambda _, d=department, p=program: show_confirmation(
                                            f"Delete program {p}?",
                                            lambda: delete_program(d.code, p),
                                        ),
                                    ).props("flat dense color=negative")
                        else:
                            ui.label("No programs yet.").classes("muted text-sm")

        def delete_department(department_code: str) -> None:
            try:
                database.delete_department(department_code)
                ui.notify("Department deleted", type="positive")
                ui.navigate.reload()
            except sqlite3.Error as error:
                notify_error(error)

        def delete_program(department_code: str, program: str) -> None:
            try:
                database.delete_program(department_code, program)
                ui.notify("Program deleted", type="positive")
                ui.navigate.reload()
            except (ValueError, sqlite3.Error) as error:
                notify_error(error)

        def edit_program(department_code: str, program: str) -> None:
            dialog = ui.dialog()
            with dialog, ui.card().classes("w-full max-w-md"):
                name_input = ui.input("Program name", value=program).classes("w-full")

                def save() -> None:
                    try:
                        if not name_input.value.strip():
                            raise ValueError("Program name is required.")
                        database.rename_program(
                            department_code, program, name_input.value.strip()
                        )
                        ui.notify("Program updated", type="positive")
                        ui.navigate.reload()
                    except (ValueError, sqlite3.Error) as error:
                        notify_error(error)

                with ui.row().classes("w-full justify-end"):
                    ui.button("Cancel", on_click=dialog.close).props("flat")
                    ui.button("Save", on_click=save)
            dialog.open()

        refresh_departments()


def render_professors() -> None:
    with ui.column().classes("w-full gap-4"):
        ui.label("Professors").classes("text-xl font-semibold")
        departments = current_departments()
        department_options = {
            item.code: f"{item.code} - {item.name}" for item in departments
        }
        department_select = ui.select(
            department_options, label="Department",
            value=next(iter(department_options), None),
        ).classes("w-full")
        program_select = ui.select({}, label="Assigned programs", multiple=True).classes("w-full")
        professor_name = ui.input("Professor name").classes("w-full")

        def refresh_program_options(_: object = None) -> None:
            code = department_select.value
            program_select.options = professor_program_options(code) if code else {}
            program_select.set_value([])
            program_select.update()

        department_select.on_value_change(refresh_program_options)
        refresh_program_options()

        def add_professor() -> None:
            try:
                if not professor_name.value.strip() or not department_select.value:
                    raise ValueError("Professor name and department are required.")
                assignments = parse_program_values(program_select.value)
                database.add_professor(
                    Professor(professor_name.value.strip(), department_select.value, assignments)
                )
                professor_name.set_value("")
                program_select.set_value([])
                refresh_professors()
                ui.notify("Professor added", type="positive")
            except (ValueError, sqlite3.Error) as error:
                notify_error(error)

        ui.button("Add professor", icon="person_add", on_click=add_professor)
        professor_list = ui.column().classes("w-full gap-2")

        def refresh_professors() -> None:
            professor_list.clear()
            with professor_list:
                professors = database.load_professors()
                if not professors:
                    ui.label("No professors have been added yet.").classes("muted")
                for professor in professors:
                    assigned = ", ".join(
                        f"{department} / {program}" for department, program in professor.programs
                    ) or "No programs assigned"
                    with ui.row().classes(
                        "w-full items-center justify-between rounded-lg bg-white p-3"
                    ):
                        with ui.column().classes("gap-0"):
                            ui.label(professor.name).classes("font-semibold")
                            ui.label(f"{professor.department} · {assigned}").classes(
                                "muted text-sm"
                            )
                        ui.button(
                            "Edit",
                            on_click=lambda _, p=professor: edit_professor(p),
                        ).props("flat dense")
                        ui.button(
                            icon="delete",
                            on_click=lambda _, p=professor: show_confirmation(
                                f"Delete professor {p.name}?",
                                lambda: delete_professor(p.id),
                            ),
                        ).props("flat color=negative")

        def delete_professor(professor_id: int | None) -> None:
            try:
                database.delete_professor(professor_id)
                ui.notify("Professor deleted", type="positive")
                refresh_professors()
            except (ValueError, sqlite3.Error) as error:
                notify_error(error)

        def edit_professor(professor: Professor) -> None:
            dialog = ui.dialog()
            edit_departments = current_departments()
            options = {
                item.code: f"{item.code} - {item.name}" for item in edit_departments
            }
            with dialog, ui.card().classes("w-full max-w-lg"):
                name_input = ui.input("Professor name", value=professor.name).classes("w-full")
                department_input = ui.select(
                    options, label="Department", value=professor.department
                ).classes("w-full")
                program_input = ui.select(
                    professor_program_options(professor.department),
                    label="Assigned programs",
                    value=[
                        f"{department}::{program}"
                        for department, program in professor.programs
                        if department == professor.department
                    ],
                    multiple=True,
                ).classes("w-full")

                def update_programs(_: object = None) -> None:
                    department_code = department_input.value
                    program_input.options = (
                        professor_program_options(department_code)
                        if department_code else {}
                    )
                    program_input.set_value([])
                    program_input.update()

                department_input.on_value_change(update_programs)

                def save() -> None:
                    try:
                        if not name_input.value.strip() or not department_input.value:
                            raise ValueError("Professor name and department are required.")
                        if professor.id is None:
                            raise ValueError("This professor record has no database ID.")
                        assignments = parse_program_values(program_input.value)
                        database.update_professor(
                            professor.id,
                            Professor(
                                name_input.value.strip(),
                                department_input.value,
                                assignments,
                            ),
                        )
                        ui.notify("Professor updated", type="positive")
                        dialog.close()
                        refresh_professors()
                    except (ValueError, sqlite3.Error) as error:
                        notify_error(error)

                with ui.row().classes("w-full justify-end"):
                    ui.button("Cancel", on_click=dialog.close).props("flat")
                    ui.button("Save", on_click=save)
            dialog.open()

        refresh_professors()


def render_rooms() -> None:
    with ui.column().classes("w-full gap-4"):
        ui.label("Rooms").classes("text-xl font-semibold")
        with ui.row().classes("w-full items-end"):
            building = ui.input("Building").classes("flex-grow")
            floor = ui.input("Floor").classes("flex-grow")
            room = ui.input("Room").classes("flex-grow")
        room_list = ui.column().classes("w-full gap-2")

        def refresh_rooms() -> None:
            room_list.clear()
            with room_list:
                room_rows = database.connection.execute(
                    "SELECT building, floor, room FROM rooms ORDER BY building, floor, room"
                ).fetchall()
                if not room_rows:
                    ui.label("No rooms have been added yet.").classes("muted")
                for row in room_rows:
                    location = (row["building"], row["floor"], row["room"])
                    with ui.row().classes(
                        "w-full items-center justify-between rounded-lg bg-white p-3"
                    ):
                        ui.label(" / ".join(location))
                        ui.button(
                            "Remove",
                            on_click=lambda _, item=location: show_confirmation(
                                f"Remove room {' / '.join(item)}?",
                                lambda: delete_room(*item),
                            ),
                        ).props("flat dense color=negative")

        def add_room() -> None:
            try:
                database.add_room(building.value, floor.value, room.value)
                building.set_value("")
                floor.set_value("")
                room.set_value("")
                refresh_rooms()
                ui.notify("Room added", type="positive")
            except (ValueError, sqlite3.Error) as error:
                notify_error(error)

        def delete_room(building_name: str, floor_name: str, room_name: str) -> None:
            try:
                database.delete_room(building_name, floor_name, room_name)
                ui.notify("Room removed", type="positive")
                refresh_rooms()
            except (ValueError, sqlite3.Error) as error:
                notify_error(error)

        ui.button("Add room", icon="add", on_click=add_room)
        refresh_rooms()


def render_curriculum() -> None:
    with ui.column().classes("w-full gap-4"):
        ui.label("Curriculum").classes("text-xl font-semibold")
        departments = current_departments()
        department_options = {
            department.code: f"{department.code} - {department.name}"
            for department in departments
        }
        department_select = ui.select(
            department_options, label="Department",
            value=next(iter(department_options), None),
        ).classes("w-full")
        program_select = ui.select({}, label="Program").classes("w-full")
        year_select = ui.select(list(YEARS), label="Year", value=YEARS[0]).classes("w-full")
        semester_select = ui.select(
            list(SEMESTERS), label="Semester", value=SEMESTERS[0]
        ).classes("w-full")
        with ui.row().classes("w-full items-end"):
            subject_code = ui.input("Subject code").classes("w-40")
            subject_name = ui.input("Subject name").classes("flex-grow")
            subject_list = ui.column().classes("w-full gap-2")

        def refresh_program_options(_: object = None) -> None:
            code = department_select.value
            programs = next(
                (department.programs for department in departments if department.code == code),
                [],
            )
            program_select.options = programs
            program_select.set_value(programs[0] if programs else None)
            program_select.update()
            refresh_subjects()

        def refresh_subjects(_: object = None) -> None:
            subject_list.clear()
            if not department_select.value or not program_select.value:
                return
            curriculum = database.load_curriculum(
                program_select.value, department_select.value
            )
            with subject_list:
                subjects = curriculum.get(year_select.value, {}).get(semester_select.value, [])
                if not subjects:
                    ui.label("No subjects in this year and semester.").classes("muted")
                for subject in subjects:
                    with ui.row().classes(
                        "w-full items-center justify-between rounded-lg bg-white p-3"
                    ):
                        ui.label(subject)
                        ui.button(
                            "Edit",
                            on_click=partial(edit_subject, subject),
                        ).props("flat dense")

        def edit_subject(old_subject: str) -> None:
            old_code, separator, old_name = old_subject.partition(" - ")
            if not separator:
                old_name = old_code
                old_code = ""
            dialog = ui.dialog()
            with dialog, ui.card().classes("w-full max-w-md"):
                code_input = ui.input("Subject code", value=old_code).classes("w-full")
                name_input = ui.input("Subject name", value=old_name).classes("w-full")

                def save() -> None:
                    try:
                        database.update_subject(
                            program_select.value,
                            department_select.value,
                            year_select.value,
                            semester_select.value,
                            old_subject,
                            code_input.value.strip(),
                            name_input.value.strip(),
                        )
                        ui.notify("Subject updated", type="positive")
                        dialog.close()
                        refresh_subjects()
                    except (ValueError, sqlite3.Error) as error:
                        notify_error(error)

                with ui.row().classes("w-full justify-end"):
                    ui.button("Cancel", on_click=dialog.close).props("flat")
                    ui.button("Save", on_click=save)
            dialog.open()

        def add_subject() -> None:
            try:
                if not department_select.value or not program_select.value:
                    raise ValueError("Select a department and program first.")
                if not subject_name.value.strip():
                    raise ValueError("Subject name is required.")
                database.add_subject(
                    program_select.value,
                    department_select.value,
                    year_select.value,
                    semester_select.value,
                    subject_code.value.strip(),
                    subject_name.value.strip(),
                )
                subject_code.set_value("")
                subject_name.set_value("")
                refresh_subjects()
                ui.notify("Subject added", type="positive")
            except (ValueError, sqlite3.Error) as error:
                notify_error(error)

        department_select.on_value_change(refresh_program_options)
        program_select.on_value_change(refresh_subjects)
        year_select.on_value_change(refresh_subjects)
        semester_select.on_value_change(refresh_subjects)
        ui.button("Add subject", icon="add", on_click=add_subject)
        with ui.row().classes("w-full items-center"):
            async def upload_curriculum(event: events.UploadEventArguments) -> None:
                await run_upload(event, ".xlsx", import_curriculum)

            ui.upload(
                on_upload=upload_curriculum,
                max_file_size=20 * 1024 * 1024,
                auto_upload=True,
            ).props('accept=".xlsx" label="Import curriculum (.xlsx)"').classes("max-w-sm")
            ui.button(
                "Export curriculum",
                icon="download",
                on_click=lambda: export_curriculum(),
            )
        refresh_program_options()

        def import_curriculum(path: Path) -> None:
            if not department_select.value or not program_select.value:
                raise ValueError("Select a department and program before importing.")
            imported = read_xlsx(path)
            count = database.replace_curriculum(
                program_select.value, department_select.value, imported
            )
            refresh_subjects()
            ui.notify(f"Imported {count} subjects", type="positive")

        def export_curriculum() -> None:
            if not department_select.value or not program_select.value:
                notify_error(ValueError("Select a department and program first."))
                return
            data = database.load_curriculum(program_select.value, department_select.value)
            with tempfile.NamedTemporaryFile(
                suffix=".xlsx", dir=MODERN_UI_ROOT, delete=False
            ) as output:
                path = Path(output.name)
            try:
                write_xlsx(path, data)
                ui.download(path.read_bytes(), f"{program_select.value}-curriculum.xlsx")
                ui.notify("Curriculum download started", type="positive")
            except (OSError, ValueError) as error:
                notify_error(error)
            finally:
                path.unlink(missing_ok=True)


def admin1_dashboard() -> None:
    app_header("Scheduling workspace", "admin1")
    with ui.column().classes("app-shell w-full p-5"):
        ui.label("Admin 1").classes("text-3xl font-bold")
        ui.label("Manage the reference data used to build schedules.").classes("muted")
        with ui.tabs().classes("w-full") as tabs:
            departments_tab = ui.tab("Departments")
            professors_tab = ui.tab("Professors")
            rooms_tab = ui.tab("Rooms")
            curriculum_tab = ui.tab("Curriculum")
        with ui.tab_panels(tabs, value=departments_tab).classes("w-full bg-transparent"):
            with ui.tab_panel(departments_tab):
                render_departments()
            with ui.tab_panel(professors_tab):
                render_professors()
            with ui.tab_panel(rooms_tab):
                render_rooms()
            with ui.tab_panel(curriculum_tab):
                render_curriculum()


def time_to_minutes(value: str) -> int:
    return parse_time(value)


async def schedule_upload(event: events.UploadEventArguments) -> None:
    def process(path: Path) -> None:
        rows = read_schedule_xlsx(path)

        def name_key(value: str) -> str:
            return re.sub(r"[^a-z0-9]", "", value.lower())

        programs = {
            name_key(program): (department.code, program)
            for department in current_departments()
            for program in department.programs
        }
        professors = {
            name_key(professor.name): professor.name
            for professor in database.load_professors()
        }
        reference_data_exists = bool(programs or professors)
        pending: list[Schedule] = []
        skipped_invalid = 0
        skipped_conflicts = 0
        for row in rows:
            program_text = " ".join(row.get("program", "").split())
            professor_text = " ".join(row.get("professor", "").split())
            subject = " ".join(row.get("subject", "").split())
            try:
                if not program_text or not professor_text or not subject:
                    raise ValueError("Program, professor, and subject are required.")
                start, end = parse_time_range(row.get("time", ""))
                schedule = Schedule(
                    department="",
                    program=program_text,
                    subject=subject,
                    subject_type=canonical_type(row.get("subject_type", "")),
                    professor=professor_text,
                    day=canonical_day(row.get("day", "")),
                    start_minutes=start,
                    end_minutes=end,
                    year=row.get("year", ""),
                    room=row.get("room", ""),
                )
            except ValueError:
                skipped_invalid += 1
                continue
            matched_program = programs.get(name_key(program_text))
            matched_professor = professors.get(name_key(professor_text))
            if matched_program and matched_professor:
                schedule.department, schedule.program = matched_program
                schedule.professor = matched_professor
            elif reference_data_exists:
                skipped_invalid += 1
                continue
            conflicts = database.conflicting_schedules(schedule) + [
                earlier for earlier in pending
                if database.schedules_conflict(earlier, schedule)
            ]
            if conflicts:
                skipped_conflicts += 1
                continue
            pending.append(schedule)
        database.add_schedules(pending)
        ui.notify(
            f"Imported {len(pending)} schedules; skipped {skipped_conflicts} conflicts "
            f"and {skipped_invalid} invalid or unmatched rows.",
            type="positive",
            close_button=True,
        )
        ui.navigate.reload()

    await run_upload(event, ".xlsx", process)


def render_admin2_schedule() -> None:
    app_header("Scheduling workspace", "admin2")
    with ui.column().classes("app-shell w-full p-5"):
        ui.label("Admin 2").classes("text-3xl font-bold")
        ui.label("Create, review, import, and export timetable entries.").classes("muted")

        departments = current_departments()
        department_options = {
            department.code: f"{department.code} - {department.name}"
            for department in departments
        }
        with ui.card().classes("w-full data-card p-4"):
            ui.label("New schedule").classes("text-lg font-semibold")
            department_select = ui.select(
                department_options, label="Department",
                value=next(iter(department_options), None),
            ).classes("w-full")
            program_select = ui.select({}, label="Program").classes("w-full")
            professor_select = ui.select({}, label="Professor").classes("w-full")
            with ui.row().classes("w-full"):
                year_select = ui.select(
                    ["", *YEARS], label="Year", value=""
                ).classes("flex-grow")
                semester_select = ui.select(
                    ["", *SEMESTERS], label="Semester", value=""
                ).classes("flex-grow")
            subject = ui.input("Subject").classes("w-full")
            subject_type = ui.select(
                list(SUBJECT_TYPES), label="Subject type", value=SUBJECT_TYPES[0]
            ).classes("w-full")
            day_select = ui.select(list(DAYS), label="Day", value=DAYS[0]).classes("w-full")
            with ui.row().classes("w-full"):
                start_time = ui.input("Start time", value="08:00").classes("flex-grow")
                end_time = ui.input("End time", value="09:00").classes("flex-grow")
            room_options = {"": "No room"}
            room_options.update({item: item for item in database.load_room_details()})
            room_select = ui.select(
                room_options, label="Room", value=""
            ).classes("w-full")

            def update_programs(_: object = None) -> None:
                code = department_select.value
                selected_department = next(
                    (item for item in current_departments() if item.code == code), None
                )
                options = selected_department.programs if selected_department else []
                program_select.options = options
                program_select.set_value(options[0] if options else None)
                program_select.update()
                update_professors()

            def update_professors(_: object = None) -> None:
                program = program_select.value
                code = department_select.value
                options = {
                    item.name: item.name
                    for item in database.load_professors()
                    if (code, program) in item.programs
                } if program else {}
                professor_select.options = options
                professor_select.set_value(next(iter(options.values()), None))
                professor_select.update()

            department_select.on_value_change(update_programs)
            program_select.on_value_change(update_professors)
            update_programs()

            def candidate() -> Schedule:
                if not all((
                    department_select.value,
                    program_select.value,
                    professor_select.value,
                    subject.value.strip(),
                )):
                    raise ValueError(
                        "Select a department, program, and professor, and enter a subject."
                    )
                start = time_to_minutes(start_time.value)
                end = time_to_minutes(end_time.value)
                if start >= end:
                    raise ValueError("End time must be later than start time.")
                room_value = room_select.value or ""
                parts = room_value.split(" / ", 2) if room_value else ["", "", ""]
                return Schedule(
                    department=department_select.value,
                    program=program_select.value,
                    subject=subject.value.strip(),
                    subject_type=subject_type.value,
                    professor=professor_select.value,
                    day=day_select.value,
                    start_minutes=start,
                    end_minutes=end,
                    year=year_select.value or "",
                    semester=semester_select.value or "",
                    room=parts[2],
                    room_building=parts[0],
                    room_floor=parts[1],
                )

            def save_schedule(schedule: Schedule) -> None:
                try:
                    database.add_schedule(schedule)
                    subject.set_value("")
                    refresh_schedule_list()
                    ui.notify("Schedule added", type="positive")
                except (ValueError, sqlite3.Error) as error:
                    notify_error(error)

            def add_schedule() -> None:
                try:
                    schedule = candidate()
                    conflicts = database.conflicting_schedules(schedule)
                    if not conflicts:
                        save_schedule(schedule)
                        return
                    details = "\n".join(
                        f"{item.professor} · {item.day} {item.time_display} · "
                        f"{item.program} / {item.subject}"
                        for item in conflicts[:5]
                    )
                    dialog = ui.dialog()
                    with dialog, ui.card().classes("w-full max-w-xl"):
                        ui.label("Schedule overlap").classes("text-lg font-semibold")
                        ui.label(details).classes("whitespace-pre-line")
                        ui.label("Add this entry anyway?").classes("text-amber-700")
                        with ui.row().classes("w-full justify-end"):
                            ui.button("Cancel", on_click=dialog.close).props("flat")
                            ui.button(
                                "Add anyway",
                                on_click=lambda: (dialog.close(), save_schedule(schedule)),
                            ).props("color=warning")
                    dialog.open()
                except (ValueError, sqlite3.Error) as error:
                    notify_error(error)

            ui.button("Add to schedule", icon="event_available", on_click=add_schedule)

        with ui.row().classes("w-full items-center justify-between"):
            ui.label("Schedules").classes("text-xl font-semibold")
            with ui.row().classes("items-center"):
                ui.upload(
                    on_upload=schedule_upload,
                    max_file_size=20 * 1024 * 1024,
                    auto_upload=True,
                ).props(
                    'accept=".xlsx" label="Import XLSX"'
                ).classes("max-w-xs")
                ui.button("Export CSV", icon="download", on_click=export_schedule_csv)
                ui.button(
                    "Export professor PDF",
                    icon="picture_as_pdf",
                    on_click=export_selected_professor_pdf,
                )
        with ui.row().classes("w-full"):
            day_filter = ui.select(["All", *DAYS], value="All", label="Day").classes("flex-grow")
            time_filter = ui.select(
                ["All", "AM", "PM"], value="All", label="Time of day"
            ).classes("flex-grow")
            program_filter = ui.select(["All"], value="All", label="Program").classes("flex-grow")
            type_filter = ui.select(
                ["All", *SUBJECT_TYPES], value="All", label="Subject type"
            ).classes("flex-grow")
        schedule_container = ui.column().classes("w-full gap-2")

        def edit_schedule(schedule: Schedule) -> None:
            dialog = ui.dialog()
            with dialog, ui.card().classes("w-full max-w-2xl"):
                ui.label("Edit schedule").classes("text-lg font-semibold")
                department_input = ui.input(
                    "Department", value=schedule.department
                ).classes("w-full")
                program_input = ui.input("Program", value=schedule.program).classes("w-full")
                professor_input = ui.input(
                    "Professor", value=schedule.professor
                ).classes("w-full")
                subject_input = ui.input("Subject", value=schedule.subject).classes("w-full")
                type_input = ui.select(
                    list(SUBJECT_TYPES),
                    label="Subject type",
                    value=schedule.subject_type,
                ).classes("w-full")
                day_input = ui.select(
                    list(DAYS), label="Day", value=schedule.day
                ).classes("w-full")
                with ui.row().classes("w-full"):
                    year_input = ui.input("Year", value=schedule.year).classes("flex-grow")
                    semester_input = ui.input(
                        "Semester", value=schedule.semester
                    ).classes("flex-grow")
                with ui.row().classes("w-full"):
                    start_input = ui.input(
                        "Start time", value=format_minutes(schedule.start_minutes)
                    ).classes("flex-grow")
                    end_input = ui.input(
                        "End time", value=format_minutes(schedule.end_minutes)
                    ).classes("flex-grow")
                with ui.row().classes("w-full"):
                    building_input = ui.input(
                        "Building", value=schedule.room_building
                    ).classes("flex-grow")
                    floor_input = ui.input(
                        "Floor", value=schedule.room_floor
                    ).classes("flex-grow")
                    room_input = ui.input("Room", value=schedule.room).classes("flex-grow")

                def persist(updated: Schedule) -> None:
                    try:
                        database.update_schedule(updated)
                        ui.notify("Schedule updated", type="positive")
                        dialog.close()
                        refresh_schedule_list()
                    except (ValueError, sqlite3.Error) as error:
                        notify_error(error)

                def save() -> None:
                    try:
                        start = time_to_minutes(start_input.value)
                        end = time_to_minutes(end_input.value)
                        if start >= end:
                            raise ValueError("End time must be later than start time.")
                        updated = Schedule(
                            department=department_input.value.strip(),
                            program=program_input.value.strip(),
                            subject=subject_input.value.strip(),
                            subject_type=type_input.value,
                            professor=professor_input.value.strip(),
                            day=day_input.value,
                            start_minutes=start,
                            end_minutes=end,
                            year=year_input.value.strip(),
                            semester=semester_input.value.strip(),
                            room=room_input.value.strip(),
                            id=schedule.id,
                            room_building=building_input.value.strip(),
                            room_floor=floor_input.value.strip(),
                        )
                        conflicts = database.conflicting_schedules(
                            updated, exclude_id=schedule.id
                        )
                        if conflicts:
                            descriptions = "\n".join(
                                f"{item.professor} · {item.day} {item.time_display} · "
                                f"{item.program} / {item.subject}"
                                for item in conflicts[:5]
                            )
                            show_confirmation(
                                "This edit overlaps existing schedules:\n\n" + descriptions
                                + "\n\nSave it anyway?",
                                lambda: persist(updated),
                            )
                        else:
                            persist(updated)
                    except (ValueError, sqlite3.Error) as error:
                        notify_error(error)

                with ui.row().classes("w-full justify-end"):
                    ui.button("Cancel", on_click=dialog.close).props("flat")
                    ui.button("Save changes", on_click=save)
            dialog.open()

        def refresh_schedule_list() -> None:
            schedules = database.load_schedules()
            program_options = ["All"] + sorted({item.program for item in schedules})
            program_filter.options = program_options
            if program_filter.value not in program_options:
                program_filter.set_value("All")
            program_filter.update()
            filtered = [
                item for item in schedules
                if day_filter.value in ("All", item.day)
                and (time_filter.value == "All"
                     or (time_filter.value == "AM" and item.start_minutes < 720)
                     or (time_filter.value == "PM" and item.start_minutes >= 720))
                and program_filter.value in ("All", item.program)
                and type_filter.value in ("All", item.subject_type)
            ]
            schedule_container.clear()
            with schedule_container:
                if not filtered:
                    ui.label("No schedules match these filters.").classes("muted")
                for item in filtered:
                    with ui.card().classes("w-full data-card p-3"):
                        with ui.row().classes("w-full items-center justify-between"):
                            with ui.column().classes("gap-0"):
                                ui.label(f"{item.day} · {item.time_display}").classes(
                                    "font-semibold"
                                )
                                ui.label(
                                    f"{item.program} · {item.year or 'Year not set'} · "
                                    f"{item.subject} ({item.subject_type})"
                                )
                                location = " / ".join(
                                    part for part in (
                                        item.room_building, item.room_floor, item.room
                                    ) if part
                                )
                                ui.label(
                                    f"{item.professor}" + (f" · {location}" if location else "")
                                ).classes("muted text-sm")
                            with ui.row():
                                ui.button(
                                    "Edit",
                                    on_click=lambda _, schedule=item: edit_schedule(schedule),
                                ).props("flat dense")
                                ui.button(
                                    icon="delete",
                                    on_click=lambda _, schedule=item: show_confirmation(
                                        f"Delete {schedule.subject} on {schedule.day} "
                                        f"at {schedule.time_display}?",
                                        lambda: delete_schedule(schedule.id),
                                    ),
                                ).props("flat color=negative")

        def delete_schedule(schedule_id: int | None) -> None:
            if schedule_id is None:
                return
            try:
                database.delete_schedule(schedule_id)
                ui.notify("Schedule deleted", type="positive")
                refresh_schedule_list()
            except sqlite3.Error as error:
                notify_error(error)

        for filter_control in (day_filter, time_filter, program_filter, type_filter):
            filter_control.on_value_change(lambda _: refresh_schedule_list())
        refresh_schedule_list()


def export_schedule_csv() -> None:
    output = io.StringIO(newline="")
    writer = csv.writer(output)
    writer.writerow([
        "Department", "Program", "Year", "Semester", "Subject", "Type",
        "Professor", "Room", "Day", "Time",
    ])
    for item in database.load_schedules():
        writer.writerow([
            item.department, item.program, item.year, item.semester, item.subject,
            item.subject_type, item.professor, item.room, item.day, item.time_display,
        ])
    ui.download(
        output.getvalue().encode("utf-8-sig"),
        "school-schedules.csv",
        media_type="text/csv",
    )
    ui.notify("CSV download started", type="positive")


def export_selected_professor_pdf() -> None:
    professors = sorted({item.professor for item in database.load_schedules()})
    if not professors:
        ui.notify("There are no schedules to export yet.", type="warning")
        return
    dialog = ui.dialog()
    with dialog, ui.card().classes("w-full max-w-md"):
        ui.label("Export professor schedule").classes("text-lg font-semibold")
        professor = ui.select(professors, label="Professor").classes("w-full")

        def export() -> None:
            if not professor.value:
                ui.notify("Select a professor.", type="warning")
                return
            schedules = [
                item for item in database.load_schedules()
                if item.professor == professor.value
            ]
            with tempfile.NamedTemporaryFile(
                suffix=".pdf", dir=MODERN_UI_ROOT, delete=False
            ) as output:
                path = Path(output.name)
            try:
                export_professor_pdf(path, schedules, professor.value)
                ui.download(path.read_bytes(), professor_pdf_filename(professor.value))
                ui.notify("PDF download started", type="positive")
            except (OSError, ValueError, sqlite3.Error, FPDFException) as error:
                notify_error(error)
            finally:
                path.unlink(missing_ok=True)
            dialog.close()

        with ui.row().classes("w-full justify-end"):
            ui.button("Cancel", on_click=dialog.close).props("flat")
            ui.button("Export PDF", on_click=export)
    dialog.open()


def home_page() -> None:
    with ui.column().classes("w-full min-h-screen items-center justify-center p-6"):
        with ui.card().classes("w-full max-w-3xl data-card p-8"):
            ui.label("School Scheduling").classes("text-sm font-semibold text-blue-700")
            ui.label("Modern workspace").classes("text-3xl font-bold")
            ui.label(
                "Choose an admin area. Both areas use the same local scheduling database."
            ).classes("muted")
            with ui.row().classes("w-full flex-wrap"):
                for application, description, icon in (
                    ("admin1", "Departments, programs, professors, rooms, and curriculum.", "school"),
                    ("admin2", "Create, review, import, and export schedules.", "calendar_month"),
                ):
                    with ui.card().classes("min-w-64 flex-grow data-card"):
                        ui.icon(icon, size="2rem").classes("text-blue-700")
                        ui.label(application.title()).classes("text-xl font-semibold")
                        ui.label(description).classes("muted")
                        if app.storage.user.get(f"{application}_authenticated"):
                            ui.button(
                                "Open workspace",
                                on_click=lambda _, path=application: ui.navigate.to(f"/{path}"),
                            ).props("color=primary")
                        else:
                            ui.button(
                                "Sign in",
                                on_click=lambda _, path=application: ui.navigate.to(f"/{path}"),
                            ).props("color=primary")


@ui.page("/")
def home_route() -> None:
    setup_page()
    home_page()


@ui.page("/admin1")
def admin1_route() -> None:
    setup_page()
    if not app.storage.user.get("admin1_authenticated"):
        login_page("admin1")
        return
    admin1_dashboard()


@ui.page("/admin2")
def admin2_route() -> None:
    setup_page()
    if not app.storage.user.get("admin2_authenticated"):
        login_page("admin2")
        return
    render_admin2_schedule()


def main() -> None:
    ui.run(
        title="School Scheduling - Modern UI",
        host="127.0.0.1",
        port=8080,
        reload=False,
        storage_secret=os.environ.get(
            "SCHOOL_MODERN_UI_STORAGE_SECRET", secrets.token_urlsafe(32)
        ),
    )


if __name__ in {"__main__", "__mp_main__"}:
    main()

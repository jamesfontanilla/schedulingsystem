"""FastAPI web application wrapping the SQLite scheduling backend."""

from __future__ import annotations

import sys
import tempfile
from pathlib import Path

from fastapi import FastAPI, HTTPException
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel

_WEBAPP_DIR = Path(__file__).resolve().parent
_PROJECT_ROOT = _WEBAPP_DIR.parent
sys.path.insert(0, str(_PROJECT_ROOT))
sys.path.insert(0, str(_PROJECT_ROOT / "admin1"))
sys.path.insert(0, str(_PROJECT_ROOT / "admin2"))

from scheduling_system.database import Database  # noqa: E402
from scheduling_system.models import Schedule  # noqa: E402
from admin2_app.professor_pdf import export_professor_pdf, professor_pdf_filename  # noqa: E402

DB_PATH = _PROJECT_ROOT / "scheduling.db"

app = FastAPI(title="Scheduling System Web App")


def get_db() -> Database:
    db = Database(DB_PATH)
    db.connection.execute("PRAGMA journal_mode=WAL;")
    return db


class LoginRequest(BaseModel):
    username: str
    password: str


class RecoverRequest(BaseModel):
    username: str
    recovery_answer: str
    new_password: str


class ScheduleCreate(BaseModel):
    department: str
    program: str
    subject: str
    subject_type: str
    professor: str
    day: str
    start_minutes: int
    end_minutes: int
    year: str = ""
    semester: str = ""
    section: str = ""
    room: str = ""
    room_building: str = ""
    room_floor: str = ""
    lab_room: str = ""
    lab_room_floor: str = ""
    force: bool = False


class UserCreate(BaseModel):
    username: str
    password: str
    role: str = "program_chair"
    assigned_departments: str = ""
    signatory_name: str = ""
    signatory_title: str = ""
    recovery_question: str = ""
    recovery_answer: str = ""


class DepartmentCreate(BaseModel):
    code: str
    name: str


class ProgramCreate(BaseModel):
    department_code: str
    name: str


class ProfessorCreate(BaseModel):
    department_code: str
    name: str


class RoomCreate(BaseModel):
    building: str
    floor: str
    room: str
    allowed_department: str = ""


class SectionCreate(BaseModel):
    program_name: str
    name: str


class SubjectCreate(BaseModel):
    program_name: str
    year: str = "1st Year"
    semester: str = "1st Sem"
    subject_code: str = ""
    subject: str


@app.post("/api/login")
def login(payload: LoginRequest) -> dict[str, object]:
    db = get_db()
    try:
        user = db.verify_user(payload.username, payload.password)
        if user is None:
            raise HTTPException(status_code=401, detail="Invalid username or password")
        return {"user": user}
    finally:
        db.close()


@app.post("/api/recover")
def recover(payload: RecoverRequest) -> dict[str, bool]:
    db = get_db()
    try:
        ok = db.reset_password_with_recovery(
            payload.username, payload.recovery_answer, payload.new_password
        )
        if not ok:
            raise HTTPException(status_code=400, detail="Invalid username or recovery answer")
        return {"ok": True}
    finally:
        db.close()


@app.get("/api/departments")
def list_departments(assigned: str = "") -> list[dict[str, object]]:
    db = get_db()
    try:
        depts = db.load_departments()
        profs = db.load_professors()
        allowed = {d.strip().upper() for d in assigned.split(",") if d.strip()}
        return [
            {
                "code": d.code,
                "name": d.name,
                "programs": d.programs,
                "professors": [p.name for p in profs if p.department == d.code],
            }
            for d in depts
            if not allowed or d.code.strip().upper() in allowed
        ]
    finally:
        db.close()


@app.post("/api/departments")
def create_department(payload: DepartmentCreate) -> dict[str, bool]:
    db = get_db()
    try:
        with db.connection:
            db.connection.execute(
                "INSERT INTO departments (code, name) VALUES (?, ?)",
                (payload.code.strip().upper(), payload.name.strip()),
            )
        return {"ok": True}
    finally:
        db.close()


@app.post("/api/programs")
def create_program(payload: ProgramCreate) -> dict[str, bool]:
    db = get_db()
    try:
        row = db.connection.execute(
            "SELECT id FROM departments WHERE upper(code) = upper(?)",
            (payload.department_code.strip(),),
        ).fetchone()
        if not row:
            raise HTTPException(status_code=404, detail="Department not found")
        with db.connection:
            db.connection.execute(
                "INSERT INTO programs (department_id, name) VALUES (?, ?)",
                (row["id"], payload.name.strip()),
            )
        return {"ok": True}
    finally:
        db.close()


@app.post("/api/professors")
def create_professor(payload: ProfessorCreate) -> dict[str, bool]:
    db = get_db()
    try:
        row = db.connection.execute(
            "SELECT id FROM departments WHERE upper(code) = upper(?)",
            (payload.department_code.strip(),),
        ).fetchone()
        if not row:
            raise HTTPException(status_code=404, detail="Department not found")
        with db.connection:
            db.connection.execute(
                "INSERT INTO professors (name, department_id) VALUES (?, ?)",
                (payload.name.strip(), row["id"]),
            )
        return {"ok": True}
    finally:
        db.close()


@app.post("/api/rooms")
def create_room(payload: RoomCreate) -> dict[str, bool]:
    db = get_db()
    try:
        with db.connection:
            db.connection.execute(
                "INSERT INTO rooms (building, floor, room, allowed_department) VALUES (?, ?, ?, ?)",
                (payload.building.strip().upper(), payload.floor.strip(),
                 payload.room.strip(), payload.allowed_department.strip().upper()),
            )
        return {"ok": True}
    finally:
        db.close()


@app.get("/api/users")
def list_users() -> list[dict[str, object]]:
    db = get_db()
    try:
        return db.list_users()
    finally:
        db.close()


@app.post("/api/users")
def create_user(payload: UserCreate) -> dict[str, bool]:
    db = get_db()
    try:
        db.create_user(
            username=payload.username,
            password=payload.password,
            role=payload.role,
            assigned_departments=payload.assigned_departments,
            signatory_name=payload.signatory_name,
            signatory_title=payload.signatory_title,
            recovery_question=payload.recovery_question,
            recovery_answer=payload.recovery_answer,
        )
        return {"ok": True}
    except Exception as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@app.get("/api/sections")
def list_sections(program: str = "") -> list[str]:
    db = get_db()
    try:
        db.connection.execute(
            "CREATE TABLE IF NOT EXISTS sections (id INTEGER PRIMARY KEY AUTOINCREMENT, program_id INTEGER NOT NULL, name TEXT NOT NULL)"
        )
        rows = db.connection.execute(
            """
            SELECT s.name FROM sections s
            JOIN programs p ON p.id = s.program_id
            WHERE (? = '' OR p.name = ?)
            ORDER BY s.name
            """,
            (program, program),
        ).fetchall()
        return [str(r[0]) for r in rows]
    finally:
        db.close()


@app.post("/api/sections")
def create_section(payload: SectionCreate) -> dict[str, bool]:
    db = get_db()
    try:
        db.connection.execute(
            "CREATE TABLE IF NOT EXISTS sections (id INTEGER PRIMARY KEY AUTOINCREMENT, program_id INTEGER NOT NULL, name TEXT NOT NULL)"
        )
        row = db.connection.execute(
            "SELECT id FROM programs WHERE name = ?", (payload.program_name.strip(),)
        ).fetchone()
        if not row:
            raise HTTPException(status_code=404, detail="Program not found")
        with db.connection:
            db.connection.execute(
                "INSERT INTO sections (program_id, name) VALUES (?, ?)",
                (row[0], payload.name.strip()),
            )
        return {"ok": True}
    finally:
        db.close()


@app.get("/api/subjects")
def list_subjects(program: str = "") -> list[str]:
    db = get_db()
    try:
        rows = db.connection.execute(
            """
            SELECT DISTINCT CASE WHEN trim(c.subject_code) != '' THEN c.subject_code || ' - ' || c.subject ELSE c.subject END
            FROM curricula c
            JOIN programs p ON p.id = c.program_id
            WHERE (? = '' OR p.name = ?)
            ORDER BY 1
            """,
            (program, program),
        ).fetchall()
        return [str(r[0]) for r in rows]
    finally:
        db.close()


@app.post("/api/subjects")
def create_subject(payload: SubjectCreate) -> dict[str, bool]:
    db = get_db()
    try:
        row = db.connection.execute(
            "SELECT id FROM programs WHERE name = ?", (payload.program_name.strip(),)
        ).fetchone()
        if not row:
            raise HTTPException(status_code=404, detail="Program not found")
        with db.connection:
            db.connection.execute(
                "INSERT INTO curricula (program_id, year, semester, subject_code, subject) VALUES (?, ?, ?, ?, ?)",
                (row[0], payload.year.strip(), payload.semester.strip(),
                 payload.subject_code.strip(), payload.subject.strip()),
            )
        return {"ok": True}
    finally:
        db.close()


@app.get("/api/rooms")
def list_rooms(department: str = "") -> list[dict[str, str]]:
    db = get_db()
    try:
        return db.load_room_records(department=department)
    finally:
        db.close()


@app.get("/api/schedules")
def list_schedules(department: str = "") -> list[dict[str, object]]:
    db = get_db()
    try:
        rows = db.load_schedules(as_dict=True)
        if department:
            rows = [r for r in rows if str(r["department"]).upper() == department.upper()]
        return rows
    finally:
        db.close()


def _check_duplicate_section_subject(db: Database, candidate: Schedule) -> None:
    if not candidate.section.strip():
        return
    for existing in db.load_schedules():
        if (
            existing.department.strip().lower() == candidate.department.strip().lower()
            and existing.program.strip().lower() == candidate.program.strip().lower()
            and existing.section.strip().lower() == candidate.section.strip().lower()
            and existing.subject.strip().lower() == candidate.subject.strip().lower()
            and existing.subject_type.strip().lower() == candidate.subject_type.strip().lower()
        ):
            raise HTTPException(
                status_code=409,
                detail=(
                    f"Section {candidate.section} is already scheduled for "
                    f"{candidate.subject} ({candidate.subject_type}) with "
                    f"{existing.professor} ({existing.day} {existing.time_display})"
                ),
            )


@app.post("/api/schedules")
def create_schedule(payload: ScheduleCreate) -> dict[str, object]:
    db = get_db()
    try:
        if payload.subject_type == "Laboratory":
            lec_start = payload.start_minutes
            lec_end = lec_start + 180
            lab_start = lec_end + 30
            lab_end = lab_start + 180
            lec = Schedule(
                department=payload.department,
                program=payload.program,
                subject=payload.subject,
                subject_type="Lecture",
                professor=payload.professor,
                day=payload.day,
                start_minutes=lec_start,
                end_minutes=lec_end,
                year=payload.year,
                semester=payload.semester,
                section=payload.section,
                room=payload.room,
                room_building="IL",
                room_floor=payload.room_floor,
            )
            lab = Schedule(
                department=payload.department,
                program=payload.program,
                subject=payload.subject,
                subject_type="Laboratory",
                professor=payload.professor,
                day=payload.day,
                start_minutes=lab_start,
                end_minutes=lab_end,
                year=payload.year,
                semester=payload.semester,
                section=payload.section,
                room=payload.lab_room or payload.room,
                room_building="IK",
                room_floor=payload.lab_room_floor or payload.room_floor,
            )
            for candidate in (lec, lab):
                _check_duplicate_section_subject(db, candidate)
                conflicts = db.conflicting_schedules(candidate)
                if conflicts:
                    raise HTTPException(
                        status_code=409,
                        detail=f"Schedule conflict ({candidate.subject_type}) with {conflicts[0].professor} ({conflicts[0].day} {conflicts[0].time_display})",
                    )
            try:
                db.add_schedules([lec, lab])
            except ValueError as exc:
                raise HTTPException(status_code=400, detail=str(exc)) from exc
            return {"id": lec.id, "lab_id": lab.id}

        candidate = Schedule(
            department=payload.department,
            program=payload.program,
            subject=payload.subject,
            subject_type=payload.subject_type,
            professor=payload.professor,
            day=payload.day,
            start_minutes=payload.start_minutes,
            end_minutes=payload.end_minutes,
            year=payload.year,
            semester=payload.semester,
            section=payload.section,
            room=payload.room,
            room_building=payload.room_building,
            room_floor=payload.room_floor,
        )
        _check_duplicate_section_subject(db, candidate)
        conflicts = db.conflicting_schedules(candidate)
        if conflicts:
            raise HTTPException(
                status_code=409,
                detail=f"Schedule conflict with {conflicts[0].professor} ({conflicts[0].day} {conflicts[0].time_display})",
            )
        duration_hours = (candidate.end_minutes - candidate.start_minutes) / 60.0
        if duration_hours > 3.0 and not payload.force:
            raise HTTPException(
                status_code=422,
                detail=f"Session is {duration_hours:.1f} hrs (exceeds 3.0 hrs). Pass force=true to confirm.",
            )
        try:
            db.add_schedule(candidate)
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc
        return {"id": candidate.id}
    finally:
        db.close()


@app.delete("/api/schedules/{schedule_id}")
def delete_schedule(schedule_id: int) -> dict[str, bool]:
    db = get_db()
    try:
        db.delete_schedule(schedule_id)
        return {"ok": True}
    finally:
        db.close()


@app.get("/api/export/pdf")
def export_pdf(
    professor: str,
    department: str = "",
    semester: str = "",
    school_year: str = "",
    college: str = "",
    signatory_name: str = "",
    signatory_title: str = "",
) -> FileResponse:
    db = get_db()
    try:
        schedules = [s for s in db.load_schedules() if s.professor == professor]
        if not schedules:
            raise HTTPException(status_code=404, detail="No schedules found for professor")
        tmp = Path(tempfile.mkdtemp()) / professor_pdf_filename(professor)
        sched_depts = {s.department.strip().upper() for s in schedules if s.department.strip()}
        sigs: list[tuple[str, str]] = []
        for u in db.list_users():
            if u.get("role") == "program_chair" and u.get("signatory_name"):
                u_depts = {str(d).strip().upper() for d in (u.get("assigned_departments") or [])}
                if u_depts & sched_depts:
                    sigs.append((str(u["signatory_name"]), str(u.get("signatory_title", ""))))
        if not sigs and signatory_name:
            sigs = [(signatory_name, signatory_title)]
        export_professor_pdf(
            tmp,
            schedules,
            professor,
            department=", ".join(sorted(sched_depts)) or department,
            school_year=school_year,
            semester=semester,
            college=college,
            signatories=sigs or None,
        )
        return FileResponse(tmp, media_type="application/pdf", filename=tmp.name)
    finally:
        db.close()


app.mount("/", StaticFiles(directory=str(_WEBAPP_DIR / "static"), html=True), name="static")

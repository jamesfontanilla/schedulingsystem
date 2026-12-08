"""SQLite persistence for the scheduling system."""

from __future__ import annotations

import os
import shutil
import sqlite3
import sys
import tempfile
from contextlib import suppress
from pathlib import Path
from typing import Literal, overload

from scheduling_system.models import Department, Professor, Schedule


class Database:
    def __init__(self, path: Path | None = None) -> None:
        if path is not None:
            self.path = path
        elif getattr(sys, "frozen", False):
            # Keep editable data outside the PyInstaller bundle. In one-file
            # mode, files beside __file__ live in a temporary extraction dir.
            data_root = Path(os.environ.get("LOCALAPPDATA", Path.home())) / "Admin1"
            data_root.mkdir(parents=True, exist_ok=True)
            self.path = data_root / "scheduling.db"
            bundled_database = Path(__file__).with_name("scheduling.db")
            if not self.path.exists() and bundled_database.exists():
                shutil.copy2(bundled_database, self.path)
        else:
            self.path = Path(__file__).with_name("scheduling.db")
        self.connection = sqlite3.connect(self.path, timeout=15.0)
        self.connection.row_factory = sqlite3.Row
        self.connection.execute("PRAGMA busy_timeout = 15000")
        if self.path != Path(":memory:"):
            self.connection.execute("PRAGMA journal_mode = WAL")
        self.connection.execute("PRAGMA foreign_keys = ON")
        self._create_schema()

    def _create_schema(self) -> None:
        self.connection.executescript(
            """
            PRAGMA foreign_keys = ON;
            CREATE TABLE IF NOT EXISTS departments (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                code TEXT NOT NULL UNIQUE,
                name TEXT NOT NULL
            );
            CREATE TABLE IF NOT EXISTS programs (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                department_id INTEGER NOT NULL REFERENCES departments(id) ON DELETE CASCADE,
                name TEXT NOT NULL,
                UNIQUE(department_id, name)
            );
            CREATE TABLE IF NOT EXISTS professors (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                name TEXT NOT NULL,
                department_id INTEGER NOT NULL REFERENCES departments(id) ON DELETE CASCADE
            );
            CREATE TABLE IF NOT EXISTS professor_programs (
                professor_id INTEGER NOT NULL REFERENCES professors(id) ON DELETE CASCADE,
                program_id INTEGER NOT NULL REFERENCES programs(id) ON DELETE CASCADE,
                PRIMARY KEY(professor_id, program_id)
            );
            CREATE TABLE IF NOT EXISTS curricula (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                program_id INTEGER NOT NULL REFERENCES programs(id) ON DELETE CASCADE,
                year TEXT NOT NULL,
                semester TEXT NOT NULL,
                subject TEXT NOT NULL,
                subject_code TEXT,
                subject_name TEXT,
                UNIQUE(program_id, year, semester, subject)
            );
            CREATE TABLE IF NOT EXISTS rooms (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                building TEXT NOT NULL,
                floor TEXT NOT NULL,
                room TEXT NOT NULL,
                UNIQUE(building, floor, room)
            );
            CREATE TABLE IF NOT EXISTS settings (
                key TEXT PRIMARY KEY,
                value TEXT NOT NULL
            );
            CREATE TABLE IF NOT EXISTS schedules (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                department TEXT NOT NULL,
                program TEXT NOT NULL,
                year TEXT NOT NULL DEFAULT '',
                semester TEXT NOT NULL DEFAULT '',
                section TEXT NOT NULL DEFAULT '',
                subject TEXT NOT NULL,
                subject_type TEXT NOT NULL,
                professor TEXT NOT NULL,
                room TEXT NOT NULL DEFAULT '',
                room_building TEXT NOT NULL DEFAULT '',
                room_floor TEXT NOT NULL DEFAULT '',
                day TEXT NOT NULL,
                start_minutes INTEGER NOT NULL,
                end_minutes INTEGER NOT NULL
            );
            CREATE TABLE IF NOT EXISTS users (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                username TEXT NOT NULL UNIQUE,
                password_hash TEXT NOT NULL,
                salt TEXT NOT NULL DEFAULT '',
                role TEXT NOT NULL DEFAULT 'program_chair',
                assigned_departments TEXT NOT NULL DEFAULT '',
                signatory_name TEXT NOT NULL DEFAULT '',
                signatory_title TEXT NOT NULL DEFAULT '',
                recovery_question TEXT NOT NULL DEFAULT '',
                recovery_answer_hash TEXT NOT NULL DEFAULT ''
            );
            CREATE INDEX IF NOT EXISTS idx_schedules_day_time ON schedules(day, start_minutes, end_minutes);
            CREATE INDEX IF NOT EXISTS idx_schedules_prof_dept_day ON schedules(professor, department, day);
            CREATE INDEX IF NOT EXISTS idx_schedules_section ON schedules(program, department, year, semester);
            CREATE INDEX IF NOT EXISTS idx_professor_programs_prof_id ON professor_programs(professor_id);
            CREATE INDEX IF NOT EXISTS idx_curricula_lookup ON curricula(program_id, year, semester);
            CREATE INDEX IF NOT EXISTS idx_programs_department_id ON programs(department_id);
            CREATE INDEX IF NOT EXISTS idx_rooms_building_floor ON rooms(building, floor);
            """
        )
        room_columns = {
            row["name"]
            for row in self.connection.execute("PRAGMA table_info(rooms)").fetchall()
        }
        if "allowed_department" not in room_columns:
            self.connection.execute(
                "ALTER TABLE rooms ADD COLUMN allowed_department TEXT NOT NULL DEFAULT ''"
            )
        schedule_columns = {
            row["name"]
            for row in self.connection.execute("PRAGMA table_info(schedules)").fetchall()
        }
        if "section" not in schedule_columns:
            self.connection.execute(
                "ALTER TABLE schedules ADD COLUMN section TEXT NOT NULL DEFAULT ''"
            )
        columns = {
            row["name"]
            for row in self.connection.execute("PRAGMA table_info(curricula)").fetchall()
        }
        if "subject_code" not in columns:
            self.connection.execute("ALTER TABLE curricula ADD COLUMN subject_code TEXT")
        if "subject_name" not in columns:
            self.connection.execute("ALTER TABLE curricula ADD COLUMN subject_name TEXT")
        room_columns = {
            row["name"]
            for row in self.connection.execute("PRAGMA table_info(rooms)").fetchall()
        }
        if "allowed_department" not in room_columns:
            self.connection.execute(
                "ALTER TABLE rooms ADD COLUMN allowed_department TEXT NOT NULL DEFAULT ''"
            )
        schedule_columns = {
            row["name"]
            for row in self.connection.execute("PRAGMA table_info(schedules)").fetchall()
        }
        if "room_building" not in schedule_columns:
            self.connection.execute(
                "ALTER TABLE schedules ADD COLUMN room_building TEXT NOT NULL DEFAULT ''"
            )
        if "room_floor" not in schedule_columns:
            self.connection.execute(
                "ALTER TABLE schedules ADD COLUMN room_floor TEXT NOT NULL DEFAULT ''"
            )
        if self.connection.execute(
            "SELECT 1 FROM curricula WHERE subject_code IS NULL LIMIT 1"
        ).fetchone():
            self.connection.execute(
                """
                UPDATE curricula
                SET subject_code = CASE
                        WHEN instr(subject, ' - ') > 0 THEN substr(subject, 1, instr(subject, ' - ') - 1)
                        ELSE ''
                    END,
                    subject_name = CASE
                        WHEN instr(subject, ' - ') > 0 THEN substr(subject, instr(subject, ' - ') + 3)
                        ELSE subject
                    END
                WHERE subject_code IS NULL
                """
            )
        self.connection.commit()

    def snapshot_to(self, target: Path) -> None:
        """Atomically copy the current committed database, including WAL pages."""
        target = target.resolve()
        source = self.path.resolve() if self.path != Path(":memory:") else None
        if source is not None and target == source:
            raise ValueError("Snapshot target must differ from the open database")
        target.parent.mkdir(parents=True, exist_ok=True)
        descriptor, temporary_name = tempfile.mkstemp(
            prefix=f".{target.name}.", suffix=".tmp", dir=target.parent
        )
        os.close(descriptor)
        temporary = Path(temporary_name)
        destination: sqlite3.Connection | None = None
        try:
            destination = sqlite3.connect(temporary, timeout=15.0)
            self.connection.backup(destination)
            integrity = destination.execute("PRAGMA integrity_check").fetchone()
            if integrity is None or integrity[0] != "ok":
                raise sqlite3.DatabaseError("Database snapshot failed its integrity check")
            destination.close()
            destination = None
            os.link(temporary, target)
        finally:
            if destination is not None:
                destination.close()
            with suppress(OSError):
                temporary.unlink(missing_ok=True)

    @staticmethod
    def _split_subject(subject: str) -> tuple[str, str]:
        if " - " in subject:
            code, name = subject.split(" - ", 1)
            return code, name
        return "", subject

    @staticmethod
    def _format_subject(code: str, name: str) -> str:
        return f"{code} - {name}" if code and name else code or name

    @overload
    def load_departments(self, as_dict: Literal[False] = False) -> list[Department]:
        ...

    @overload
    def load_departments(self, as_dict: Literal[True]) -> list[dict[str, object]]:
        ...

    def load_departments(
        self, as_dict: bool = False
    ) -> list[Department] | list[dict[str, object]]:
        cursor = self.connection.cursor()
        rows = cursor.execute(
            """
            SELECT d.code, d.name, p.name
            FROM departments d
            LEFT JOIN programs p ON p.department_id = d.id
            ORDER BY d.code, p.id
            """
        ).fetchall()
        dept_map: dict[str, Department] = {}
        for code, name, prog_name in rows:
            if code not in dept_map:
                dept_map[code] = Department(code, name, [])
            if prog_name is not None:
                dept_map[code].programs.append(prog_name)
        depts = list(dept_map.values())
        if as_dict:
            return [{"code": d.code, "name": d.name, "programs": d.programs} for d in depts]
        return depts

    @overload
    def load_professors(self, as_dict: Literal[False] = False) -> list[Professor]:
        ...

    @overload
    def load_professors(self, as_dict: Literal[True]) -> list[dict[str, object]]:
        ...

    def load_professors(
        self, as_dict: bool = False
    ) -> list[Professor] | list[dict[str, object]]:
        cursor = self.connection.cursor()
        rows = cursor.execute(
            """
            SELECT p.id, p.name, d.code, d_prog.code, pr.name
            FROM professors p
            JOIN departments d ON d.id = p.department_id
            LEFT JOIN professor_programs pp ON pp.professor_id = p.id
            LEFT JOIN programs pr ON pr.id = pp.program_id
            LEFT JOIN departments d_prog ON d_prog.id = pr.department_id
            ORDER BY p.id, pr.id
            """
        ).fetchall()
        prof_map: dict[int, Professor] = {}
        for prof_id, prof_name, dept_code, prog_dept, prog_name in rows:
            if prof_id not in prof_map:
                prof_map[prof_id] = Professor(prof_name, dept_code, [], prof_id)
            if prog_name is not None and prog_dept is not None:
                prof_map[prof_id].programs.append((prog_dept, prog_name))
        profs = list(prof_map.values())
        if as_dict:
            return [
                {"id": p.id, "name": p.name, "department": p.department, "programs": p.programs}
                for p in profs
            ]
        return profs

    def _resolve_program_ids(self, programs: list[tuple[str, str]]) -> list[int]:
        ids = []
        for department_code, program_name in programs:
            row = self.connection.execute(
                """
                SELECT pr.id FROM programs pr
                JOIN departments d ON d.id = pr.department_id
                WHERE d.code = ? AND pr.name = ?
                """,
                (department_code, program_name),
            ).fetchone()
            if row:
                ids.append(row["id"])
        return ids

    def add_department(self, department: Department) -> None:
        with self.connection:
            self.connection.execute(
                "INSERT INTO departments (code, name) VALUES (?, ?)",
                (department.code, department.name),
            )

    def add_program(self, department_code: str, program: str) -> None:
        department = self.connection.execute(
            "SELECT id FROM departments WHERE code = ?", (department_code,)
        ).fetchone()
        if department is None:
            raise ValueError("Department does not exist")
        with self.connection:
            self.connection.execute(
                "INSERT INTO programs (department_id, name) VALUES (?, ?)",
                (department["id"], program),
            )

    def _program_name_is_unique(self, program: str) -> bool:
        return self.connection.execute(
            "SELECT COUNT(*) FROM programs WHERE lower(trim(name)) = lower(trim(?))",
            (program,),
        ).fetchone()[0] == 1

    def rename_program(self, department_code: str, old_name: str, new_name: str) -> None:
        update_blank_department = self._program_name_is_unique(old_name)
        with self.connection:
            self.connection.execute(
                """
                UPDATE programs SET name = ?
                WHERE name = ? AND department_id = (SELECT id FROM departments WHERE code = ?)
                """,
                (new_name, old_name, department_code),
            )
            self.connection.execute(
                """
                UPDATE schedules SET program = ?
                WHERE lower(trim(program)) = lower(trim(?))
                  AND (
                      lower(trim(department)) = lower(trim(?))
                      OR (trim(department) = '' AND ?)
                  )
                """,
                (new_name, old_name, department_code, update_blank_department),
            )

    def delete_program(self, department_code: str, program: str) -> None:
        delete_blank_department = self._program_name_is_unique(program)
        with self.connection:
            self.connection.execute(
                """
                DELETE FROM programs
                WHERE name = ? AND department_id = (SELECT id FROM departments WHERE code = ?)
                """,
                (program, department_code),
            )
            self.connection.execute(
                """
                DELETE FROM schedules
                WHERE lower(trim(program)) = lower(trim(?))
                  AND (
                      lower(trim(department)) = lower(trim(?))
                      OR (trim(department) = '' AND ?)
                  )
                """,
                (program, department_code, delete_blank_department),
            )

    def load_program_summary(self, department_code: str, program: str) -> dict[str, int]:
        row = self.connection.execute(
            """
            SELECT pr.id,
                   (SELECT COUNT(*) FROM curricula c WHERE c.program_id = pr.id) AS subjects,
                   (SELECT COUNT(*) FROM professor_programs pp WHERE pp.program_id = pr.id) AS assignments
            FROM programs pr
            JOIN departments d ON d.id = pr.department_id
            WHERE pr.name = ? AND d.code = ?
            """,
            (program, department_code),
        ).fetchone()
        if row is None:
            raise ValueError("Program does not exist")
        return {"subjects": row["subjects"], "assignments": row["assignments"]}

    def add_professor(self, professor: Professor) -> None:
        department = self.connection.execute(
            "SELECT id FROM departments WHERE code = ?", (professor.department,)
        ).fetchone()
        if department is None:
            raise ValueError("Department does not exist")
        program_ids = self._resolve_program_ids(professor.programs)
        with self.connection:
            cursor = self.connection.execute(
                "INSERT INTO professors (name, department_id) VALUES (?, ?)",
                (professor.name, department["id"]),
            )
            professor.id = cursor.lastrowid
            self.connection.executemany(
                "INSERT INTO professor_programs (professor_id, program_id) VALUES (?, ?)",
                [(professor.id, program_id) for program_id in program_ids],
            )

    def _professor_name_is_unique(self, name: str) -> bool:
        return self.connection.execute(
            "SELECT COUNT(*) FROM professors WHERE lower(trim(name)) = lower(trim(?))",
            (name,),
        ).fetchone()[0] == 1

    def update_professor(self, professor_id: int, professor: Professor) -> None:
        row = self.connection.execute(
            """
            SELECT p.id, p.name, d.code AS department
            FROM professors p
            JOIN departments d ON d.id = p.department_id
            WHERE p.id = ?
            """,
            (professor_id,),
        ).fetchone()
        if row is None:
            raise ValueError("Professor does not exist")
        old_name = row["name"]
        old_programs = {
            (item["department"], item["program"])
            for item in self.connection.execute(
                """
                SELECT d.code AS department, pr.name AS program
                FROM professor_programs pp
                JOIN programs pr ON pr.id = pp.program_id
                JOIN departments d ON d.id = pr.department_id
                WHERE pp.professor_id = ?
                """,
                (professor_id,),
            ).fetchall()
        }
        update_blank_department = self._professor_name_is_unique(old_name)
        program_ids = self._resolve_program_ids(professor.programs)
        with self.connection:
            self.connection.execute(
                "UPDATE professors SET name = ? WHERE id = ?",
                (professor.name, professor_id),
            )
            self.connection.execute(
                "DELETE FROM professor_programs WHERE professor_id = ?", (professor_id,)
            )
            self.connection.executemany(
                "INSERT INTO professor_programs (professor_id, program_id) VALUES (?, ?)",
                [(professor_id, program_id) for program_id in program_ids],
            )
            if old_name != professor.name:
                for assigned_department, assigned_program in old_programs:
                    self.connection.execute(
                        """
                        UPDATE schedules SET professor = ?
                        WHERE lower(trim(professor)) = lower(trim(?))
                          AND lower(trim(department)) = lower(trim(?))
                          AND lower(trim(program)) = lower(trim(?))
                        """,
                        (professor.name, old_name, assigned_department, assigned_program),
                    )
                if update_blank_department:
                    self.connection.execute(
                        """
                        UPDATE schedules SET professor = ?
                        WHERE lower(trim(professor)) = lower(trim(?))
                          AND trim(department) = ''
                        """,
                        (professor.name, old_name),
                    )

    def delete_professor(self, professor_id: int | None) -> None:
        if professor_id is None:
            raise ValueError("Professor record has no database ID")
        row = self.connection.execute(
            """
            SELECT p.name, d.code AS department
            FROM professors p
            JOIN departments d ON d.id = p.department_id
            WHERE p.id = ?
            """,
            (professor_id,),
        ).fetchone()
        delete_blank_department = self._professor_name_is_unique(row["name"]) if row else False
        assigned_programs = [] if row is None else self.connection.execute(
            """
            SELECT d.code AS department, pr.name AS program
            FROM professor_programs pp
            JOIN programs pr ON pr.id = pp.program_id
            JOIN departments d ON d.id = pr.department_id
            WHERE pp.professor_id = ?
            """,
            (professor_id,),
        ).fetchall()
        with self.connection:
            if row:
                for assignment in assigned_programs:
                    self.connection.execute(
                        """
                        DELETE FROM schedules
                        WHERE lower(trim(professor)) = lower(trim(?))
                          AND lower(trim(department)) = lower(trim(?))
                          AND lower(trim(program)) = lower(trim(?))
                        """,
                        (row["name"], assignment["department"], assignment["program"]),
                    )
                if delete_blank_department:
                    self.connection.execute(
                        """
                        DELETE FROM schedules
                        WHERE lower(trim(professor)) = lower(trim(?))
                          AND trim(department) = ''
                        """,
                        (row["name"],),
                    )
            self.connection.execute(
                "DELETE FROM professors WHERE id = ?", (professor_id,)
            )

    def import_program_curriculum(
        self,
        department_code: str,
        department_name: str,
        program: str,
        curriculum: dict[str, dict[str, list[str]]],
    ) -> int:
        """Create missing reference data and its curriculum in one transaction."""
        records: list[tuple[str, str, str, str, str]] = []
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
                    records.append((year, semester, subject, *self._split_subject(subject)))
        with self.connection:
            department = self.connection.execute(
                "SELECT id FROM departments WHERE code = ?", (department_code,)
            ).fetchone()
            if department is None:
                cursor = self.connection.execute(
                    "INSERT INTO departments (code, name) VALUES (?, ?)",
                    (department_code, department_name),
                )
                department_id = cursor.lastrowid
            else:
                department_id = department["id"]
            cursor = self.connection.execute(
                "INSERT INTO programs (department_id, name) VALUES (?, ?)",
                (department_id, program),
            )
            program_id = cursor.lastrowid
            self.connection.executemany(
                """
                INSERT INTO curricula
                    (program_id, year, semester, subject, subject_code, subject_name)
                VALUES (?, ?, ?, ?, ?, ?)
                """,
                [(program_id, *record) for record in records],
            )
        return len(records)

    def replace_curriculum(
        self, program: str, department: str, curriculum: dict[str, dict[str, list[str]]]
    ) -> int:
        program_row = self.connection.execute(
            """
            SELECT pr.id FROM programs pr
            JOIN departments d ON d.id = pr.department_id
            WHERE pr.name = ? AND d.code = ?
            """,
            (program, department),
        ).fetchone()
        if program_row is None:
            raise ValueError("Program does not exist")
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
                    records.append(
                        (
                            program_row["id"], year, semester, subject,
                            *Database._split_subject(subject),
                        )
                    )
        with self.connection:
            self.connection.execute(
                "DELETE FROM curricula WHERE program_id = ?", (program_row["id"],)
            )
            self.connection.executemany(
                """
                INSERT INTO curricula
                    (program_id, year, semester, subject, subject_code, subject_name)
                VALUES (?, ?, ?, ?, ?, ?)
                """,
                records,
            )
        return len(records)

    def add_subject(
        self, program: str, department: str, year: str, semester: str,
        subject_code: str, subject_name: str,
    ) -> None:
        program_row = self.connection.execute(
            """
            SELECT pr.id FROM programs pr
            JOIN departments d ON d.id = pr.department_id
            WHERE pr.name = ? AND d.code = ?
            """,
            (program, department),
        ).fetchone()
        if program_row is None:
            raise ValueError("Program does not exist")
        subject = self._format_subject(subject_code, subject_name)
        with self.connection:
            self.connection.execute(
                """
                INSERT INTO curricula
                    (program_id, year, semester, subject, subject_code, subject_name)
                VALUES (?, ?, ?, ?, ?, ?)
                """,
                (program_row["id"], year, semester, subject, subject_code, subject_name),
            )

    def get_setting(self, key: str, default: str | None = None) -> str | None:
        row = self.connection.execute(
            "SELECT value FROM settings WHERE key = ?", (key,)
        ).fetchone()
        return row["value"] if row else default

    def set_setting(self, key: str, value: str) -> None:
        with self.connection:
            self.connection.execute(
                "INSERT OR REPLACE INTO settings (key, value) VALUES (?, ?)",
                (key, value),
            )

    def add_room(self, building: str, floor: str, room: str) -> None:
        building, floor, room = (value.strip() for value in (building, floor, room))
        if not building or not floor or not room:
            raise ValueError("Building, floor, and room are required")
        with self.connection:
            self.connection.execute(
                "INSERT INTO rooms (building, floor, room) VALUES (?, ?, ?)",
                (building, floor, room),
            )

    def load_room_locations(self) -> list[tuple[str, str]]:
        rows = self.connection.execute(
            "SELECT DISTINCT building, floor FROM rooms ORDER BY building, floor"
        ).fetchall()
        return [(row["building"], row["floor"]) for row in rows]

    def load_rooms(self, building: str, floor: str) -> list[str]:
        rows = self.connection.execute(
            """
            SELECT room FROM rooms
            WHERE building = ? AND floor = ?
            ORDER BY id
            """,
            (building, floor),
        ).fetchall()
        return [row["room"] for row in rows]

    def load_curriculum(
        self, program: str, department: str
    ) -> dict[str, dict[str, list[str]]]:
        rows = self.connection.execute(
            """
            SELECT c.year, c.semester,
                   COALESCE(c.subject_code, '') AS subject_code,
                   COALESCE(c.subject_name, c.subject) AS subject_name
            FROM curricula c
            JOIN programs pr ON pr.id = c.program_id
            JOIN departments d ON d.id = pr.department_id
            WHERE pr.name = ? AND d.code = ?
            ORDER BY c.id
            """,
            (program, department),
        ).fetchall()
        curriculum = {
            f"{year} Year": {"1st Sem": [], "2nd Sem": []}
            for year in ("1st", "2nd", "3rd", "4th")
        }
        for row in rows:
            year = row["year"]
            semester = row["semester"]
            curriculum.setdefault(year, {}).setdefault(semester, []).append(
                self._format_subject(row["subject_code"], row["subject_name"])
            )
        return curriculum

    def update_subject(
        self,
        program: str,
        department: str,
        year: str,
        semester: str,
        old_subject: str,
        subject_code: str,
        subject_name: str,
    ) -> None:
        program_row = self.connection.execute(
            """
            SELECT pr.id FROM programs pr
            JOIN departments d ON d.id = pr.department_id
            WHERE pr.name = ? AND d.code = ?
            """,
            (program, department),
        ).fetchone()
        if program_row is None:
            raise ValueError("Program does not exist")
        old_code, old_name = self._split_subject(old_subject)
        new_subject = self._format_subject(subject_code, subject_name)
        with self.connection:
            cursor = self.connection.execute(
                """
                UPDATE curricula
                SET subject = ?, subject_code = ?, subject_name = ?
                WHERE program_id = ? AND year = ? AND semester = ?
                  AND COALESCE(subject_code, '') = ?
                  AND COALESCE(subject_name, subject) = ?
                """,
                (
                    new_subject, subject_code, subject_name, program_row["id"],
                    year, semester, old_code, old_name,
                ),
            )
            if cursor.rowcount == 0:
                raise ValueError(
                    "Subject not found in this curriculum; it may have changed. "
                    "Reopen the subject and try again."
                )
            if old_subject != new_subject:
                self.connection.execute(
                    """
                    UPDATE schedules SET subject = ?
                    WHERE lower(trim(subject)) = lower(trim(?))
                      AND lower(trim(program)) = lower(trim(?))
                      AND (
                          lower(trim(department)) = lower(trim(?))
                          OR (trim(department) = '' AND ?)
                      )
                      AND lower(trim(year)) = lower(trim(?))
                      AND lower(trim(semester)) = lower(trim(?))
                    """,
                    (
                        new_subject, old_subject, program, department,
                        self._program_name_is_unique(program), year, semester,
                    ),
                )

    DAY_ORDER = ("Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday", "Sunday")

    @staticmethod
    def schedules_conflict(first: Schedule, second: Schedule) -> bool:
        """True when two entries overlap in time and share a professor, section, or room."""
        if first.day != second.day:
            return False
        overlaps = (first.start_minutes < second.end_minutes
                    and second.start_minutes < first.end_minutes)
        if not overlaps:
            return False
        same_professor = first.professor.strip().lower() == second.professor.strip().lower()
        same_section = (
            first.department, first.program, first.year, first.semester,
            first.section.strip().lower(),
        ) == (
            second.department, second.program, second.year, second.semester,
            second.section.strip().lower(),
        )
        same_room = False
        if bool(first.room.strip()) and first.room.strip().lower() == second.room.strip().lower():
            b1 = first.room_building.strip().lower()
            b2 = second.room_building.strip().lower()
            f1 = first.room_floor.strip().lower()
            f2 = second.room_floor.strip().lower()
            building_match = not b1 or not b2 or b1 == b2
            floor_match = not f1 or not f2 or f1 == f2
            same_room = building_match and floor_match
        return same_professor or same_section or same_room

    def conflicting_schedules(
        self, schedule: Schedule, exclude_id: int | None = None
    ) -> list[Schedule]:
        prof_pattern = schedule.professor.strip().lower()
        room_pattern = schedule.room.strip().lower()
        cursor = self.connection.cursor()
        query = """
            SELECT department, program, subject, subject_type, professor, day,
                   start_minutes, end_minutes, year, semester, room, id,
                   room_building, room_floor, section
            FROM schedules
            WHERE day = ?
              AND start_minutes < ?
              AND end_minutes > ?
              AND (
                  lower(trim(professor)) = ?
                  OR (department = ? AND program = ? AND year = ? AND semester = ? AND lower(trim(section)) = ?)
                  OR (? != '' AND lower(trim(room)) = ?)
              )
        """
        params: list[object] = [
            schedule.day,
            schedule.end_minutes,
            schedule.start_minutes,
            prof_pattern,
            schedule.department,
            schedule.program,
            schedule.year,
            schedule.semester,
            schedule.section.strip().lower(),
            room_pattern,
            room_pattern,
        ]
        if exclude_id is not None:
            query += " AND id != ?"
            params.append(exclude_id)

        query += """
            ORDER BY CASE day
                WHEN 'Monday' THEN 1 WHEN 'Tuesday' THEN 2 WHEN 'Wednesday' THEN 3
                WHEN 'Thursday' THEN 4 WHEN 'Friday' THEN 5 WHEN 'Saturday' THEN 6
                ELSE 7 END,
                start_minutes, professor, subject
        """
        rows = cursor.execute(query, params).fetchall()
        candidates = [Schedule(*r) for r in rows]
        return [c for c in candidates if self.schedules_conflict(c, schedule)]

    def update_schedule(self, schedule: Schedule) -> None:
        with self.connection:
            self.connection.execute("BEGIN IMMEDIATE")
            self._validate_schedule(schedule)
            self.connection.execute(
                """
                UPDATE schedules
                SET department = ?, program = ?, year = ?, semester = ?, section = ?,
                    subject = ?, subject_type = ?, professor = ?, room = ?,
                    room_building = ?, room_floor = ?,
                    day = ?, start_minutes = ?, end_minutes = ?
                WHERE id = ?
                """,
                (schedule.department, schedule.program, schedule.year, schedule.semester,
                 schedule.section,
                 schedule.subject, schedule.subject_type, schedule.professor,
                 schedule.room, schedule.room_building, schedule.room_floor,
                 schedule.day, schedule.start_minutes,
                 schedule.end_minutes, schedule.id),
            )
            if self.connection.execute(
                "SELECT changes()"
            ).fetchone()[0] == 0:
                raise ValueError("Schedule does not exist")

    def _validate_schedule(self, schedule: Schedule) -> None:
        if schedule.day not in self.DAY_ORDER:
            raise ValueError("Invalid schedule day")
        if schedule.subject_type not in {"Lecture", "Laboratory"}:
            raise ValueError("Invalid subject type")
        if schedule.start_minutes < 0 or schedule.end_minutes <= schedule.start_minutes:
            raise ValueError("Invalid schedule time range")
        if not all(value.strip() for value in (schedule.program, schedule.subject, schedule.professor)):
            raise ValueError("Schedule fields cannot be empty")

        has_reference_data = self.connection.execute(
            """
            SELECT EXISTS(SELECT 1 FROM programs)
                OR EXISTS(SELECT 1 FROM professors)
            """
        ).fetchone()[0]
        if not has_reference_data:
            return
        if not schedule.department:
            raise ValueError("Schedule department does not exist")
        program = self.connection.execute(
            """
            SELECT 1 FROM programs pr
            JOIN departments d ON d.id = pr.department_id
            WHERE d.code = ? AND pr.name = ?
            """,
            (schedule.department, schedule.program),
        ).fetchone()
        if program is None:
            raise ValueError("Schedule program does not exist")
        professor = self.connection.execute(
            """
            SELECT 1 FROM professors p
            JOIN professor_programs pp ON pp.professor_id = p.id
            JOIN programs pr ON pr.id = pp.program_id
            JOIN departments d ON d.id = pr.department_id
            WHERE lower(trim(p.name)) = lower(trim(?))
              AND d.code = ? AND pr.name = ?
            """,
            (schedule.professor, schedule.department, schedule.program),
        ).fetchone()
        if professor is None:
            raise ValueError("Schedule professor does not exist")

    def add_schedules(self, schedules: list[Schedule]) -> None:
        """Validate and insert a batch in one write transaction."""
        inserted_ids: list[int] = []
        with self.connection:
            self.connection.execute("BEGIN IMMEDIATE")
            for schedule in schedules:
                self._validate_schedule(schedule)
            for schedule in schedules:
                cursor = self.connection.execute(
                    """
                    INSERT INTO schedules
                        (department, program, year, semester, section, subject, subject_type,
                         professor, room, room_building, room_floor, day, start_minutes, end_minutes)
                    VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                    """,
                    (schedule.department, schedule.program, schedule.year, schedule.semester,
                     schedule.section,
                     schedule.subject, schedule.subject_type, schedule.professor,
                     schedule.room, schedule.room_building, schedule.room_floor,
                     schedule.day, schedule.start_minutes, schedule.end_minutes),
                )
                inserted_ids.append(cursor.lastrowid)
        for schedule, schedule_id in zip(schedules, inserted_ids, strict=True):
            schedule.id = schedule_id

    def add_schedule(self, schedule: Schedule) -> None:
        self.add_schedules([schedule])

    @overload
    def load_schedules(self, as_dict: Literal[False] = False) -> list[Schedule]:
        ...

    @overload
    def load_schedules(self, as_dict: Literal[True]) -> list[dict[str, object]]:
        ...

    def load_schedules(
        self, as_dict: bool = False
    ) -> list[Schedule] | list[dict[str, object]]:
        cursor = self.connection.cursor()
        rows = cursor.execute(
            """
            SELECT department, program, subject, subject_type, professor, day,
                   start_minutes, end_minutes, year, semester, room, id,
                   room_building, room_floor, section
            FROM schedules
            ORDER BY CASE day
                WHEN 'Monday' THEN 1 WHEN 'Tuesday' THEN 2 WHEN 'Wednesday' THEN 3
                WHEN 'Thursday' THEN 4 WHEN 'Friday' THEN 5 WHEN 'Saturday' THEN 6
                ELSE 7 END,
                start_minutes, professor, subject
            """
        ).fetchall()
        if as_dict:
            return [
                {
                    "department": r[0], "program": r[1], "subject": r[2], "subject_type": r[3],
                    "professor": r[4], "day": r[5], "start_minutes": r[6], "end_minutes": r[7],
                    "year": r[8], "semester": r[9], "room": r[10], "id": r[11],
                    "room_building": r[12], "room_floor": r[13], "section": r[14],
                }
                for r in rows
            ]
        return [Schedule(*r) for r in rows]

    def load_room_records(self, department: str = "") -> list[dict[str, str]]:
        rows = self.connection.execute(
            """
            SELECT building, floor, room, COALESCE(allowed_department, '') AS allowed_department
            FROM rooms
            ORDER BY building, floor, room
            """
        ).fetchall()
        dept_upper = department.strip().upper()
        result: list[dict[str, str]] = []
        for row in rows:
            allowed = str(row["allowed_department"]).strip().upper()
            if allowed and dept_upper and allowed != dept_upper:
                continue
            result.append({
                "building": str(row["building"]),
                "floor": str(row["floor"]),
                "room": str(row["room"]),
                "allowed_department": str(row["allowed_department"]),
            })
        return result

    def load_all_rooms(self) -> list[str]:
        rows = self.connection.execute(
            "SELECT room FROM rooms ORDER BY building, floor, room"
        ).fetchall()
        return [row["room"] for row in rows]

    def load_room_details(self) -> list[str]:
        rows = self.connection.execute(
            "SELECT building, floor, room FROM rooms ORDER BY building, floor, room"
        ).fetchall()
        return [f"{row['building']} / {row['floor']} / {row['room']}" for row in rows]

    @staticmethod
    def _hash_secret(secret: str, salt: str) -> str:
        import hashlib
        return hashlib.sha256(f"{salt}:{secret}".encode("utf-8")).hexdigest()

    def create_user(
        self,
        username: str,
        password: str,
        role: str = "program_chair",
        assigned_departments: list[str] | str = "",
        signatory_name: str = "",
        signatory_title: str = "",
        recovery_question: str = "",
        recovery_answer: str = "",
    ) -> None:
        import secrets
        clean_user = username.strip()
        if not clean_user:
            raise ValueError("Username cannot be empty")
        if not password:
            raise ValueError("Password cannot be empty")
        if role not in {"master_admin", "program_chair", "staff"}:
            raise ValueError("Invalid role")
        depts = (
            ",".join(d.strip() for d in assigned_departments if d.strip())
            if isinstance(assigned_departments, list)
            else str(assigned_departments).strip()
        )
        salt = secrets.token_hex(16)
        pw_hash = self._hash_secret(password, salt)
        rec_hash = (
            self._hash_secret(recovery_answer.strip().lower(), salt)
            if recovery_answer.strip()
            else ""
        )
        with self.connection:
            self.connection.execute(
                """
                INSERT INTO users (
                    username, password_hash, salt, role, assigned_departments,
                    signatory_name, signatory_title, recovery_question, recovery_answer_hash
                )
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (clean_user, pw_hash, salt, role, depts,
                 signatory_name.strip(), signatory_title.strip(),
                 recovery_question.strip(), rec_hash),
            )

    def get_user(self, username: str) -> dict[str, object] | None:
        row = self.connection.execute(
            """
            SELECT id, username, role, assigned_departments,
                   signatory_name, signatory_title, recovery_question
            FROM users
            WHERE lower(trim(username)) = lower(trim(?))
            """,
            (username,),
        ).fetchone()
        if row is None:
            return None
        depts = [d.strip() for d in row["assigned_departments"].split(",") if d.strip()]
        return {
            "id": row["id"],
            "username": row["username"],
            "role": row["role"],
            "assigned_departments": depts,
            "signatory_name": row["signatory_name"],
            "signatory_title": row["signatory_title"],
            "recovery_question": row["recovery_question"],
        }

    def verify_user(self, username: str, password: str) -> dict[str, object] | None:
        import hmac
        row = self.connection.execute(
            """
            SELECT id, username, password_hash, salt, role, assigned_departments,
                   signatory_name, signatory_title, recovery_question
            FROM users
            WHERE lower(trim(username)) = lower(trim(?))
            """,
            (username,),
        ).fetchone()
        if row is None:
            return None
        candidate = self._hash_secret(password, row["salt"])
        if not hmac.compare_digest(candidate, row["password_hash"]):
            return None
        depts = [d.strip() for d in row["assigned_departments"].split(",") if d.strip()]
        return {
            "id": row["id"],
            "username": row["username"],
            "role": row["role"],
            "assigned_departments": depts,
            "signatory_name": row["signatory_name"],
            "signatory_title": row["signatory_title"],
            "recovery_question": row["recovery_question"],
        }

    def reset_password_with_recovery(
        self, username: str, recovery_answer: str, new_password: str
    ) -> bool:
        import hmac, secrets
        if not new_password:
            raise ValueError("New password cannot be empty")
        row = self.connection.execute(
            """
            SELECT id, salt, recovery_answer_hash
            FROM users
            WHERE lower(trim(username)) = lower(trim(?))
            """,
            (username,),
        ).fetchone()
        if row is None or not row["recovery_answer_hash"]:
            return False
        candidate = self._hash_secret(recovery_answer.strip().lower(), row["salt"])
        if not hmac.compare_digest(candidate, row["recovery_answer_hash"]):
            return False
        new_salt = secrets.token_hex(16)
        new_hash = self._hash_secret(new_password, new_salt)
        with self.connection:
            self.connection.execute(
                "UPDATE users SET password_hash = ?, salt = ? WHERE id = ?",
                (new_hash, new_salt, row["id"]),
            )
        return True

    def list_users(self) -> list[dict[str, object]]:
        rows = self.connection.execute(
            """
            SELECT id, username, role, assigned_departments,
                   signatory_name, signatory_title
            FROM users
            ORDER BY username
            """
        ).fetchall()
        return [
            {
                "id": r["id"],
                "username": r["username"],
                "role": r["role"],
                "assigned_departments": [
                    d.strip() for d in r["assigned_departments"].split(",") if d.strip()
                ],
                "signatory_name": r["signatory_name"],
                "signatory_title": r["signatory_title"],
            }
            for r in rows
        ]

    def delete_schedule(self, schedule_id: int) -> None:
        with self.connection:
            self.connection.execute(
                "DELETE FROM schedules WHERE id = ?", (schedule_id,)
            )


    def delete_department(self, code: str) -> None:
        with self.connection:
            self.connection.execute("DELETE FROM schedules WHERE department = ?", (code,))
            self.connection.execute("DELETE FROM departments WHERE code = ?", (code,))

    def delete_room(self, building: str, floor: str, room: str) -> None:
        with self.connection:
            self.connection.execute("BEGIN IMMEDIATE")
            referenced = self.connection.execute(
                """
                SELECT 1 FROM schedules
                WHERE lower(trim(room)) = lower(trim(?))
                  AND (
                      trim(room_building, char(9) || char(10) || char(13) || ' ') = ''
                      OR lower(trim(room_building)) = lower(trim(?))
                  )
                  AND (
                      trim(room_floor, char(9) || char(10) || char(13) || ' ') = ''
                      OR lower(trim(room_floor)) = lower(trim(?))
                  )
                LIMIT 1
                """,
                (room, building, floor),
            ).fetchone()
            if referenced:
                raise ValueError("Room is used by one or more schedules")
            self.connection.execute(
                "DELETE FROM rooms WHERE building = ? AND floor = ? AND room = ?",
                (building, floor, room),
            )

    def close(self) -> None:
        self.connection.close()

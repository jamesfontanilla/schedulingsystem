"""Isolated regression tests for database location configuration.

Run from the admin1 directory with:
    python -B -m unittest test_database_config -v
"""

import sqlite3
import tempfile
import tkinter as tk
import unittest
from pathlib import Path
from unittest.mock import Mock, patch

from scheduling_system.database import Database as RealDatabase
from scheduling_system.models import Department
from scheduling_system.ui import SchedulingApp


class DatabaseConfigTests(unittest.TestCase):
    def setUp(self) -> None:
        try:
            self.root = tk.Tk()
        except tk.TclError as error:
            self.skipTest(f"Tk display unavailable: {error}")
        self.root.withdraw()
        self.addCleanup(self.root.destroy)
        self.directory = tempfile.TemporaryDirectory()
        self.addCleanup(self.directory.cleanup)
        self.base_dir = Path(self.directory.name) / "base"
        self.base_dir.mkdir()
        self.base_path = self.base_dir / "scheduling.db"
        self.bootstrap = RealDatabase(self.base_path)
        self.bootstrap.add_department(Department("COE", "Engineering"))
        self.bootstrap.add_program("COE", "BS CpE")
        self.app = None
        self.addCleanup(self._close_current_db)

    def _close_current_db(self) -> None:
        if self.app is not None:
            try:
                self.app.database.close()
            except sqlite3.Error:
                pass
        else:
            try:
                self.bootstrap.close()
            except sqlite3.Error:
                pass

    def run_app(self) -> SchedulingApp:
        def factory(path=None):
            return self.bootstrap if path is None else RealDatabase(path)

        with patch("scheduling_system.ui.Database", side_effect=factory):
            self.app = SchedulingApp(self.root)
        self.app.show_notice = Mock()
        return self.app

    def test_database_starts_at_default_location(self) -> None:
        app = self.run_app()
        self.assertEqual(app.database.path, self.base_path)
        self.assertEqual(app.database.get_setting("database_path"), str(self.base_path))

    def test_move_to_new_folder_preserves_current_database(self) -> None:
        app = self.run_app()
        target_dir = Path(self.directory.name) / "new home"
        with patch("scheduling_system.ui.filedialog.askdirectory",
                   return_value=str(target_dir)):
            app._choose_database_location()
        target = target_dir / "scheduling.db"
        self.assertTrue(target.exists())
        self.assertEqual(app.database.path, target.resolve())
        self.assertEqual(app.database.get_setting("database_path"), str(target))
        departments = app.database.load_departments()
        self.assertEqual([department.code for department in departments], ["COE"])
        self.assertEqual(departments[0].programs, ["BS CpE"])
        app.show_notice.assert_called_once()
        self.assertIn("Database moved with all data", app.show_notice.call_args[0][0])
        self.assertIn(str(target_dir), app.show_notice.call_args[0][0])

    def test_first_curriculum_import_populates_a_new_database(self) -> None:
        app = self.run_app()
        target_dir = Path(self.directory.name) / "new home"
        app._move_database(target_dir)
        app.show_notice.reset_mock()
        workbook = Path(self.directory.name) / "curriculum.xlsx"
        curriculum = {
            "1st Year": {"1st Sem": ["CS101 - Programming 1"], "2nd Sem": []},
            "2nd Year": {"1st Sem": [], "2nd Sem": []},
            "3rd Year": {"1st Sem": [], "2nd Sem": []},
            "4th Year": {"1st Sem": [], "2nd Sem": []},
        }
        code = Mock(get=Mock(return_value="CCS"))
        name = Mock(get=Mock(return_value="College of Computer Studies"))
        program = Mock(get=Mock(return_value="BS Computer Science"))
        dialog = Mock()
        with patch("scheduling_system.ui.filedialog.askopenfilename",
                   return_value=str(workbook)), \
             patch("scheduling_system.ui.read_xlsx", return_value=curriculum):
            app._choose_first_curriculum_file(code, name, program, dialog)
        self.assertEqual(
            app.database.load_departments()[0].programs, ["BS Computer Science"],
        )
        self.assertEqual(
            app.database.load_curriculum("BS Computer Science", "CCS"), curriculum,
        )
        dialog.destroy.assert_called_once()
        self.assertIn("Created CCS / BS Computer Science", app.show_notice.call_args[0][0])

    def test_failed_first_curriculum_import_rolls_back_reference_data(self) -> None:
        app = self.run_app()
        workbook = Path(self.directory.name) / "duplicate.xlsx"
        curriculum = {
            "1st Year": {"1st Sem": ["CS101", "CS101"], "2nd Sem": []},
        }
        code = Mock(get=Mock(return_value="CCS"))
        name = Mock(get=Mock(return_value="College of Computer Studies"))
        program = Mock(get=Mock(return_value="BS Computer Science"))
        dialog = Mock()
        with patch("scheduling_system.ui.filedialog.askopenfilename",
                   return_value=str(workbook)), \
             patch("scheduling_system.ui.read_xlsx", return_value=curriculum):
            app._choose_first_curriculum_file(code, name, program, dialog)
        self.assertEqual([department.code for department in app.database.load_departments()], ["COE"])
        dialog.destroy.assert_not_called()
        self.assertIn("appears more than once", app.show_notice.call_args[0][0])

    def test_first_curriculum_sql_failure_rolls_back_created_owner(self) -> None:
        self.bootstrap.connection.execute(
            """
            CREATE TRIGGER fail_second_curriculum
            BEFORE INSERT ON curricula
            WHEN NEW.subject = 'CS102'
            BEGIN
                SELECT RAISE(ABORT, 'forced curriculum failure');
            END
            """
        )
        curriculum = {
            "1st Year": {"1st Sem": ["CS101", "CS102"], "2nd Sem": []},
        }
        with self.assertRaises(sqlite3.IntegrityError):
            self.bootstrap.import_program_curriculum(
                "NEW", "New Department", "New Program", curriculum,
            )
        self.assertIsNone(self.bootstrap.connection.execute(
            "SELECT 1 FROM departments WHERE code = 'NEW'"
        ).fetchone())
        self.assertIsNone(self.bootstrap.connection.execute(
            "SELECT 1 FROM programs WHERE name = 'New Program'"
        ).fetchone())
        self.assertEqual(self.bootstrap.connection.execute(
            "SELECT COUNT(*) FROM curricula WHERE subject IN ('CS101', 'CS102')"
        ).fetchone()[0], 0)

    def test_first_curriculum_sql_failure_rolls_back_program_in_existing_department(self) -> None:
        self.bootstrap.connection.execute(
            """
            CREATE TRIGGER fail_curriculum_insert
            BEFORE INSERT ON curricula
            BEGIN
                SELECT RAISE(ABORT, 'forced curriculum failure');
            END
            """
        )
        with self.assertRaises(sqlite3.IntegrityError):
            self.bootstrap.import_program_curriculum(
                "COE", "Engineering", "Second Program",
                {"1st Year": {"1st Sem": ["CS101"], "2nd Sem": []}},
            )
        self.assertEqual([department.code for department in self.bootstrap.load_departments()], ["COE"])
        self.assertIsNone(self.bootstrap.connection.execute(
            "SELECT 1 FROM programs WHERE name = 'Second Program'"
        ).fetchone())

    def test_snapshot_does_not_overwrite_concurrently_created_target(self) -> None:
        target_dir = Path(self.directory.name) / "raced"
        target_dir.mkdir()
        target_path = target_dir / "scheduling.db"
        original_link = __import__("os").link

        def create_target_then_link(source, destination):
            raced = RealDatabase(target_path)
            raced.add_department(Department("RACE", "Created concurrently"))
            raced.close()
            return original_link(source, destination)

        with patch("scheduling_system.database.os.link", side_effect=create_target_then_link):
            with self.assertRaises(FileExistsError):
                self.bootstrap.snapshot_to(target_path)
        raced = RealDatabase(target_path)
        try:
            self.assertEqual([department.code for department in raced.load_departments()], ["RACE"])
        finally:
            raced.close()

    def test_move_failure_keeps_source_usable_when_pointer_restore_also_fails(self) -> None:
        app = self.run_app()
        target_dir = Path(self.directory.name) / "unavailable"
        app.show_notice.reset_mock()
        original_set_setting = app.database.set_setting
        calls = 0

        def fail_setting(key, value):
            nonlocal calls
            calls += 1
            if calls >= 1:
                raise sqlite3.OperationalError("forced setting failure")
            return original_set_setting(key, value)

        with patch.object(app.database, "snapshot_to", side_effect=OSError("forced backup failure")), \
             patch.object(app.database, "set_setting", side_effect=fail_setting):
            app._move_database(target_dir)
        self.assertEqual([department.code for department in app.database.load_departments()], ["COE"])
        self.assertFalse((target_dir / "scheduling.db").exists())
        self.assertIn("Could not move the database", app.show_notice.call_args[0][0])

    def test_move_to_folder_with_existing_database_adopts_it(self) -> None:
        target_dir = Path(self.directory.name) / "existing"
        target_dir.mkdir()
        existing = RealDatabase(target_dir / "scheduling.db")
        existing.add_department(Department("LEGACY", "Old data"))
        existing.close()
        app = self.run_app()
        with patch("scheduling_system.ui.filedialog.askdirectory",
                   return_value=str(target_dir)):
            app._choose_database_location()
        self.assertEqual(app.database.path, target_dir / "scheduling.db")
        self.assertEqual([d.code for d in app.database.load_departments()], ["LEGACY"])

    def test_move_forwards_pointer_in_previous_database(self) -> None:
        app = self.run_app()
        target_dir = Path(self.directory.name) / "elsewhere"
        with patch("scheduling_system.ui.filedialog.askdirectory",
                   return_value=str(target_dir)):
            app._choose_database_location()
        previous = RealDatabase(self.base_path)
        try:
            self.assertEqual(
                previous.get_setting("database_path"), str(target_dir / "scheduling.db"),
            )
        finally:
            previous.close()

    def test_restart_opens_configured_database(self) -> None:
        target_dir = Path(self.directory.name) / "configured"
        target_path = target_dir / "scheduling.db"
        target_dir.mkdir()
        configured = RealDatabase(target_path)
        configured.add_department(Department("CCS", "Configured data"))
        configured.set_setting("database_path", str(target_path))
        configured.close()
        self.bootstrap.set_setting("database_path", str(target_path))
        app = self.run_app()
        self.assertEqual(app.database.path, target_path)
        self.assertEqual([d.code for d in app.database.load_departments()], ["CCS"])

    def test_stale_configured_path_falls_back_to_default(self) -> None:
        self.bootstrap.set_setting(
            "database_path", str(Path(self.directory.name) / "missing" / "scheduling.db"),
        )
        app = self.run_app()
        self.assertEqual(app.database.path, self.base_path)
        self.assertEqual([d.code for d in app.database.load_departments()], ["COE"])


if __name__ == "__main__":
    unittest.main()

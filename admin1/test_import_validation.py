"""Isolated regression tests for curriculum import validation and delete dialogs.

Run from the admin1 directory with:
    python -B -m unittest test_import_validation -v
"""

import tempfile
import tkinter as tk
import unittest
from pathlib import Path
from tkinter import ttk
from unittest.mock import Mock, patch
from zipfile import ZipFile

from scheduling_system.curriculum import read_xlsx, write_xlsx
from scheduling_system.database import Database
from scheduling_system.models import Department, Professor, Schedule
from scheduling_system.ui import SchedulingApp
from scheduling_system.workbook_security import MAX_WORKBOOK_PART_BYTES

XML_DECL = '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>\n'
MAIN_NS = "http://schemas.openxmlformats.org/spreadsheetml/2006/main"

WORKBOOK_XML = (
    XML_DECL
    + '<workbook xmlns="' + MAIN_NS + '" '
    'xmlns:r="http://schemas.openxmlformats.org/officeDocument/2006/relationships">'
    '<sheets><sheet name="Curriculum" sheetId="1" r:id="rId1"/></sheets></workbook>'
)
RELS_XML = (
    XML_DECL
    + '<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">'
    '<Relationship Id="rId1" '
    'Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/worksheet" '
    'Target="worksheets/sheet1.xml"/></Relationships>'
)


def inline_cell(reference: str, text: str) -> str:
    return f'<c r="{reference}" t="inlineStr"><is><t>{text}</t></is></c>'


def rich_cell(reference: str, *runs: str) -> str:
    body = "".join(f"<r><t>{run}</t></r>" for run in runs)
    return f'<c r="{reference}" t="inlineStr"><is>{body}</is></c>'


def sheet_xml(rows: list[str]) -> str:
    body = "".join(f'<row r="{number}">{cells}</row>' for number, cells in enumerate(rows, 1))
    return XML_DECL + f'<worksheet xmlns="{MAIN_NS}"><sheetData>{body}</sheetData></worksheet>'


def write_workbook(path: Path, sheet: str, shared: list[str] | None = None) -> None:
    with ZipFile(path, "w") as workbook:
        workbook.writestr("xl/workbook.xml", WORKBOOK_XML)
        workbook.writestr("xl/_rels/workbook.xml.rels", RELS_XML)
        workbook.writestr("xl/worksheets/sheet1.xml", sheet)
        if shared is not None:
            items = "".join(f"<si><t>{text}</t></si>" for text in shared)
            workbook.writestr(
                "xl/sharedStrings.xml",
                XML_DECL + f'<sst xmlns="{MAIN_NS}">{items}</sst>',
            )


def shared_cell(reference: str, index: int) -> str:
    return f'<c r="{reference}" t="s"><v>{index}</v></c>'


HEADERS_ROW = " ".join(
    inline_cell(f"{column}1", header)
    for column, header in (
        ("A", "1ST YEAR 1ST SEM"), ("B", "1ST YEAR 2ND SEM"),
    )
)


class ImportValidationTests(unittest.TestCase):
    def setUp(self) -> None:
        self.directory = tempfile.TemporaryDirectory()
        self.addCleanup(self.directory.cleanup)
        self.path = Path(self.directory.name) / "workbook.xlsx"

    def test_reference_format_parses(self) -> None:
        write_workbook(self.path, sheet_xml([
            HEADERS_ROW,
            inline_cell("A2", "CS101 - Programming 1"),
            inline_cell("B2", "CS102 - Programming 2"),
        ]))
        curriculum = read_xlsx(self.path)
        self.assertEqual(curriculum["1st Year"]["1st Sem"], ["CS101 - Programming 1"])
        self.assertEqual(curriculum["1st Year"]["2nd Sem"], ["CS102 - Programming 2"])

    def test_rich_text_inline_cells_parse(self) -> None:
        write_workbook(self.path, sheet_xml([
            HEADERS_ROW,
            rich_cell("A2", "CS", "101", " - Programming 1"),
        ]))
        self.assertEqual(read_xlsx(self.path)["1st Year"]["1st Sem"], ["CS101 - Programming 1"])

    def test_shared_string_cells_parse(self) -> None:
        write_workbook(
            self.path,
            sheet_xml([HEADERS_ROW, shared_cell("A2", 1)]),
            shared=["HEADER", "CS101 - Programming 1"],
        )
        self.assertEqual(read_xlsx(self.path)["1st Year"]["1st Sem"], ["CS101 - Programming 1"])

    def test_unrecognized_headers_are_rejected(self) -> None:
        write_workbook(self.path, sheet_xml([
            inline_cell("A1", "Subject"), inline_cell("B1", "Units"),
            inline_cell("A2", "CS101"),
        ]))
        with self.assertRaises(ValueError) as raised:
            read_xlsx(self.path)
        self.assertIn("Unrecognized curriculum format", str(raised.exception))

    def test_headers_without_subjects_are_rejected(self) -> None:
        write_workbook(self.path, sheet_xml([HEADERS_ROW]))
        with self.assertRaises(ValueError) as raised:
            read_xlsx(self.path)
        self.assertIn("No curriculum subjects", str(raised.exception))

    def test_workbook_without_rows_is_rejected(self) -> None:
        write_workbook(self.path, sheet_xml([]))
        with self.assertRaises(ValueError):
            read_xlsx(self.path)

    def test_exported_workbook_round_trips_through_importer(self) -> None:
        curriculum = {
            "1st Year": {
                "1st Sem": ["CS101 - Programming 1", "MATH 1 - Algebra"],
                "2nd Sem": ["CS102 - Programming 2"],
            },
            "2nd Year": {"1st Sem": [], "2nd Sem": ["NET201 - Networks"]},
            "3rd Year": {"1st Sem": [], "2nd Sem": []},
            "4th Year": {"1st Sem": [], "2nd Sem": []},
        }
        write_xlsx(self.path, curriculum)
        self.assertEqual(read_xlsx(self.path), curriculum)

    def test_export_requires_program_with_curriculum(self) -> None:
        try:
            self.root = tk.Tk()
        except tk.TclError as error:
            self.skipTest(f"Tk display unavailable: {error}")
        self.root.withdraw()
        self.addCleanup(self.root.destroy)
        db = Database(Path(":memory:"))
        self.addCleanup(db.close)
        with patch("scheduling_system.ui.Database", return_value=db):
            app = SchedulingApp(self.root)
        notices = []
        app.show_notice = notices.append
        app.export_curriculum()
        self.assertEqual(
            notices,
            ["Select a department and program with a curriculum to export"],
        )


class DialogFlowTests(unittest.TestCase):
    def setUp(self) -> None:
        try:
            self.root = tk.Tk()
        except tk.TclError as error:
            self.skipTest(f"Tk display unavailable: {error}")
        self.root.withdraw()
        self.addCleanup(self.root.destroy)
        self.db = Database(Path(":memory:"))
        self.addCleanup(self.db.close)
        self.db.add_department(Department("COE", "Engineering"))
        self.db.add_program("COE", "BS CpE")
        self.db.replace_curriculum(
            "BS CpE", "COE",
            {"1st Year": {"1st Sem": ["CS101 - Programming 1"], "2nd Sem": []}},
        )
        self.db.add_professor(Professor("Jane Doe", "COE", [("COE", "BS CpE")]))
        with patch("scheduling_system.ui.Database", return_value=self.db):
            self.app = SchedulingApp(self.root)
        self.app.show_notice = Mock()

    def test_invalid_import_rejected_before_database_changes(self) -> None:
        before = self.db.load_curriculum("BS CpE", "COE")
        with patch("scheduling_system.ui.read_xlsx", side_effect=ValueError("bad format")), \
             patch("scheduling_system.ui.filedialog.askopenfilename", return_value="bad.xlsx"):
            self.app._choose_curriculum_file(
                tk.StringVar(self.root, value="COE — BS CpE"), Mock(),
            )
        self.assertEqual(self.db.load_curriculum("BS CpE", "COE"), before)
        self.app.show_notice.assert_called_once()
        self.assertIn("bad format", self.app.show_notice.call_args[0][0])

    def test_program_delete_dialog_lists_curriculum_and_can_cancel(self) -> None:
        self.app.selected_department.set("COE")
        self.app.selected_program.set("BS CpE")
        self.app._refresh_board()
        program_list = self.app.program_list
        program_list.selection_set(0)
        with patch("scheduling_system.ui.messagebox.askyesno", return_value=False) as ask:
            self.app.delete_selected_program()
        message = ask.call_args[0][1]
        self.assertIn("BS CpE (COE)", message)
        self.assertIn("1 curriculum subject", message)
        self.assertIn("1 professor program assignment", message)
        self.assertEqual(self.db.load_curriculum("BS CpE", "COE")["1st Year"]["1st Sem"],
                         ["CS101 - Programming 1"])

    def test_confirmed_program_delete_removes_curriculum(self) -> None:
        self.app.selected_department.set("COE")
        self.app.selected_program.set("BS CpE")
        self.app._refresh_board()
        self.app.program_list.selection_set(0)
        with patch("scheduling_system.ui.messagebox.askyesno", return_value=True):
            self.app.delete_selected_program()
        self.assertEqual(
            self.db.load_departments()[0].programs, [],
        )
        with self.assertRaises(ValueError):
            self.db.load_program_summary("COE", "BS CpE")
        self.app.show_notice.assert_called_once()
        self.assertIn("1 curriculum subject", self.app.show_notice.call_args[0][0])

    def test_professor_delete_dialog_lists_assignments_and_can_cancel(self) -> None:
        self.app.selected_department.set("COE")
        self.app._refresh_board()
        self.app.professor_list.selection_set(0)
        with patch("scheduling_system.ui.messagebox.askyesno", return_value=False) as ask:
            self.app.delete_selected_professor()
        self.assertIn("Jane Doe (COE)", ask.call_args[0][1])
        self.assertIn("1 program assignment", ask.call_args[0][1])
        self.assertEqual([p.name for p in self.db.load_professors()], ["Jane Doe"])


class BugFixRegressionTests(unittest.TestCase):
    def setUp(self) -> None:
        try:
            self.root = tk.Tk()
        except tk.TclError as error:
            self.skipTest(f"Tk display unavailable: {error}")
        self.root.withdraw()
        self.addCleanup(self.root.destroy)
        self.db = Database(Path(":memory:"))
        self.addCleanup(self.db.close)
        self.db.add_department(Department("COE", "Engineering"))
        self.db.add_program("COE", "BS CpE")
        self.db.replace_curriculum(
            "BS CpE", "COE",
            {"1st Year": {"1st Sem": ["CS101 - Programming 1"], "2nd Sem": []}},
        )
        self.db.add_professor(Professor("Jane Doe", "COE", [("COE", "BS CpE")]))
        with patch("scheduling_system.ui.Database", return_value=self.db):
            self.app = SchedulingApp(self.root)

    def test_department_and_program_autoselect_on_startup(self) -> None:
        self.assertEqual(self.app.selected_department.get(), "COE")
        self.assertEqual(self.app.selected_program.get(), "BS CpE")
        self.assertEqual(
            self.app.curriculum["1st Year"]["1st Sem"], ["CS101 - Programming 1"],
        )
        self.assertEqual(self.app.dept_program_label.cget("text"), "COE | BS CpE")
        self.assertEqual(self.app.department_list.get(0, "end"), ("COE - Engineering",))
        self.assertEqual(self.app.department_list.curselection(), (0,))
        self.assertEqual(self.app.program_list.get(0, "end"), ("BS CpE",))
        self.assertEqual(self.app.program_list.curselection(), (0,))

    def test_a_z_filter_narrows_departments_and_programs(self) -> None:
        self.db.add_program("COE", "BS ECE")
        self.app.departments = self.db.load_departments()
        self.app.selected_department.set("COE")
        self.app._refresh_board()
        self.assertEqual(self.app.program_list.get(0, "end"), ("BS CpE", "BS ECE"))

        self.app.program_filter.set("cpe")
        self.assertEqual(self.app.program_list.get(0, "end"), ("BS CpE",))
        self.app.program_filter.set("")
        self.assertEqual(self.app.program_list.get(0, "end"), ("BS CpE", "BS ECE"))

        self.db.add_department(Department("CCS", "Computing"))
        self.app.departments = self.db.load_departments()
        self.app._refresh_board()
        self.app.program_filter.set("ccs")
        self.assertEqual(self.app.department_list.get(0, "end"), ("CCS - Computing",))
        self.app.program_filter.set("")
        self.assertEqual(
            self.app.department_list.get(0, "end"),
            ("CCS - Computing", "COE - Engineering"),
        )

    def test_department_list_click_switches_department(self) -> None:
        self.db.add_department(Department("CCS", "Computing"))
        self.db.add_program("CCS", "BS IS")
        self.app.departments = self.db.load_departments()
        self.app._refresh_board()
        self.assertEqual(self.app.selected_department.get(), "COE")

        codes = self.app.department_list.get(0, "end")
        self.app.department_list.selection_clear(0, "end")
        self.app.department_list.selection_set(
            next(i for i, text in enumerate(codes) if text.startswith("CCS")))
        self.app._department_list_selected()
        self.root.update()
        self.assertEqual(self.app.selected_department.get(), "CCS")
        self.assertEqual(self.app.selected_program.get(), "BS IS")
        self.assertEqual(self.app.dept_program_label.cget("text"), "CCS | BS IS")

    def test_professor_single_click_no_longer_opens_edit_dialog(self) -> None:
        self.app.selected_department.set("COE")
        self.app._refresh_board()
        self.assertEqual(self.app.professor_list.bind("<<ListboxSelect>>"), "")
        self.assertTrue(self.app.professor_list.bind("<Double-Button-1>"))
        self.app.professor_list.selection_set(0)
        with patch.object(SchedulingApp, "open_edit_professor_dialog") as open_dialog:
            self.app.professor_list.event_generate("<<ListboxSelect>>")
            self.root.update()
        open_dialog.assert_not_called()

    def _modal_buttons(self) -> list[ttk.Button]:
        dialog = next(child for child in self.root.winfo_children() if isinstance(child, tk.Toplevel))
        frame = dialog.winfo_children()[0]
        return [child for child in frame.winfo_children() if isinstance(child, ttk.Button)]

    def test_program_single_click_selects_without_modal(self) -> None:
        self.app.selected_department.set("COE")
        self.app._refresh_board()
        self.app.program_list.selection_clear(0, "end")
        self.app.program_list.selection_set(0)
        with patch.object(SchedulingApp, "_open_program_options") as open_options:
            self.app._program_changed()
            self.root.update()
        open_options.assert_not_called()
        self.assertEqual(self.app.selected_program.get(), "BS CpE")
        self.assertEqual(
            self.app.curriculum["1st Year"]["1st Sem"], ["CS101 - Programming 1"],
        )

    def test_program_double_click_opens_options_modal(self) -> None:
        self.app.selected_department.set("COE")
        self.app._refresh_board()
        self.assertTrue(self.app.program_list.bind("<Double-Button-1>"))
        self.app.program_list.selection_set(0)
        with patch("scheduling_system.ui.messagebox.askyesno", return_value=False):
            self.app._open_program_options()
            buttons = self._modal_buttons()
            self.assertEqual(
                [b.cget("text") for b in buttons], ["Edit", "Delete", "Cancel"],
            )

    def test_program_click_rebuilds_dependents_but_keeps_list(self) -> None:
        """A program click must not destroy the program listbox, or the
        follow-up double-click can never reach the options modal."""
        self.db.add_program("COE", "BS ECE")
        self.app.departments = self.db.load_departments()
        self.app._refresh_board()
        program_list = self.app.program_list
        entries = list(self.app.program_list.get(0, "end"))
        self.app.program_list.selection_clear(0, "end")
        self.app.program_list.selection_set(entries.index("BS ECE"))
        self.app._program_changed()
        self.root.update()
        self.assertIs(self.app.program_list, program_list)
        self.assertTrue(program_list.winfo_exists())
        self.assertEqual(self.app.selected_program.get(), "BS ECE")
        self.assertEqual(self.app.dept_program_label.cget("text"), "COE | BS ECE")

    def test_professor_options_modal_offers_edit_and_delete(self) -> None:
        self.app.selected_department.set("COE")
        self.app._refresh_board()
        self.app.professor_list.selection_set(0)
        with patch("scheduling_system.ui.messagebox.askyesno", return_value=False) as ask, \
             patch.object(SchedulingApp, "open_edit_professor_dialog") as open_edit:
            self.app._open_professor_options()
            buttons = self._modal_buttons()
            self.assertEqual([b.cget("text") for b in buttons], ["Edit", "Delete", "Cancel"])
            buttons[1].invoke()
            self.assertIn("Jane Doe", ask.call_args[0][1])
            self.assertEqual([p.name for p in self.db.load_professors()], ["Jane Doe"])
            self.app._open_professor_options()
            buttons = self._modal_buttons()
            buttons[0].invoke()
            self.assertEqual(open_edit.call_count, 1)
            self.assertEqual(open_edit.call_args[0][0].name, "Jane Doe")

    def test_program_options_modal_offers_edit_and_delete(self) -> None:
        self.app.selected_department.set("COE")
        self.app._refresh_board()
        self.app.program_list.selection_set(0)
        with patch("scheduling_system.ui.messagebox.askyesno", return_value=False) as ask, \
             patch("scheduling_system.ui.simpledialog.askstring", return_value=None):
            self.app._open_program_options()
            buttons = self._modal_buttons()
            self.assertEqual([b.cget("text") for b in buttons], ["Edit", "Delete", "Cancel"])
            buttons[1].invoke()
            self.assertIn("BS CpE (COE)", ask.call_args[0][1])
            self.assertEqual(self.db.load_departments()[0].programs, ["BS CpE"])
            self.app._open_program_options()
            buttons = self._modal_buttons()
            buttons[0].invoke()
            self.assertEqual(self.db.load_departments()[0].programs, ["BS CpE"])

    def test_renamed_non_excel_file_is_rejected(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "not-excel.xlsx"
            path.write_text("This is definitely not a zip archive")
            with self.assertRaises(ValueError) as raised:
                read_xlsx(path)
        self.assertIn("not a valid Excel workbook", str(raised.exception))

    def test_entity_declared_in_workbook_part_is_rejected(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "entity.xlsx"
            write_workbook(
                path,
                sheet_xml([HEADERS_ROW, shared_cell("A2", 0)]),
                shared=["HEADER"],
            )
            from zipfile import ZipFile
            with ZipFile(path, "a") as workbook:
                workbook.writestr(
                    "xl/workbook.xml",
                    XML_DECL + '<!DOCTYPE workbook [<!ENTITY laugh "ha">]>'
                    + f'<workbook xmlns="{MAIN_NS}"><sheets/></workbook>',
                )
            with self.assertRaises(ValueError) as raised:
                read_xlsx(path)
        self.assertIn("declares entities", str(raised.exception))

    def test_utf16_entity_declaration_is_rejected(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "utf16-entity.xlsx"
            write_workbook(path, sheet_xml([HEADERS_ROW]))
            hostile = (
                '<?xml version="1.0" encoding="UTF-16"?>'
                '<!DOCTYPE workbook [<!ENTITY laugh "ha">]>'
                f'<workbook xmlns="{MAIN_NS}"><sheets/></workbook>'
            ).encode("utf-16")
            with ZipFile(path, "a") as workbook:
                workbook.writestr("xl/workbook.xml", hostile)
            with self.assertRaises(ValueError) as raised:
                read_xlsx(path)
        self.assertIn("declares entities", str(raised.exception))

    def test_bomless_utf16_entity_declaration_is_rejected(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "bomless-utf16-entity.xlsx"
            write_workbook(path, sheet_xml([HEADERS_ROW]))
            hostile = (
                '<!DOCTYPE workbook [<!ENTITY laugh "EXPANDED">]>'
                f'<workbook xmlns="{MAIN_NS}"><sheets><sheet>&laugh;</sheet></sheets></workbook>'
            ).encode("utf-16-le")
            with ZipFile(path, "a") as workbook:
                workbook.writestr("xl/workbook.xml", hostile)
            with self.assertRaises(ValueError) as raised:
                read_xlsx(path)
        self.assertIn("declares entities", str(raised.exception))

    def test_fake_encoding_declaration_in_comment_cannot_bypass_entity_rejection(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "spoofed-encoding.xlsx"
            write_workbook(path, sheet_xml([HEADERS_ROW]))
            hostile = (
                '<!-- <?xml version="1.0" encoding="utf-16le"?> -->'
                '<!DOCTYPE workbook [<!ENTITY laugh "EXPANDED">]>'
                f'<workbook xmlns="{MAIN_NS}"><sheets><sheet>&laugh;</sheet></sheets></workbook>'
            ).encode("utf-8")
            with ZipFile(path, "a") as workbook:
                workbook.writestr("xl/workbook.xml", hostile)
            with self.assertRaises(ValueError) as raised:
                read_xlsx(path)
        self.assertIn("declares entities", str(raised.exception))

    def test_oversized_workbook_part_is_rejected_before_read(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "oversized.xlsx"
            write_workbook(path, sheet_xml([HEADERS_ROW]))
            with ZipFile(path, "a") as workbook:
                workbook.writestr(
                    "xl/workbook.xml",
                    b" " * (MAX_WORKBOOK_PART_BYTES + 1),
                )
            with self.assertRaises(ValueError) as raised:
                read_xlsx(path)
        self.assertIn("exceeds the 20 MB limit", str(raised.exception))

    def test_corrupt_shared_string_reference_is_rejected(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "corrupt.xlsx"
            write_workbook(
                path,
                sheet_xml([HEADERS_ROW, shared_cell("A2", 99)]),
                shared=["HEADER"],
            )
            with self.assertRaises(ValueError) as raised:
                read_xlsx(path)
        self.assertIn("invalid shared string reference", str(raised.exception))

    def test_subject_rename_cascades_to_matching_schedules(self) -> None:
        schedule = Schedule(
            department="COE", program="BS CpE", year="1st Year", semester="1st Sem",
            subject="CS101 - Programming 1", subject_type="Lecture",
            professor="Jane Doe", day="Monday", start_minutes=420, end_minutes=480,
        )
        self.db.add_schedule(schedule)
        self.db.update_subject(
            "BS CpE", "COE", "1st Year", "1st Sem",
            "CS101 - Programming 1", "CS111", "Programming Fundamentals",
        )
        self.assertEqual(
            self.db.load_schedules()[0].subject,
            "CS111 - Programming Fundamentals",
        )

    def test_subject_rename_updates_unambiguous_legacy_row(self) -> None:
        self.db.connection.execute(
            """
            INSERT INTO schedules
                (department, program, year, semester, subject, subject_type,
                 professor, day, start_minutes, end_minutes)
            VALUES ('', ' bs cpe ', ' 1st year ', ' 1st sem ',
                    ' cs101 - programming 1 ', 'Lecture', 'Jane Doe',
                    'Monday', 420, 480)
            """
        )
        self.db.connection.commit()
        self.db.update_subject(
            "BS CpE", "COE", "1st Year", "1st Sem",
            "CS101 - Programming 1", "CS111", "Programming Fundamentals",
        )
        self.assertEqual(
            self.db.load_schedules()[0].subject,
            "CS111 - Programming Fundamentals",
        )

    def test_noncanonical_curriculum_period_does_not_crash_load(self) -> None:
        program_id = self.db.connection.execute(
            "SELECT id FROM programs WHERE name = 'BS CpE'"
        ).fetchone()[0]
        self.db.connection.execute(
            """
            INSERT INTO curricula
                (program_id, year, semester, subject, subject_code, subject_name)
            VALUES (?, '5th Year', 'Summer', 'CS500 - Capstone', 'CS500', 'Capstone')
            """,
            (program_id,),
        )
        self.db.connection.commit()
        curriculum = self.db.load_curriculum("BS CpE", "COE")
        self.assertEqual(curriculum["5th Year"]["Summer"], ["CS500 - Capstone"])

    def test_professor_without_database_id_is_not_deleted(self) -> None:
        self.app.show_notice = Mock()
        self.app.selected_department.set("COE")
        self.app.professors[0].id = None
        self.app._refresh_board()
        self.app.professor_list.selection_set(0)
        self.app.delete_selected_professor()
        self.assertEqual([professor.name for professor in self.db.load_professors()], ["Jane Doe"])
        self.app.show_notice.assert_called_once_with(
            "Could not delete professor: the record has no database ID"
        )

    def test_stale_subject_edit_raises_and_changes_nothing(self) -> None:
        with self.assertRaises(ValueError) as raised:
            self.db.update_subject(
                "BS CpE", "COE", "1st Year", "1st Sem",
                "CS101 - Wrong Name", "CS999", "Renamed",
            )
        self.assertIn("Subject not found", str(raised.exception))
        curriculum = self.db.load_curriculum("BS CpE", "COE")
        self.assertEqual(
            curriculum["1st Year"]["1st Sem"], ["CS101 - Programming 1"],
        )


if __name__ == "__main__":
    unittest.main()

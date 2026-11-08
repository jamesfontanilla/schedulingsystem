"""Isolated regression tests for user-managed rooms.

Run from the admin1 directory with: python -B -m unittest test_rooms -v
"""

import sqlite3
import tempfile
import tkinter as tk
import unittest
from pathlib import Path
from tkinter import ttk
from unittest.mock import Mock, patch

from scheduling_system.database import Database
from scheduling_system.models import Department
from scheduling_system.ui import SchedulingApp


class RoomDatabaseTests(unittest.TestCase):
    def test_rooms_start_empty_and_persist_without_defaults(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "rooms.db"
            db = Database(path)
            try:
                self.assertEqual(db.load_room_locations(), [])
                db.add_room("NORTH-WING", "Ground", "N-001")
                db.add_room("NORTH-WING", "Ground", "N-002")
                db.add_room("IK", "7", "IK-701")
                self.assertEqual(
                    db.load_room_locations(),
                    [("IK", "7"), ("NORTH-WING", "Ground")],
                )
                with self.assertRaises(sqlite3.IntegrityError):
                    db.add_room("NORTH-WING", "Ground", "N-001")
            finally:
                db.close()
            db = Database(path)
            try:
                self.assertEqual(db.load_rooms("NORTH-WING", "Ground"), ["N-001", "N-002"])
                self.assertEqual(db.load_rooms("IK", "7"), ["IK-701"])
                self.assertEqual(db.load_rooms("IL", "2"), [])
            finally:
                db.close()


class RoomUITests(unittest.TestCase):
    def setUp(self) -> None:
        try:
            self.root = tk.Tk()
        except tk.TclError as error:
            self.skipTest(f"Tk display unavailable: {error}")
        self.root.withdraw()
        self.addCleanup(self.root.destroy)
        self.db = Database(Path(":memory:"))
        self.addCleanup(self.db.close)
        with patch("scheduling_system.ui.Database", return_value=self.db):
            self.app = SchedulingApp(self.root)

    def room_widgets(self) -> tuple[ttk.Combobox, tk.Listbox]:
        frame, content = self.app.cards["room"]
        combo = next(child for child in frame.winfo_children()[0].winfo_children()
                     if isinstance(child, ttk.Combobox))
        listing = next(child for child in content.winfo_children()
                       if isinstance(child, tk.Listbox))
        return combo, listing

    def test_window_starts_fullscreen_with_window_controls(self) -> None:
        self.assertTrue(self.app.root.attributes("-fullscreen"))
        texts = [w.cget("text") for w in self._all_buttons()]
        self.assertIn("—", texts)
        self.assertIn("✕", texts)
        self.assertTrue(self.app.root.bind("<F11>"))
        self.app._toggle_fullscreen()
        self.assertFalse(self.app.root.attributes("-fullscreen"))
        self.app._toggle_fullscreen()
        self.assertTrue(self.app.root.attributes("-fullscreen"))

    def _all_buttons(self) -> list[ttk.Button]:
        def descend(widget):
            for child in widget.winfo_children():
                if isinstance(child, ttk.Button):
                    yield child
                yield from descend(child)
        return list(descend(self.app.root))

    def test_sidebar_navigation_switches_sections_without_horizontal_scrolling(self) -> None:
        self.root.attributes("-fullscreen", False)
        self.root.state("normal")
        self.root.geometry("1280x760")
        self.root.deiconify()
        self.root.update()
        self.assertFalse(hasattr(self.app, "board_hscroll"))
        self.assertEqual(len(self.app.nav_buttons), 4)
        self.assertEqual(self.app.active_section, "people")
        people, schedule, resources, data = (
            self.app.section_frames[key] for key, _label in self.app.SECTIONS
        )

        self.assertTrue(self.app.cards["department"][0].winfo_ismapped())
        self.assertTrue(self.app.cards["professor"][0].winfo_ismapped())
        self.assertFalse(self.app.cards["day"][0].winfo_ismapped())
        self.assertFalse(self.app.cards["room"][0].winfo_ismapped())
        self.assertFalse(data.winfo_ismapped())

        self.app._show_section("schedule")
        self.root.update()
        self.assertTrue(self.app.cards["day"][0].winfo_ismapped())
        self.assertTrue(self.app.cards["time"][0].winfo_ismapped())
        self.assertFalse(self.app.cards["professor"][0].winfo_ismapped())

        self.app._show_section("resources")
        self.root.update()
        for key in ("room", "subject", "subject_type"):
            self.assertTrue(self.app.cards[key][0].winfo_ismapped())
            self.assertLessEqual(
                self.app.cards[key][0].winfo_rootx() + self.app.cards[key][0].winfo_width(),
                self.root.winfo_rootx() + self.root.winfo_width(),
            )

        self.app._show_section("data")
        self.root.update()
        self.assertTrue(self.app.cards["data"][0].winfo_ismapped())
        button_texts = [button.cget("text") for button in self._all_buttons()]
        self.assertIn("IMPORT SUBJECT", button_texts)
        self.assertIn("EXPORT CURRICULUM", button_texts)
        self.assertIn("+  Department", button_texts)
        self.assertIn("+  Room", button_texts)
        # Every section stays inside the viewport at the supported minimum width.
        self.root.geometry("900x600")
        self.root.update()
        panel = self.app.content_panel
        self.assertLessEqual(
            panel.winfo_rootx() + panel.winfo_width(),
            self.root.winfo_rootx() + self.root.winfo_width(),
        )

    def test_subject_curriculum_lists_remain_visible_in_resources_section(self) -> None:
        self.db.add_department(Department("COE", "Engineering"))
        self.db.add_program("COE", "BS CpE")
        self.db.replace_curriculum(
            "BS CpE", "COE",
            {"1st Year": {
                "1st Sem": ["CPE101 - Introduction"],
                "2nd Sem": ["CPE102 - Programming"],
            }},
        )
        self.app.departments = self.db.load_departments()
        self.app.selected_department.set("COE")
        self.app.selected_program.set("BS CpE")
        self.app.selected_year.set("1st Year")
        self.root.attributes("-fullscreen", False)
        self.root.geometry("900x600")
        self.root.deiconify()
        self.app._refresh_board()
        self.app._show_section("resources")
        self.root.update()

        subject_content = self.app.cards["subject"][1]
        semester_lists = [
            child
            for section in subject_content.winfo_children()
            for child in section.winfo_children()
            if isinstance(child, tk.Listbox)
        ]
        self.assertEqual(len(semester_lists), 2)
        self.assertEqual(semester_lists[0].get(0, "end"), ("CPE101 - Introduction",))
        self.assertEqual(semester_lists[1].get(0, "end"), ("CPE102 - Programming",))
        self.assertTrue(all(listing.winfo_ismapped() for listing in semester_lists))
        self.assertTrue(all(listing.winfo_height() >= 40 for listing in semester_lists))

    def test_window_starts_maximized(self) -> None:
        self.skipTest("superseded by fullscreen startup test")

    def test_empty_board_has_no_hardcoded_locations(self) -> None:
        combo, listing = self.room_widgets()
        self.assertEqual(tuple(combo["values"]), ())
        self.assertEqual(listing.get(0, "end"), ())
        self.assertEqual(self.app.selected_floor.get(), "")
        self.assertEqual(self.app.selected_room.get(), "")

    def test_board_uses_saved_locations_and_clears_stale_room(self) -> None:
        self.db.add_room("IL", "1", "IL-101")
        self.db.add_room("IK", "7", "IK-701")
        self.db.add_room("NORTH-WING", "Ground", "N-001")
        self.app.selected_floor.set("NORTH-WING / Ground")
        self.app.selected_room.set("N-001")
        self.app._refresh_board()
        combo, listing = self.room_widgets()
        self.assertEqual(tuple(combo["values"]), ("IK / 7", "IL / 1", "NORTH-WING / Ground"))
        self.assertEqual(listing.get(0, "end"), ("N-001",))
        self.assertEqual(listing.curselection(), (0,))
        self.app.selected_floor.set("IK / 7")
        self.app._refresh_board()
        self.assertEqual(self.app.selected_room.get(), "")
        self.assertEqual(self.room_widgets()[1].get(0, "end"), ("IK-701",))

    def test_add_room_dialog_allows_custom_building_and_floor(self) -> None:
        self.app.open_room_dialog()
        dialog = next(child for child in self.root.winfo_children() if isinstance(child, tk.Toplevel))
        try:
            frame = dialog.winfo_children()[0]
            combos = [child for child in frame.winfo_children() if isinstance(child, ttk.Combobox)]
            self.assertEqual(len(combos), 2)
            for combo in combos:
                self.assertEqual(str(combo["state"]), "normal")
                self.assertEqual(tuple(combo["values"]), ())
        finally:
            dialog.destroy()

    def test_save_room_normalizes_and_selects_new_location(self) -> None:
        self.app.show_notice = Mock()
        dialog = Mock()
        self.app._save_room(
            tk.StringVar(self.root, value=" north-wing "),
            tk.StringVar(self.root, value=" Ground "),
            Mock(get=Mock(return_value=" n-001 ")),
            dialog,
        )
        self.assertEqual(self.db.load_rooms("NORTH-WING", "Ground"), ["N-001"])
        self.assertEqual(self.app.selected_floor.get(), "NORTH-WING / Ground")
        self.assertEqual(self.app.selected_room.get(), "N-001")
        self.assertEqual(self.room_widgets()[1].get(0, "end"), ("N-001",))
        dialog.destroy.assert_called_once()

    def test_invalid_and_duplicate_rooms_do_not_change_saved_rooms(self) -> None:
        self.app.show_notice = Mock()
        dialog = Mock()
        building = tk.StringVar(self.root, value="")
        floor = tk.StringVar(self.root, value="1")
        entry = Mock(get=Mock(return_value="R-101"))
        self.app._save_room(building, floor, entry, dialog)
        self.assertEqual(self.db.load_room_locations(), [])
        dialog.destroy.assert_not_called()
        building.set("IL")
        self.db.add_room("IL", "1", "R-101")
        self.app._save_room(building, floor, entry, dialog)
        self.assertEqual(self.db.load_rooms("IL", "1"), ["R-101"])
        dialog.destroy.assert_not_called()
        self.app.show_notice.assert_called_with("That room already exists on this floor")


if __name__ == "__main__":
    unittest.main()

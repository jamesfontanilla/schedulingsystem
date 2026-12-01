"""Tkinter user interface for the scheduling system."""

from __future__ import annotations

import sqlite3
import tkinter as tk
from pathlib import Path
from tkinter import filedialog, messagebox, simpledialog, ttk
from typing import Callable
from xml.etree import ElementTree

from scheduling_system.curriculum import read_xlsx, write_xlsx
from scheduling_system.database import Database
from scheduling_system.models import Department, Professor
from scheduling_system.theme import THEMES


class SchedulingApp:
    """Manage the scheduling workspace and its editable reference data."""

    THEMES = THEMES

    SECTIONS = (
        ("people", "Professors & Departments"),
        ("schedule", "Time & Day"),
        ("resources", "Rooms & Subjects"),
        ("data", "Import & Export"),
    )
    # Per-section card rows: (minsize, weight) applied in card order.
    SECTION_ROWS = {
        "people": ((180, 1), (180, 1)),
        "schedule": ((180, 1), (240, 1)),
        "resources": ((140, 2), (200, 3), (110, 1)),
    }

    def __init__(self, root: tk.Tk) -> None:
        self.root = root
        self.database = Database()
        configured = self.database.get_setting("database_path")
        if configured:
            configured_path = Path(configured)
            if configured_path != self.database.path and configured_path.exists():
                self.database.close()
                self.database = Database(configured_path)
        self.database.set_setting("database_path", str(self.database.path))
        self.theme_name = self.database.get_setting("theme", "light")
        if self.theme_name not in self.THEMES:
            self.theme_name = "light"
        self.COLORS = dict(self.THEMES[self.theme_name])

        self.root.title("Admin 1 - Scheduling Workspace")
        self.root.geometry("1280x760")
        self.root.minsize(900, 600)
        self.root.attributes("-fullscreen", True)
        self.root.bind("<F11>", self._toggle_fullscreen)
        self.root.configure(bg=self.COLORS["background"])

        self.root.protocol("WM_DELETE_WINDOW", self._close)
        self.root.bind("<Destroy>", self._cancel_notice_callback, add="+")
        self.departments = self.database.load_departments()
        self.professors = self.database.load_professors()
        self.selected_department = tk.StringVar()
        self.selected_program = tk.StringVar()
        self.selected_period = tk.StringVar(value="AM")
        self.selected_floor = tk.StringVar()
        self.selected_year = tk.StringVar(value="1st Year")
        self.selected_day = tk.StringVar()
        self.selected_time = tk.StringVar()
        self.selected_room = tk.StringVar()
        self.selected_subject_type = tk.StringVar()
        self.curriculum: dict[str, dict[str, list[str]]] = {}
        self.notice = tk.StringVar()
        self.program_filter = tk.StringVar()
        self.program_filter.trace_add("write", self._on_program_filter_changed)
        self.dept_program_label: tk.Label
        self.department_list: tk.Listbox
        self.program_list: tk.Listbox
        self.professor_list: tk.Listbox
        self.notice_after_id: str | None = None
        self.active_section = "people"
        self.cards: dict[str, tuple[ttk.Frame, ttk.Frame]] = {}
        self.section_frames: dict[str, ttk.Frame] = {}
        self.nav_buttons: dict[str, ttk.Button] = {}
        self.curriculum_summary: ttk.Label | None = None

        self._configure_styles()
        self._build_interface()
        self._refresh_board()

    def _toggle_fullscreen(self, _event: tk.Event | None = None) -> None:
        self.root.attributes("-fullscreen", not self.root.attributes("-fullscreen"))

    def _close(self) -> None:
        if self.notice_after_id:
            self.root.after_cancel(self.notice_after_id)
            self.notice_after_id = None
        self.database.close()
        self.root.destroy()

    def _cancel_notice_callback(self, event: tk.Event) -> None:
        if event.widget is self.root and self.notice_after_id:
            self.root.after_cancel(self.notice_after_id)
            self.notice_after_id = None

    def _configure_styles(self) -> None:
        style = ttk.Style()
        style.theme_use("clam")
        style.configure("TFrame", background=self.COLORS["background"])
        style.configure("Panel.TFrame", background=self.COLORS["panel"])
        style.configure("Card.TFrame", background=self.COLORS["panel"], relief="flat", borderwidth=0)
        style.configure("Header.TLabel", background=self.COLORS["panel"], font=("Segoe UI", 10, "bold"))
        style.configure("Title.TLabel", background=self.COLORS["background"], font=("Segoe UI", 30, "bold"))
        style.configure("Muted.TLabel", background=self.COLORS["panel"], foreground=self.COLORS["muted"])
        style.configure("ColumnTitle.TLabel", background=self.COLORS["header"],
                        foreground=self.COLORS["primary_dark"], font=("Segoe UI", 9, "bold"))
        style.configure("Primary.TButton", background=self.COLORS["primary"], foreground="white",
                        padding=(14, 7), font=("Segoe UI", 9, "bold"), borderwidth=0)
        style.map("Primary.TButton", background=[("active", self.COLORS["primary_hover"])])
        style.configure("Action.TButton", background=self.COLORS["button"],
                        foreground=self.COLORS["primary_dark"],
                        padding=(12, 7), font=("Segoe UI", 9, "bold"), borderwidth=0)
        style.map("Action.TButton", background=[("active", self.COLORS["accent"])])
        style.configure("Danger.TButton", foreground=self.COLORS["danger"], padding=(8, 5))
        style.configure("TButton", padding=(9, 5), font=("Segoe UI", 9),
                        background=self.COLORS["button"], foreground=self.COLORS["ink"])
        style.map("TButton", background=[("active", self.COLORS["accent"])])
        style.configure("Nav.TButton", padding=(12, 9), font=("Segoe UI", 9, "bold"),
                        background=self.COLORS["button"], foreground=self.COLORS["muted"],
                        borderwidth=0, anchor="w")
        style.map("Nav.TButton", background=[("active", self.COLORS["accent"])])
        style.configure("Nav.Active.TButton", padding=(12, 9), font=("Segoe UI", 9, "bold"),
                        background=self.COLORS["select_bg"], foreground=self.COLORS["select_fg"],
                        borderwidth=0, anchor="w")
        style.map("Nav.Active.TButton", background=[("active", self.COLORS["select_bg"])])
        style.configure("TCombobox", padding=4, font=("Segoe UI", 9),
                        fieldbackground=self.COLORS["dropdown"], background=self.COLORS["dropdown"],
                        foreground=self.COLORS["ink"])
        style.map("TCombobox",
                  fieldbackground=[("readonly", self.COLORS["dropdown"])],
                  background=[("readonly", self.COLORS["dropdown"])],
                  foreground=[("readonly", self.COLORS["ink"])])
        self.root.option_add("*TCombobox*Listbox.background", self.COLORS["dropdown"])
        self.root.option_add("*TCombobox*Listbox.foreground", self.COLORS["ink"])
        self.root.option_add("*TCombobox*Listbox.selectBackground", self.COLORS["select_bg"])
        self.root.option_add("*TCombobox*Listbox.selectForeground", self.COLORS["select_fg"])
        style.configure("TEntry", padding=6,
                        fieldbackground=self.COLORS["dropdown"], foreground=self.COLORS["ink"])
        style.configure("TLabel", background=self.COLORS["panel"], foreground=self.COLORS["ink"])
        style.configure("TCheckbutton", background=self.COLORS["panel"], foreground=self.COLORS["ink"])
        style.configure("TRadiobutton", background=self.COLORS["panel"], foreground=self.COLORS["ink"])
        style.configure("TLabelframe", background=self.COLORS["panel"], foreground=self.COLORS["ink"])
        style.configure("TLabelframe.Label", background=self.COLORS["panel"],
                        foreground=self.COLORS["ink"])

    def _apply_theme(self, theme_name: str) -> None:
        if theme_name not in self.THEMES:
            return
        self.theme_name = theme_name
        self.COLORS = dict(self.THEMES[theme_name])
        self.database.set_setting("theme", theme_name)
        self.root.configure(bg=self.COLORS["background"])
        self._configure_styles()
        self.notice_label.configure(
            bg=self.COLORS["notice_bg"], fg=self.COLORS["notice_fg"],
        )
        self._refresh_board()

    def open_settings_dialog(self) -> None:
        dialog = tk.Toplevel(self.root)
        dialog.title("Settings")
        dialog.transient(self.root)
        dialog.grab_set()
        dialog.geometry("460x340")
        self._center_dialog(dialog)
        frame = ttk.Frame(dialog, padding=22)
        frame.pack(fill="both", expand=True)
        ttk.Label(frame, text="Settings", font=("Segoe UI", 16, "bold")).pack(anchor="w")
        ttk.Label(
            frame,
            text="Theme changes apply immediately and are remembered next time you open the app.",
            style="Muted.TLabel", wraplength=380,
        ).pack(anchor="w", pady=(3, 16))
        ttk.Label(frame, text="Theme", font=("Segoe UI", 9, "bold")).pack(anchor="w")
        theme = tk.StringVar(value=self.theme_name)
        for value, label in (("light", "Light"), ("dark", "Dark")):
            ttk.Radiobutton(
                frame, text=label, value=value, variable=theme,
                command=lambda: self._apply_theme(theme.get()),
            ).pack(anchor="w", pady=(4, 0))
        ttk.Label(frame, text="Database", font=("Segoe UI", 9, "bold")).pack(anchor="w", pady=(18, 4))
        self.database_path_label = ttk.Label(
            frame, text=str(self.database.path), style="Muted.TLabel", wraplength=380,
        )
        self.database_path_label.pack(anchor="w")
        ttk.Button(
            frame, text="Change database location...",
            command=self._choose_database_location,
        ).pack(anchor="w", pady=(6, 0))
        ttk.Button(frame, text="Close", command=dialog.destroy).pack(anchor="e", pady=(18, 0))

    def _choose_database_location(self) -> None:
        directory = filedialog.askdirectory(
            title="Choose or create a folder for the database",
        )
        if not directory:
            return
        self._move_database(Path(directory))

    def _move_database(self, directory: Path) -> None:
        target = directory / "scheduling.db"
        current = self.database.path
        if target.resolve() == current.resolve():
            self.show_notice("The database is already stored in that folder")
            return
        copied = not target.exists()
        previous_pointer = self.database.get_setting("database_path")
        moved: Database | None = None
        try:
            if copied:
                self.database.snapshot_to(target)
            moved = Database(target)
            moved.set_setting("database_path", str(target))
            self.database.set_setting("database_path", str(target))
        except (OSError, sqlite3.Error, ValueError) as error:
            if moved is not None:
                try:
                    moved.close()
                except sqlite3.Error:
                    pass
            try:
                if previous_pointer is None:
                    with self.database.connection:
                        self.database.connection.execute(
                            "DELETE FROM settings WHERE key = 'database_path'"
                        )
                else:
                    self.database.set_setting("database_path", previous_pointer)
            except sqlite3.Error:
                pass
            self.show_notice(f"Could not move the database: {error}")
            return
        self.database.close()
        assert moved is not None
        self.database = moved
        self.departments = self.database.load_departments()
        self.professors = self.database.load_professors()
        self.selected_department.set("")
        self.selected_program.set("")
        self._apply_theme(self.database.get_setting("theme") or "light")
        if hasattr(self, "database_path_label") and self.database_path_label.winfo_exists():
            self.database_path_label.configure(text=str(target))
        if copied:
            self.show_notice(f"Database moved with all data to {directory}")
        else:
            self.show_notice(f"Using existing database in {directory}")

    def _build_interface(self) -> None:
        self.outer = ttk.Frame(self.root)
        self.outer.pack(fill="both", expand=True, padx=12, pady=8)

        self.header_card = ttk.Frame(self.outer, style="Card.TFrame", padding=(16, 10))
        self.header_card.pack(fill="x", pady=(0, 12))
        ttk.Label(self.header_card, text="ADMIN 1", style="ColumnTitle.TLabel").pack(
            side="left", padx=(4, 12),
        )
        ttk.Label(self.header_card, text="Reference Data Workspace",
                  style="Muted.TLabel").pack(side="left")

        window_controls = ttk.Frame(self.header_card, style="Card.TFrame")
        window_controls.pack(side="right", padx=(8, 2))
        ttk.Button(window_controls, text="—", width=3,
                   command=self.root.iconify).pack(side="left", padx=1)
        ttk.Button(window_controls, text="✕", width=3, style="Danger.TButton",
                   command=self._close).pack(side="left", padx=1)
        ttk.Button(self.header_card, text="⚙  Settings", style="Action.TButton",
                   command=self.open_settings_dialog).pack(side="right", padx=3)

        self.notice_label = tk.Label(
            self.outer, textvariable=self.notice, anchor="w",
            bg=self.COLORS["notice_bg"], fg=self.COLORS["notice_fg"],
            padx=12, pady=7, font=("Segoe UI", 9),
        )

        self.board = ttk.Frame(self.outer, style="Panel.TFrame")
        self.board.pack(fill="both", expand=True)

        self.sidebar = ttk.Frame(self.board, style="Panel.TFrame", width=210)
        self.sidebar.pack(side="left", fill="y", padx=(0, 10))
        self.sidebar.pack_propagate(False)
        ttk.Label(self.sidebar, text="NAVIGATION", style="Muted.TLabel",
                  font=("Segoe UI", 8, "bold")).pack(anchor="w", padx=12, pady=(6, 2))
        self.nav_buttons = {}
        for section_id, label in self.SECTIONS:
            button = ttk.Button(
                self.sidebar, text=label, style="Nav.TButton",
                command=lambda sid=section_id: self._show_section(sid),
            )
            button.pack(fill="x", padx=10, pady=4)
            self.nav_buttons[section_id] = button

        self.content_panel = ttk.Frame(self.board, style="Panel.TFrame")
        self.content_panel.pack(side="left", fill="both", expand=True)
        self.content_panel.rowconfigure(0, weight=1)
        self.content_panel.columnconfigure(0, weight=1)

    def _show_section(self, section_id: str) -> None:
        if section_id not in self.section_frames:
            return
        self.active_section = section_id
        for key, frame in self.section_frames.items():
            if key == section_id:
                frame.grid(row=0, column=0, sticky="nsew")
            else:
                frame.grid_remove()
        for key, button in self.nav_buttons.items():
            button.configure(
                style="Nav.Active.TButton" if key == section_id else "Nav.TButton",
            )

    def _section_frame(self, section_id: str) -> ttk.Frame:
        frame = ttk.Frame(self.content_panel, style="Panel.TFrame")
        frame.columnconfigure(0, weight=1)
        self.section_frames[section_id] = frame
        return frame

    def _section_actions(self, section: ttk.Frame,
                         commands: list[tuple[str, Callable[[], None]]]) -> None:
        row = ttk.Frame(section, style="Panel.TFrame")
        row.grid(row=0, column=0, sticky="ew", padx=4, pady=(4, 0))
        for index, (label, command) in enumerate(commands):
            ttk.Button(row, text=label, style="Action.TButton", command=command).grid(
                row=0, column=index, sticky="ew", padx=2,
            )
            row.columnconfigure(index, weight=1)

    def _place_card(self, section: ttk.Frame, card: ttk.Frame,
                    row: int, minsize: int, weight: int) -> None:
        card.grid(row=row, column=0, sticky="nsew", padx=4, pady=4)
        section.rowconfigure(row, weight=weight, minsize=minsize)

    def _column(self, title: str, key: str, parent: ttk.Frame,
                control_factory: Callable[[ttk.Frame], ttk.Widget] | None = None
                ) -> tuple[ttk.Frame, ttk.Frame]:
        frame = ttk.Frame(parent, style="Card.TFrame")
        title_row = tk.Frame(frame, background=self.COLORS["header"], height=42)
        title_row.pack(fill="x", padx=1, pady=(1, 0))
        title_row.pack_propagate(False)
        tk.Label(title_row, text=title.upper(), background=self.COLORS["header"],
                 foreground=self.COLORS["primary_dark"], font=("Segoe UI", 9, "bold"),
                 anchor="w").pack(side="left", fill="x", expand=True, padx=(11, 4))
        if control_factory is not None:
            control = control_factory(title_row)  # type: ignore
            control.pack(side="right", padx=(6, 8))
        ttk.Separator(frame, orient="horizontal").pack(fill="x")
        content = ttk.Frame(frame, style="Panel.TFrame")
        content.pack(fill="both", expand=True, padx=14, pady=14)
        self.cards[key] = (frame, content)
        return frame, content

    def _refresh_board(self) -> None:
        for child in self.content_panel.winfo_children():
            child.destroy()
        self.cards = {}
        self.section_frames = {}
        self.curriculum_summary = None
        if self.selected_department.get() not in [d.code for d in self.departments]:
            self.selected_department.set(self.departments[0].code if self.departments else "")
        department = self._active_department()
        if department and self.selected_program.get() not in department.programs:
            self.selected_program.set(department.programs[0] if department.programs else "")
        if department and self.selected_program.get():
            self.curriculum = self.database.load_curriculum(
                self.selected_program.get(), department.code
            )
        else:
            self.curriculum = {}

        self._build_people_section(department)
        self._build_schedule_section()
        self._build_resources_section()
        self._build_data_section(department)
        self._show_section(self.active_section)

    def _build_people_section(self, department: Department | None) -> None:
        section = self._section_frame("people")
        self._section_actions(section, (
            ("+  Department", self.open_department_dialog),
            ("+  Program", self.open_program_dialog),
            ("+  Professor", self.open_professor_dialog),
        ))

        def create_dept_program_label(parent: ttk.Frame) -> tk.Label:
            self.dept_program_label = tk.Label(
                parent, text=self._dept_program_text(),
                background=self.COLORS["header"],
                foreground=self.COLORS["primary_dark"],
                font=("Segoe UI", 9, "bold"),
            )
            return self.dept_program_label

        _, department_content = self._column(
            "Dept. / Prog.", "department", section, create_dept_program_label,
        )
        filter_row = ttk.Frame(department_content, style="Panel.TFrame")
        filter_row.pack(fill="x", pady=(0, 8))
        ttk.Label(filter_row, text="Filter A–Z", style="Muted.TLabel").pack(
            side="left", padx=(0, 8),
        )
        ttk.Entry(filter_row, textvariable=self.program_filter).pack(
            side="left", fill="x", expand=True,
        )

        lists_row = ttk.Frame(department_content, style="Panel.TFrame")
        lists_row.pack(fill="both", expand=True)
        lists_row.columnconfigure(0, weight=1, uniform="deptprog")
        lists_row.columnconfigure(1, weight=2, uniform="deptprog")
        lists_row.rowconfigure(1, weight=1)

        departments_frame = ttk.Frame(lists_row, style="Panel.TFrame")
        departments_frame.grid(row=0, column=0, rowspan=2, sticky="nsew", padx=(0, 8))
        ttk.Label(departments_frame, text="DEPARTMENTS", style="Muted.TLabel",
                  font=("Segoe UI", 8, "bold")).pack(anchor="w")
        self.department_list = tk.Listbox(
            departments_frame, height=12, exportselection=False, borderwidth=0,
            relief="flat", activestyle="none", background=self.COLORS["surface"],
            foreground=self.COLORS["ink"], selectbackground=self.COLORS["select_bg"],
            selectforeground=self.COLORS["select_fg"], highlightthickness=0,
            highlightcolor=self.COLORS["highlight"], font=("Segoe UI", 11),
        )
        self.department_list.pack(fill="both", expand=True)
        self.department_list.bind("<<ListboxSelect>>", self._department_list_selected)

        programs_frame = ttk.Frame(lists_row, style="Panel.TFrame")
        programs_frame.grid(row=0, column=1, rowspan=2, sticky="nsew")
        ttk.Label(programs_frame, text="PROGRAMS", style="Muted.TLabel",
                  font=("Segoe UI", 8, "bold")).pack(anchor="w")
        self.program_list = tk.Listbox(
            programs_frame, height=12, exportselection=False, borderwidth=0,
            relief="flat", activestyle="none", background=self.COLORS["surface"],
            foreground=self.COLORS["ink"], selectbackground=self.COLORS["select_bg"],
            selectforeground=self.COLORS["select_fg"], highlightthickness=0,
            highlightcolor=self.COLORS["highlight"], font=("Segoe UI", 11),
        )
        self.program_list.pack(fill="both", expand=True)
        self.program_list.bind("<<ListboxSelect>>", self._program_changed)
        self.program_list.bind("<Double-Button-1>", self._open_program_options)
        self._refresh_department_program_lists()
        self._place_card(
            section, self.cards["department"][0], 1, *self.SECTION_ROWS["people"][0],
        )

        _, professor_content = self._column("Professor", "professor", section)
        self.professor_list = tk.Listbox(
            professor_content, height=12, exportselection=False, borderwidth=0,
            relief="flat", activestyle="none", background=self.COLORS["surface"],
            foreground=self.COLORS["ink"], selectbackground=self.COLORS["select_bg"],
            selectforeground=self.COLORS["select_fg"], highlightthickness=0,
            highlightcolor=self.COLORS["highlight"], font=("Segoe UI", 11),
        )
        self.professor_list.pack(fill="both", expand=True)
        for professor in self._visible_professors():
            self.professor_list.insert("end", professor.name)
        self.professor_list.bind("<Double-Button-1>", self._open_professor_options)
        self._place_card(
            section, self.cards["professor"][0], 2, *self.SECTION_ROWS["people"][1],
        )

    def _build_schedule_section(self) -> None:
        section = self._section_frame("schedule")
        _, day_content = self._column("Day", "day", section)
        day_list = tk.Listbox(
            day_content, height=6, exportselection=False, borderwidth=0,
            relief="flat", activestyle="none", background=self.COLORS["surface"],
            foreground=self.COLORS["ink"], selectbackground=self.COLORS["select_bg"],
            selectforeground=self.COLORS["select_fg"], highlightthickness=0,
            highlightcolor=self.COLORS["highlight"], font=("Segoe UI", 11),
        )
        day_list.pack(fill="both", expand=True)
        for day in Database.DAY_ORDER:
            day_list.insert("end", day)
        if self.selected_day.get():
            day_list.selection_set(day_list.get(0, "end").index(self.selected_day.get()))
        day_list.bind("<<ListboxSelect>>", lambda _event: self._day_changed(day_list))
        self._place_card(
            section, self.cards["day"][0], 0, *self.SECTION_ROWS["schedule"][0],
        )

        def create_period_combo(parent: ttk.Frame) -> ttk.Combobox:
            combo = ttk.Combobox(
                parent, textvariable=self.selected_period, state="readonly",
                values=("AM", "PM"), width=5,
            )
            combo.bind("<<ComboboxSelected>>", lambda _event: self._refresh_board())
            return combo

        _, time_content = self._column("Time", "time", section, create_period_combo)
        time_list = tk.Listbox(
            time_content, height=12, exportselection=False, borderwidth=0,
            relief="flat", activestyle="none", background=self.COLORS["surface"],
            foreground=self.COLORS["ink"], selectbackground=self.COLORS["select_bg"],
            selectforeground=self.COLORS["select_fg"], highlightthickness=0,
            highlightcolor=self.COLORS["highlight"], font=("Segoe UI", 11),
        )
        time_list.pack(fill="both", expand=True)
        for slot in self._visible_time_slots():
            time_list.insert("end", slot)
        if self.selected_time.get() in self._visible_time_slots():
            time_list.selection_set(self._visible_time_slots().index(self.selected_time.get()))
        time_list.bind("<<ListboxSelect>>", lambda _event: self._time_changed(time_list))
        self._place_card(
            section, self.cards["time"][0], 1, *self.SECTION_ROWS["schedule"][1],
        )

    def _build_resources_section(self) -> None:
        section = self._section_frame("resources")
        self._section_actions(section, (
            ("+  Room", self.open_room_dialog),
            ("+  Subject", self.open_subject_dialog),
        ))

        locations = {
            f"{building} / {floor}": (building, floor)
            for building, floor in self.database.load_room_locations()
        }
        if self.selected_floor.get() not in locations:
            self.selected_floor.set(next(iter(locations), ""))

        def create_floor_combo(parent: ttk.Frame) -> ttk.Combobox:
            combo = ttk.Combobox(
                parent, textvariable=self.selected_floor, state="readonly",
                values=list(locations), width=10,
            )
            combo.bind("<<ComboboxSelected>>", lambda _event: self._refresh_board())
            return combo

        _, room_content = self._column("Room", "room", section, create_floor_combo)
        room_list = tk.Listbox(
            room_content, height=6, exportselection=False, borderwidth=0,
            relief="flat", activestyle="none", background=self.COLORS["surface"],
            foreground=self.COLORS["ink"], selectbackground=self.COLORS["select_bg"],
            selectforeground=self.COLORS["select_fg"], highlightthickness=0,
            highlightcolor=self.COLORS["highlight"], font=("Segoe UI", 11),
        )
        room_list.pack(fill="both", expand=True)
        location = locations.get(self.selected_floor.get())
        rooms = self.database.load_rooms(*location) if location else []
        if self.selected_room.get() not in rooms:
            self.selected_room.set("")
        for room in rooms:
            room_list.insert("end", room)
        if self.selected_room.get() in rooms:
            room_list.selection_set(rooms.index(self.selected_room.get()))
        room_list.bind("<<ListboxSelect>>", lambda _event: self._room_changed(room_list))
        if not rooms:
            ttk.Label(
                room_content, text="No rooms yet. Use + Room to add one.",
                style="Muted.TLabel", wraplength=160,
            ).pack(anchor="w", pady=(8, 0))
        self._place_card(
            section, self.cards["room"][0], 1, *self.SECTION_ROWS["resources"][0],
        )

        def create_year_combo(parent: ttk.Frame) -> ttk.Combobox:
            combo = ttk.Combobox(
                parent, textvariable=self.selected_year, state="readonly",
                values=("1st Year", "2nd Year", "3rd Year", "4th Year"), width=10,
            )
            combo.bind("<<ComboboxSelected>>", lambda _event: self._refresh_board())
            return combo

        _, subject_content = self._column("Subj.", "subject", section, create_year_combo)
        self._build_subject_content(subject_content)
        self._place_card(
            section, self.cards["subject"][0], 2, *self.SECTION_ROWS["resources"][1],
        )

        _, subject_type_content = self._column("Subj. type", "subject_type", section)
        subject_type_list = tk.Listbox(
            subject_type_content, height=2, exportselection=False, borderwidth=0,
            relief="flat", activestyle="none", background=self.COLORS["surface"],
            foreground=self.COLORS["ink"], selectbackground=self.COLORS["select_bg"],
            selectforeground=self.COLORS["select_fg"], highlightthickness=0,
            highlightcolor=self.COLORS["highlight"], font=("Segoe UI", 11),
        )
        subject_type_list.pack(fill="both", expand=True)
        for subject_type in ("Laboratory", "Lecture"):
            subject_type_list.insert("end", subject_type)
        if self.selected_subject_type.get() in subject_type_list.get(0, "end"):
            subject_type_list.selection_set(
                subject_type_list.get(0, "end").index(self.selected_subject_type.get())
            )
        subject_type_list.bind(
            "<<ListboxSelect>>",
            lambda _event: self._subject_type_changed(subject_type_list),
        )
        self._place_card(
            section, self.cards["subject_type"][0], 3, *self.SECTION_ROWS["resources"][2],
        )

    def _build_data_section(self, department: Department | None) -> None:
        section = self._section_frame("data")
        _, content = self._column("Import & Export", "data", section)
        ttk.Label(content, text="Curriculum workbook tools",
                  style="Header.TLabel").pack(anchor="w")
        ttk.Label(
            content,
            text="Import a subject curriculum from an .xlsx workbook, or export the "
                 "selected program's curriculum to an .xlsx file that can be re-imported.",
            style="Muted.TLabel", wraplength=380,
        ).pack(anchor="w", pady=(4, 12))
        ttk.Button(content, text="IMPORT SUBJECT", style="Primary.TButton",
                   command=self.import_file).pack(fill="x", pady=(0, 6))
        ttk.Button(content, text="EXPORT CURRICULUM", style="Action.TButton",
                   command=self.export_curriculum).pack(fill="x")
        total = sum(
            len(subjects)
            for semesters in self.curriculum.values()
            for subjects in semesters.values()
        )
        summary_program = (
            f"{department.code} — {self.selected_program.get()}"
            if department and self.selected_program.get() else "No program selected"
        )
        summary_text = (
            f"Selected: {summary_program} — {total} subject(s) loaded."
            if total else f"Selected: {summary_program} — no curriculum loaded yet."
        )
        self.curriculum_summary = ttk.Label(
            content, text=summary_text, style="Muted.TLabel", wraplength=380,
        )
        self.curriculum_summary.pack(anchor="w", pady=(14, 0))
        self._place_card(section, self.cards["data"][0], 0, 200, 1)

    def _build_subject_content(self, parent: ttk.Frame) -> None:
        year_data = self.curriculum.get(self.selected_year.get(), {})
        parent.columnconfigure(0, weight=1, uniform="semester")
        parent.columnconfigure(1, weight=1, uniform="semester")
        parent.rowconfigure(0, weight=1)
        for column, (semester, label) in enumerate((
            ("1st Sem", "1ST SEMESTER"), ("2nd Sem", "2ND SEMESTER"),
        )):
            section = ttk.Frame(parent, style="Panel.TFrame")
            section.grid(
                row=0, column=column, sticky="nsew",
                padx=(0, 5) if column == 0 else (5, 0),
            )
            tk.Label(
                section, text=label, anchor="w", background=self.COLORS["accent"],
                foreground=self.COLORS["primary_dark"],
                font=("Segoe UI", 8, "bold"), padx=8, pady=5,
            ).pack(fill="x")
            subjects = year_data.get(semester, [])
            if subjects:
                subject_list = tk.Listbox(
                    section, height=min(max(len(subjects), 3), 8),
                    exportselection=False, borderwidth=0, relief="flat",
                    activestyle="none", background=self.COLORS["surface"],
                    foreground=self.COLORS["ink"], selectbackground=self.COLORS["select_bg"],
                    selectforeground=self.COLORS["select_fg"],
                    highlightthickness=0,
                    font=("Segoe UI", 11),
                )
                subject_list.pack(fill="both", expand=True)
                for subject in subjects:
                    subject_list.insert("end", subject)
                subject_list.bind(
                    "<Double-Button-1>",
                    lambda _event, sem=semester, listing=subject_list:
                    self._edit_subject(sem, listing),
                )
            else:
                ttk.Label(
                    section,
                    text="Import a curriculum workbook to show subjects.",
                    style="Muted.TLabel",
                    wraplength=260,
                ).pack(anchor="w", padx=8, pady=10)

    def _edit_subject(self, semester: str, subject_list: tk.Listbox) -> None:
        selection = subject_list.curselection()
        department = self._active_department()
        if not selection or not department or not self.selected_program.get():
            return
        old_subject = subject_list.get(selection[0])
        code, name = self.database._split_subject(old_subject)
        dialog = tk.Toplevel(self.root)
        dialog.title("Edit subject")
        dialog.transient(self.root)
        dialog.grab_set()
        dialog.geometry("500x300")
        self._center_dialog(dialog)
        frame = ttk.Frame(dialog, padding=22)
        frame.pack(fill="both", expand=True)
        ttk.Label(frame, text="Edit subject", font=("Segoe UI", 16, "bold")).pack(anchor="w")
        ttk.Label(frame, text="Update the subject code and subject name.",
                  style="Muted.TLabel").pack(anchor="w", pady=(3, 18))
        ttk.Label(frame, text="Subject code", font=("Segoe UI", 9, "bold")).pack(anchor="w")
        code_entry = ttk.Entry(frame)
        code_entry.insert(0, code)
        code_entry.pack(fill="x", pady=(4, 12))
        ttk.Label(frame, text="Subject name", font=("Segoe UI", 9, "bold")).pack(anchor="w")
        name_entry = ttk.Entry(frame)
        name_entry.insert(0, name)
        name_entry.pack(fill="x", pady=(4, 18))
        buttons = ttk.Frame(frame)
        buttons.pack(fill="x")
        ttk.Button(buttons, text="Cancel", command=dialog.destroy).pack(side="right", padx=(8, 0))
        ttk.Button(
            buttons, text="Save subject", style="Primary.TButton",
            command=lambda: self._save_subject(
                semester, old_subject, code_entry, name_entry, dialog,
            ),
        ).pack(side="right")
        code_entry.focus_set()

    def _save_subject(
        self,
        semester: str,
        old_subject: str,
        code_entry: ttk.Entry,
        name_entry: ttk.Entry,
        dialog: tk.Toplevel,
    ) -> None:
        department = self._active_department()
        code = code_entry.get().strip()
        name = name_entry.get().strip()
        if not department or not self.selected_program.get() or not code or not name:
            self.show_notice("Enter both a subject code and subject name")
            return
        try:
            self.database.update_subject(
                self.selected_program.get(), department.code, self.selected_year.get(),
                semester, old_subject, code, name,
            )
        except (sqlite3.Error, ValueError) as error:
            self.show_notice(f"Could not save subject: {error}")
            return
        dialog.destroy()
        self.curriculum = self.database.load_curriculum(
            self.selected_program.get(), department.code
        )
        self._refresh_board()
        self.show_notice("Subject updated")

    def _active_department(self) -> Department | None:
        return next((d for d in self.departments if d.code == self.selected_department.get()), None)

    def _visible_professors(self) -> list[Professor]:
        department = self._active_department()
        selected_program = self.selected_program.get()
        if department and selected_program:
            key = (department.code, selected_program)
            return [professor for professor in self.professors if key in professor.programs]
        return [
            professor for professor in self.professors
            if professor.department == self.selected_department.get()
        ]

    def _visible_time_slots(self) -> list[str]:
        morning = self.selected_period.get() == "AM"
        slots = []
        for index in range(28):
            start = 7 * 60 + index * 30
            if (start < 12 * 60) == morning:
                slots.append(f"{self._format_time(start)} - {self._format_time(start + 30)}")
        return slots

    @staticmethod
    def _format_time(minutes: int) -> str:
        hour, minute = divmod(minutes, 60)
        period = "PM" if hour >= 12 else "AM"
        display_hour = hour % 12 or 12
        return f"{display_hour}:{minute:02d} {period}"

    def _dept_program_text(self) -> str:
        department = self.selected_department.get()
        program = self.selected_program.get()
        if department and program:
            return f"{department} | {program}"
        return department or "No department"

    def _on_program_filter_changed(self, *_args: object) -> None:
        self._refresh_department_program_lists()

    def _filtered_departments(self) -> list[Department]:
        text = self.program_filter.get().strip().lower()
        if not text:
            return list(self.departments)
        return [
            item for item in self.departments
            if text in item.code.lower() or text in item.name.lower()
        ]

    def _filtered_programs(self, department: Department | None) -> list[str]:
        if department is None:
            return []
        text = self.program_filter.get().strip().lower()
        if not text:
            return list(department.programs)
        return [program for program in department.programs if text in program.lower()]

    def _refresh_department_program_lists(self) -> None:
        if not (hasattr(self, "department_list") and self.department_list.winfo_exists()):
            return
        departments = self._filtered_departments()
        self.department_list.delete(0, "end")
        for item in departments:
            self.department_list.insert("end", f"{item.code} - {item.name}")
        department_code = self.selected_department.get()
        codes = [item.code for item in departments]
        if department_code in codes:
            self.department_list.selection_set(codes.index(department_code))

        department = self._active_department()
        programs = self._filtered_programs(department)
        self.program_list.delete(0, "end")
        for program in programs:
            self.program_list.insert("end", program)
        program_name = self.selected_program.get()
        if program_name in programs:
            program_index = programs.index(program_name)
            self.program_list.selection_set(program_index)
            self.program_list.activate(program_index)

    def _department_list_selected(self, _event: tk.Event | None = None) -> None:
        selection = self.department_list.curselection()
        if not selection:
            return
        code = self.department_list.get(selection[0]).split(" - ", 1)[0]
        if code == self.selected_department.get():
            return
        self.selected_department.set(code)
        self.selected_program.set("")
        self._refresh_board()

    def _program_changed(self, _event: tk.Event | None = None) -> None:
        selection = self.program_list.curselection()
        if not selection:
            return
        self.selected_program.set(self.program_list.get(selection[0]))
        self._refresh_program_dependents()

    def _refresh_program_dependents(self) -> None:
        """Rebuild only the program-dependent sections.

        The full board rebuild destroys the department/program listboxes, so a
        double-click on the program list never reaches the options modal —
        the first click recreates the widget before the second one lands.
        """
        department = self._active_department()
        if department and self.selected_program.get():
            self.curriculum = self.database.load_curriculum(
                self.selected_program.get(), department.code
            )
        else:
            self.curriculum = {}
        for key in ("resources", "data"):
            frame = self.section_frames.get(key)
            if frame is not None and frame.winfo_exists():
                frame.destroy()
        self.curriculum_summary = None
        self._build_resources_section()
        self._build_data_section(department)
        if hasattr(self, "dept_program_label") and self.dept_program_label.winfo_exists():
            self.dept_program_label.configure(text=self._dept_program_text())
        self._show_section(self.active_section)

    def _day_changed(self, day_list: tk.Listbox) -> None:
        selection = day_list.curselection()
        if selection:
            self.selected_day.set(day_list.get(selection[0]))

    def _time_changed(self, time_list: tk.Listbox) -> None:
        selection = time_list.curselection()
        if selection:
            self.selected_time.set(time_list.get(selection[0]))

    def _room_changed(self, room_list: tk.Listbox) -> None:
        selection = room_list.curselection()
        if selection:
            self.selected_room.set(room_list.get(selection[0]))

    def _subject_type_changed(self, subject_type_list: tk.Listbox) -> None:
        selection = subject_type_list.curselection()
        if selection:
            self.selected_subject_type.set(subject_type_list.get(selection[0]))

    def show_notice(self, message: str) -> None:
        self.notice.set(message)
        if not self.notice_label.winfo_ismapped():
            self.notice_label.pack(fill="x", pady=(0, 12), before=self.board)
        if self.notice_after_id:
            self.root.after_cancel(self.notice_after_id)
        self.notice_after_id = self.root.after(3000, self._hide_notice)

    def _hide_notice(self) -> None:
        self.notice.set("")
        self.notice_label.pack_forget()
        self.notice_after_id = None

    def _center_dialog(self, dialog: tk.Toplevel) -> None:
        dialog.update_idletasks()
        x = self.root.winfo_rootx() + (self.root.winfo_width() - dialog.winfo_width()) // 2
        y = self.root.winfo_rooty() + (self.root.winfo_height() - dialog.winfo_height()) // 2
        dialog.geometry(f"+{max(x, 0)}+{max(y, 0)}")

    def export_curriculum(self) -> None:
        department = self._active_department()
        program = self.selected_program.get()
        if not department or not program or not self.curriculum:
            self.show_notice(
                "Select a department and program with a curriculum to export"
            )
            return
        path = filedialog.asksaveasfilename(
            title="Export curriculum workbook",
            defaultextension=".xlsx",
            initialfile=f"{program.replace(' ', '_')}_curriculum.xlsx",
            filetypes=[("Excel workbook", "*.xlsx")],
        )
        if not path:
            return
        try:
            write_xlsx(Path(path), self.curriculum)
        except OSError as error:
            self.show_notice(f"Could not export curriculum: {error}")
            return
        self.show_notice(f"Curriculum exported to {Path(path).name}")

    def import_file(self) -> None:
        program_options = [
            f"{department.code} — {program}"
            for department in self.departments
            for program in department.programs
        ]
        if not program_options:
            self._open_first_curriculum_import()
            return
        dialog = tk.Toplevel(self.root)
        dialog.title("Import subject curriculum")
        dialog.transient(self.root)
        dialog.grab_set()
        dialog.geometry("560x300")
        self._center_dialog(dialog)
        frame = ttk.Frame(dialog, padding=22)
        frame.pack(fill="both", expand=True)
        ttk.Label(frame, text="Import subject curriculum",
                  font=("Segoe UI", 16, "bold")).pack(anchor="w")
        ttk.Label(
            frame, text="Choose the program that owns this curriculum.",
            style="Muted.TLabel",
        ).pack(anchor="w", pady=(3, 18))
        ttk.Label(frame, text="Program", font=("Segoe UI", 9, "bold")).pack(anchor="w")
        selected_option = next(
            (option for option in program_options
             if option == f"{self.selected_department.get()} — {self.selected_program.get()}"),
            program_options[0],
        )
        program = tk.StringVar(value=selected_option)
        ttk.Combobox(frame, textvariable=program, state="readonly",
                     values=program_options).pack(fill="x", pady=(4, 20))
        buttons = ttk.Frame(frame)
        buttons.pack(fill="x")
        ttk.Button(buttons, text="Cancel", command=dialog.destroy).pack(side="right", padx=(8, 0))
        ttk.Button(
            buttons, text="Choose XLSX", style="Primary.TButton",
            command=lambda: self._choose_curriculum_file(program, dialog),
        ).pack(side="right")

    def _open_first_curriculum_import(self) -> None:
        """Collect the owner details needed to import into a blank database."""
        dialog = tk.Toplevel(self.root)
        dialog.title("Import first curriculum")
        dialog.transient(self.root)
        dialog.grab_set()
        dialog.geometry("560x460")
        self._center_dialog(dialog)
        frame = ttk.Frame(dialog, padding=22)
        frame.pack(fill="both", expand=True)
        ttk.Label(frame, text="Import first curriculum",
                  font=("Segoe UI", 16, "bold")).pack(anchor="w")
        ttk.Label(
            frame,
            text=("This database has no programs yet. Enter the department and "
                  "program that own this Excel curriculum."),
            style="Muted.TLabel", wraplength=490,
        ).pack(anchor="w", pady=(3, 18))
        fields = (
            ("Department code", self.selected_department.get().strip().upper()),
            ("Department name", ""),
            ("Program name", self.selected_program.get().strip()),
        )
        entries: list[ttk.Entry] = []
        for label, value in fields:
            ttk.Label(frame, text=label, font=("Segoe UI", 9, "bold")).pack(anchor="w")
            entry = ttk.Entry(frame)
            entry.insert(0, value)
            entry.pack(fill="x", pady=(4, 12))
            entries.append(entry)
        buttons = ttk.Frame(frame)
        buttons.pack(fill="x", pady=(8, 0))
        ttk.Button(buttons, text="Cancel", command=dialog.destroy).pack(
            side="right", padx=(8, 0)
        )
        ttk.Button(
            buttons, text="Choose XLSX", style="Primary.TButton",
            command=lambda: self._choose_first_curriculum_file(
                entries[0], entries[1], entries[2], dialog,
            ),
        ).pack(side="right")
        entries[0].focus_set()

    def _choose_curriculum_file(self, program: tk.StringVar, dialog: tk.Toplevel) -> None:
        path = filedialog.askopenfilename(
            parent=dialog,
            filetypes=[("Excel workbook", "*.xlsx"), ("All files", "*.*")],
        )
        if not path:
            return
        if Path(path).suffix.lower() != ".xlsx":
            self.show_notice("Please select an XLSX curriculum workbook")
            return
        try:
            curriculum = read_xlsx(Path(path))
            department_code, program_name = [part.strip() for part in program.get().split("—", 1)]
            total = self.database.replace_curriculum(program_name, department_code, curriculum)
        except (OSError, KeyError, ValueError, TypeError, sqlite3.Error, ElementTree.ParseError) as error:
            self.show_notice(f"Could not read workbook: {error}")
            return
        if total == 0:
            self.show_notice("No curriculum subjects were found in that workbook")
            return
        dialog.destroy()
        self.selected_department.set(department_code)
        self.selected_program.set(program_name)
        self.curriculum = curriculum
        self._refresh_board()
        self.show_notice(f"Imported {total} subjects from {Path(path).name}")

    def _choose_first_curriculum_file(
        self,
        department_code_entry: ttk.Entry,
        department_name_entry: ttk.Entry,
        program_name_entry: ttk.Entry,
        dialog: tk.Toplevel,
    ) -> None:
        department_code = department_code_entry.get().strip().upper()
        department_name = department_name_entry.get().strip()
        program_name = program_name_entry.get().strip()
        existing_department = next(
            (item for item in self.departments if item.code == department_code), None
        )
        if not department_code or not program_name:
            self.show_notice("Enter a department code and program name")
            return
        if existing_department is None and not department_name:
            self.show_notice("Enter the department name for the new department")
            return
        if existing_department and program_name in existing_department.programs:
            self.show_notice("That program already exists in this department")
            return

        path = filedialog.askopenfilename(
            parent=dialog,
            filetypes=[("Excel workbook", "*.xlsx"), ("All files", "*.*")],
        )
        if not path:
            return
        if Path(path).suffix.lower() != ".xlsx":
            self.show_notice("Please select an XLSX curriculum workbook")
            return
        try:
            curriculum = read_xlsx(Path(path))
            total = self.database.import_program_curriculum(
                department_code, department_name, program_name, curriculum,
            )
        except (OSError, KeyError, ValueError, TypeError, sqlite3.Error,
                ElementTree.ParseError) as error:
            self.show_notice(f"Could not import workbook: {error}")
            return
        if total == 0:
            self.show_notice("No curriculum subjects were found in that workbook")
            return
        dialog.destroy()
        self.departments = self.database.load_departments()
        self.professors = self.database.load_professors()
        self.selected_department.set(department_code)
        self.selected_program.set(program_name)
        self.curriculum = curriculum
        self._refresh_board()
        self.show_notice(
            f"Created {department_code} / {program_name} and imported {total} subjects"
        )

    def open_room_dialog(self) -> None:
        dialog = tk.Toplevel(self.root)
        dialog.title("Add room")
        dialog.transient(self.root)
        dialog.grab_set()
        dialog.geometry("500x430")
        self._center_dialog(dialog)
        dialog.minsize(500, 430)
        frame = ttk.Frame(dialog, padding=(28, 24))
        frame.pack(fill="both", expand=True)
        ttk.Label(frame, text="Add room", font=("Segoe UI", 20, "bold")).pack(anchor="w")
        ttk.Label(frame, text="Add a room to a building floor.", style="Muted.TLabel").pack(
            anchor="w", pady=(4, 26)
        )
        locations = self.database.load_room_locations()
        active_location = next(
            (location for location in locations
             if f"{location[0]} / {location[1]}" == self.selected_floor.get()),
            ("", ""),
        )
        ttk.Label(frame, text="Building", font=("Segoe UI", 9, "bold")).pack(anchor="w")
        building = tk.StringVar(value=active_location[0])
        ttk.Combobox(
            frame, textvariable=building,
            values=sorted({item[0] for item in locations}),
        ).pack(fill="x", pady=(6, 18), ipady=3)
        ttk.Label(frame, text="Floor", font=("Segoe UI", 9, "bold")).pack(anchor="w")
        floor = tk.StringVar(value=active_location[1])
        ttk.Combobox(
            frame, textvariable=floor,
            values=sorted({item[1] for item in locations}),
        ).pack(fill="x", pady=(6, 18), ipady=3)
        ttk.Label(frame, text="Room code", font=("Segoe UI", 9, "bold")).pack(anchor="w")
        room = ttk.Entry(frame)
        room.pack(fill="x", pady=(6, 26), ipady=5)
        buttons = ttk.Frame(frame)
        buttons.pack(fill="x")
        ttk.Button(buttons, text="Cancel", width=12,
                   command=dialog.destroy).pack(side="right", padx=(10, 0), ipady=4)
        ttk.Button(
            buttons, text="Add room", style="Primary.TButton", width=12,
            command=lambda: self._save_room(building, floor, room, dialog),
        ).pack(side="right", ipady=4)

    def _save_room(
        self, building: tk.StringVar, floor: tk.StringVar,
        room_entry: ttk.Entry, dialog: tk.Toplevel,
    ) -> None:
        building_code = building.get().strip().upper()
        floor_name = floor.get().strip()
        room = room_entry.get().strip().upper()
        if not building_code or not floor_name or not room:
            self.show_notice("Enter a building, floor, and room code")
            return
        try:
            self.database.add_room(building_code, floor_name, room)
        except sqlite3.IntegrityError:
            self.show_notice("That room already exists on this floor")
            return
        except sqlite3.Error as error:
            self.show_notice(f"Could not save room: {error}")
            return
        dialog.destroy()
        self.selected_floor.set(f"{building_code} / {floor_name}")
        self.selected_room.set(room)
        self._refresh_board()
        self.show_notice(f"Room {room} added")

    def open_subject_dialog(self) -> None:
        program_options = [
            f"{department.code} — {program}"
            for department in self.departments
            for program in department.programs
        ]
        if not program_options:
            self.show_notice("Create a department and program before adding a subject")
            return
        dialog = tk.Toplevel(self.root)
        dialog.title("Add subject")
        dialog.transient(self.root)
        dialog.grab_set()
        dialog.geometry("560x470")
        self._center_dialog(dialog)
        frame = ttk.Frame(dialog, padding=22)
        frame.pack(fill="both", expand=True)
        ttk.Label(frame, text="Add subject", font=("Segoe UI", 16, "bold")).pack(anchor="w")
        ttk.Label(frame, text="Add a subject directly to a program curriculum.",
                  style="Muted.TLabel").pack(anchor="w", pady=(3, 18))
        ttk.Label(frame, text="Program", font=("Segoe UI", 9, "bold")).pack(anchor="w")
        selected = tk.StringVar(value=(
            f"{self.selected_department.get()} — {self.selected_program.get()}"
            if self.selected_program.get() else program_options[0]
        ))
        ttk.Combobox(frame, textvariable=selected, state="readonly",
                     values=program_options).pack(fill="x", pady=(4, 12))
        row = ttk.Frame(frame)
        row.pack(fill="x")
        ttk.Label(row, text="Year", font=("Segoe UI", 9, "bold")).grid(row=0, column=0, sticky="w")
        ttk.Label(row, text="Semester", font=("Segoe UI", 9, "bold")).grid(row=0, column=1, sticky="w", padx=(12, 0))
        year = tk.StringVar(value=self.selected_year.get())
        semester = tk.StringVar(value="1st Sem")
        ttk.Combobox(row, textvariable=year, state="readonly",
                     values=("1st Year", "2nd Year", "3rd Year", "4th Year"),
                     width=18).grid(row=1, column=0, sticky="ew", pady=(4, 12))
        ttk.Combobox(row, textvariable=semester, state="readonly",
                     values=("1st Sem", "2nd Sem"), width=14).grid(row=1, column=1, sticky="ew", padx=(12, 0), pady=(4, 12))
        ttk.Label(frame, text="Subject code", font=("Segoe UI", 9, "bold")).pack(anchor="w")
        code = ttk.Entry(frame)
        code.pack(fill="x", pady=(4, 12))
        ttk.Label(frame, text="Subject name", font=("Segoe UI", 9, "bold")).pack(anchor="w")
        name = ttk.Entry(frame)
        name.pack(fill="x", pady=(4, 18))
        buttons = ttk.Frame(frame)
        buttons.pack(fill="x")
        ttk.Button(buttons, text="Cancel", command=dialog.destroy).pack(side="right", padx=(8, 0))
        ttk.Button(
            buttons, text="Add subject", style="Primary.TButton",
            command=lambda: self._save_manual_subject(
                selected, year, semester, code, name, dialog,
            ),
        ).pack(side="right")
        code.focus_set()

    def _save_manual_subject(
        self, selected: tk.StringVar, year: tk.StringVar, semester: tk.StringVar,
        code_entry: ttk.Entry, name_entry: ttk.Entry, dialog: tk.Toplevel,
    ) -> None:
        code = code_entry.get().strip()
        name = name_entry.get().strip()
        if not code or not name:
            self.show_notice("Enter both a subject code and subject name")
            return
        try:
            department, program = [part.strip() for part in selected.get().split("—", 1)]
            self.database.add_subject(program, department, year.get(), semester.get(), code, name)
        except sqlite3.IntegrityError:
            self.show_notice("That subject already exists in this curriculum")
            return
        except (sqlite3.Error, ValueError) as error:
            self.show_notice(f"Could not save subject: {error}")
            return
        dialog.destroy()
        self.selected_department.set(department)
        self.selected_program.set(program)
        self.curriculum = self.database.load_curriculum(program, department)
        self._refresh_board()
        self.show_notice(f"{code} added to {program}")

    def open_department_dialog(self) -> None:
        dialog = tk.Toplevel(self.root)
        dialog.title("Add department")
        dialog.transient(self.root)
        dialog.grab_set()
        dialog.geometry("520x300")
        self._center_dialog(dialog)
        frame = ttk.Frame(dialog, padding=20)
        frame.pack(fill="both", expand=True)
        ttk.Label(frame, text="Add department", font=("Segoe UI", 16, "bold")).pack(anchor="w")
        ttk.Label(frame, text="Departments are shared across the scheduling workspace.", style="Muted.TLabel").pack(anchor="w", pady=(3, 18))

        fields = ttk.Frame(frame)
        fields.pack(fill="x")
        ttk.Label(fields, text="Code").grid(row=0, column=0, sticky="w")
        ttk.Label(fields, text="Department name").grid(row=0, column=1, sticky="w", padx=8)
        code = ttk.Entry(fields, width=14)
        name = ttk.Entry(fields, width=38)
        code.grid(row=1, column=0, sticky="ew")
        name.grid(row=1, column=1, sticky="ew", padx=8)
        fields.columnconfigure(1, weight=1)
        ttk.Button(fields, text="Add Dept.", command=lambda: self._add_department(code, name, dialog)).grid(row=1, column=2)
        ttk.Button(frame, text="Close", command=dialog.destroy).pack(anchor="e", pady=(28, 0))

    def open_program_dialog(self) -> None:
        dialog = tk.Toplevel(self.root)
        dialog.title("Add program")
        dialog.transient(self.root)
        dialog.grab_set()
        dialog.geometry("500x300")
        self._center_dialog(dialog)
        frame = ttk.Frame(dialog, padding=22)
        frame.pack(fill="both", expand=True)
        ttk.Label(frame, text="Add program", font=("Segoe UI", 16, "bold")).pack(anchor="w")
        ttk.Label(frame, text="Add a program to an existing department.", style="Muted.TLabel").pack(
            anchor="w", pady=(3, 20)
        )
        ttk.Label(frame, text="Department", font=("Segoe UI", 9, "bold")).pack(anchor="w")
        department = tk.StringVar(value=self.selected_department.get())
        combo = ttk.Combobox(
            frame, textvariable=department, state="readonly",
            values=[d.code for d in self.departments],
        )
        combo.pack(fill="x", pady=(5, 14))
        if not department.get() and self.departments:
            department.set(self.departments[0].code)
        ttk.Label(frame, text="Program name", font=("Segoe UI", 9, "bold")).pack(anchor="w")
        program = ttk.Entry(frame)
        program.pack(fill="x", pady=(5, 0))
        buttons = ttk.Frame(frame)
        buttons.pack(fill="x", pady=(24, 0))
        ttk.Button(buttons, text="Cancel", command=dialog.destroy).pack(side="right", padx=(8, 0))
        ttk.Button(
            buttons, text="Add program", style="Primary.TButton",
            command=lambda: self._add_program(program, department, dialog),
        ).pack(side="right")
        program.focus_set()

    def _add_department(self, code_entry: ttk.Entry, name_entry: ttk.Entry, dialog: tk.Toplevel) -> None:
        code = code_entry.get().strip().upper()
        name = name_entry.get().strip()
        if not code or not name or any(d.code == code for d in self.departments):
            self.show_notice("Enter a unique department code and name")
            return
        department = Department(code, name)
        try:
            self.database.add_department(department)
        except sqlite3.Error as error:
            self.show_notice(f"Could not save department: {error}")
            return
        self.departments = self.database.load_departments()
        self.selected_department.set(code)
        self.selected_program.set("")
        self._refresh_board()
        code_entry.delete(0, "end")
        name_entry.delete(0, "end")
        self.show_notice(f"{code} department added")

    def _add_program(self, entry: ttk.Entry, department_code: tk.StringVar,
                     dialog: tk.Toplevel) -> None:
        department = next(
            (item for item in self.departments if item.code == department_code.get()),
            None,
        )
        program = entry.get().strip()
        if not department or not program or program in department.programs:
            self.show_notice("Enter a unique program for the selected department")
            return
        try:
            self.database.add_program(department.code, program)
        except sqlite3.Error as error:
            self.show_notice(f"Could not save program: {error}")
            return
        self.departments = self.database.load_departments()
        self.selected_department.set(department.code)
        self.selected_program.set(program)
        dialog.destroy()
        self._refresh_board()
        self.show_notice(f"{program} added to {department.code}")

    def open_professor_dialog(self) -> None:
        dialog = tk.Toplevel(self.root)
        dialog.title("Add professor")
        dialog.transient(self.root)
        dialog.grab_set()
        dialog.geometry("560x560")
        self._center_dialog(dialog)
        frame = ttk.Frame(dialog, padding=20)
        frame.pack(fill="both", expand=True)
        ttk.Label(frame, text="Add professor", font=("Segoe UI", 16, "bold")).pack(anchor="w")
        ttk.Label(
            frame,
            text="Choose a home department, then assign programs from any department.",
            style="Muted.TLabel",
        ).pack(anchor="w", pady=(3, 18))
        ttk.Label(frame, text="Professor name").pack(anchor="w")
        name = ttk.Entry(frame)
        name.pack(fill="x", pady=(4, 12))
        ttk.Label(frame, text="Department").pack(anchor="w")
        department = tk.StringVar(value=self.selected_department.get())
        combo = ttk.Combobox(frame, textvariable=department, state="readonly",
                             values=[d.code for d in self.departments])
        combo.pack(fill="x", pady=(4, 12))
        programs_frame = ttk.LabelFrame(frame, text="Programs", padding=8)
        programs_frame.pack(fill="both", expand=True)
        checks: dict[tuple[str, str], tk.BooleanVar] = {}

        def rebuild_checks(_event: tk.Event | None = None) -> None:
            for child in programs_frame.winfo_children():
                child.destroy()
            checks.clear()
            programs = [
                (item.code, program)
                for item in self.departments
                for program in item.programs
            ]
            if programs:
                for department_code, program in programs:
                    value = tk.BooleanVar()
                    checks[(department_code, program)] = value
                    ttk.Checkbutton(
                        programs_frame,
                        text=f"{department_code} — {program}",
                        variable=value,
                    ).pack(anchor="w")
            else:
                ttk.Label(
                    programs_frame, text="Create at least one program first.",
                    style="Muted.TLabel",
                ).pack(anchor="w")

        combo.bind("<<ComboboxSelected>>", rebuild_checks)
        rebuild_checks()
        buttons = ttk.Frame(frame)
        buttons.pack(fill="x", pady=(14, 0))
        ttk.Button(buttons, text="Cancel", command=dialog.destroy).pack(side="right", padx=(8, 0))
        ttk.Button(buttons, text="Add Prof.", style="Primary.TButton",
                   command=lambda: self._save_professor(name, department, checks, dialog)).pack(side="right")

    def _save_professor(self, name_entry: ttk.Entry, department: tk.StringVar,
                        checks: dict[tuple[str, str], tk.BooleanVar], dialog: tk.Toplevel) -> None:
        name = name_entry.get().strip()
        programs = [key for key, value in checks.items() if value.get()]
        if not name or not department.get() or not programs:
            self.show_notice("Enter a professor name, department, and at least one program")
            return
        professor = Professor(name, department.get(), programs)
        try:
            self.database.add_professor(professor)
        except (sqlite3.Error, ValueError) as error:
            self.show_notice(f"Could not save professor: {error}")
            return
        self.professors = self.database.load_professors()
        dialog.destroy()
        self._refresh_board()
        self.show_notice(f"{name} assigned to {len(programs)} program{'s' if len(programs) != 1 else ''}")

    def _open_professor_options(self, _event: tk.Event | None = None) -> None:
        selection = self.professor_list.curselection()
        if not selection:
            return
        professor = self._visible_professors()[selection[0]]
        dialog = tk.Toplevel(self.root)
        dialog.title("Professor options")
        dialog.transient(self.root)
        dialog.grab_set()
        dialog.geometry("320x250")
        self._center_dialog(dialog)
        frame = ttk.Frame(dialog, padding=24)
        frame.pack(fill="both", expand=True)
        ttk.Label(frame, text=professor.name, font=("Segoe UI", 14, "bold")).pack(anchor="w")
        ttk.Label(
            frame, text=f"{professor.department} — choose an action.",
            style="Muted.TLabel",
        ).pack(anchor="w", pady=(2, 16))
        ttk.Button(
            frame, text="Edit", style="Action.TButton",
            command=lambda: (dialog.destroy(), self.open_edit_professor_dialog(professor)),
        ).pack(fill="x", pady=(0, 8))
        ttk.Button(
            frame, text="Delete", style="Danger.TButton",
            command=lambda: (dialog.destroy(), self.delete_selected_professor()),
        ).pack(fill="x", pady=(0, 8))
        ttk.Button(frame, text="Cancel", command=dialog.destroy).pack(fill="x")

    def _open_program_options(self, _event: tk.Event | None = None) -> None:
        department = self._active_department()
        selection = self.program_list.curselection()
        if not department or not selection:
            return
        program = self.program_list.get(selection[0])
        dialog = tk.Toplevel(self.root)
        dialog.title("Program options")
        dialog.transient(self.root)
        dialog.grab_set()
        dialog.geometry("320x250")
        self._center_dialog(dialog)
        frame = ttk.Frame(dialog, padding=24)
        frame.pack(fill="both", expand=True)
        ttk.Label(frame, text=program, font=("Segoe UI", 14, "bold")).pack(anchor="w")
        ttk.Label(
            frame, text=f"{department.code} — choose an action.",
            style="Muted.TLabel",
        ).pack(anchor="w", pady=(2, 16))
        ttk.Button(
            frame, text="Edit", style="Action.TButton",
            command=lambda: (dialog.destroy(), self.edit_selected_program()),
        ).pack(fill="x", pady=(0, 8))
        ttk.Button(
            frame, text="Delete", style="Danger.TButton",
            command=lambda: (dialog.destroy(), self.delete_selected_program()),
        ).pack(fill="x", pady=(0, 8))
        ttk.Button(frame, text="Cancel", command=dialog.destroy).pack(fill="x")

    def open_edit_professor_dialog(self, professor: Professor) -> None:
        dialog = tk.Toplevel(self.root)
        dialog.title("Edit professor")
        dialog.transient(self.root)
        dialog.grab_set()
        dialog.geometry("500x500")
        self._center_dialog(dialog)
        frame = ttk.Frame(dialog, padding=22)
        frame.pack(fill="both", expand=True)
        ttk.Label(frame, text="Edit professor", font=("Segoe UI", 16, "bold")).pack(anchor="w")
        ttk.Label(
            frame, text="Change the name and assign programs from any department.",
            style="Muted.TLabel",
        ).pack(anchor="w", pady=(3, 18))
        ttk.Label(frame, text="Professor name", font=("Segoe UI", 9, "bold")).pack(anchor="w")
        name = ttk.Entry(frame)
        name.insert(0, professor.name)
        name.pack(fill="x", pady=(5, 14))
        ttk.Label(frame, text="Department", font=("Segoe UI", 9, "bold")).pack(anchor="w")
        ttk.Label(
            frame, text=professor.department, style="Muted.TLabel",
        ).pack(anchor="w", pady=(5, 14))
        programs_frame = ttk.LabelFrame(frame, text="Assigned programs", padding=10)
        programs_frame.pack(fill="both", expand=True)
        checks: dict[tuple[str, str], tk.BooleanVar] = {}
        programs = [
            (item.code, program)
            for item in self.departments
            for program in item.programs
        ]
        if programs:
            for department_code, program in programs:
                value = tk.BooleanVar(value=(department_code, program) in professor.programs)
                checks[(department_code, program)] = value
                ttk.Checkbutton(
                    programs_frame,
                    text=f"{department_code} — {program}",
                    variable=value,
                ).pack(anchor="w", pady=2)
        buttons = ttk.Frame(frame)
        buttons.pack(fill="x", pady=(18, 0))
        ttk.Button(buttons, text="Cancel", command=dialog.destroy).pack(
            side="right", padx=(8, 0)
        )
        ttk.Button(
            buttons, text="Save changes", style="Primary.TButton",
            command=lambda: self._save_professor_changes(
                professor, name, checks, dialog,
            ),
        ).pack(side="right")
        name.focus_set()

    def _find_department(self, code: str) -> Department | None:
        return next((item for item in self.departments if item.code == code), None)

    def _save_professor_changes(
        self,
        professor: Professor,
        name_entry: ttk.Entry,
        checks: dict[tuple[str, str], tk.BooleanVar],
        dialog: tk.Toplevel,
    ) -> None:
        name = name_entry.get().strip()
        programs = [key for key, value in checks.items() if value.get()]
        if not name or not programs:
            self.show_notice("Enter a professor name and select at least one program")
            return
        if professor.id is None:
            return
        updated = Professor(name, professor.department, programs)
        try:
            self.database.update_professor(professor.id, updated)
        except (sqlite3.Error, ValueError) as error:
            self.show_notice(f"Could not save professor: {error}")
            return
        self.professors = self.database.load_professors()
        dialog.destroy()
        self._refresh_board()
        self.show_notice("Professor updated")

    def delete_selected_professor(self) -> None:
        selection = self.professor_list.curselection()
        if not selection:
            return
        professor = self._visible_professors()[selection[0]]
        if professor.id is None:
            self.show_notice("Could not delete professor: the record has no database ID")
            return
        assignments = len(professor.programs)
        if not messagebox.askyesno(
            "Delete professor",
            "This will permanently delete:\n\n"
            f"• Professor: {professor.name} ({professor.department})\n"
            f"• {assignments} program assignment{'s' if assignments != 1 else ''}",
            icon="warning",
            parent=self.root,
        ):
            return
        try:
            self.database.delete_professor(professor.id)
        except (sqlite3.Error, ValueError) as error:
            self.show_notice(f"Could not delete professor: {error}")
            return
        self.professors = self.database.load_professors()
        self._refresh_board()
        self.show_notice(
            f"Deleted {professor.name} and "
            f"{assignments} program assignment{'s' if assignments != 1 else ''}"
        )

    def edit_selected_program(self) -> None:
        department = self._active_department()
        selection = self.program_list.curselection()
        if not department or not selection:
            return
        old_name = self.program_list.get(selection[0])
        new_name = simpledialog.askstring("Edit program name", "Program name:", initialvalue=old_name, parent=self.root)
        if not new_name or not new_name.strip() or new_name.strip() == old_name:
            return
        new_name = new_name.strip()
        if new_name in department.programs:
            self.show_notice("That program already exists in this department")
            return
        try:
            self.database.rename_program(department.code, old_name, new_name)
        except sqlite3.Error as error:
            self.show_notice(f"Could not save program: {error}")
            return
        self.departments = self.database.load_departments()
        self.professors = self.database.load_professors()
        if self.selected_program.get() == old_name:
            self.selected_program.set(new_name)
        self._refresh_board()
        self.show_notice("Program updated")

    def delete_selected_program(self) -> None:
        department = self._active_department()
        selection = self.program_list.curselection()
        if not department or not selection:
            return
        program = self.program_list.get(selection[0])
        summary = self.database.load_program_summary(department.code, program)
        subjects = summary["subjects"]
        assignments = summary["assignments"]
        details = [f"• Program: {program} ({department.code})"]
        if subjects:
            details.append(
                f"• All {subjects} curriculum subject{'s' if subjects != 1 else ''}"
            )
        if assignments:
            details.append(
                f"• {assignments} professor program assignment{'s' if assignments != 1 else ''}"
            )
        if not messagebox.askyesno(
            "Delete program",
            "This will permanently delete:\n\n" + "\n".join(details),
            icon="warning",
            parent=self.root,
        ):
            return
        try:
            self.database.delete_program(department.code, program)
        except sqlite3.Error as error:
            self.show_notice(f"Could not delete program: {error}")
            return
        self.departments = self.database.load_departments()
        self.professors = self.database.load_professors()
        if self.selected_program.get() == program:
            self.selected_program.set("")
        self._refresh_board()
        removed = f"Deleted {program} ({department.code})"
        if subjects:
            removed += f" and {subjects} curriculum subject{'s' if subjects != 1 else ''}"
        self.show_notice(removed)

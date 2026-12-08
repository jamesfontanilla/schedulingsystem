"""Tkinter interface for Admin 2: assign schedule entries built in Admin 1."""

from __future__ import annotations

import re
import sqlite3
import tkinter as tk
import webbrowser
from datetime import datetime
from html import escape
from pathlib import Path
from tkinter import filedialog, messagebox, ttk
from xml.etree import ElementTree

from admin2_app.professor_pdf import (
    FPDFException,
    export_professor_pdf,
    professor_pdf_filename,
)
from admin2_app.schedule_import import (
    canonical_day,
    canonical_type,
    parse_time_range,
    read_schedule_xlsx,
)
from admin2_app.shared import Database, Schedule, THEMES

DAYS = ("Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday", "Sunday")
YEARS = ("1st Year", "2nd Year", "3rd Year", "4th Year")
SEMESTERS = ("1st Sem", "2nd Sem")
FILTER_ALL = "All"
COMPACT_BREAKPOINT = 1180

WIDE_SCHEDULE_COLUMNS = (
    ("day", "Day", 68),
    ("time", "Time", 118),
    ("program", "Program", 100),
    ("year", "Year", 72),
    ("subject", "Subject", 190),
    ("type", "Type", 78),
    ("professor", "Professor", 130),
    ("room", "Room", 72),
)
COMPACT_SCHEDULE_COLUMNS = (
    ("when", "Day / Time", 175),
    ("program_year", "Program / Year", 185),
    ("subject_type", "Subject / Type", 300),
    ("professor_room", "Professor / Room", 220),
)


class Admin2App:
    """Assign each part of a schedule entry and manage the schedule list."""

    def __init__(self, root: tk.Tk, current_user: dict[str, object] | None = None) -> None:
        self.root = root
        self.current_user = current_user or {}
        self.database = Database()
        configured = self.database.get_setting("database_path")
        if configured:
            configured_path = Path(configured)
            if configured_path != self.database.path and configured_path.exists():
                self.database.close()
                self.database = Database(configured_path)
        self.database.set_setting("database_path", str(self.database.path))
        self.theme_name = self.database.get_setting("theme", "light")
        if self.theme_name not in THEMES:
            self.theme_name = "light"
        self.COLORS = dict(THEMES[self.theme_name])

        self.root.title("Admin 2 - Scheduling Workspace")
        self.root.geometry("1280x760")
        self.root.minsize(900, 600)
        self.root.attributes("-fullscreen", True)
        self.root.bind("<F11>", self._toggle_fullscreen)
        self.root.configure(bg=self.COLORS["background"])
        self.root.protocol("WM_DELETE_WINDOW", self._close)
        self.root.bind("<Destroy>", self._cancel_notice_callback, add="+")

        self.selected = {
            "department": tk.StringVar(), "program": tk.StringVar(),
            "professor": tk.StringVar(), "day": tk.StringVar(),
            "time": tk.StringVar(), "room": tk.StringVar(),
            "room_building": tk.StringVar(), "room_floor": tk.StringVar(),
            "subject": tk.StringVar(), "subject_type": tk.StringVar(),
            "section": tk.StringVar(),
        }
        self.time_start: int | None = None
        self.time_end: int | None = None
        self.subject_year = ""
        self.subject_semester = ""
        self.notice = tk.StringVar()
        self.notice_after_id: str | None = None
        self.filters = {
            "day": tk.StringVar(value=FILTER_ALL),
            "time": tk.StringVar(value=FILTER_ALL),
            "professor": tk.StringVar(value=FILTER_ALL),
            "program": tk.StringVar(value=FILTER_ALL),
            "type": tk.StringVar(value=FILTER_ALL),
        }
        self.logs: list[str] = []
        self.value_labels: dict[str, ttk.Label] = {}
        self._layout_mode: str | None = None
        self._layout_after_id: str | None = None

        self._configure_styles()
        self._build_interface()
        self.root.bind("<Configure>", self._queue_responsive_layout, add="+")
        self.log(f"Admin 2 started (database: {self.database.path})")
        self._refresh_schedule_list()
        self._update_conflict_warning()

    def _toggle_fullscreen(self, _event: tk.Event | None = None) -> None:
        self.root.attributes("-fullscreen", not self.root.attributes("-fullscreen"))

    def _close(self) -> None:
        if self._layout_after_id:
            self.root.after_cancel(self._layout_after_id)
            self._layout_after_id = None
        if self.notice_after_id:
            self.root.after_cancel(self.notice_after_id)
            self.notice_after_id = None
        self.database.close()
        self.root.destroy()

    def _cancel_notice_callback(self, event: tk.Event) -> None:
        if event.widget is self.root and self.notice_after_id:
            self.root.after_cancel(self.notice_after_id)
            self.notice_after_id = None

    # ------------------------------------------------------------------ styles

    def _configure_styles(self) -> None:
        style = ttk.Style()
        style.theme_use("clam")
        style.configure("TFrame", background=self.COLORS["background"])
        style.configure("Panel.TFrame", background=self.COLORS["panel"])
        style.configure("Card.TFrame", background=self.COLORS["panel"], relief="flat", borderwidth=0)
        style.configure("Header.TLabel", background=self.COLORS["panel"],
                        font=("Segoe UI", 10, "bold"))
        style.configure("Muted.TLabel", background=self.COLORS["panel"],
                        foreground=self.COLORS["muted"])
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
        style.configure("TRadiobutton", background=self.COLORS["panel"], foreground=self.COLORS["ink"])
        style.configure("Treeview", background=self.COLORS["surface"],
                        fieldbackground=self.COLORS["surface"], foreground=self.COLORS["ink"],
                        rowheight=26, borderwidth=0, font=("Segoe UI", 9))
        style.configure("Treeview.Heading", background=self.COLORS["header"],
                        foreground=self.COLORS["primary_dark"],
                        font=("Segoe UI", 9, "bold"), borderwidth=0)
        style.map("Treeview",
                  background=[("selected", self.COLORS["select_bg"])],
                  foreground=[("selected", self.COLORS["select_fg"])])

    # ------------------------------------------------------------------ layout

    def _build_interface(self) -> None:
        self.outer = ttk.Frame(self.root)
        self.outer.pack(fill="both", expand=True, padx=12, pady=8)

        self.header_card = ttk.Frame(self.outer, style="Card.TFrame", padding=(16, 10))
        self.header_card.pack(fill="x", pady=(0, 8))

        self.header_primary = ttk.Frame(self.header_card, style="Card.TFrame")
        self.header_primary.pack(fill="x")
        ttk.Label(
            self.header_primary, text="ADMIN 2", style="ColumnTitle.TLabel",
        ).pack(side="left", padx=(4, 12))
        ttk.Label(
            self.header_primary, text="Scheduling Workspace", style="Muted.TLabel",
        ).pack(side="left")

        self.window_controls = ttk.Frame(self.header_primary, style="Card.TFrame")
        self.window_controls.pack(side="right", padx=(8, 2))
        ttk.Button(
            self.window_controls, text="—", width=3, command=self.root.iconify,
        ).pack(side="left", padx=1)
        ttk.Button(
            self.window_controls, text="✕", width=3, style="Danger.TButton",
            command=self._close,
        ).pack(side="left", padx=1)
        ttk.Button(
            self.header_primary, text="IMPORT SCHED", style="Primary.TButton",
            command=self.import_schedule,
        ).pack(side="right", padx=3)
        ttk.Button(
            self.header_primary, text="⚙  Settings", style="Action.TButton",
            command=self.open_settings_dialog,
        ).pack(side="right", padx=3)

        self.header_actions = ttk.Frame(self.header_card, style="Card.TFrame")
        self.header_actions.pack(fill="x", pady=(8, 0))
        self.set_buttons: list[ttk.Button] = []
        for column, (label, command) in enumerate((
            ("SET DEPARTMENT", self.set_department),
            ("SET PROGRAM", self.set_program),
            ("SET PROF", self.set_professor),
            ("SET DAY", self.set_day),
            ("SET TIME", self.set_time),
            ("SET ROOM", self.set_room),
            ("SET SUBJECT", self.set_subject),
            ("SET SUBJECT TYPE", self.set_subject_type),
            ("SET SECTION", self.set_section),
        )):
            button = ttk.Button(
                self.header_actions, text=label, style="Action.TButton", command=command,
            )
            button.grid(row=0, column=column, sticky="ew", padx=2, pady=2)
            self.header_actions.columnconfigure(column, weight=1)
            self.set_buttons.append(button)
        self._apply_user_department_scope()

        self.notice_container = ttk.Frame(self.outer, style="Card.TFrame", height=36)
        self.notice_container.pack(fill="x", pady=(0, 8))
        self.notice_container.pack_propagate(False)
        self.notice_label = tk.Label(
            self.notice_container, textvariable=self.notice, anchor="w",
            bg=self.COLORS["notice_bg"], fg=self.COLORS["notice_fg"],
            padx=12, pady=7, font=("Segoe UI", 9),
        )
        self.notice_label.pack(fill="both", expand=True)

        self.logs_card = ttk.Frame(self.outer, style="Card.TFrame", padding=(20, 10))
        self.logs_card.pack(side="bottom", fill="x", pady=(10, 0))
        ttk.Label(self.logs_card, text="LOGS", font=("Segoe UI", 12, "bold")).pack(anchor="w")
        logs_frame = ttk.Frame(self.logs_card, style="Panel.TFrame")
        logs_frame.pack(fill="x", pady=(8, 0))
        self.logs_listbox = self._listbox(logs_frame)
        self.logs_listbox.configure(height=5, yscrollcommand=lambda first, last: self.logs_vscroll.set(first, last))
        self.logs_vscroll = ttk.Scrollbar(
            logs_frame, orient="vertical", command=self.logs_listbox.yview,
        )
        self.logs_listbox.pack(side="left", fill="both", expand=True)
        self.logs_vscroll.pack(side="right", fill="y")

        self.content = ttk.Frame(self.outer)
        self.content.pack(fill="both", expand=True)

        self.preview_card = ttk.Frame(self.content, style="Card.TFrame", padding=(20, 16))
        self.summary_card = self.preview_card
        ttk.Label(self.preview_card, text="PREVIEW SCHED ENTRY",
                  font=("Segoe UI", 12, "bold")).pack(anchor="w")
        self.preview_grid = ttk.Frame(self.preview_card, style="Panel.TFrame")
        self.preview_grid.pack(fill="x", pady=(10, 8))
        titles = {
            "department": "Department", "program": "Program", "professor": "Professor",
            "day": "Day", "time": "Time", "room": "Room",
            "subject": "Subject", "subject_type": "Subject type",
        }
        self.value_labels = {}
        self.preview_labels: dict[str, ttk.Label] = {}
        for row, key in enumerate(titles):
            caption = ttk.Label(self.preview_grid, text=titles[key], style="Header.TLabel")
            caption.grid(row=row, column=0, sticky="w", pady=3, padx=(0, 24))
            value = ttk.Label(self.preview_grid, text="Not set", style="Muted.TLabel", wraplength=280)
            value.grid(row=row, column=1, sticky="w", pady=3)
            self.preview_labels[key] = caption
            self.value_labels[key] = value
        self.preview_grid.columnconfigure(1, weight=1)
        self.conflict_label = tk.Label(
            self.preview_card, text="", anchor="w", wraplength=350,
            bg=self.COLORS["panel"], fg=self.COLORS["danger"],
            font=("Segoe UI", 9, "bold"), justify="left",
        )
        self.conflict_label.pack(anchor="w", fill="x", pady=(2, 8))
        actions = ttk.Frame(self.preview_card, style="Panel.TFrame")
        actions.pack(fill="x")
        ttk.Button(actions, text="ADD TO SCHEDULE", style="Primary.TButton",
                   command=self.add_to_schedule).pack(side="left")
        ttk.Button(actions, text="Clear", command=self.clear_entry).pack(side="left", padx=(8, 0))

        self.list_card = ttk.Frame(self.content, style="Card.TFrame", padding=(20, 12))
        ttk.Label(self.list_card, text="SCHEDULES", font=("Segoe UI", 12, "bold")).pack(anchor="w")
        ttk.Label(self.list_card, text="Double-click a row to edit or delete it.",
                  style="Muted.TLabel").pack(anchor="w")
        self.filter_bar = ttk.Frame(self.list_card, style="Panel.TFrame")
        self.filter_bar.pack(fill="x", pady=(8, 8))
        self.filter_combos: dict[str, ttk.Combobox] = {}
        self.filter_controls: list[tuple[ttk.Label, ttk.Combobox]] = []
        for key, label in (
            ("day", "Day"), ("time", "Time"), ("professor", "Professor"),
            ("program", "Program"), ("type", "Type"),
        ):
            caption = ttk.Label(self.filter_bar, text=label, style="Muted.TLabel")
            combo = ttk.Combobox(
                self.filter_bar, textvariable=self.filters[key], state="readonly",
            )
            combo.bind("<<ComboboxSelected>>", lambda _e: self._refresh_schedule_list())
            self.filter_combos[key] = combo
            self.filter_controls.append((caption, combo))
        self.clear_filters_button = ttk.Button(
            self.filter_bar, text="Clear filters", command=self.clear_filters,
        )
        self.export_button = ttk.Button(
            self.filter_bar, text="⭳  EXPORT", style="Primary.TButton",
            command=self.export_schedule,
        )

        self.table_frame = ttk.Frame(self.list_card, style="Panel.TFrame")
        self.table_frame.pack(fill="both", expand=True)
        self.schedule_tree = ttk.Treeview(self.table_frame, show="headings")
        self.schedule_vscroll = ttk.Scrollbar(
            self.table_frame, orient="vertical", command=self.schedule_tree.yview,
        )
        self.schedule_tree.configure(yscrollcommand=self.schedule_vscroll.set)
        self.schedule_tree.bind(
            "<Double-Button-1>", lambda _event: self._on_schedule_activated())
        self.table_frame.rowconfigure(0, weight=1)
        self.table_frame.columnconfigure(0, weight=1)
        self.schedule_tree.grid(row=0, column=0, sticky="nsew")
        self.schedule_vscroll.grid(row=0, column=1, sticky="ns")

        self._layout_mode = None
        self._apply_responsive_layout(force=True)
        self._refresh_summary()

    def _rebuild_interface(self) -> None:
        selected = self.schedule_tree.selection() if hasattr(self, "schedule_tree") else ()
        yview = self.schedule_tree.yview() if hasattr(self, "schedule_tree") else (0.0, 1.0)
        if hasattr(self, "outer") and self.outer.winfo_exists():
            self.outer.destroy()
        self._build_interface()
        self._replay_logs()
        self._refresh_schedule_list()
        if selected and self.schedule_tree.exists(selected[0]):
            self.schedule_tree.selection_set(selected[0])
            self.schedule_tree.see(selected[0])
        elif yview:
            self.schedule_tree.yview_moveto(yview[0])
        self._update_conflict_warning()

    def _queue_responsive_layout(self, event: tk.Event) -> None:
        if event.widget is not self.root:
            return
        if self._layout_after_id:
            self.root.after_cancel(self._layout_after_id)
        self._layout_after_id = self.root.after(40, self._apply_responsive_layout)

    def _apply_responsive_layout(self, force: bool = False) -> None:
        self._layout_after_id = None
        width = self.root.winfo_width()
        mode = "compact" if width < COMPACT_BREAKPOINT else "wide"
        if not force and mode == self._layout_mode:
            return
        self._layout_mode = mode
        columns = 4
        for button in self.set_buttons:
            button.grid_forget()
        for column in range(4):
            self.header_actions.columnconfigure(column, weight=1 if column < columns else 0)
        for index, button in enumerate(self.set_buttons):
            button.grid(
                row=index // columns, column=index % columns,
                sticky="ew", padx=2, pady=2,
            )

        self.preview_card.grid_forget()
        self.list_card.grid_forget()
        self.content.columnconfigure(0, weight=0)
        self.content.columnconfigure(1, weight=0)
        self.content.rowconfigure(0, weight=0)
        self.content.rowconfigure(1, weight=0)
        if mode == "wide":
            self.preview_card.grid(row=0, column=0, sticky="nsew", padx=(0, 10))
            self.list_card.grid(row=0, column=1, sticky="nsew")
            self.content.columnconfigure(0, weight=2, uniform="content")
            self.content.columnconfigure(1, weight=5, uniform="content")
            self.content.rowconfigure(0, weight=1)
        else:
            self.preview_card.grid(row=0, column=0, sticky="nsew", pady=(0, 10))
            self.list_card.grid(row=1, column=0, sticky="nsew")
            self.content.columnconfigure(0, weight=1)
            self.content.rowconfigure(0, weight=0)
            self.content.rowconfigure(1, weight=1)

        wraplength = 280 if mode == "wide" else max((width - 300) // 2, 240)
        if mode == "compact":
            for index, key in enumerate(self.value_labels):
                group = index % 2
                row = index // 2
                self.preview_labels[key].grid(
                    row=row, column=group * 2, sticky="w", pady=3,
                    padx=(0, 10),
                )
                self.value_labels[key].grid(
                    row=row, column=group * 2 + 1, sticky="w", pady=3,
                    padx=(0, 18),
                )
            self.preview_grid.columnconfigure(1, weight=1)
            self.preview_grid.columnconfigure(3, weight=1)
        else:
            for row, key in enumerate(self.value_labels):
                self.preview_labels[key].grid(
                    row=row, column=0, sticky="w", pady=3, padx=(0, 24),
                )
                self.value_labels[key].grid(row=row, column=1, sticky="w", pady=3)
            self.preview_grid.columnconfigure(1, weight=1)
            self.preview_grid.columnconfigure(3, weight=0)
        for label in self.value_labels.values():
            label.configure(wraplength=wraplength)
        self.conflict_label.configure(wraplength=max(wraplength + 70, 350))
        self._layout_filters(columns=5 if mode == "wide" else 3)
        self._configure_schedule_columns()
        self._refresh_schedule_list()

    def _layout_filters(self, columns: int) -> None:
        for child in self.filter_bar.winfo_children():
            child.grid_forget()
        for column in range(columns):
            self.filter_bar.columnconfigure(column, weight=1, uniform="filters")
        for index, (label, combo) in enumerate(self.filter_controls):
            row = (index // columns) * 2
            column = index % columns
            label.grid(row=row, column=column, sticky="w", padx=3, pady=(2, 0))
            combo.grid(row=row + 1, column=column, sticky="ew", padx=3, pady=(0, 4))
        action_row = ((len(self.filter_controls) - 1) // columns + 1) * 2
        self.clear_filters_button.grid(row=action_row, column=0, sticky="w", padx=3, pady=(4, 0))
        self.export_button.grid(
            row=action_row, column=columns - 1, sticky="e", padx=3, pady=(4, 0),
        )

    def _configure_schedule_columns(self) -> None:
        definitions = (COMPACT_SCHEDULE_COLUMNS
                       if self._layout_mode == "compact" else WIDE_SCHEDULE_COLUMNS)
        columns = tuple(column for column, _heading, _width in definitions)
        self.schedule_tree.configure(columns=columns, displaycolumns=columns)
        for column, heading, width in definitions:
            self.schedule_tree.heading(column, text=heading)
            self.schedule_tree.column(column, width=width, minwidth=60,
                                      anchor="w", stretch=True)

    def _listbox(self, parent: tk.Widget) -> tk.Listbox:
        return tk.Listbox(
            parent, exportselection=False, borderwidth=0, relief="flat",
            activestyle="none", background=self.COLORS["surface"],
            foreground=self.COLORS["ink"], selectbackground=self.COLORS["select_bg"],
            selectforeground=self.COLORS["select_fg"], highlightthickness=0,
            font=("Segoe UI", 9),
        )

    # ------------------------------------------------------------------ logs

    def log(self, message: str) -> None:
        entry = f"[{datetime.now().strftime('%H:%M:%S')}] {message}"
        self.logs.append(entry)
        if len(self.logs) > 500:
            self.logs = self.logs[-500:]
        if hasattr(self, "logs_listbox") and self.logs_listbox.winfo_exists():
            self.logs_listbox.insert("end", entry)
            self.logs_listbox.see("end")

    def _replay_logs(self) -> None:
        if hasattr(self, "logs_listbox") and self.logs_listbox.winfo_exists():
            for entry in self.logs:
                self.logs_listbox.insert("end", entry)
            self.logs_listbox.see("end")

    # ------------------------------------------------------------------ summary

    def _refresh_summary(self) -> None:
        for key, label in self.value_labels.items():
            value = self.selected[key].get()
            label.configure(text=value or "Not set")
            label.configure(foreground=self.COLORS["ink"] if value else self.COLORS["muted"])

    def _candidate_schedule(self) -> Schedule | None:
        subject = self.selected["subject"].get()
        if not (self.selected["department"].get() and self.selected["program"].get()
                and self.selected["professor"].get() and self.selected["day"].get()
                and subject and self.selected["subject_type"].get()
                and self.selected["room"].get()
                and self.time_start is not None and self.time_end is not None):
            return None
        return Schedule(
            department=self.selected["department"].get(),
            program=self.selected["program"].get(),
            subject=subject,
            subject_type=self.selected["subject_type"].get(),
            professor=self.selected["professor"].get(),
            day=self.selected["day"].get(),
            start_minutes=self.time_start,
            end_minutes=self.time_end,
            year=self.subject_year,
            semester=self.subject_semester,
            room=self.selected["room"].get(),
            room_building=self.selected["room_building"].get(),
            room_floor=self.selected["room_floor"].get(),
            section=self.selected["section"].get(),
        )

    def _update_conflict_warning(self) -> None:
        if not hasattr(self, "conflict_label") or not self.conflict_label.winfo_exists():
            return
        candidate = self._candidate_schedule()
        if candidate is None:
            self.conflict_label.configure(text="")
            return
        conflicts = self.database.conflicting_schedules(candidate)
        if not conflicts:
            self.conflict_label.configure(text="")
            return
        details = "; ".join(
            f"{c.professor} — {c.day} {c.time_display} ({c.program})" for c in conflicts[:3]
        )
        self.conflict_label.configure(
            text=f"⚠ OVERLAP: {details}" + (" …" if len(conflicts) > 3 else "")
        )

    def clear_entry(self) -> None:
        for variable in self.selected.values():
            variable.set("")
        self.time_start = self.time_end = None
        self.subject_year = self.subject_semester = ""
        self._refresh_summary()
        self._update_conflict_warning()
        self.log("Preview entry cleared")

    # ------------------------------------------------------------------ dialogs

    def _center_dialog(self, dialog: tk.Toplevel) -> None:
        dialog.update_idletasks()
        x = self.root.winfo_rootx() + (self.root.winfo_width() - dialog.winfo_width()) // 2
        y = self.root.winfo_rooty() + (self.root.winfo_height() - dialog.winfo_height()) // 2
        dialog.geometry(f"+{max(x, 0)}+{max(y, 0)}")

    def _modal(self, title: str, size: str) -> tuple[tk.Toplevel, ttk.Frame]:
        dialog = tk.Toplevel(self.root)
        dialog.title(title)
        dialog.transient(self.root)
        dialog.grab_set()
        dialog.geometry(size)
        self._center_dialog(dialog)
        frame = ttk.Frame(dialog, padding=22)
        frame.pack(fill="both", expand=True)
        return dialog, frame

    def _choice_modal(self, title: str, options: list[str], on_set,
                      note: str | None = None) -> None:
        dialog, frame = self._modal(title, "440x480")
        ttk.Label(frame, text=title, font=("Segoe UI", 16, "bold")).pack(anchor="w")
        if note:
            ttk.Label(frame, text=note, style="Muted.TLabel",
                      wraplength=380).pack(anchor="w", pady=(3, 10))
        listing = self._listbox(frame)
        listing.configure(font=("Segoe UI", 10))
        listing.pack(fill="both", expand=True, pady=(12, 14))
        for option in options:
            listing.insert("end", option)

        def confirm() -> None:
            selection = listing.curselection()
            if not selection:
                self.show_notice("Select an item first")
                return
            on_set(options[selection[0]])
            dialog.destroy()

        listing.bind("<Double-Button-1>", lambda _event: confirm())
        buttons = ttk.Frame(frame)
        buttons.pack(fill="x")
        ttk.Button(buttons, text="Cancel", command=dialog.destroy).pack(side="right", padx=(8, 0))
        ttk.Button(buttons, text="Set", style="Primary.TButton",
                   command=confirm).pack(side="right")

    # ------------------------------------------------------------------ setters

    def _allowed_departments(self) -> list:
        departments = self.database.load_departments()
        role = self.current_user.get("role", "master_admin")
        assigned = self.current_user.get("assigned_departments") or []
        if role != "master_admin" and assigned:
            allowed = {str(d).strip().upper() for d in assigned}
            return [d for d in departments if d.code.strip().upper() in allowed]
        return departments

    def _apply_user_department_scope(self) -> None:
        role = self.current_user.get("role", "master_admin")
        assigned = self.current_user.get("assigned_departments") or []
        if role != "master_admin" and assigned:
            allowed = self._allowed_departments()
            if allowed:
                self.selected["department"].set(allowed[0].code)
            if len(allowed) <= 1 and self.set_buttons:
                self.set_buttons[0].configure(state="disabled")

    def set_department(self) -> None:
        departments = self._allowed_departments()
        if not departments:
            self.show_notice("No departments yet — create them in Admin 1")
            return
        options = [f"{d.code} — {d.name}" for d in departments]

        def on_set(option: str) -> None:
            code = option.split(" — ", 1)[0]
            self.selected["department"].set(code)
            for key in ("program", "professor", "subject"):
                self.selected[key].set("")
            self.subject_year = self.subject_semester = ""
            self._after_selection(f"Department set to {code}")

        self._choice_modal("Set department", options, on_set)

    def set_program(self) -> None:
        department = self._department()
        if department is None:
            self.show_notice("Set a department first")
            return
        if not department.programs:
            self.show_notice("This department has no programs — create them in Admin 1")
            return

        def on_set(option: str) -> None:
            self.selected["program"].set(option)
            self.selected["subject"].set("")
            self.selected["professor"].set("")
            self.subject_year = self.subject_semester = ""
            self._after_selection(f"Program set to {option}")

        self._choice_modal("Set program", list(department.programs), on_set)

    def set_professor(self) -> None:
        professors = self.database.load_professors()
        department = self._department()
        if department is not None:
            professors = [p for p in professors if p.department == department.code]
        program = self.selected["program"].get()
        if program and department is not None:
            professors = [
                p for p in professors
                if (department.code, program) in p.programs
            ]
        if not professors:
            self.show_notice("No professors available — create them in Admin 1")
            return
        options = [f"{p.name} ({p.department})" for p in professors]

        def on_set(option: str) -> None:
            name = option.rsplit(" (", 1)[0]
            self.selected["professor"].set(name)
            self._after_selection(f"Professor set to {name}")

        self._choice_modal("Set professor", options, on_set)

    def set_day(self) -> None:
        def on_set(option: str) -> None:
            self.selected["day"].set(option)
            self._after_selection(f"Day set to {option}")

        self._choice_modal("Set day", list(DAYS), on_set)

    def set_room(self) -> None:
        details = self.database.load_room_details()
        room_by_name: dict[str, list[str]] = {}
        for detail in details:
            room_by_name.setdefault(detail.rsplit(" / ", 1)[-1], []).append(detail)
        rooms = []
        records = self.database.load_room_records(
            department=self.selected["department"].get()
        )
        if not records:
            self.show_notice("No rooms available for this department — create them in Admin 1")
            return

        dialog, frame = self._modal("Set room", "420x320")
        ttk.Label(frame, text="Set room", font=("Segoe UI", 16, "bold")).pack(anchor="w")

        buildings = sorted({r["building"] for r in records})
        b_var = tk.StringVar(value=self.selected["room_building"].get() or buildings[0])
        if b_var.get() not in buildings:
            b_var.set(buildings[0])
        f_var = tk.StringVar(value=self.selected["room_floor"].get())
        r_var = tk.StringVar(value=self.selected["room"].get())

        ttk.Label(frame, text="Building").pack(anchor="w", pady=(10, 2))
        b_combo = ttk.Combobox(frame, textvariable=b_var, values=buildings, state="readonly")
        b_combo.pack(fill="x")

        ttk.Label(frame, text="Floor").pack(anchor="w", pady=(10, 2))
        f_combo = ttk.Combobox(frame, textvariable=f_var, state="readonly")
        f_combo.pack(fill="x")

        ttk.Label(frame, text="Room").pack(anchor="w", pady=(10, 2))
        r_combo = ttk.Combobox(frame, textvariable=r_var, state="readonly")
        r_combo.pack(fill="x")

        def refresh_rooms(*_: object) -> None:
            matching_rooms = sorted({
                r["room"] for r in records
                if r["building"] == b_var.get() and r["floor"] == f_var.get()
            })
            r_combo.configure(values=matching_rooms)
            if r_var.get() not in matching_rooms:
                r_var.set(matching_rooms[0] if matching_rooms else "")

        def refresh_floors(*_: object) -> None:
            matching_floors = sorted({
                r["floor"] for r in records if r["building"] == b_var.get()
            })
            f_combo.configure(values=matching_floors)
            if f_var.get() not in matching_floors:
                f_var.set(matching_floors[0] if matching_floors else "")
            refresh_rooms()

        b_combo.bind("<<ComboboxSelected>>", refresh_floors)
        f_combo.bind("<<ComboboxSelected>>", refresh_rooms)
        refresh_floors()

        def apply_room() -> None:
            if not r_var.get():
                return
            self.selected["room_building"].set(b_var.get())
            self.selected["room_floor"].set(f_var.get())
            self.selected["room"].set(r_var.get())
            dialog.destroy()
            self._after_selection(
                f"Room set to {b_var.get()} / {f_var.get()} / {r_var.get()}"
            )

        ttk.Button(frame, text="Apply", style="Primary.TButton", command=apply_room).pack(
            anchor="e", pady=(16, 0)
        )
        return

    def set_section(self) -> None:
        from tkinter import simpledialog
        value = simpledialog.askstring(
            "Set section",
            "Enter section (e.g. A, B, 1A):",
            initialvalue=self.selected["section"].get(),
            parent=self.root,
        )
        if value is None:
            return
        self.selected["section"].set(value.strip())
        self._after_selection(f"Section set to {value.strip() or '(none)'}")

    def set_subject_type(self) -> None:
        def on_set(option: str) -> None:
            self.selected["subject_type"].set(option)
            self._after_selection(f"Subject type set to {option}")

        self._choice_modal("Set subject type", ["Laboratory", "Lecture"], on_set)

    def _time_options(self) -> list[str]:
        return [self._format_time(m) for m in range(7 * 60, 21 * 60 + 1, 30)]

    def set_time(self) -> None:
        dialog, frame = self._modal("Set time", "420x330")
        ttk.Label(frame, text="Set time", font=("Segoe UI", 16, "bold")).pack(anchor="w")
        ttk.Label(frame, text="Pick a start and end time.",
                  style="Muted.TLabel").pack(anchor="w", pady=(3, 12))
        options = self._time_options()
        start = tk.StringVar(value=self._format_time(self.time_start) if self.time_start is not None
                             else options[0])
        end = tk.StringVar(value=self._format_time(self.time_end) if self.time_end is not None
                           else options[12])
        ttk.Label(frame, text="Start", font=("Segoe UI", 9, "bold")).pack(anchor="w")
        start_combo = ttk.Combobox(frame, textvariable=start, state="readonly",
                                   values=options)
        start_combo.pack(fill="x", pady=(4, 10))
        ttk.Label(frame, text="End", font=("Segoe UI", 9, "bold")).pack(anchor="w")
        end_combo = ttk.Combobox(frame, textvariable=end, state="readonly", values=options)
        end_combo.pack(fill="x", pady=(4, 16))

        def confirm() -> None:
            start_minutes = self._parse_display_time(start.get())
            end_minutes = self._parse_display_time(end.get())
            if start_minutes is None or end_minutes is None or start_minutes >= end_minutes:
                self.show_notice("Choose an end time after the start time")
                return
            self.time_start, self.time_end = start_minutes, end_minutes
            display = f"{self._format_time(start_minutes)} - {self._format_time(end_minutes)}"
            self.selected["time"].set(display)
            self._after_selection(f"Time set to {display}")
            dialog.destroy()

        buttons = ttk.Frame(frame)
        buttons.pack(fill="x")
        ttk.Button(buttons, text="Cancel", command=dialog.destroy).pack(side="right", padx=(8, 0))
        ttk.Button(buttons, text="Set", style="Primary.TButton",
                   command=confirm).pack(side="right")

    def set_subject(self) -> None:
        department = self._department()
        program = self.selected["program"].get()
        if department is None or not program:
            self.show_notice("Set a department and program first")
            return
        curriculum = self.database.load_curriculum(program, department.code)
        if not any(subjects for semesters in curriculum.values()
                   for subjects in semesters.values()):
            self.show_notice("This program has no curriculum — import it in Admin 1")
            return

        dialog, frame = self._modal("Set subject", "480x520")
        ttk.Label(frame, text="Set subject", font=("Segoe UI", 16, "bold")).pack(anchor="w")
        selectors = ttk.Frame(frame)
        selectors.pack(fill="x", pady=(10, 8))
        year = tk.StringVar(value=self.subject_year or YEARS[0])
        semester = tk.StringVar(value=self.subject_semester or SEMESTERS[0])
        ttk.Combobox(selectors, textvariable=year, state="readonly", values=YEARS,
                     width=12).pack(side="left")
        ttk.Combobox(selectors, textvariable=semester, state="readonly", values=SEMESTERS,
                     width=10).pack(side="left", padx=(10, 0))
        listing = self._listbox(frame)
        listing.configure(font=("Segoe UI", 10))
        listing.pack(fill="both", expand=True, pady=(8, 14))

        def subjects() -> list[str]:
            return curriculum.get(year.get(), {}).get(semester.get(), [])

        def rebuild(_event=None) -> None:
            listing.delete(0, "end")
            for subject in subjects():
                listing.insert("end", subject)
            current = self.selected["subject"].get()
            if current in subjects():
                listing.selection_set(subjects().index(current))

        def confirm() -> None:
            selection = listing.curselection()
            if not selection:
                self.show_notice("Select a subject first")
                return
            subject = listing.get(selection[0])
            self.selected["subject"].set(subject)
            self.subject_year, self.subject_semester = year.get(), semester.get()
            self._after_selection(f"Subject set to {subject}")
            dialog.destroy()

        year.trace_add("write", lambda *_: rebuild())
        semester.trace_add("write", lambda *_: rebuild())
        rebuild()
        listing.bind("<Double-Button-1>", lambda _event: confirm())
        buttons = ttk.Frame(frame)
        buttons.pack(fill="x")
        ttk.Button(buttons, text="Cancel", command=dialog.destroy).pack(side="right", padx=(8, 0))
        ttk.Button(buttons, text="Set", style="Primary.TButton",
                   command=confirm).pack(side="right")

    def _after_selection(self, message: str) -> None:
        self._refresh_summary()
        self._update_conflict_warning()
        self.log(message)
        self.show_notice(message)

    @staticmethod
    def _canonical_year(text: str) -> str:
        year = text.strip()
        for known in YEARS:
            if year.lower() == known.lower():
                return known
        return year

    def _department(self):
        code = self.selected["department"].get()
        return next((d for d in self.database.load_departments() if d.code == code), None)

    @staticmethod
    def _format_time(minutes: int) -> str:
        hour, minute = divmod(minutes, 60)
        suffix = "PM" if hour >= 12 else "AM"
        display_hour = hour % 12 or 12
        return f"{display_hour}:{minute:02d} {suffix}"

    @staticmethod
    def _parse_display_time(text: str) -> int | None:
        from admin2_app.schedule_import import parse_time

        try:
            return parse_time(text)
        except ValueError:
            return None

    # ------------------------------------------------------------------ add / list

    def _professor_total_hours(self, professor: str, semester: str = "") -> float:
        total_minutes = sum(
            s.end_minutes - s.start_minutes
            for s in self.database.load_schedules()
            if s.professor.strip().lower() == professor.strip().lower()
            and (not semester or s.semester == semester)
        )
        return total_minutes / 60.0

    def add_to_schedule(self) -> None:
        candidate = self._candidate_schedule()
        if candidate is None:
            self.show_notice("Set all schedule fields before adding")
            self.log("Add blocked: preview entry incomplete")
            return
        duration_hours = (candidate.end_minutes - candidate.start_minutes) / 60.0
        if duration_hours > 3.0:
            if not messagebox.askyesno(
                "Duration warning",
                f"This class is {duration_hours:.1f} hours long (exceeds standard 3.0 hours).\n\n"
                "Do you want to continue?",
                parent=self.root,
            ):
                return
        current_load = self._professor_total_hours(candidate.professor, candidate.semester)
        if current_load + duration_hours > 30.0:
            if not messagebox.askyesno(
                "Professor load warning",
                f"{candidate.professor} currently has {current_load:.1f} hrs; "
                f"adding {duration_hours:.1f} hrs brings total to {current_load + duration_hours:.1f} hrs "
                "(exceeds 30.0 hrs allowable load).\n\nContinue anyway?",
                parent=self.root,
            ):
                return
        conflicts = self.database.conflicting_schedules(candidate)
        if conflicts:
            details = "\n".join(
                f"• {c.professor} — {c.day} {c.time_display} ({c.program} {c.subject})"
                for c in conflicts[:5]
            )
            proceed = messagebox.askyesno(
                "Schedule overlap",
                "This entry overlaps an existing schedule:\n\n" + details +
                "\n\nAdd it anyway?",
                icon="warning", parent=self.root,
            )
            if not proceed:
                self.log("Add cancelled: overlap warning declined")
                return
        try:
            self.database.add_schedule(candidate)
        except (sqlite3.Error, ValueError) as error:
            self.show_notice(f"Could not add schedule: {error}")
            return
        self.log(
            f"Schedule added: {candidate.subject} — {candidate.day} "
            f"{candidate.time_display} ({candidate.professor})"
            + (" — despite overlap warning" if conflicts else "")
        )
        if conflicts:
            self.log(f"Overlap warning accepted for {len(conflicts)} existing entr"
                     f"{'y' if len(conflicts) == 1 else 'ies'}")
        for key in ("professor", "day", "time", "room", "room_building", "room_floor", "subject", "subject_type"):
            self.selected[key].set("")
        self.time_start = self.time_end = None
        self.subject_year = self.subject_semester = ""
        self._refresh_summary()
        self._update_conflict_warning()
        self._refresh_schedule_list()
        self.show_notice("Schedule added")

    def _all_schedules(self) -> list[Schedule]:
        return self.database.load_schedules()

    def _filtered_schedules(self) -> list[Schedule]:
        def keep(schedule: Schedule) -> bool:
            if self.filters["day"].get() not in (FILTER_ALL, schedule.day):
                return False
            time_filter = self.filters["time"].get()
            if time_filter == "AM" and schedule.start_minutes >= 12 * 60:
                return False
            if time_filter == "PM" and schedule.start_minutes < 12 * 60:
                return False
            if self.filters["professor"].get() not in (FILTER_ALL, schedule.professor):
                return False
            if self.filters["program"].get() not in (FILTER_ALL, schedule.program):
                return False
            if self.filters["type"].get() not in (FILTER_ALL, schedule.subject_type):
                return False
            return True

        return [schedule for schedule in self._all_schedules() if keep(schedule)]

    def _refresh_schedule_list(self) -> None:
        schedules = self._all_schedules()
        options = {
            "day": [FILTER_ALL] + list(DAYS),
            "time": [FILTER_ALL, "AM", "PM"],
            "professor": [FILTER_ALL] + sorted({s.professor for s in schedules}),
            "program": [FILTER_ALL] + sorted({s.program for s in schedules}),
            "type": [FILTER_ALL, "Laboratory", "Lecture"],
        }
        for key, combo in self.filter_combos.items():
            current = self.filters[key].get()
            combo.configure(values=options[key])
            if current not in options[key]:
                self.filters[key].set(FILTER_ALL)
        self.schedule_tree.delete(*self.schedule_tree.get_children())
        compact = self._layout_mode == "compact"
        for schedule in self._filtered_schedules():
            if compact:
                values = (
                    f"{schedule.day}\n{schedule.time_display}",
                    f"{schedule.program}\n{schedule.year or 'No year'}",
                    f"{schedule.subject}\n{schedule.subject_type}",
                    f"{schedule.professor}\n{schedule.room}",
                )
            else:
                values = (
                    schedule.day, schedule.time_display, schedule.program, schedule.year,
                    schedule.subject, schedule.subject_type, schedule.professor, schedule.room,
                )
            self.schedule_tree.insert("", "end", iid=str(schedule.id), values=values)

    def clear_filters(self) -> None:
        for variable in self.filters.values():
            variable.set(FILTER_ALL)
        self._refresh_schedule_list()
        self.log("Filters cleared")

    def delete_selected_schedule(self) -> None:
        selection = self.schedule_tree.selection()
        if not selection:
            self.show_notice("Select a schedule row first")
            return
        schedule_id = int(selection[0])
        schedule = next((s for s in self._all_schedules() if s.id == schedule_id), None)
        name = f"{schedule.subject} ({schedule.day} {schedule.time_display})" if schedule else str(schedule_id)
        if not messagebox.askyesno(
            "Delete schedule",
            f"This will permanently delete:\n\n• {name}",
            icon="warning", parent=self.root,
        ):
            return
        try:
            self.database.delete_schedule(schedule_id)
        except sqlite3.Error as error:
            self.show_notice(f"Could not delete schedule: {error}")
            return
        self.log(f"Schedule deleted: {name}")
        self._refresh_schedule_list()
        self._update_conflict_warning()
        self.show_notice("Schedule deleted")

    def _on_schedule_activated(self) -> None:
        selection = self.schedule_tree.selection()
        if selection:
            self._open_schedule_options(int(selection[0]))

    def _open_schedule_options(self, schedule_id: int) -> None:
        schedule = next((s for s in self._all_schedules() if s.id == schedule_id), None)
        if schedule is None:
            return
        dialog = tk.Toplevel(self.root)
        dialog.title("Schedule options")
        dialog.transient(self.root)
        dialog.grab_set()
        dialog.geometry("340x270")
        self._center_dialog(dialog)
        frame = ttk.Frame(dialog, padding=24)
        frame.pack(fill="both", expand=True)
        ttk.Label(frame, text=schedule.subject, font=("Segoe UI", 13, "bold"),
                  wraplength=280).pack(anchor="w")
        ttk.Label(
            frame,
            text=f"{schedule.day} {schedule.time_display} — {schedule.program}",
            style="Muted.TLabel", wraplength=280,
        ).pack(anchor="w", pady=(2, 16))
        ttk.Button(
            frame, text="Edit", style="Action.TButton",
            command=lambda: (dialog.destroy(), self._open_edit_schedule_dialog(schedule)),
        ).pack(fill="x", pady=(0, 8))
        ttk.Button(
            frame, text="Delete", style="Danger.TButton",
            command=lambda: (dialog.destroy(), self.delete_selected_schedule()),
        ).pack(fill="x", pady=(0, 8))
        ttk.Button(frame, text="Cancel", command=dialog.destroy).pack(fill="x")

    def _open_edit_schedule_dialog(self, schedule: Schedule) -> None:
        dialog = tk.Toplevel(self.root)
        dialog.title("Edit schedule")
        dialog.transient(self.root)
        dialog.grab_set()
        dialog.geometry("480x600")
        self._center_dialog(dialog)
        frame = ttk.Frame(dialog, padding=24)
        frame.pack(fill="both", expand=True)
        ttk.Label(frame, text="Edit schedule", font=("Segoe UI", 16, "bold")).pack(anchor="w")
        ttk.Label(
            frame,
            text=f"{schedule.program} ({schedule.department}) — "
                 f"{schedule.year or 'no year'} {schedule.semester}".strip(),
            style="Muted.TLabel", wraplength=400,
        ).pack(anchor="w", pady=(3, 14))

        curriculum = self.database.load_curriculum(
            schedule.program, schedule.department
        ) if schedule.program and schedule.department else {}
        subject_options = curriculum.get(
            schedule.year or YEARS[0], {}
        ).get(schedule.semester or SEMESTERS[0], []) or [schedule.subject]
        professor_options = sorted({p.name for p in self.database.load_professors()})
        if schedule.professor not in professor_options:
            professor_options = [schedule.professor] + professor_options
        room_options = [""] + self.database.load_room_details()
        current_room = " / ".join(
            part for part in (schedule.room_building, schedule.room_floor, schedule.room)
            if part
        )
        if current_room and current_room not in room_options:
            room_options = [current_room] + room_options
        time_options = self._time_options()

        fields: list[tuple[str, tk.StringVar, list[str]]] = [
            ("Subject", tk.StringVar(value=schedule.subject), subject_options),
            ("Subject type", tk.StringVar(value=schedule.subject_type),
             ["Laboratory", "Lecture"]),
            ("Professor", tk.StringVar(value=schedule.professor), professor_options),
            ("Day", tk.StringVar(value=schedule.day), list(DAYS)),
            ("Start", tk.StringVar(value=self._format_time(schedule.start_minutes)),
             time_options),
            ("End", tk.StringVar(value=self._format_time(schedule.end_minutes)),
             time_options),
            ("Room", tk.StringVar(value=current_room), room_options),
        ]
        for label, variable, values in fields:
            ttk.Label(frame, text=label, font=("Segoe UI", 9, "bold")).pack(anchor="w")
            ttk.Combobox(frame, textvariable=variable, values=values,
                         width=30).pack(anchor="w", pady=(3, 8), ipady=2)
        buttons = ttk.Frame(frame)
        buttons.pack(fill="x", pady=(12, 0))
        ttk.Button(buttons, text="Cancel", command=dialog.destroy).pack(side="right", padx=(8, 0))
        ttk.Button(
            buttons, text="Save changes", style="Primary.TButton",
            command=lambda: self._save_schedule_edit(schedule, fields, dialog),
        ).pack(side="right")

    def _save_schedule_edit(self, schedule: Schedule,
                            fields: list[tuple[str, tk.StringVar, list[str]]],
                            dialog: tk.Toplevel) -> None:
        values = {label: variable.get().strip() for label, variable, _ in fields}
        if not all(values[label] for label in
                   ("Subject", "Subject type", "Professor", "Day")):
            self.show_notice("Subject, type, professor, and day cannot be empty")
            return
        start_minutes = self._parse_display_time(values["Start"])
        end_minutes = self._parse_display_time(values["End"])
        if start_minutes is None or end_minutes is None or start_minutes >= end_minutes:
            self.show_notice("Choose an end time after the start time")
            return
        updated = Schedule(
            department=schedule.department, program=schedule.program,
            subject=values["Subject"], subject_type=values["Subject type"],
            professor=values["Professor"], day=values["Day"],
            start_minutes=start_minutes, end_minutes=end_minutes,
            year=schedule.year, semester=schedule.semester,
            room=values["Room"].split(" / ")[2]
            if len(values["Room"].split(" / ")) == 3 else values["Room"],
            room_building=values["Room"].split(" / ")[0]
            if len(values["Room"].split(" / ")) == 3 else "",
            room_floor=values["Room"].split(" / ")[1]
            if len(values["Room"].split(" / ")) == 3 else "",
            id=schedule.id,
        )
        conflicts = self.database.conflicting_schedules(updated, exclude_id=schedule.id)
        if conflicts:
            details = "\n".join(
                f"• {c.professor} — {c.day} {c.time_display} ({c.program} {c.subject})"
                for c in conflicts[:5]
            )
            proceed = messagebox.askyesno(
                "Schedule overlap",
                "Your changes overlap another schedule:\n\n" + details + "\n\nSave anyway?",
                icon="warning", parent=self.root,
            )
            if not proceed:
                self.log("Edit cancelled: overlap warning declined")
                return
        try:
            self.database.update_schedule(updated)
        except (sqlite3.Error, ValueError) as error:
            self.show_notice(f"Could not save schedule: {error}")
            return
        dialog.destroy()
        self.log(
            f"Schedule updated: {updated.subject} — {updated.day} {updated.time_display}"
            + (" — despite overlap warning" if conflicts else "")
        )
        self._refresh_schedule_list()
        self._update_conflict_warning()
        self.show_notice("Schedule updated")

    # ------------------------------------------------------------------ import / export

    def import_schedule(self) -> None:
        path = filedialog.askopenfilename(
            parent=self.root,
            filetypes=[("Excel workbook", "*.xlsx"), ("All files", "*.*")],
        )
        if not path:
            return
        if Path(path).suffix.lower() != ".xlsx":
            self.show_notice("Please select an XLSX schedule workbook")
            return
        try:
            rows = read_schedule_xlsx(Path(path))
        except (ValueError, OSError, KeyError, ElementTree.ParseError) as error:
            self.show_notice(f"Could not read workbook: {error}")
            self.log(f"Import failed: {error}")
            return

        def name_key(name: str) -> str:
            return re.sub(r"[^a-z0-9]", "", name.lower())

        programs = {
            name_key(program): (department.code, program)
            for department in self.database.load_departments()
            for program in department.programs
        }
        professors = {
            name_key(professor.name): professor.name
            for professor in self.database.load_professors()
        }
        reference_data_exists = bool(programs or professors)

        accepted = 0
        skipped_conflict = 0
        skipped_invalid = 0
        unmatched = 0
        pending: list[Schedule] = []
        for row in rows:
            program_text = " ".join(row.get("program", "").split())
            professor_text = " ".join(row.get("professor", "").split())
            subject = " ".join(row.get("subject", "").split())
            try:
                if not program_text:
                    raise ValueError("empty program")
                if not professor_text:
                    raise ValueError("empty professor")
                if not subject:
                    raise ValueError("empty subject")
                day = canonical_day(row.get("day", ""))
                subject_type = canonical_type(row.get("subject_type", ""))
                start_minutes, end_minutes = parse_time_range(row.get("time", ""))
            except ValueError as error:
                skipped_invalid += 1
                self.log(f"Import skipped row: {error}")
                continue
            matched_program = programs.get(name_key(program_text))
            matched_professor = professors.get(name_key(professor_text))
            if matched_program is None or matched_professor is None:
                if reference_data_exists:
                    unmatched += 1
                    missing = []
                    if matched_program is None:
                        missing.append(f"program '{program_text}'")
                    if matched_professor is None:
                        missing.append(f"professor '{professor_text}'")
                    self.log("Import skipped: " + " and ".join(missing)
                             + " is not set up in Admin 1")
                    skipped_invalid += 1
                    continue
                unmatched += 1
                missing = []
                if matched_program is None:
                    missing.append(f"program '{program_text}'")
                if matched_professor is None:
                    missing.append(f"professor '{professor_text}'")
                self.log(
                    "Import note: " + " and ".join(missing)
                    + " not set up in Admin 1 — imported with the workbook values"
                )
            entry = Schedule(
                department=matched_program[0] if matched_program else "",
                program=matched_program[1] if matched_program else program_text,
                subject=subject,
                subject_type=subject_type,
                professor=matched_professor or professor_text,
                day=day,
                start_minutes=start_minutes, end_minutes=end_minutes,
                room=row.get("room", ""),
                year=self._canonical_year(row.get("year", "")),
            )
            conflicts = self.database.conflicting_schedules(entry) + [
                earlier for earlier in pending
                if self.database.schedules_conflict(earlier, entry)
            ]
            if conflicts:
                skipped_conflict += 1
                self.log(
                    f"Import skipped (overlap): {subject} — {day} "
                    f"{entry.time_display} ({entry.professor})"
                )
                continue
            pending.append(entry)

        try:
            self.database.add_schedules(pending)
        except (sqlite3.Error, ValueError) as error:
            self.log(f"Import failed; no rows were saved: {error}")
            self.show_notice(f"Import failed; no schedules were saved: {error}")
            return
        accepted = len(pending)

        summary = (f"Imported {accepted} schedule{'s' if accepted != 1 else ''}"
                   f", skipped {skipped_conflict} overlap"
                   f"{'' if skipped_conflict == 1 else 's'}"
                   f", {skipped_invalid} invalid")
        if unmatched:
            summary += f" ({unmatched} row{'s' if unmatched != 1 else ''} used workbook values for program/professor)"
        self.log(f"Import finished: {summary}")
        self.show_notice(summary)
        self._refresh_schedule_list()
        self._update_conflict_warning()

    def export_schedule(self) -> None:
        """Open the export modal: pick a professor for a tabulated PDF, or export all."""
        schedules = self._all_schedules()
        if not schedules:
            self.show_notice("Nothing to export yet — add schedules first")
            return
        counts: dict[str, int] = {}
        for schedule in schedules:
            counts[schedule.professor] = counts.get(schedule.professor, 0) + 1
        names = sorted(set(counts) | {p.name for p in self.database.load_professors()})
        dialog, frame = self._modal("Export schedule", "470x540")
        ttk.Label(frame, text="Export schedule",
                  font=("Segoe UI", 16, "bold")).pack(anchor="w")
        ttk.Label(
            frame, style="Muted.TLabel", wraplength=410,
            text=("Pick a professor to export their tabulated PDF schedule, "
                  "or export all schedules as a printable HTML table."),
        ).pack(anchor="w", pady=(3, 10))
        search_var = tk.StringVar()
        search_entry = ttk.Entry(frame, textvariable=search_var)
        search_entry.pack(fill="x")
        listing = self._listbox(frame)
        listing.configure(font=("Segoe UI", 10))
        listing.pack(fill="both", expand=True, pady=(10, 12))

        def professor_options() -> list[str]:
            query = search_var.get().strip().lower()
            return [f"{name}  —  {counts.get(name, 0)} classes"
                    for name in names if query in name.lower()]

        def refresh() -> None:
            listing.delete(0, "end")
            for option in professor_options():
                listing.insert("end", option)

        search_var.trace_add("write", lambda *_: refresh())
        refresh()

        def export_professor() -> None:
            options = professor_options()
            selection = listing.curselection()
            if not selection:
                self.show_notice("Select a professor first")
                return
            dialog.destroy()
            self._export_professor_pdf(
                options[selection[0]].rsplit("  —  ", 1)[0])

        listing.bind("<Double-Button-1>", lambda _event: export_professor())

        buttons = ttk.Frame(frame)
        buttons.pack(fill="x")

        def export_all() -> None:
            dialog.destroy()
            self._export_full_html()

        ttk.Button(buttons, text="⭳  All schedules (HTML)",
                   command=export_all).pack(side="left")
        ttk.Button(buttons, text="Cancel",
                   command=dialog.destroy).pack(side="right", padx=(8, 0))
        ttk.Button(buttons, text="Export PDF", style="Primary.TButton",
                   command=export_professor).pack(side="right")

    def _export_professor_pdf(self, professor_name: str) -> None:
        schedules = [s for s in self._all_schedules()
                     if s.professor == professor_name]
        if not schedules:
            self.show_notice(f"No schedules to export for {professor_name}")
            return
        department = self._professor_department(schedules)
        path = filedialog.asksaveasfilename(
            parent=self.root, defaultextension=".pdf",
            initialfile=professor_pdf_filename(professor_name),
            filetypes=[("PDF document", "*.pdf"), ("All files", "*.*")],
        )
        if not path:
            return
        try:
            sig_name = str(self.current_user.get("signatory_name", "")).strip()
            sig_title = str(self.current_user.get("signatory_title", "")).strip()
            signatories = [(sig_name, sig_title)] if sig_name else None
            semester = next((s.semester for s in schedules if s.semester), "")
            export_professor_pdf(
                Path(path),
                schedules,
                professor_name,
                department=department,
                semester=semester,
                signatories=signatories,
            )
        except (OSError, FPDFException) as error:
            self.show_notice(f"Could not export: {error}")
            return
        self.log(f"Exported {len(schedules)} classes for {professor_name} to {path}")
        self.show_notice(
            f"Exported {professor_name}'s schedule ({len(schedules)} classes)")
        webbrowser.open(Path(path).resolve().as_uri())

    def _professor_department(self, schedules: list[Schedule]) -> str:
        departments = {d.code: d.name for d in self.database.load_departments()}
        codes = {s.department for s in schedules if s.department}
        return " / ".join(sorted(departments.get(code, code) for code in codes))

    def _export_full_html(self) -> None:
        schedules = self._filtered_schedules()
        if not schedules:
            self.show_notice("Nothing to export with the current filters")
            return
        path = filedialog.asksaveasfilename(
            parent=self.root, defaultextension=".html", initialfile="schedule.html",
            filetypes=[("HTML document", "*.html"), ("All files", "*.*")],
        )
        if not path:
            return
        active_filters = escape(
            ", ".join(
                f"{key}={variable.get()}" for key, variable in self.filters.items()
                if variable.get() != FILTER_ALL
            ) or "none"
        )
        rows = "\n".join(
            "<tr>"
            + "".join(f"<td>{value}</td>" for value in (
                escape(s.day), escape(s.time_display), escape(s.program), escape(s.year),
                escape(s.subject), escape(s.subject_type), escape(s.professor),
                escape(s.room),
            ))
            + "</tr>"
            for s in schedules
        )
        html = f"""<!DOCTYPE html>
<html><head><meta charset="utf-8"><title>Class Schedule</title>
<style>
 body {{ font-family: 'Segoe UI', Arial, sans-serif; margin: 24px; }}
 h1 {{ font-size: 20px; }}
 table {{ border-collapse: collapse; width: 100%; }}
 th, td {{ border: 1px solid #9aa0a6; padding: 6px 10px; font-size: 12px; text-align: left; }}
 th {{ background: #1e3a8a; color: #fff; }}
 tr:nth-child(even) td {{ background: #f3f4f6; }}
</style></head>
<body>
<h1>Class Schedule</h1>
<p>Generated {datetime.now().strftime('%Y-%m-%d %H:%M')} — filters: {active_filters}</p>
<table>
<tr><th>Day</th><th>Time</th><th>Program</th><th>Year</th><th>Subject</th>
<th>Type</th><th>Professor</th><th>Room</th></tr>
{rows}
</table>
</body></html>
"""
        try:
            Path(path).write_text(html, encoding="utf-8")
        except OSError as error:
            self.show_notice(f"Could not export: {error}")
            return
        self.log(f"Exported {len(schedules)} schedule rows to {path}")
        self.show_notice(f"Exported {len(schedules)} rows — use Print in your browser")
        webbrowser.open(Path(path).resolve().as_uri())

    # ------------------------------------------------------------------ notice / theme / settings

    def show_notice(self, message: str) -> None:
        self.notice.set(message)
        if not self.notice_container.winfo_ismapped():
            self.notice_container.pack(fill="x", pady=(0, 8), before=self.content)
        if self.notice_after_id:
            self.root.after_cancel(self.notice_after_id)
        self.notice_after_id = self.root.after(3000, self._hide_notice)

    def _hide_notice(self) -> None:
        self.notice.set("")
        self.notice_after_id = None

    def _apply_theme(self, theme_name: str) -> None:
        if theme_name not in THEMES:
            return
        self.theme_name = theme_name
        self.COLORS = dict(THEMES[theme_name])
        self.database.set_setting("theme", theme_name)
        self.root.configure(bg=self.COLORS["background"])
        self._configure_styles()
        self._rebuild_interface()
        self.log(f"Theme changed to {theme_name}")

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
        directory = filedialog.askdirectory(title="Choose or create a folder for the database")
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
        for variable in self.selected.values():
            variable.set("")
        self.time_start = self.time_end = None
        for variable in self.filters.values():
            variable.set(FILTER_ALL)
        self._apply_theme(self.database.get_setting("theme") or "light")
        if hasattr(self, "database_path_label") and self.database_path_label.winfo_exists():
            self.database_path_label.configure(text=str(target))
        if copied:
            self.show_notice(f"Database moved with all data to {directory}")
        else:
            self.show_notice(f"Using existing database in {directory}")
        self.log(f"Database switched to {target} ({'copied' if copied else 'existing'})")

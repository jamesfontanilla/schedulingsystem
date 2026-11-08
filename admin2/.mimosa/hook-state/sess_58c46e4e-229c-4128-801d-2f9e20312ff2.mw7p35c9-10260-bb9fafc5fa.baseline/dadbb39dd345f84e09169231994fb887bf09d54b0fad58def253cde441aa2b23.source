"""Tabulated PDF export of one professor's weekly class schedule."""

from __future__ import annotations

import re
from datetime import datetime
from pathlib import Path

from fpdf import FPDF, FPDFException  # noqa: F401 — FPDFException re-exported for ui.py error handling
from fpdf.enums import XPos, YPos
from fpdf.fonts import FontFace

from admin2_app.shared import Schedule

DAY_ORDER = ("Monday", "Tuesday", "Wednesday", "Thursday", "Friday",
             "Saturday", "Sunday")

HEADER_FILL = (30, 58, 138)  # indigo, matches the slate/indigo app theme
STRIPE_FILL = (243, 244, 246)
INK = (15, 23, 42)
MUTED = (100, 116, 139)


def professor_pdf_filename(professor_name: str) -> str:
    """Build a safe default file name such as Professor_Schedule_Jane_Doe.pdf."""
    cleaned = re.sub(r"[^A-Za-z0-9]+", "_", professor_name).strip("_") or "Unknown"
    return f"Professor_Schedule_{cleaned}.pdf"


def sorted_professor_rows(schedules: list[Schedule],
                          professor_name: str) -> list[Schedule]:
    """The professor's classes ordered Monday to Sunday, then by start time."""
    rows = [s for s in schedules if s.professor == professor_name]
    rows.sort(key=lambda s: (
        DAY_ORDER.index(s.day) if s.day in DAY_ORDER else len(DAY_ORDER),
        s.start_minutes, s.program, s.subject,
    ))
    return rows


def _latin(text: str) -> str:
    """Core PDF fonts only cover latin-1; swap anything outside that range."""
    return str(text).encode("latin-1", "replace").decode("latin-1")


def export_professor_pdf(path: Path, schedules: list[Schedule],
                         professor_name: str, department: str = "") -> None:
    """Write a tabulated PDF of ``professor_name``'s classes to ``path``."""
    rows = sorted_professor_rows(schedules, professor_name)
    pdf = FPDF(orientation="landscape", format="A4")
    pdf.alias_nb_pages()
    pdf.set_auto_page_break(auto=True, margin=18)
    pdf.add_page()

    pdf.set_font("helvetica", "B", 16)
    pdf.set_text_color(*INK)
    pdf.cell(0, 10, _latin(f"Professor Schedule - {professor_name}"),
             new_x=XPos.LMARGIN, new_y=YPos.NEXT)
    pdf.set_font("helvetica", "", 10)
    pdf.set_text_color(*MUTED)
    subtitle = f"Generated {datetime.now().strftime('%Y-%m-%d %H:%M')}"
    if department:
        subtitle = f"{department}  |  {subtitle}"
    pdf.cell(0, 8, _latin(subtitle), new_x=XPos.LMARGIN, new_y=YPos.NEXT)
    pdf.ln(6)
    pdf.set_text_color(*INK)

    pdf.set_font("helvetica", "", 10)
    with pdf.table(
        headings_style=FontFace(emphasis="BOLD", color=(255, 255, 255),
                                fill_color=HEADER_FILL),
        cell_fill_color=STRIPE_FILL, cell_fill_mode="ROWS",
        line_height=6.5, padding=2.5, text_align="LEFT",
        col_widths=(58, 88, 82, 62, 200, 72, 72),
    ) as table:
        header = table.row()
        for heading in ("Day", "Time", "Program", "Year", "Subject",
                        "Type", "Room"):
            header.cell(heading)
        for schedule in rows:
            row = table.row()
            row.cell(_latin(schedule.day))
            row.cell(_latin(schedule.time_display))
            row.cell(_latin(schedule.program))
            row.cell(_latin(schedule.year))
            row.cell(_latin(schedule.subject))
            row.cell(_latin(schedule.subject_type))
            row.cell(_latin(schedule.room))

    pdf.output(path)

"""Quezon City University — Teaching Load time-grid PDF export."""

from __future__ import annotations

import re
from datetime import datetime
from pathlib import Path

from fpdf import FPDF, FPDFException  # noqa: F401 — FPDFException re-exported for ui.py error handling

from admin2_app.shared import Schedule

DAY_ORDER = ("Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday")
INK = (15, 23, 42)
MUTED = (71, 85, 105)
GRID_LINE = (100, 116, 139)
HEADER_BG = (241, 245, 249)
CELL_BG = (248, 250, 252)


def professor_pdf_filename(professor_name: str) -> str:
    """Build a safe default file name such as Professor_Schedule_Jane_Doe.pdf."""
    cleaned = re.sub(r"[^A-Za-z0-9]+", "_", professor_name).strip("_") or "Unknown"
    return f"Professor_Schedule_{cleaned}.pdf"


def sorted_professor_rows(schedules: list[Schedule], professor_name: str) -> list[Schedule]:
    """The professor's classes ordered Monday to Saturday, then by start time."""
    rows = [s for s in schedules if s.professor == professor_name]
    rows.sort(key=lambda s: (
        DAY_ORDER.index(s.day) if s.day in DAY_ORDER else len(DAY_ORDER),
        s.start_minutes, s.program, s.subject,
    ))
    return rows


def _latin(text: str) -> str:
    """Core PDF fonts only cover latin-1; swap anything outside that range."""
    return str(text).encode("latin-1", "replace").decode("latin-1")


def _slot_label(start_min: int) -> str:
    def _fmt(m: int) -> str:
        h = (m // 60) % 12 or 12
        return f"{h}:{m % 60:02d}"
    return f"{_fmt(start_min)} - {_fmt(start_min + 30)}"


def export_professor_pdf(
    path: Path,
    schedules: list[Schedule],
    professor_name: str,
    department: str = "",
    school_year: str = "",
    semester: str = "",
    college: str = "",
    signatories: list[tuple[str, str]] | None = None,
    status: str = "PERMANENT / PLANTILLA",
    rank: str = "",
    effectivity_date: str = "",
) -> None:
    """Write a QCU Teaching Load time-grid PDF for ``professor_name`` to ``path``."""
    rows = sorted_professor_rows(schedules, professor_name)
    pdf = FPDF(orientation="portrait", format="A4")
    pdf.set_auto_page_break(auto=True, margin=10)
    pdf.add_page()
    pdf.set_draw_color(*GRID_LINE)
    pdf.set_text_color(*INK)

    # University Header
    pdf.set_font("helvetica", "B", 11)
    pdf.cell(0, 5, "QUEZON CITY UNIVERSITY", align="C", new_x="LMARGIN", new_y="NEXT")
    pdf.set_font("helvetica", "", 7)
    pdf.cell(0, 3.5, "673 Quirino Highway, San Bartolome, Novaliches, Quezon City", align="C", new_x="LMARGIN", new_y="NEXT")
    pdf.set_font("helvetica", "B", 10)
    pdf.cell(0, 6, "TEACHING LOAD", align="C", new_x="LMARGIN", new_y="NEXT")

    # Metadata Block
    left_w, right_w = 95, 95
    y_meta = pdf.get_y()
    pdf.set_font("helvetica", "", 7.5)
    for label, val in (
        ("NAME:", professor_name),
        ("STATUS:", status),
        ("RANK:", rank or "Instructor"),
    ):
        pdf.set_x(10)
        pdf.cell(20, 4.2, label, border=0)
        pdf.set_font("helvetica", "B", 7.5)
        pdf.cell(left_w - 20, 4.2, _latin(val), border="B", new_x="LMARGIN", new_y="NEXT")
        pdf.set_font("helvetica", "", 7.5)

    pdf.set_y(y_meta)
    for label, val in (
        ("COLLEGE:", college or department),
        ("ACADEMIC YEAR:", school_year or f"{datetime.now().year}-{datetime.now().year + 1}"),
        ("SEMESTER:", semester or "1st Semester"),
    ):
        pdf.set_x(10 + left_w + 2)
        pdf.cell(28, 4.2, label, border=0)
        pdf.set_font("helvetica", "B", 7.5)
        pdf.cell(right_w - 30, 4.2, _latin(val), border="B", new_x="LMARGIN", new_y="NEXT")
        pdf.set_font("helvetica", "", 7.5)

    pdf.ln(3)

    # Time-Grid Table: 7:00 AM (420) to 9:00 PM (1260) -> 28 slots of 30 mins
    time_w = 22
    day_w = (190 - time_w) / 6
    slot_h = 4.6
    y_grid = pdf.get_y()

    # Header Row
    pdf.set_fill_color(*HEADER_BG)
    pdf.set_font("helvetica", "B", 7)
    pdf.set_xy(10, y_grid)
    pdf.cell(time_w, 5.5, "TIME", border=1, align="C", fill=True)
    for d in DAY_ORDER:
        pdf.cell(day_w, 5.5, d.upper(), border=1, align="C", fill=True)

    y_slots = y_grid + 5.5
    num_slots = 28  # 420..1260
    pdf.set_font("helvetica", "", 6.2)
    for idx in range(num_slots):
        y = y_slots + idx * slot_h
        pdf.set_xy(10, y)
        pdf.cell(time_w, slot_h, _slot_label(420 + idx * 30), border=1, align="C")
        for d_idx in range(6):
            pdf.cell(day_w, slot_h, "", border=1)

    # Overlay Scheduled Classes
    for s in rows:
        if s.day not in DAY_ORDER:
            continue
        d_idx = DAY_ORDER.index(s.day)
        start_idx = max(0, (s.start_minutes - 420) // 30)
        end_idx = min(num_slots, (s.end_minutes - 420 + 29) // 30)
        span = max(1, end_idx - start_idx)
        x = 10 + time_w + d_idx * day_w
        y = y_slots + start_idx * slot_h
        h = span * slot_h
        pdf.set_fill_color(*CELL_BG)
        pdf.rect(x, y, day_w, h, style="DF")
        sec = f"-{s.section}" if getattr(s, "section", "") else ""
        room_txt = f"{s.room_building}{s.room}" if s.room_building and not s.room.startswith(s.room_building) else s.room
        lines = [
            s.subject[:22],
            f"{s.program[:12]}{sec}",
            s.subject_type,
            s.time_display.replace(" ", ""),
            room_txt,
        ]
        pdf.set_xy(x + 0.5, y + 1.0)
        pdf.set_font("helvetica", "B", 5.8)
        pdf.multi_cell(day_w - 1, 2.8, _latin("\n".join(p for p in lines if p)), align="C")

    # Summary Rows below Grid
    y_sum = y_slots + num_slots * slot_h
    pdf.set_font("helvetica", "B", 6.2)
    for label in ("OFFICIAL TIME", "ADVISING TIME", "LUNCH BREAK", "OVERLOAD"):
        pdf.set_xy(10, y_sum)
        pdf.cell(time_w, 4.2, label, border=1, align="L")
        for d_idx in range(6):
            txt = "REST DAY" if (label == "OFFICIAL TIME" and d_idx == 5) else ""
            pdf.cell(day_w, 4.2, txt, border=1, align="C")
        y_sum += 4.2

    # Faculty Workload & Acceptance
    total_hours = sum(max(0.0, (s.end_minutes - s.start_minutes) / 60.0) for s in rows)
    overload = max(0.0, total_hours - 30.0)
    pdf.set_y(y_sum + 3)
    y_work = pdf.get_y()
    pdf.set_font("helvetica", "B", 7)
    pdf.cell(95, 4, "FACULTY WORKLOAD", new_x="LMARGIN", new_y="NEXT")
    pdf.set_font("helvetica", "", 6.8)
    for lbl, val in (
        ("Total No. of Hours (Regular load)", f"{min(total_hours, 30.0):.1f}"),
        ("T O T A L", f"{total_hours:.1f}"),
        ("Total No. of Hours (Overload/AAA)", f"{overload:.1f}"),
    ):
        pdf.set_x(10)
        pdf.cell(65, 3.8, lbl)
        pdf.cell(20, 3.8, val, border="B", align="C", new_x="LMARGIN", new_y="NEXT")

    pdf.set_xy(110, y_work)
    pdf.set_font("helvetica", "", 6.2)
    eff = effectivity_date or datetime.now().strftime("%B %d, %Y")
    pdf.multi_cell(
        90, 3.2,
        _latin(
            f"Effectivity Date: {eff}\n"
            "I HEREBY ACCEPT the above-stated Teaching Load including all its functions "
            "and responsibilities relating to teaching these subjects without any prejudice to QCU."
        ),
    )

    # Signatories
    pdf.set_y(max(pdf.get_y(), y_work + 18) + 6)
    pdf.set_font("helvetica", "B", 7)
    pdf.cell(95, 4, "CHECKED/ATTESTED BY:")
    pdf.cell(95, 4, "APPROVED BY:", new_x="LMARGIN", new_y="NEXT")
    pdf.ln(5)
    sigs = signatories or [("Program Chair", f"Program Chair, {department or 'Department'}")]
    pdf.set_font("helvetica", "B", 7)
    for name, title in sigs[:2]:
        pdf.cell(95, 3.8, _latin(name), align="L")
        pdf.cell(95, 3.8, "VP for Academic Affairs", align="L", new_x="LMARGIN", new_y="NEXT")
        pdf.set_font("helvetica", "", 6.5)
        pdf.cell(95, 3.5, _latin(title), align="L")
        pdf.cell(95, 3.5, "Quezon City University", align="L", new_x="LMARGIN", new_y="NEXT")
        pdf.set_font("helvetica", "B", 7)

    pdf.output(path)

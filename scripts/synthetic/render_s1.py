"""Renderer for the S1 layout (FR-SYN-01).

Geometry follows the real sample S1 (US Letter): a QR-like block top right, a
bordered three-column patient header box, the department title, a bordered
column header "Test Name - specimen & method | Result | Unit | Biological Ref.
Interval", a bold profile heading, indented sub-headings, test names whose
"(method)" text wraps to a second line, "--End of Report --", a "Verified &
Certified By" block and "Page X of Y". Every department starts a new page and
the header repeats on every page. On qualitative departments (urine, serology)
a non-numeric reference range is printed in a serif font about half a line
below its row, as S1 prints its urine page. Coordinates are in points from
the top of the page; draw() converts to ReportLab's bottom-left origin.
"""
from __future__ import annotations

import io
import random

from reportlab.lib.utils import simpleSplit
from reportlab.pdfbase.pdfmetrics import stringWidth
from reportlab.pdfgen import canvas

from scripts.synthetic.model import Department, Document, Row
from scripts.synthetic.oracle import parse_reference

PAGE_W, PAGE_H = 612.0, 792.0
SANS, SANS_BOLD, SERIF, SERIF_BOLD = "Helvetica", "Helvetica-Bold", "Times-Roman", "Times-Bold"
SIZE = 8.3
X_PROFILE, X_NAME, X_RESULT, X_UNIT, X_REF = 42.5, 54.5, 252.5, 360.5, 438.5
NAME_WRAP = 166.0
CONTENT_TOP = 236.2
ROWS_BOTTOM = 694.0
ROW_HEIGHT = 20.4
LINE_HEIGHT = 12.0
PROFILE_GAP = 27.0
PROFILE_LEAD = 8.0
SERIF_DROP = 7.4
END_GAP = 16.0
SIGNATURE_HEIGHT = 70.0
PAGE_BOTTOM = 700.0
CENTER_X = 302.0
SIGNATURE_X = 487.0
FOOTER_LINE = "SYNTHETIC TEST DOCUMENT - NOT FOR CLINICAL USE"
END_OF_REPORT = "--End of Report --"
VERIFIED = "Verified & Certified By"
COLUMN_HEADERS = ("Test Name - specimen & method", "Result", "Unit", "Biological Ref. Interval")


def name_lines(name: str) -> list[str]:
    return simpleSplit(name, SANS, SIZE, NAME_WRAP)


def row_height(row: Row) -> float:
    lines = len(name_lines(row.name))
    return ROW_HEIGHT if lines == 1 else LINE_HEIGHT * lines


def serif_reference(department: Department, row: Row) -> bool:
    """S1 prints numeric ranges inline and every other reference half a line lower in a serif font."""
    return department.qualitative_style and parse_reference(row.reference_range) is None


class _Page:
    def __init__(self, department_index: int):
        self.department_index = department_index
        self.ops: list[tuple] = []


class S1Layout:
    """Places rows on pages (pass 1) then draws them (pass 2), so 'Page X of Y' is known."""

    def __init__(self, document: Document, seed: int):
        self.document = document
        self.qr_rng = random.Random(seed)
        self.pages: list[_Page] = []

    # ---- pass 1: placement ----
    def place(self) -> None:
        for index, department in enumerate(self.document.departments):
            self._place_department(index, department)
        self.document.page_count = len(self.pages)
        self.document.page_departments = [page.department_index for page in self.pages]

    def _new_page(self, department_index: int) -> float:
        self.pages.append(_Page(department_index))
        return CONTENT_TOP

    def _place_department(self, index: int, department: Department) -> None:
        y = self._new_page(index)
        page = self.pages[-1]
        for profile in department.profiles:
            first_group = profile.groups[0]
            first_need = row_height(first_group.rows[0]) + (ROW_HEIGHT if first_group.subheading else 0)
            if y + PROFILE_LEAD + PROFILE_GAP + first_need > ROWS_BOTTOM:
                y = self._new_page(index)
                page = self.pages[-1]
            if y > CONTENT_TOP:
                y += PROFILE_LEAD
            page.ops.append(("profile", y, profile.heading))
            y += PROFILE_GAP
            for group in profile.groups:
                if group.subheading:
                    if y + ROW_HEIGHT + row_height(group.rows[0]) > ROWS_BOTTOM:
                        y = self._new_page(index)
                        page = self.pages[-1]
                    page.ops.append(("subheading", y, group.subheading))
                    y += ROW_HEIGHT
                for row in group.rows:
                    height = row_height(row)
                    if y + height > ROWS_BOTTOM:
                        y = self._new_page(index)
                        page = self.pages[-1]
                    row.page = len(self.pages)
                    page.ops.append(("row", y, row, serif_reference(department, row)))
                    y += height
        end_y = y + END_GAP - ROW_HEIGHT + LINE_HEIGHT
        page.ops.append(("end", end_y))
        signature_y = end_y + 12.0
        overflow = signature_y + SIGNATURE_HEIGHT > PAGE_BOTTOM
        if overflow or (self.document.force_signature_page and index == len(self.document.departments) - 1):
            signature_y = self._new_page(index) - 4.0
            page = self.pages[-1]
        page.ops.append(("signature", signature_y, department.signer))

    # ---- pass 2: drawing ----
    def render(self) -> bytes:
        self.place()
        buffer = io.BytesIO()
        pdf = canvas.Canvas(buffer, pagesize=(PAGE_W, PAGE_H), invariant=1, pageCompression=1)
        pdf.setTitle(f"Laboratory report {self.document.stem}")
        pdf.setAuthor("synthetic-lab-report-generator")
        pdf.setCreator("synthetic-lab-report-generator")
        pdf.setSubject(FOOTER_LINE)
        qr = self._qr_modules()
        for number, page in enumerate(self.pages, start=1):
            department = self.document.departments[page.department_index]
            self._draw_header(pdf, department, qr)
            for op in page.ops:
                self._draw_op(pdf, op)
            self._text(pdf, 528.5, 708.7, f"Page {number} of {len(self.pages)}", SANS, 7.5)
            width = stringWidth(FOOTER_LINE, SANS, 6.0)
            self._text(pdf, CENTER_X - width / 2, 724.0, FOOTER_LINE, SANS, 6.0)
            pdf.showPage()
        pdf.save()
        return buffer.getvalue()

    @staticmethod
    def _text(pdf: canvas.Canvas, x: float, top: float, text: str, font: str = SANS, size: float = SIZE) -> None:
        pdf.setFont(font, size)
        pdf.drawString(x, PAGE_H - top - size * 0.82, text)

    def _centered(self, pdf, center: float, top: float, text: str, font: str, size: float) -> None:
        self._text(pdf, center - stringWidth(text, font, size) / 2, top, text, font, size)

    def _fit(self, text: str, font: str, size: float, width: float) -> float:
        while size > 5.5 and stringWidth(text, font, size) > width:
            size -= 0.3
        return size

    def _qr_modules(self) -> list[tuple[int, int]]:
        modules = 25
        cells = set()
        for row in range(modules):
            for col in range(modules):
                if self.qr_rng.random() < 0.48:
                    cells.add((row, col))
        for top, left in ((0, 0), (0, modules - 7), (modules - 7, 0)):
            for r in range(7):
                for c in range(7):
                    ring = r in (0, 6) or c in (0, 6)
                    core = 2 <= r <= 4 and 2 <= c <= 4
                    cells.discard((top + r, left + c))
                    if ring or core:
                        cells.add((top + r, left + c))
        return sorted(cells)

    def _draw_header(self, pdf: canvas.Canvas, department: Department, qr: list[tuple[int, int]]) -> None:
        patient = self.document.patient
        cell = 83.25 / 25
        pdf.setFillGray(0)
        for row, col in qr:
            pdf.rect(504.5 + col * cell, PAGE_H - 41.5 - (row + 1) * cell, cell, cell, stroke=0, fill=1)
        pdf.setLineWidth(1.0)
        for y in (128.95, 149.45, 168.2, 188.95):
            pdf.line(36.1, PAGE_H - y, 594.1, PAGE_H - y)
        for x in (36.1, 228.5, 384.1, 594.1):
            pdf.line(x, PAGE_H - 128.95, x, PAGE_H - 188.95)
        # Row 1: name | age / gender | registered
        self._text(pdf, 42.5, 136.7, "Name")
        self._text(pdf, 72.5, 137.6, ":", SANS, 7.5)
        size = self._fit(patient.printed_name, SANS_BOLD, SIZE, 146)
        self._text(pdf, 78.5, 137.9, patient.printed_name, SANS_BOLD, size)
        self._text(pdf, 233.6, 137.9, "Age / Gender")
        self._text(pdf, 295.7, 136.8, ":", SERIF, 8.9)
        self._text(pdf, 300.0, 137.9, f"{patient.age} {patient.age_unit}")
        self._text(pdf, 340.6, 136.4, "/", SERIF_BOLD, 8.8)
        self._text(pdf, 345.1, 137.9, patient.sex)
        self._label_date(pdf, 137.9, "Registered Date", patient.registered_date, patient.registered_time, 7.5)
        # Row 2: PID | ref by | sample collected
        self._text(pdf, 42.5, 156.7, "PID No.")
        self._text(pdf, 81.1, 155.6, ":", SERIF, 8.9)
        self._text(pdf, 89.3, 157.0, patient.patient_id, SANS_BOLD, SIZE)
        pid_end = 89.3 + stringWidth(patient.patient_id, SANS_BOLD, SIZE)
        if patient.secondary_id:
            self._text(pdf, pid_end + 14, 155.7, "/", SERIF_BOLD, 8.8)
            self._text(pdf, pid_end + 20, 156.7, patient.secondary_id, SANS_BOLD, 7.5)
        self._text(pdf, 232.0, 155.3, "Ref By")
        self._text(pdf, 263.2, 154.2, ":", SERIF, 8.9)
        if patient.referred_by:
            size = self._fit(patient.referred_by, SANS, SIZE, 112)
            self._text(pdf, 268.5, 155.3, patient.referred_by, SANS, size)
        self._label_date(pdf, 155.5, "Sample Collected Date", patient.collected_date, patient.collected_time, SIZE)
        # Row 3: barcode-font id line | client | certified
        barcode = patient.patient_id
        size = self._fit(barcode, SERIF, 21.3, 110)
        self._text(pdf, 45.2, 166.0, barcode, SERIF, size)
        if patient.secondary_id:
            end = 45.2 + stringWidth(barcode, SERIF, size)
            self._text(pdf, end + 6, 175.6, "/", SERIF_BOLD, 8.8)
            self._text(pdf, end + 18, 166.0, patient.secondary_id, SERIF, size)
        self._text(pdf, 233.6, 174.1, "Client Name")
        self._text(pdf, 290.1, 174.3, ":", SERIF, 8.9)
        if patient.client_name:
            size = self._fit(patient.client_name, SANS, SIZE, 86)
            self._text(pdf, 295.5, 174.1, patient.client_name, SANS, size)
        self._label_date(pdf, 174.4, "Certified Date/Time", department.certified_date, department.certified_time,
                         SIZE)
        # Department title and the bordered column header.
        self._centered(pdf, CENTER_X, 198.1, department.title, SANS_BOLD, SIZE)
        pdf.rect(36.5, PAGE_H - 226.9, 558.0, 19.9, stroke=1, fill=0)
        self._text(pdf, 42.5, 214.1, COLUMN_HEADERS[0], SANS_BOLD)
        self._text(pdf, 247.8, 215.5, COLUMN_HEADERS[1], SANS_BOLD)
        self._text(pdf, 360.5, 215.5, COLUMN_HEADERS[2], SANS_BOLD)
        self._text(pdf, 438.5, 214.1, COLUMN_HEADERS[3], SANS_BOLD)

    def _label_date(self, pdf, top: float, label: str, date: str | None, time: str | None, time_size: float) -> None:
        self._text(pdf, 386.1, top, label)
        self._text(pdf, 487.8, top - 1.1, ":", SERIF, 8.9)
        if date:
            self._text(pdf, 493.6, top + 0.2, date)
        if time:
            self._text(pdf, 548.8, top, time, SANS, time_size)

    def _draw_op(self, pdf: canvas.Canvas, op: tuple) -> None:
        kind, y = op[0], op[1]
        if kind == "profile":
            self._text(pdf, X_PROFILE, y, op[2], SANS_BOLD)
        elif kind == "subheading":
            self._text(pdf, X_NAME, y, op[2])
        elif kind == "row":
            self._draw_row(pdf, y, op[2], op[3])
        elif kind == "end":
            self._centered(pdf, CENTER_X, y, END_OF_REPORT, SANS_BOLD, 5.8)
        elif kind == "signature":
            self._draw_signature(pdf, y, op[2])

    def _draw_row(self, pdf: canvas.Canvas, y: float, row: Row, serif_ref: bool) -> None:
        # Name lines first, so the text layer keeps a wrapped name contiguous.
        for offset, line in enumerate(name_lines(row.name)):
            self._text(pdf, X_NAME, y + offset * LINE_HEIGHT, line)
        self._text(pdf, X_RESULT, y, row.value, SANS_BOLD if row.emphasis else SANS)
        if row.unit:
            self._text(pdf, X_UNIT, y, row.unit)
        if serif_ref:
            self._text(pdf, X_REF, y + SERIF_DROP, row.reference_range, SERIF, 8.9)
        else:
            self._text(pdf, X_REF, y, row.reference_range)

    def _draw_signature(self, pdf: canvas.Canvas, y: float, signer) -> None:
        self._centered(pdf, SIGNATURE_X, y, VERIFIED, SANS_BOLD, SIZE)
        pdf.setLineWidth(1.2)
        base = PAGE_H - (y + 24)
        path = pdf.beginPath()
        path.moveTo(SIGNATURE_X - 26, base)
        path.curveTo(SIGNATURE_X - 14, base + 12, SIGNATURE_X - 6, base - 8, SIGNATURE_X + 4, base + 4)
        path.curveTo(SIGNATURE_X + 12, base + 14, SIGNATURE_X + 18, base - 6, SIGNATURE_X + 28, base + 6)
        pdf.drawPath(path, stroke=1, fill=0)
        center = min(SIGNATURE_X, 588.0 - stringWidth(signer.name, SANS_BOLD, SIZE) / 2)
        self._centered(pdf, center, y + 38, signer.name, SANS_BOLD, SIZE)
        self._centered(pdf, center, y + 50, signer.title, SANS_BOLD, SIZE)


def render(document: Document, seed: int) -> bytes:
    return S1Layout(document, seed).render()

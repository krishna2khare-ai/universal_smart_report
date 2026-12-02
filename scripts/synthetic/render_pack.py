"""Renderer for the test-pack layout (FR-SYN-01): the style of test_documents/smart_report_test_pack/.

A4 page: laboratory name and a red "TEST DATA ONLY" line, a two-column
patient block, one section per page under a bold section title, a four-column
table TEST | RESULT | UNIT | REFERENCE RANGE with a rule under the header, and
a footer line plus "Page X of Y". The header block repeats on every page.
"""
from __future__ import annotations

import io

from reportlab.pdfbase.pdfmetrics import stringWidth
from reportlab.pdfgen import canvas

from scripts.synthetic.model import Document, Row

PAGE_W, PAGE_H = 595.2756, 841.8898
SANS, SANS_BOLD = "Helvetica", "Helvetica-Bold"
X_NAME, X_RESULT, X_UNIT, X_REF = 45.0, 245.0, 335.0, 435.0
ROWS_TOP = 217.0
ROW_STEP = 22.0
ROWS_BOTTOM = 770.0
SUBTITLE = "TEST DATA ONLY - NOT FOR CLINICAL USE"
FOOTER_LINE = "SYNTHETIC TEST DOCUMENT - NOT FOR CLINICAL USE"
COLUMN_HEADERS = ("TEST", "RESULT", "UNIT", "REFERENCE RANGE")


class PackLayout:
    def __init__(self, document: Document):
        self.document = document
        self.pages: list[tuple[int, str, list[Row]]] = []

    def place(self) -> None:
        for index, department in enumerate(self.document.departments):
            rows = department.rows
            per_page = int((ROWS_BOTTOM - ROWS_TOP) // ROW_STEP)
            for start in range(0, len(rows), per_page):
                chunk = rows[start:start + per_page]
                self.pages.append((index, department.title, chunk))
                for row in chunk:
                    row.page = len(self.pages)
        self.document.page_count = len(self.pages)
        self.document.page_departments = [index for index, _, _ in self.pages]

    def render(self) -> bytes:
        self.place()
        buffer = io.BytesIO()
        pdf = canvas.Canvas(buffer, pagesize=(PAGE_W, PAGE_H), invariant=1, pageCompression=1)
        pdf.setTitle(f"Laboratory report {self.document.stem}")
        pdf.setAuthor("synthetic-lab-report-generator")
        pdf.setCreator("synthetic-lab-report-generator")
        pdf.setSubject(FOOTER_LINE)
        for number, (_, title, rows) in enumerate(self.pages, start=1):
            self._draw_header(pdf)
            self._text(pdf, 45, 156, title, SANS_BOLD, 13)
            for x, label in zip((X_NAME, X_RESULT, X_UNIT, X_REF), COLUMN_HEADERS):
                self._text(pdf, x, 192, label, SANS_BOLD, 9)
            pdf.setLineWidth(0.8)
            pdf.line(45, PAGE_H - 207, 550, PAGE_H - 207)
            for offset, row in enumerate(rows):
                top = ROWS_TOP + offset * ROW_STEP
                self._text(pdf, X_NAME, top, row.name)
                self._text(pdf, X_RESULT, top, row.value)
                if row.unit:
                    self._text(pdf, X_UNIT, top, row.unit)
                self._text(pdf, X_REF, top, row.reference_range)
            self._text(pdf, 45, 798, FOOTER_LINE, SANS, 8)
            self._text(pdf, 509, 798, f"Page {number} of {len(self.pages)}", SANS, 8)
            pdf.showPage()
        pdf.save()
        return buffer.getvalue()

    @staticmethod
    def _text(pdf: canvas.Canvas, x: float, top: float, text: str, font: str = SANS, size: float = 9) -> None:
        pdf.setFont(font, size)
        pdf.drawString(x, PAGE_H - top - size * 0.82, text)

    def _draw_header(self, pdf: canvas.Canvas) -> None:
        document = self.document
        patient = document.patient
        title = document.laboratory_name or ""
        self._text(pdf, (PAGE_W - stringWidth(title, SANS_BOLD, 15)) / 2, 32, title, SANS_BOLD, 15)
        pdf.setFillColorRGB(0.75, 0.05, 0.05)
        self._text(pdf, (PAGE_W - stringWidth(SUBTITLE, SANS_BOLD, 9)) / 2, 55, SUBTITLE, SANS_BOLD, 9)
        pdf.setFillGray(0)
        self._text(pdf, 45, 90, f"Patient: {patient.printed_name}")
        self._text(pdf, 300, 90, f"Patient ID: {patient.patient_id}")
        self._text(pdf, 45, 106, f"Age / Sex: {patient.age} {patient.age_unit} / {patient.sex}")
        self._text(pdf, 300, 106, f"Collected: {patient.collected_date}")
        self._text(pdf, 45, 122, f"Reported: {document.report_date}")
        if patient.referred_by:
            self._text(pdf, 300, 122, f"Referred By: {patient.referred_by}")


def render(document: Document) -> bytes:
    return PackLayout(document).render()

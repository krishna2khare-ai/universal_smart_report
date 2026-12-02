"""Render the draft Smart Report PDF (FR-PDF-02..06, BR-SR-01, OQ-SR-07).

The layout and data rules live in report_view.build_report_view; this module
only draws that model with ReportLab, reusing the existing styles, profile
illustrations and explanation cards.
"""
from __future__ import annotations

import re
from pathlib import Path
from typing import Any
from xml.sax.saxutils import escape

from reportlab.lib import colors
from reportlab.lib.pagesizes import A4, landscape
from reportlab.lib.styles import ParagraphStyle, getSampleStyleSheet
from reportlab.lib.units import mm
from reportlab.platypus import (
    HRFlowable,
    Image as RLImage,
    KeepTogether,
    Paragraph,
    SimpleDocTemplate,
    Spacer,
    Table,
    TableStyle,
)

from app.services.report_generation.report_view import (
    DRAFT_BANNER,
    ExplanationState,
    ResultStatus,
    build_report_view,
)

# OQ-SR-07: stamped into the PDF Subject and Keywords of every generated report
# so the pipeline can refuse a generated report offered back as input.
GENERATED_REPORT_MARKER = "universal-smart-report:generated-draft:v1"
GENERATOR_NAME = "Universal Smart Report Generator"
REPORT_TITLE = "Smart Laboratory Report"

NOT_STATED = "Not stated in source"
PAGE_WIDTH, PAGE_HEIGHT = landscape(A4)
MARGIN = 10 * mm
BANNER_HEIGHT = 7 * mm
BANNER_WIDTH = PAGE_WIDTH - 2 * MARGIN
# SimpleDocTemplate's frame keeps 6 pt padding on each side.
CONTENT_WIDTH = PAGE_WIDTH - 2 * MARGIN - 12

STATUS_LABELS = {
    ResultStatus.NORMAL.value: "Normal",
    ResultStatus.HIGH.value: "High",
    ResultStatus.LOW.value: "Low",
    ResultStatus.UNCLASSIFIED.value: "Not classified",
}
STATUS_COLOURS = {
    ResultStatus.NORMAL.value: "#1E6B52",
    ResultStatus.HIGH.value: "#9A3412",
    ResultStatus.LOW.value: "#9A3412",
    ResultStatus.UNCLASSIFIED.value: "#526477",
}
EXPLANATION_LABELS = {
    ExplanationState.EXPLAINED.value: "See explanation below",
    ExplanationState.EXPLANATION_UNAVAILABLE.value: "Unavailable - clinician review required",
    ExplanationState.SAFETY_BLOCKED.value: "Withheld by safety check - clinician review required",
    ExplanationState.NOT_REQUESTED.value: "-",
}
EXPLANATION_HEADINGS = {
    "what it measures": "What it measures",
    "why it matters": "Why it matters",
    "understanding your result": "Understanding your result",
    "what to discuss next": "What to discuss next",
    "limitations": "Limitations",
}


def _text(value: Any, fallback: str = "") -> str:
    """Escape source text before placing it inside a ReportLab Paragraph."""
    if value is None or str(value).strip() == "":
        return escape(fallback)
    return escape(str(value).strip())


def _href(url: str) -> str:
    return escape(url, {"'": "&apos;", '"': "&quot;"})


def _styles():
    styles = getSampleStyleSheet()

    def add(name: str, parent: str, **kwargs):
        styles.add(ParagraphStyle(name=name, parent=styles[parent], **kwargs))

    add("SRTitle", "Title", fontName="Helvetica-Bold", fontSize=18, leading=21,
        textColor=colors.HexColor("#16324F"), alignment=0, spaceAfter=2)
    add("SRSubtitle", "Normal", fontSize=7.5, leading=9, textColor=colors.HexColor("#526477"), spaceAfter=3)
    add("SRBody", "BodyText", fontSize=7.2, leading=8.5, textColor=colors.HexColor("#263746"))
    add("SRCount", "BodyText", fontName="Helvetica-Bold", fontSize=11, leading=13,
        textColor=colors.HexColor("#16324F"))
    add("SRSmall", "BodyText", fontSize=6.2, leading=7.4, textColor=colors.HexColor("#526477"))
    add("SRSection", "Heading2", fontSize=9.5, leading=11, textColor=colors.HexColor("#16324F"),
        spaceBefore=5, spaceAfter=3)
    add("SRWarning", "BodyText", fontSize=7.1, leading=9, textColor=colors.HexColor("#7A3E00"))
    add("SRFootnote", "BodyText", fontSize=6.5, leading=7.8, textColor=colors.HexColor("#526477"))
    add("SRExplainTitle", "BodyText", fontName="Helvetica-Bold", fontSize=8.0, leading=10,
        textColor=colors.HexColor("#145B83"), spaceAfter=2)
    add("SRExplainBody", "BodyText", fontSize=7.0, leading=9, textColor=colors.HexColor("#263746"))
    add("SRExplainSource", "BodyText", fontSize=6.2, leading=7.6, textColor=colors.HexColor("#526477"))
    return styles


def _boxed(table: Table, background: str = "#F1F6F9", border: str = "#D4E0E8", padding: int = 4) -> Table:
    table.setStyle(TableStyle([
        ("BACKGROUND", (0, 0), (-1, -1), colors.HexColor(background)),
        ("BOX", (0, 0), (-1, -1), 0.5, colors.HexColor(border)),
        ("VALIGN", (0, 0), (-1, -1), "MIDDLE"),
        ("LEFTPADDING", (0, 0), (-1, -1), padding),
        ("RIGHTPADDING", (0, 0), (-1, -1), padding),
        ("TOPPADDING", (0, 0), (-1, -1), padding),
        ("BOTTOMPADDING", (0, 0), (-1, -1), padding),
    ]))
    return table


def _section_illustration(section_name: str):
    """Return one banner per profile category; never repeat per test row."""
    name = str(section_name or "").lower()
    assets = Path(__file__).resolve().parents[2] / "assets" / "report_illustrations"

    def get_image(filename, width, height):
        path = assets / filename
        return RLImage(str(path), width=width, height=height) if path.is_file() else None

    body = getSampleStyleSheet()["BodyText"]
    if any(x in name for x in ("cbc", "complete blood", "haematology", "hematology")):
        art = get_image("cbc_blood_components.png", 48 * mm, 31 * mm)
        if art is None:
            return "cbc", None
        cells = [[art, Paragraph(
            "<b>COMPLETE BLOOD COUNT</b><br/>"
            "This profile looks at red blood cells, white blood cells and platelets. "
            "Read the individual measurements together, not in isolation.",
            body,
        )]]
        widths, key = [53 * mm, CONTENT_WIDTH - 53 * mm], "cbc"
    elif any(x in name for x in ("urine", "urinalysis", "urinary")):
        arts = [
            get_image("urinary_system.png", 32 * mm, 24 * mm),
            get_image("urine_sample.png", 32 * mm, 24 * mm),
            get_image("urine_microscopy.png", 32 * mm, 24 * mm),
        ]
        arts = [x for x in arts if x is not None]
        if not arts:
            return "urine", None
        cells = [[*arts, Paragraph(
            "<b>URINE EXAMINATION</b><br/>"
            "This profile combines visual, chemical and microscopic observations "
            "from the supplied urine sample.",
            body,
        )]]
        widths, key = [35 * mm] * len(arts) + [CONTENT_WIDTH - 35 * mm * len(arts)], "urine"
    else:
        return None, None

    banner = Table(cells, colWidths=widths, hAlign="LEFT")
    banner.setStyle(TableStyle([
        ("BACKGROUND", (0, 0), (-1, -1), colors.HexColor("#F0F7F8")),
        ("BOX", (0, 0), (-1, -1), 0.6, colors.HexColor("#D5E6E8")),
        ("LINEBEFORE", (0, 0), (0, -1), 3, colors.HexColor("#19AFA3")),
        ("VALIGN", (0, 0), (-1, -1), "MIDDLE"),
        ("LEFTPADDING", (0, 0), (-1, -1), 7),
        ("RIGHTPADDING", (0, 0), (-1, -1), 7),
        ("TOPPADDING", (0, 0), (-1, -1), 5),
        ("BOTTOMPADDING", (0, 0), (-1, -1), 5),
    ]))
    return key, banner


def _link_citations(text: str, sources: list[dict[str, Any]]) -> str:
    """Make [n] markers in escaped explanation text clickable source links."""
    urls = {source["reference"]: source["url"] for source in sources if source.get("url")}

    def replace(match: re.Match) -> str:
        url = urls.get(match.group(0))
        if not url:
            return match.group(0)
        return f"<link href=\"{_href(url)}\" color=\"#2D6A8A\">{match.group(0)}</link>"

    return re.sub(r"\[\d+\]", replace, text)


def _explanation_blocks(value: str, sources: list[dict[str, Any]]) -> list[str]:
    """Split explanation text into paragraphs, section labels rendered as bold headings."""
    blocks: list[str] = []
    for line in value.replace("\r\n", "\n").replace("\r", "\n").split("\n"):
        line = line.strip()
        if not line:
            continue
        match = re.match(r"^(?:\d+[.)]\s*)?([^:]{3,50}):\s*(.*)$", line)
        if match and match.group(1).strip().lower() in EXPLANATION_HEADINGS:
            heading = EXPLANATION_HEADINGS[match.group(1).strip().lower()]
            body = match.group(2).strip()
            blocks.append(f"<b>{escape(heading)}</b>" + (f"<br/>{escape(body)}" if body else ""))
        elif blocks:
            blocks[-1] += f"<br/>{escape(line)}"
        else:
            blocks.append(escape(line))
    return [_link_citations(block, sources) for block in blocks]


def _patient_section(view: dict[str, Any], styles) -> list:
    cells, line = [], []
    for field in view["patient"]:
        line.extend([
            Paragraph(f"<b>{_text(field['label'])}</b>", styles["SRBody"]),
            Paragraph(_text(field["value"], NOT_STATED), styles["SRBody"]),
        ])
        if len(line) == 8:
            cells.append(line)
            line = []
    if line:
        line.extend([Paragraph("", styles["SRBody"])] * (8 - len(line)))
        cells.append(line)
    widths = [22 * mm, CONTENT_WIDTH / 4 - 22 * mm] * 4
    return [
        Paragraph("Patient and report details (as printed in the source report)", styles["SRSection"]),
        _boxed(Table(cells, colWidths=widths)),
    ]


def _overview_section(view: dict[str, Any], styles) -> list:
    overview = view["overview"]
    counts = [
        ("Total observations", overview["total_observations"]),
        ("Normal", overview["normal"]),
        ("Abnormal (high / low)", f"{overview['abnormal']} ({overview['high']} / {overview['low']})"),
        ("Not classified", overview["unclassified"]),
        ("Explained", overview["explained"]),
        ("Explanation unavailable", overview["explanation_unavailable"] + overview["safety_blocked"]),
    ]
    cells = [[
        [Paragraph(f"<b>{_text(label)}</b>", styles["SRBody"]), Paragraph(_text(value), styles["SRCount"])]
        for label, value in counts
    ]]
    panels = "; ".join(
        f"{_text(panel['name'])} ({panel['observation_count']})" for panel in overview["panels"]
    )
    return [
        Paragraph("Report overview", styles["SRSection"]),
        _boxed(Table(cells, colWidths=[CONTENT_WIDTH / len(counts)] * len(counts))),
        Spacer(1, 2),
        Paragraph(f"<b>Panels:</b> {panels or 'None'}", styles["SRBody"]),
        Paragraph(
            "Normal / high / low is shown only where the result is numeric and could be compared "
            "with the reference range printed by the source laboratory; every other result is "
            "shown as not classified.",
            styles["SRSmall"],
        ),
    ]


def _warnings_section(view: dict[str, Any], styles) -> list:
    if not view["warnings"]:
        return []
    items = [Paragraph("Processing notes", styles["SRSection"])]
    for warning in view["warnings"]:
        items.append(Paragraph(
            f"<b>{_text(warning['stage'])}:</b> {_text(warning['message'])}",
            styles["SRWarning"],
        ))
    return items


def _test_cell(row: dict[str, Any], styles) -> Paragraph:
    details = []
    if row.get("method"):
        details.append(f"Method: {_text(row['method'])}")
    if str(row.get("mapping_status") or "").upper() == "UNMATCHED":
        details.append("Test name not matched to a standard test")
    text = f"<b>{_text(row['test_name'], 'Unnamed test')}</b>"
    if details:
        text += f"<br/><font size='6' color='#526477'>{' | '.join(details)}</font>"
    return Paragraph(text, styles["SRBody"])


def _results_table(rows: list[dict[str, Any]], styles) -> Table:
    header = ["Test (as printed)", "Result", "Unit", "Reference range (source)", "Status", "Explanation"]
    data = [[Paragraph(f"<b>{label}</b>", styles["SRBody"]) for label in header]]
    for row in rows:
        status = row["status"]
        status_text = escape(STATUS_LABELS[status])
        if status in (ResultStatus.HIGH.value, ResultStatus.LOW.value):
            status_text = f"<b>{status_text}</b>"
        data.append([
            _test_cell(row, styles),
            Paragraph(f"<b>{_text(row['value'], '(not extracted)')}</b>", styles["SRBody"]),
            Paragraph(_text(row["unit"]), styles["SRBody"]),
            Paragraph(_text(row["reference_range"], "Not stated"), styles["SRBody"]),
            Paragraph(f"<font color='{STATUS_COLOURS[status]}'>{status_text}</font>", styles["SRBody"]),
            Paragraph(_text(EXPLANATION_LABELS[row["explanation"]["state"]]), styles["SRSmall"]),
        ])
    table = Table(
        data,
        colWidths=[92 * mm, 32 * mm, 26 * mm, 52 * mm, 24 * mm, CONTENT_WIDTH - 226 * mm],
        repeatRows=1,
        hAlign="LEFT",
    )
    table.setStyle(TableStyle([
        ("BACKGROUND", (0, 0), (-1, 0), colors.HexColor("#E5EEF4")),
        ("ROWBACKGROUNDS", (0, 1), (-1, -1), [colors.white, colors.HexColor("#F8FAFC")]),
        ("GRID", (0, 0), (-1, -1), 0.35, colors.HexColor("#D7E1E8")),
        ("VALIGN", (0, 0), (-1, -1), "MIDDLE"),
        ("LEFTPADDING", (0, 0), (-1, -1), 4),
        ("RIGHTPADDING", (0, 0), (-1, -1), 4),
        ("TOPPADDING", (0, 0), (-1, -1), 4),
        ("BOTTOMPADDING", (0, 0), (-1, -1), 4),
    ]))
    return table


def _explanation_card(row: dict[str, Any], styles) -> Table:
    """One row per section so a long explanation can continue on the next page."""
    explanation = row["explanation"]
    sources = []
    for source in explanation["sources"]:
        line = f"<b>{_text(source['reference'])} {_text(source['title'])}</b>"
        if source.get("publisher"):
            line += f" | {_text(source['publisher'])}"
        if source.get("url"):
            url = source["url"]
            line += f"<br/><link href=\"{_href(url)}\" color=\"#2D6A8A\">{escape(url)}</link>"
        sources.append(line)

    rows = [[Paragraph(f"{_text(row['test_name'], 'Unnamed test')} - what this test means", styles["SRExplainTitle"])]]
    rows += [[Paragraph(block, styles["SRExplainBody"])] for block in _explanation_blocks(explanation["text"], explanation["sources"])]
    rows.append([Paragraph("<b>Sources:</b><br/>" + "<br/>".join(sources), styles["SRExplainSource"])])
    card = Table(rows, colWidths=[215 * mm], hAlign="LEFT")
    card.setStyle(TableStyle([
        ("BACKGROUND", (0, 0), (-1, -1), colors.HexColor("#EAF6FC")),
        ("BOX", (0, 0), (-1, -1), 0.7, colors.HexColor("#76B9D8")),
        ("LINEBEFORE", (0, 0), (0, -1), 3, colors.HexColor("#76B9D8")),
        ("LEFTPADDING", (0, 0), (-1, -1), 7),
        ("RIGHTPADDING", (0, 0), (-1, -1), 7),
        ("TOPPADDING", (0, 0), (-1, -1), 2),
        ("BOTTOMPADDING", (0, 0), (-1, -1), 2),
        ("TOPPADDING", (0, 0), (-1, 0), 6),
        ("BOTTOMPADDING", (0, -1), (-1, -1), 6),
    ]))
    return card


def _results_section(view: dict[str, Any], styles) -> list:
    story = [Paragraph("Laboratory results by panel", styles["SRSection"])]
    illustrated: set[str] = set()
    for panel in view["panels"]:
        heading = Paragraph(
            f"{_text(panel['name'])} <font size='6.5'>({len(panel['rows'])} observations)</font>",
            styles["SRSection"],
        )
        key, illustration = _section_illustration(panel["name"])
        if illustration is not None and key not in illustrated:
            story.extend([KeepTogether([heading, Spacer(1, 2), illustration]), Spacer(1, 4)])
            illustrated.add(key)
        else:
            story.append(heading)
        story.append(_results_table(panel["rows"], styles))
        for row in panel["rows"]:
            if row["explanation"]["state"] == ExplanationState.EXPLAINED.value:
                # Short cards move whole to the next page; only over-long ones split.
                story.append(KeepTogether([Spacer(1, 3), _explanation_card(row, styles)]))
    return story


def _closing_note(styles) -> list:
    return [
        Spacer(1, 6),
        Paragraph(
            "<b>About this draft:</b> This report was generated automatically from the original "
            "laboratory report. Results, units and reference ranges are reproduced as printed by the "
            "source laboratory. Explanations are written only from retrieved medical knowledge and "
            "cite their sources; where no suitable knowledge was found, no explanation is given. "
            "This draft is not a diagnosis and does not recommend treatment. It has not been "
            "clinically released and must be reviewed by a qualified clinician before use.",
            styles["SRFootnote"],
        ),
    ]


def _draw_page_frame(canvas, document) -> None:
    """BR-SR-01 banner on top of every page, generator footer at the bottom."""
    canvas.saveState()
    top = PAGE_HEIGHT - 3 * mm
    canvas.setFillColor(colors.HexColor("#FFF1D6"))
    canvas.setStrokeColor(colors.HexColor("#E6A23C"))
    canvas.rect(MARGIN, top - BANNER_HEIGHT, BANNER_WIDTH, BANNER_HEIGHT, fill=1, stroke=1)
    canvas.setFillColor(colors.HexColor("#7A3E00"))
    canvas.setFont("Helvetica-Bold", 10)
    canvas.drawCentredString(PAGE_WIDTH / 2, top - BANNER_HEIGHT + 2.2 * mm, DRAFT_BANNER)

    canvas.setStrokeColor(colors.HexColor("#D6E0E8"))
    canvas.line(MARGIN, 8 * mm, PAGE_WIDTH - MARGIN, 8 * mm)
    canvas.setFont("Helvetica", 6.5)
    canvas.setFillColor(colors.HexColor("#64748B"))
    canvas.drawString(MARGIN, 4.5 * mm, f"{GENERATOR_NAME.upper()} | AUTOMATED DRAFT, NOT CLINICALLY RELEASED")
    canvas.drawRightString(PAGE_WIDTH - MARGIN, 4.5 * mm, f"Page {document.page}")
    canvas.restoreState()


def generate_report_pdf(report_payload: dict[str, Any], output_path: str | Path) -> Path:
    """
    Generate a source-preserving draft Smart Report PDF from report_payload.

    This function does not diagnose, prescribe, approve, or release a report.
    """
    view = build_report_view(report_payload)
    output_path = Path(output_path)
    output_path.parent.mkdir(parents=True, exist_ok=True)
    styles = _styles()

    doc = SimpleDocTemplate(
        str(output_path),
        pagesize=landscape(A4),
        leftMargin=MARGIN,
        rightMargin=MARGIN,
        topMargin=3 * mm + BANNER_HEIGHT + 4 * mm,
        bottomMargin=12 * mm,
        title=f"{REPORT_TITLE} ({DRAFT_BANNER})",
        author=GENERATOR_NAME,
        creator=GENERATOR_NAME,
        subject=GENERATED_REPORT_MARKER,
        keywords=[GENERATED_REPORT_MARKER, "draft", "pending clinician review"],
    )

    story = [
        Paragraph(REPORT_TITLE, styles["SRTitle"]),
        Paragraph(
            "Patient-friendly draft generated from the original laboratory report | "
            "Explanations from retrieved medical knowledge",
            styles["SRSubtitle"],
        ),
        HRFlowable(width="100%", thickness=1, color=colors.HexColor("#2D6A8A"), spaceAfter=4),
    ]
    story += _patient_section(view, styles)
    story += _overview_section(view, styles)
    story += _warnings_section(view, styles)
    story += _results_section(view, styles)
    story += _closing_note(styles)

    doc.build(story, onFirstPage=_draw_page_frame, onLaterPages=_draw_page_frame)
    return output_path

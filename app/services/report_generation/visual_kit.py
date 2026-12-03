"""Shared building blocks for the visual report variants (FR-VIS-01..03).

Everything here draws the report view (report_view.build_report_view) and
nothing else: statuses come from the view, bars come from range_gauge (which
refuses to draw when the data does not support a bar), explanations are shown
only when the view marks them EXPLAINED with sources (BR-SR-07), and patient
fields are printed as extracted. Every page gets the BR-SR-01 banner from
`page_painter`, and every PDF is stamped with the generated-report marker
(OQ-SR-07) by `build_pdf`.
"""
from __future__ import annotations

import re
from pathlib import Path
from typing import Any, Callable, Iterable
from xml.sax.saxutils import escape

from reportlab.lib import colors
from reportlab.lib.enums import TA_CENTER
from reportlab.lib.pagesizes import A4
from reportlab.lib.styles import ParagraphStyle
from reportlab.lib.units import mm
from reportlab.pdfbase.pdfmetrics import stringWidth
from reportlab.platypus import BaseDocTemplate, Flowable, Frame, PageTemplate, Paragraph, Spacer, Table, TableStyle

from app.services.report_generation.icons import draw_icon
from app.services.report_generation.pdf_generator import (
    GENERATED_REPORT_MARKER,
    GENERATOR_NAME,
    REPORT_TITLE,
    _explanation_blocks,
    _href,
    _link_citations,
)
from app.services.report_generation.range_gauge import Gauge
from app.services.report_generation.report_view import DRAFT_BANNER, ExplanationState, ResultStatus

PAGE_WIDTH, PAGE_HEIGHT = A4
MARGIN = 14 * mm
CONTENT_WIDTH = PAGE_WIDTH - 2 * MARGIN - 12  # the frame keeps 6 pt padding per side
BANNER_TOP = PAGE_HEIGHT - 3 * mm
BANNER_HEIGHT = 6.5 * mm

INK = "#1B2B3A"
MUTED = "#5B6B7B"
LINE = "#E1E7EE"
SOFT = "#F4F7FA"
WHITE = "#FFFFFF"

STATUS_META: dict[str, dict[str, str]] = {
    ResultStatus.NORMAL.value: {
        "chip": "NORMAL", "label": "Within range", "color": "#1F9D68", "tint": "#E2F5EC", "icon": "check",
    },
    ResultStatus.HIGH.value: {
        "chip": "HIGH", "label": "Above range", "color": "#E5484D", "tint": "#FDE7E8", "icon": "up",
    },
    ResultStatus.LOW.value: {
        "chip": "LOW", "label": "Below range", "color": "#EF8A0F", "tint": "#FEF0DC", "icon": "down",
    },
    ResultStatus.UNCLASSIFIED.value: {
        "chip": "NOT CLASSIFIED", "label": "Not classified", "color": "#8391A2", "tint": "#EDF0F4", "icon": "dash",
    },
}
STATUS_ORDER = (ResultStatus.HIGH.value, ResultStatus.LOW.value, ResultStatus.NORMAL.value, ResultStatus.UNCLASSIFIED.value)

# Panel-level tone (counts only, never a medical verdict).
TONE_META = {
    "OUTSIDE": {"label": "Some results outside the printed range", "color": "#E5484D", "tint": "#FDE7E8"},
    "WITHIN": {"label": "All compared results within range", "color": "#1F9D68", "tint": "#E2F5EC"},
    "UNCOMPARED": {"label": "Results could not be compared", "color": "#8391A2", "tint": "#EDF0F4"},
}

SECTION_META = (
    ("what_it_is", "What it is", "info"),
    ("your_result", "Your result", "target"),
    ("why_it_matters", "Why it matters", "star"),
    ("why_reassuring", "Why this is reassuring", "star"),
    ("how_it_may_affect_you", "How it may affect your body", "info"),
    ("may_indicate", "Possible reasons for this result (not a diagnosis)", "magnifier"),
    ("if_abnormal", "If this result were outside range", "magnifier"),
    ("talk_to_doctor", "What to discuss next", "chat"),
)

UNEXPLAINED_NOTES = {
    ExplanationState.EXPLANATION_UNAVAILABLE.value:
        "No explanation yet: no matching medical knowledge was found. Your clinician can explain this result.",
    ExplanationState.SAFETY_BLOCKED.value:
        "Explanation withheld by a safety check. Your clinician can explain this result.",
    # NOT_REQUESTED has no per-row note: the report says it once in its processing notes.
}

# FR-EXP-02 fallback: the static intros the classic renderer already prints.
_STATIC_INTROS: tuple[tuple[tuple[str, ...], str], ...] = (
    (("cbc", "complete blood", "haematology", "hematology"),
     "This profile looks at red blood cells, white blood cells and platelets. "
     "Read the individual measurements together, not in isolation."),
    (("urine", "urinalysis", "urinary"),
     "This profile combines visual, chemical and microscopic observations from the supplied urine sample."),
)

ABOUT_DRAFT = (
    "This report was generated automatically from the original laboratory report. Results, units and "
    "reference ranges are reproduced as printed by the source laboratory. Normal / high / low is shown "
    "only where the result is a number that could be compared with the printed range. Explanations are "
    "written only from retrieved medical knowledge and cite their sources; where no suitable knowledge "
    "was found, no explanation is given. This draft is not a diagnosis and does not recommend treatment. "
    "It has not been clinically released and must be reviewed by a qualified clinician before use."
)


def hex_color(value: str):
    return colors.HexColor(value)


def text(value: Any, fallback: str = "") -> str:
    """Escape source text before placing it inside a Paragraph."""
    if value is None or str(value).strip() == "":
        return escape(fallback)
    return escape(" ".join(str(value).split()))


def cited(value: str, sources: list[dict[str, Any]]) -> str:
    """Normalize unsupported typography in generated explanatory prose before PDF rendering.

    This is intentionally applied only to explanation copy. Original laboratory
    names, values, units and reference ranges remain verbatim in their data tables.
    """
    replacements = {
        "\u2010": "-", "\u2011": "-", "\u2012": "-", "\u2013": "-",
        "\u2014": "-", "\u2015": "-", "\u2212": "-", "\u25a0": "-",
        "\ufffd": "-", "\u00ad": "",
    }
    display = str(value or "").translate(str.maketrans(replacements))
    display = display.replace("\u00a0", " ")
    return _link_citations(text(display), sources)


def status_meta(status: str) -> dict[str, str]:
    return STATUS_META.get(status, STATUS_META[ResultStatus.UNCLASSIFIED.value])


# ---------------------------------------------------------------------------
# View helpers (presentation only)
# ---------------------------------------------------------------------------

def display_name(row: dict[str, Any]) -> str:
    """Plain name for a heading: the standard name when the test was matched, else as printed."""
    printed = row.get("test_name") or "Unnamed test"
    normalized = row.get("normalized_test_name")
    if normalized and str(row.get("mapping_status") or "").upper() == "MATCHED":
        name = str(normalized).strip()
        return name[:1].upper() + name[1:]
    return str(printed)


def printed_name_note(row: dict[str, Any]) -> str | None:
    """'As printed' line whenever the heading differs from the lab's own wording."""
    printed = row.get("test_name")
    notes = []
    if printed and str(printed).strip() != display_name(row):
        notes.append(f"As printed: {' '.join(str(printed).split())}")
    if str(row.get("mapping_status") or "").upper() == "UNMATCHED":
        notes.append("Test name not matched to a standard test")
    return " | ".join(notes) or None


def value_with_unit(row: dict[str, Any]) -> str:
    value = text(row.get("value"), "(not extracted)")
    unit = text(row.get("unit"))
    return f"{value} {unit}".strip()


def panel_counts(panel: dict[str, Any]) -> dict[str, int]:
    counts = {status: 0 for status in STATUS_META}
    for row in panel["rows"]:
        counts[row["status"]] = counts.get(row["status"], 0) + 1
    return counts


def panel_tone(panel: dict[str, Any]) -> str:
    counts = panel_counts(panel)
    if counts[ResultStatus.HIGH.value] or counts[ResultStatus.LOW.value]:
        return "OUTSIDE"
    if counts[ResultStatus.NORMAL.value]:
        return "WITHIN"
    return "UNCOMPARED"


def panel_summary(panel: dict[str, Any]) -> str:
    counts = panel_counts(panel)
    total = len(panel["rows"])
    parts = [f"{total} result{'s' if total != 1 else ''}"]
    for status, word in ((ResultStatus.HIGH.value, "above"), (ResultStatus.LOW.value, "below")):
        if counts[status]:
            parts.append(f"{counts[status]} {word} range")
    if counts[ResultStatus.UNCLASSIFIED.value]:
        parts.append(f"{counts[ResultStatus.UNCLASSIFIED.value]} not classified")
    return " \N{BULLET} ".join(parts)


def static_intro(panel_name: str) -> str | None:
    name = str(panel_name or "").casefold()
    for keywords, intro in _STATIC_INTROS:
        if any(keyword in name for keyword in keywords):
            return intro
    return None


def panel_intro_markup(panel: dict[str, Any]) -> str:
    """FR-EXP-02 grounded intro with linked citations, else the static fallback."""
    intro = panel.get("intro")
    if intro:
        return cited(intro["text"], intro["sources"])
    fallback = static_intro(panel["name"])
    if fallback:
        return escape(fallback)
    return f"The results your laboratory printed for {text(panel['name'])}, shown with the lab's own reference ranges."


def flagged_rows(view: dict[str, Any]) -> list[dict[str, Any]]:
    rows = [row for panel in view["panels"] for row in panel["rows"]]
    return [row for row in rows if row["status"] in (ResultStatus.HIGH.value, ResultStatus.LOW.value)]


def patient_value(view: dict[str, Any], *keys: str) -> str | None:
    fields = {field["key"]: field["value"] for field in view["patient"]}
    for key in keys:
        value = fields.get(key)
        if value is not None and str(value).strip():
            return " ".join(str(value).split())
    return None


def header_fields(view: dict[str, Any]) -> list[tuple[str, str]]:
    """Patient strip fields, only those printed in the source (FR-EXT-06)."""
    fields = []
    name = patient_value(view, "patient_name")
    if name:
        fields.append(("Name", name))
    patient_id = patient_value(view, "patient_id", "pid_no")
    if patient_id:
        fields.append(("Patient ID", patient_id))
    age, sex = patient_value(view, "age"), patient_value(view, "sex")
    if age or sex:
        fields.append(("Age | Sex", " | ".join(part for part in (age, sex) if part)))
    date = patient_value(view, "report_date", "reported_datetime", "collected_datetime")
    if date:
        fields.append(("Report date", date))
    return fields


def all_sources(view: dict[str, Any]) -> list[dict[str, Any]]:
    """Every cited source once (by URL, else title), in first-use order."""
    seen, sources = set(), []
    records = [row["explanation"]["sources"] for panel in view["panels"] for row in panel["rows"]]
    records += [panel["intro"]["sources"] for panel in view["panels"] if panel.get("intro")]
    for group in records:
        for source in group:
            key = source.get("url") or source.get("title")
            if key and key not in seen:
                seen.add(key)
                sources.append(source)
    return sources


# ---------------------------------------------------------------------------
# Styles
# ---------------------------------------------------------------------------

def make_styles(accent: str) -> dict[str, ParagraphStyle]:
    def style(name: str, **kwargs) -> ParagraphStyle:
        base = {"fontName": "Helvetica", "fontSize": 8.4, "leading": 11, "textColor": hex_color(INK)}
        base.update(kwargs)
        return ParagraphStyle(name=name, **base)

    return {
        "h1": style("h1", fontName="Helvetica-Bold", fontSize=20, leading=24, textColor=hex_color(accent)),
        "h2": style("h2", fontName="Helvetica-Bold", fontSize=13.5, leading=17, textColor=hex_color(accent), spaceAfter=4),
        "h3": style("h3", fontName="Helvetica-Bold", fontSize=10.5, leading=13),
        "body": style("body"),
        "body_c": style("body_c", alignment=TA_CENTER),
        "small": style("small", fontSize=7.2, leading=9.2, textColor=hex_color(MUTED)),
        "tiny": style("tiny", fontSize=6.4, leading=8, textColor=hex_color(MUTED)),
        "lead": style("lead", fontSize=9.4, leading=12.5),
        "label": style("label", fontName="Helvetica-Bold", fontSize=7.6, leading=9.5, textColor=hex_color(accent)),
        "value": style("value", fontName="Helvetica-Bold", fontSize=11, leading=13.5),
        "note": style("note", fontName="Helvetica-Oblique", fontSize=7.4, leading=9.4, textColor=hex_color(MUTED)),
        "warn": style("warn", fontSize=7.6, leading=10, textColor=hex_color("#7A3E00")),
    }


# ---------------------------------------------------------------------------
# Flowables
# ---------------------------------------------------------------------------

class Drawn(Flowable):
    """A fixed-size flowable painted by painter(canvas, width, height)."""

    def __init__(self, width: float, height: float, painter: Callable[[Any, float, float], None], h_align: str = "LEFT"):
        super().__init__()
        self.width, self.height, self.painter = width, height, painter
        self.hAlign = h_align

    def wrap(self, available_width, available_height):
        return self.width, self.height

    def draw(self):
        self.painter(self.canv, self.width, self.height)


def icon_badge(kind: str, size: float, background: str, foreground: str = WHITE, ring: str | None = None) -> Drawn:
    def paint(c, w, h):
        c.saveState()
        if ring:
            c.setFillColor(hex_color(ring))
            c.circle(w / 2, h / 2, size / 2, stroke=0, fill=1)
            c.setFillColor(hex_color(background))
            c.circle(w / 2, h / 2, size / 2 - 2.2, stroke=0, fill=1)
        else:
            c.setFillColor(hex_color(background))
            c.circle(w / 2, h / 2, size / 2, stroke=0, fill=1)
        c.restoreState()
        draw_icon(c, kind, w / 2, h / 2, size * 0.52, foreground, hole=background)
    return Drawn(size, size, paint)


def chip_width(status: str, font_size: float = 7.0, with_icon: bool = True) -> float:
    label = status_meta(status)["chip"]
    return stringWidth(label, "Helvetica-Bold", font_size) + (font_size * 2.6 if with_icon else font_size * 1.6)


def draw_chip(c, x: float, y: float, status: str, font_size: float = 7.0, solid: bool = False) -> float:
    """Status pill with a drawn icon; returns its width. (x, y) is the lower-left corner."""
    meta = status_meta(status)
    height = font_size * 2.0
    width = chip_width(status, font_size)
    c.saveState()
    c.setFillColor(hex_color(meta["color"] if solid else meta["tint"]))
    c.roundRect(x, y, width, height, height / 2, stroke=0, fill=1)
    icon_color = WHITE if solid else meta["color"]
    draw_icon(c, meta["icon"], x + height * 0.55, y + height / 2, font_size * 1.05, icon_color,
              hole=meta["color"] if solid else meta["tint"])
    c.setFillColor(hex_color(WHITE if solid else meta["color"]))
    c.setFont("Helvetica-Bold", font_size)
    c.drawString(x + font_size * 1.9, y + height / 2 - font_size * 0.35, meta["chip"])
    c.restoreState()
    return width


def status_chip(status: str, font_size: float = 7.0, solid: bool = False, h_align: str = "RIGHT") -> Drawn:
    width = chip_width(status, font_size)
    return Drawn(width, font_size * 2.0, lambda c, w, h: draw_chip(c, 0, 0, status, font_size, solid), h_align)


def _zone_colors(zone_status: str, active: bool) -> tuple[str, str]:
    meta = status_meta(zone_status)
    return (meta["color"], WHITE) if active else (meta["tint"], meta["color"])


def _fit_text(c, label: str, font: str, size: float, max_width: float) -> tuple[str, float]:
    while size > 4.6 and stringWidth(label, font, size) > max_width:
        size -= 0.3
    return label, size


def segment_bar(gauge: Gauge, width: float, bar_height: float = 12) -> Drawn:
    """Segmented low | normal | high bar with printed bounds and a 'You: value' tag (clinic style)."""
    tag_height = 12
    height = bar_height + tag_height + 14

    def paint(c, w, h):
        base = tag_height + 5
        gap = 2.5
        for zone in gauge.zones:
            x0 = zone.start * w + (gap / 2 if zone.start > 0 else 0)
            x1 = zone.end * w - (gap / 2 if zone.end < 1 else 0)
            active = zone.status == gauge.status
            fill, ink = _zone_colors(zone.status, active)
            c.setFillColor(hex_color(fill))
            c.roundRect(x0, base, x1 - x0, bar_height, 3, stroke=0, fill=1)
            label, size = _fit_text(c, zone.label, "Helvetica-Bold", 7, x1 - x0 - 6)
            c.setFillColor(hex_color(ink))
            c.setFont("Helvetica-Bold", size)
            c.drawCentredString((x0 + x1) / 2, base + bar_height / 2 - size * 0.35, label)
            c.setFillColor(hex_color(MUTED))
            c.setFont("Helvetica", 5.8)
            title = status_meta(zone.status)["chip"] if zone.status != ResultStatus.NORMAL.value else "NORMAL RANGE"
            c.drawString(x0 + 1, base + bar_height + 3, title)
        # "You" tag under the bar, pointing at the value.
        mx = gauge.marker * w
        label = f"You: {gauge.value_text}"
        tag_width = stringWidth(label, "Helvetica-Bold", 7) + 10
        tx = min(max(mx - tag_width / 2, 0), w - tag_width)
        c.setFillColor(hex_color(INK))
        c.roundRect(tx, 0, tag_width, tag_height, 3, stroke=0, fill=1)
        path = c.beginPath()
        path.moveTo(mx - 3.5, tag_height - 0.5)
        path.lineTo(mx + 3.5, tag_height - 0.5)
        path.lineTo(mx, tag_height + 4.5)
        path.close()
        c.drawPath(path, stroke=0, fill=1)
        c.setFillColor(hex_color(WHITE))
        c.setFont("Helvetica-Bold", 7)
        c.drawCentredString(tx + tag_width / 2, 3.4, label)

    return Drawn(width, height, paint)


def big_gauge(gauge: Gauge, width: float) -> Drawn:
    """Large linear gauge with a 'YOU' pin above the track (vivid style)."""
    track = 14
    height = 58

    def paint(c, w, h):
        y = 16
        c.setFillColor(hex_color("#EEF2F6"))
        c.roundRect(0, y, w, track, track / 2, stroke=0, fill=1)
        for zone in gauge.zones:
            active = zone.status == gauge.status
            fill = status_meta(zone.status)["color"] if active else status_meta(zone.status)["tint"]
            x0, x1 = zone.start * w, zone.end * w
            c.setFillColor(hex_color(fill))
            if zone.start == 0 or zone.end == 1:
                c.saveState()
                clip = c.beginPath()
                clip.roundRect(0, y, w, track, track / 2)
                c.clipPath(clip, stroke=0, fill=0)
                c.rect(x0, y, x1 - x0, track, stroke=0, fill=1)
                c.restoreState()
            else:
                c.rect(x0, y, x1 - x0, track, stroke=0, fill=1)
            label, size = _fit_text(c, zone.label, "Helvetica-Bold", 7.2, x1 - x0 - 6)
            c.setFillColor(hex_color(MUTED if not active else status_meta(zone.status)["color"]))
            c.setFont("Helvetica-Bold", size)
            c.drawCentredString((x0 + x1) / 2, y - 10, label)
        for zone in gauge.zones[1:]:
            c.setFillColor(hex_color(WHITE))
            c.rect(zone.start * w - 1, y, 2, track, stroke=0, fill=1)
        # Pin: a circle on the track and a value bubble above it.
        mx = gauge.marker * w
        color = hex_color(status_meta(gauge.status)["color"])
        c.setFillColor(hex_color(WHITE))
        c.circle(mx, y + track / 2, track / 2 + 2.5, stroke=0, fill=1)
        c.setFillColor(color)
        c.circle(mx, y + track / 2, track / 2 - 1, stroke=0, fill=1)
        label = f"YOU  {gauge.value_text}"
        bubble = stringWidth(label, "Helvetica-Bold", 8) + 12
        bx = min(max(mx - bubble / 2, 0), w - bubble)
        by = y + track + 8
        c.roundRect(bx, by, bubble, 14, 7, stroke=0, fill=1)
        path = c.beginPath()
        path.moveTo(mx - 4, by + 0.5)
        path.lineTo(mx + 4, by + 0.5)
        path.lineTo(mx, by - 5)
        path.close()
        c.drawPath(path, stroke=0, fill=1)
        c.setFillColor(hex_color(WHITE))
        c.setFont("Helvetica-Bold", 8)
        c.drawCentredString(bx + bubble / 2, by + 4, label)

    return Drawn(width, height, paint)


def donut(counts: list[tuple[str, int]], size: float, total_label: str, center_caption: str) -> Drawn:
    """Ring chart of status counts; colours from STATUS_META, total in the middle."""
    def paint(c, w, h):
        cx, cy, radius = w / 2, h / 2, size / 2
        total = sum(count for _, count in counts)
        start = 90.0
        if total == 0:
            c.setFillColor(hex_color(LINE))
            c.circle(cx, cy, radius, stroke=0, fill=1)
        for status, count in counts:
            if not count:
                continue
            extent = -360.0 * count / total
            c.setFillColor(hex_color(status_meta(status)["color"]))
            if abs(extent) >= 359.99:
                c.circle(cx, cy, radius, stroke=0, fill=1)
            else:
                c.wedge(cx - radius, cy - radius, cx + radius, cy + radius, start, extent, stroke=0, fill=1)
            start += extent
        # White separators between slices.
        c.setFillColor(hex_color(WHITE))
        c.circle(cx, cy, radius * 0.62, stroke=0, fill=1)
        c.setFillColor(hex_color(INK))
        c.setFont("Helvetica-Bold", size * 0.2)
        c.drawCentredString(cx, cy + size * 0.01, total_label)
        c.setFillColor(hex_color(MUTED))
        c.setFont("Helvetica", size * 0.07)
        c.drawCentredString(cx, cy - size * 0.1, center_caption)

    return Drawn(size, size, paint, "CENTER")


def stacked_bar(counts: list[tuple[str, int]], width: float, height: float = 16) -> Drawn:
    def paint(c, w, h):
        total = sum(count for _, count in counts) or 1
        x = 0.0
        c.saveState()
        clip = c.beginPath()
        clip.roundRect(0, 0, w, height, height / 2)
        c.clipPath(clip, stroke=0, fill=0)
        for status, count in counts:
            if not count:
                continue
            part = w * count / total
            c.setFillColor(hex_color(status_meta(status)["color"]))
            c.rect(x, 0, part, height, stroke=0, fill=1)
            if part > 18:
                c.setFillColor(hex_color(WHITE))
                c.setFont("Helvetica-Bold", 8)
                c.drawCentredString(x + part / 2, height / 2 - 2.8, str(count))
            x += part
        c.restoreState()

    return Drawn(width, height, paint)


def legend(width: float, items: Iterable[tuple[str, str]], font_size: float = 7.2) -> Drawn:
    """Row of coloured dots with labels: items are (colour, label)."""
    items = list(items)

    def paint(c, w, h):
        x = 0.0
        for color, label in items:
            c.setFillColor(hex_color(color))
            c.circle(x + 4, h / 2, 3.6, stroke=0, fill=1)
            c.setFillColor(hex_color(MUTED))
            c.setFont("Helvetica", font_size)
            c.drawString(x + 11, h / 2 - font_size * 0.35, label)
            x += 11 + stringWidth(label, "Helvetica", font_size) + 14

    return Drawn(width, 12, paint)


def status_legend(width: float) -> Drawn:
    return legend(width, [(status_meta(s)["color"], status_meta(s)["label"]) for s in
                          (ResultStatus.NORMAL.value, ResultStatus.HIGH.value, ResultStatus.LOW.value,
                           ResultStatus.UNCLASSIFIED.value)])


# ---------------------------------------------------------------------------
# Explanations
# ---------------------------------------------------------------------------

def unexplained_note(row: dict[str, Any]) -> str | None:
    return UNEXPLAINED_NOTES.get(row["explanation"]["state"])


def _with_citation(raw: str, sources: list[dict[str, Any]]) -> str:
    """Linked text; a statement printed without its own [n] marker gets its sources' markers."""
    markup = cited(raw, sources)
    if re.search(r"\[\d+\]", raw):
        return markup
    markers = " ".join(
        f"<link href=\"{_href(source['url'])}\" color=\"#2D6A8A\">{text(source['reference'])}</link>"
        if source.get("url") else text(source["reference"])
        for source in sources
    )
    return f"{markup} {markers}".strip()


def one_liner_markup(row: dict[str, Any]) -> str | None:
    """The FR-EXP-01 one-liner (or the first section) of an EXPLAINED row, always with its citation."""
    explanation = row["explanation"]
    if explanation["state"] != ExplanationState.EXPLAINED.value:
        return None
    sources = explanation["sources"]
    if explanation.get("one_liner"):
        return _with_citation(explanation["one_liner"], sources)
    sections = explanation.get("sections") or {}
    if sections.get("what_it_is"):
        return _with_citation(sections["what_it_is"], sources)
    return None


def sources_markup(sources: list[dict[str, Any]]) -> str:
    """Deduplicate repeated source records while retaining every citation number."""
    grouped: dict[tuple[str, str, str], list[str]] = {}
    for source in sources:
        key = (
            str(source.get("title") or "Untitled source").strip(),
            str(source.get("publisher") or "").strip(),
            str(source.get("url") or "").strip(),
        )
        reference = text(source.get("reference"))
        grouped.setdefault(key, [])
        if reference and reference not in grouped[key]:
            grouped[key].append(reference)

    parts = []
    for (raw_title, _publisher, url), references in grouped.items():
        title = text(raw_title, "Untitled source")
        if url:
            title = f"<link href=\"{_href(url)}\" color=\"#2D6A8A\"><u>{title}</u></link>"
        parts.append(f"{', '.join(references)} {title}")
    return "Sources: " + "; ".join(parts)


def section_rows(row: dict[str, Any], styles, accent: str, icon_size: float = 15,
                 keys: tuple[str, ...] | None = None) -> list[list[Any]]:
    """[icon, heading + text] table rows for the present FR-EXP-01 sections."""
    explanation = row["explanation"]
    sections = explanation.get("sections") or {}
    sources = explanation["sources"]
    rows = []
    for key, heading, icon in SECTION_META:
        if keys is not None and key not in keys:
            continue
        value = sections.get(key)
        if not value:
            continue
        if isinstance(value, list):
            body = "<br/>".join(f"\N{BULLET} {cited(item, sources)}" for item in value)
        else:
            body = cited(value, sources)
        rows.append([
            icon_badge(icon, icon_size, accent),
            Paragraph(f"<font color='{accent}'><b>{escape(heading)}</b></font><br/>{body}", styles["body"]),
        ])
    return rows


def explanation_body(row: dict[str, Any], styles, accent: str, width: float, icon_size: float = 15,
                     keys: tuple[str, ...] | None = None) -> list[Flowable]:
    """Icon-led section rows, the legacy text when no sections exist, then the sources."""
    explanation = row["explanation"]
    if explanation["state"] != ExplanationState.EXPLAINED.value:
        note = unexplained_note(row)
        return [Paragraph(escape(note), styles["note"])] if note else []
    flowables: list[Flowable] = []
    rows = section_rows(row, styles, accent, icon_size, keys)
    if rows:
        table = Table(rows, colWidths=[icon_size + 8, width - icon_size - 8], hAlign="LEFT")
        table.setStyle(TableStyle([
            ("VALIGN", (0, 0), (-1, -1), "TOP"),
            ("LEFTPADDING", (0, 0), (-1, -1), 0),
            ("RIGHTPADDING", (0, 0), (-1, -1), 0),
            ("TOPPADDING", (0, 0), (-1, -1), 2.5),
            ("BOTTOMPADDING", (0, 0), (-1, -1), 2.5),
        ]))
        flowables.append(table)
    elif not explanation.get("sections"):
        for block in _explanation_blocks(explanation["text"], explanation["sources"]):
            flowables.append(Paragraph(block, styles["body"]))
    flowables.append(Spacer(1, 2))
    flowables.append(Paragraph(sources_markup(explanation["sources"]), styles["tiny"]))
    return flowables


def card(content: list[list[Any]], width: float, background: str = WHITE, border: str = LINE,
         accent_bar: str | None = None, padding: float = 8, radius: float = 6, col_widths=None) -> Table:
    table = Table(content, colWidths=col_widths or [width], hAlign="LEFT", cornerRadii=[radius] * 4)
    style = [
        ("BACKGROUND", (0, 0), (-1, -1), hex_color(background)),
        ("BOX", (0, 0), (-1, -1), 0.6, hex_color(border)),
        ("VALIGN", (0, 0), (-1, -1), "TOP"),
        ("LEFTPADDING", (0, 0), (-1, -1), padding),
        ("RIGHTPADDING", (0, 0), (-1, -1), padding),
        ("TOPPADDING", (0, 0), (-1, -1), padding * 0.55),
        ("BOTTOMPADDING", (0, 0), (-1, -1), padding * 0.55),
        ("TOPPADDING", (0, 0), (-1, 0), padding),
        ("BOTTOMPADDING", (0, -1), (-1, -1), padding),
    ]
    if accent_bar:
        style.append(("LINEBEFORE", (0, 0), (0, -1), 3.5, hex_color(accent_bar)))
    table.setStyle(TableStyle(style))
    return table


def sources_section(view: dict[str, Any], styles, title: str = "Where the explanations come from") -> list[Flowable]:
    """Every cited source once, with its link (FR-PDF-04 clickable citations)."""
    sources = all_sources(view)
    if not sources:
        return []
    items: list[Flowable] = [Paragraph(escape(title), styles["h2"])]
    for index, source in enumerate(sources, 1):
        line = f"{index}. <b>{text(source['title'])}</b>"
        if source.get("publisher"):
            line += f" | {text(source['publisher'])}"
        if source.get("url"):
            line += f" <link href=\"{_href(source['url'])}\" color=\"#2D6A8A\">{text(source['url'])}</link>"
        items.append(Paragraph(line, styles["small"]))
    return items


def warnings_block(view: dict[str, Any], styles, heading_style: str = "h3") -> list[Flowable]:
    if not view["warnings"]:
        return []
    items: list[Flowable] = [Paragraph("Processing notes", styles[heading_style])]
    for warning in view["warnings"]:
        items.append(Paragraph(f"<b>{text(warning['stage'])}:</b> {text(warning['message'])}", styles["warn"]))
    return items


def about_block(styles) -> list[Flowable]:
    return [Spacer(1, 6), Paragraph(f"<b>About this draft:</b> {escape(ABOUT_DRAFT)}", styles["small"])]


# ---------------------------------------------------------------------------
# Page frame and document
# ---------------------------------------------------------------------------

def draw_banner(c) -> None:
    """BR-SR-01: DRAFT (U+2014) PENDING CLINICIAN REVIEW on top of every page."""
    c.saveState()
    width = PAGE_WIDTH - 2 * MARGIN
    c.setFillColor(hex_color("#FFF1D6"))
    c.setStrokeColor(hex_color("#E6A23C"))
    c.setLineWidth(0.6)
    c.roundRect(MARGIN, BANNER_TOP - BANNER_HEIGHT, width, BANNER_HEIGHT, 3, fill=1, stroke=1)
    c.setFillColor(hex_color("#7A3E00"))
    c.setFont("Helvetica-Bold", 9)
    c.drawCentredString(PAGE_WIDTH / 2, BANNER_TOP - BANNER_HEIGHT + 2.1 * mm, DRAFT_BANNER)
    c.restoreState()


def draw_header_strip(c, fields: list[tuple[str, str]], top: float, accent: str) -> None:
    """Patient fields as printed, label above value, with a rule underneath."""
    if not fields:
        return
    c.saveState()
    width = PAGE_WIDTH - 2 * MARGIN
    slot = width / max(len(fields), 1)
    for index, (label, value) in enumerate(fields):
        x = MARGIN + index * slot
        align_right = index == len(fields) - 1 and len(fields) > 1
        c.setFont("Helvetica", 6.3)
        c.setFillColor(hex_color(MUTED))
        value_text, size = _fit_text(c, value, "Helvetica-Bold", 8.2, slot - 8)
        if align_right:
            c.drawRightString(MARGIN + width, top - 7, label.upper())
            c.setFont("Helvetica-Bold", size)
            c.setFillColor(hex_color(INK))
            c.drawRightString(MARGIN + width, top - 17, value_text)
        else:
            c.drawString(x, top - 7, label.upper())
            c.setFont("Helvetica-Bold", size)
            c.setFillColor(hex_color(INK))
            c.drawString(x, top - 17, value_text)
    c.setStrokeColor(hex_color(accent))
    c.setLineWidth(0.8)
    c.setDash(2, 2)
    c.line(MARGIN, top - 22, PAGE_WIDTH - MARGIN, top - 22)
    c.restoreState()


def draw_footer(c, page_number: int, variant_label: str, legend_items: list[tuple[str, str]] | None = None) -> None:
    c.saveState()
    c.setStrokeColor(hex_color(LINE))
    c.setLineWidth(0.6)
    c.line(MARGIN, 11 * mm, PAGE_WIDTH - MARGIN, 11 * mm)
    c.setFont("Helvetica", 6.3)
    c.setFillColor(hex_color(MUTED))
    c.drawString(MARGIN, 7 * mm, f"{GENERATOR_NAME.upper()} | {variant_label.upper()} | AUTOMATED DRAFT, NOT CLINICALLY RELEASED")
    c.drawRightString(PAGE_WIDTH - MARGIN, 7 * mm, f"Page {page_number}")
    if legend_items:
        x = PAGE_WIDTH / 2 - 20
        for color, label in legend_items:
            c.setFillColor(hex_color(color))
            c.circle(x, 4 * mm + 1, 2.4, stroke=0, fill=1)
            c.setFillColor(hex_color(MUTED))
            c.drawString(x + 5, 4 * mm - 1, label)
            x += 9 + stringWidth(label, "Helvetica", 6.3) + 8
    c.restoreState()


def build_pdf(
    output_path: str | Path,
    variant: str,
    story: list[Flowable],
    painters: dict[str, Callable[[Any, Any], None]],
    tops: dict[str, float],
    bottom: float = 15 * mm,
) -> Path:
    """Build a multi-template A4 portrait PDF stamped with the generated-report marker.

    `painters` and `tops` map template ids ("cover", "body") to the page painter
    and the top margin of that template's frame. Painters must call draw_banner.
    """
    output_path = Path(output_path)
    output_path.parent.mkdir(parents=True, exist_ok=True)
    doc = BaseDocTemplate(
        str(output_path),
        pagesize=A4,
        leftMargin=MARGIN,
        rightMargin=MARGIN,
        topMargin=min(tops.values()),
        bottomMargin=bottom,
        title=f"{REPORT_TITLE} ({DRAFT_BANNER})",
        author=GENERATOR_NAME,
        creator=GENERATOR_NAME,
        subject=GENERATED_REPORT_MARKER,
        keywords=[GENERATED_REPORT_MARKER, "draft", "pending clinician review", f"variant:{variant}"],
    )
    templates = []
    for template_id, painter in painters.items():
        top = tops[template_id]
        frame = Frame(MARGIN, bottom, PAGE_WIDTH - 2 * MARGIN, PAGE_HEIGHT - top - bottom, id=f"{template_id}-frame")
        templates.append(PageTemplate(id=template_id, frames=[frame], onPage=painter))
    doc.addPageTemplates(templates)
    doc.build(story)
    return output_path

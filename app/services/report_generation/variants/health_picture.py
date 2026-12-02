"""`health-picture` variant: cover, hub-and-spoke health picture, tiles, explained results, data table (FR-VIS-01).

Pattern: a cover prepared for the patient (as printed); "Your health picture"
with one node per panel coloured by panel tone (counts only, never a verdict);
"results at a glance" tiles grouped by panel; "results explained" with results
outside the range first; a clinical data table with a colour legend. Drawn from
the report view only.
"""
from __future__ import annotations

import math
import random
from pathlib import Path
from typing import Any

from reportlab.lib.units import mm
from reportlab.platypus import KeepTogether, NextPageTemplate, PageBreak, Paragraph, Spacer, Table, TableStyle

from app.services.report_generation import visual_kit as kit
from app.services.report_generation.icons import draw_icon, panel_icon
from app.services.report_generation.report_view import ResultStatus, build_report_view

VARIANT = "health-picture"
ACCENT = "#1D4ED8"
WIDTH = kit.CONTENT_WIDTH
TOP = 3 * mm + kit.BANNER_HEIGHT + 6 * mm
LEGEND = [(kit.status_meta(s)["color"], kit.status_meta(s)["label"]) for s in
          (ResultStatus.NORMAL.value, ResultStatus.HIGH.value, ResultStatus.LOW.value, ResultStatus.UNCLASSIFIED.value)]


def _painter(view: dict[str, Any]):
    def paint(c, doc):
        kit.draw_banner(c)
        kit.draw_footer(c, doc.page, "health picture view", LEGEND)
    return paint


def _network(c, w, h) -> None:
    """Abstract decoration: seeded dots and links (data-independent)."""
    rng = random.Random(7)
    palette = ["#1F9D68", "#EF8A0F", "#E5484D", "#8391A2", "#1D4ED8", "#F2C94C"]
    nodes = [(rng.uniform(0, w * 0.5), rng.uniform(0, h), rng.uniform(4, 11)) for _ in range(34)]
    c.setStrokeColor(kit.hex_color("#C9D3DE"))
    c.setLineWidth(0.8)
    for index, (x, y, _) in enumerate(nodes):
        for x2, y2, _ in nodes[index + 1:index + 3]:
            if math.hypot(x - x2, y - y2) < 120:
                c.line(x, y, x2, y2)
    for x, y, r in nodes:
        c.setFillColor(kit.hex_color(rng.choice(palette)))
        c.circle(x, y, r, stroke=0, fill=1)


def _cover(view: dict[str, Any], styles) -> list:
    name = kit.patient_value(view, "patient_name")
    date = kit.patient_value(view, "report_date", "reported_datetime")
    lab = kit.patient_value(view, "laboratory_name")

    def paint(c, w, h):
        c.saveState()
        c.translate(0, 0)
        _network(c, w, h * 0.55)
        c.restoreState()
        c.setFillColor(kit.hex_color(ACCENT))
        c.setFont("Helvetica", 38)
        for index, word in enumerate(("Your", "Health", "Picture")):
            c.drawString(w * 0.38, h - 60 - index * 44, word)
        c.setFont("Helvetica-Bold", 12)
        c.drawString(w * 0.38, h - 205, "A visual guide to your laboratory results")
        c.setFillColor(kit.hex_color(kit.INK))
        c.setFont("Helvetica", 10)
        y = h - 250
        if name:
            c.drawString(w * 0.38, y, "Prepared for")
            c.setFont("Helvetica-Bold", 14)
            c.setFillColor(kit.hex_color(ACCENT))
            c.drawString(w * 0.38, y - 18, name)
            y -= 50
        c.setFont("Helvetica", 9)
        c.setFillColor(kit.hex_color(kit.MUTED))
        for label, value in (("Report date", date), ("Laboratory", lab)):
            if value:
                c.drawString(w * 0.62, y, f"{label}: {value}")
                y -= 14
    return [kit.Drawn(WIDTH, 560, paint), PageBreak()]


def _hub(view: dict[str, Any]) -> kit.Drawn:
    panels = view["panels"]
    size = 330

    def paint(c, w, h):
        cx, cy = w / 2, h / 2
        radius_x, radius_y = w * 0.36, h * 0.38
        c.setFillColor(kit.hex_color("#E8EEF6"))
        c.circle(cx, cy, 44, stroke=0, fill=1)
        draw_icon(c, "person", cx, cy + 8, 30, ACCENT, hole="#E8EEF6")
        c.setFillColor(kit.hex_color(kit.INK))
        c.setFont("Helvetica-Bold", 7.5)
        c.drawCentredString(cx, cy - 26, "YOUR HEALTH PICTURE")
        for index, panel in enumerate(panels):
            angle = math.pi / 2 - 2 * math.pi * index / max(len(panels), 1)
            x, y = cx + radius_x * math.cos(angle), cy + radius_y * math.sin(angle)
            tone = kit.TONE_META[kit.panel_tone(panel)]
            c.setStrokeColor(kit.hex_color("#B8C4D2"))
            c.setDash(2, 3)
            c.line(cx + 44 * math.cos(angle), cy + 44 * math.sin(angle), x - 26 * math.cos(angle), y - 26 * math.sin(angle))
            c.setDash()
            c.setFillColor(kit.hex_color(tone["color"]))
            c.circle(x, y, 25, stroke=0, fill=1)
            c.setFillColor(kit.hex_color("#FFFFFF"))
            c.circle(x, y, 21, stroke=0, fill=1)
            draw_icon(c, panel_icon(panel["name"]), x, y, 22, tone["color"], hole="#FFFFFF")
            c.setFillColor(kit.hex_color(kit.INK))
            c.setFont("Helvetica-Bold", 6.6)
            c.drawCentredString(x, y - 34, str(panel["name"]).upper()[:30])
            c.setFont("Helvetica", 6.2)
            c.setFillColor(kit.hex_color(tone["color"]))
            counts = kit.panel_counts(panel)
            out = counts[ResultStatus.HIGH.value] + counts[ResultStatus.LOW.value]
            uncompared = counts[ResultStatus.UNCLASSIFIED.value]
            label = f"{out} of {len(panel['rows'])} outside range"
            c.drawCentredString(x, y - 42, label + (f", {uncompared} not compared" if uncompared else ""))
    return kit.Drawn(WIDTH, size, paint)


def _summary(view: dict[str, Any], styles) -> list:
    overview = view["overview"]
    flagged = kit.flagged_rows(view)
    within = [p for p in view["panels"] if kit.panel_tone(p) == "WITHIN"]
    left = [Paragraph("<b>Good to know</b>", styles["h3"]),
            Paragraph(f"{overview['normal']} of {overview['total_observations']} results are within the range your "
                      "laboratory printed.", styles["body"])]
    left += [Paragraph(f"\N{BULLET} {kit.text(panel['name'])}: all compared results within range"
                       + (f" ({kit.panel_counts(panel)[ResultStatus.UNCLASSIFIED.value]} not compared)"
                          if kit.panel_counts(panel)[ResultStatus.UNCLASSIFIED.value] else ""), styles["small"])
             for panel in within]
    right = [Paragraph("<b>Worth discussing</b>", styles["h3"]),
             Paragraph(f"{len(flagged)} results are outside the printed range.", styles["body"])]
    right += [Paragraph(f"\N{BULLET} <b>{kit.text(kit.display_name(row))}</b> {kit.value_with_unit(row)} "
                        f"<font color='{kit.status_meta(row['status'])['color']}'>({kit.status_meta(row['status'])['label'].lower()})</font>",
                        styles["small"]) for row in flagged]
    boxes = Table([[kit.card([[left]], WIDTH / 2 - 6, background="#E9F7F0", border="#E9F7F0", padding=10),
                    kit.card([[right]], WIDTH / 2 - 6, background="#FDEDEE", border="#FDEDEE", padding=10)]],
                  colWidths=[WIDTH / 2] * 2, hAlign="LEFT")
    boxes.setStyle(TableStyle([("VALIGN", (0, 0), (-1, -1), "TOP"), ("LEFTPADDING", (0, 0), (-1, -1), 0)]))
    return [Paragraph("Your health summary", styles["h1"]), Spacer(1, 6), boxes, Spacer(1, 12),
            Paragraph("Your health picture", styles["h2"]),
            Paragraph("One circle per profile. Colours only count results against your lab's printed ranges; they "
                      "are not a diagnosis.", styles["small"]),
            _hub(view), kit.legend(WIDTH, [(t["color"], t["label"]) for t in kit.TONE_META.values()]), PageBreak()]


def _tiles(view: dict[str, Any], styles) -> list:
    story = [Paragraph("Your results at a glance", styles["h1"]), Spacer(1, 6)]
    tile_width = (WIDTH - 70) / 4
    for panel in view["panels"]:
        tone = kit.TONE_META[kit.panel_tone(panel)]
        tiles = []
        for row in panel["rows"]:
            meta = kit.status_meta(row["status"])
            tile = Table([[Paragraph(f"<font size='6.6' color='{ACCENT}'><b>{kit.text(kit.display_name(row)).upper()}</b></font><br/>"
                                     f"Value: <font color='{meta['color']}'><b>{kit.value_with_unit(row)}</b></font><br/>"
                                     f"<font size='6.4' color='{kit.MUTED}'>Range: {kit.text(row['reference_range'], 'not stated')}</font>",
                                     styles["small"])]], colWidths=[tile_width - 4])
            tile.setStyle(TableStyle([("BACKGROUND", (0, 0), (-1, -1), kit.hex_color("#F1F4F8")),
                                      ("LINEABOVE", (0, 0), (-1, 0), 3, kit.hex_color(meta["color"])),
                                      ("TOPPADDING", (0, 0), (-1, -1), 4), ("BOTTOMPADDING", (0, 0), (-1, -1), 4)]))
            tiles.append(tile)
        grid = [tiles[i:i + 4] + [""] * (4 - len(tiles[i:i + 4])) for i in range(0, len(tiles), 4)]
        table = Table(grid, colWidths=[tile_width] * 4, hAlign="LEFT")
        table.setStyle(TableStyle([("LEFTPADDING", (0, 0), (-1, -1), 2), ("RIGHTPADDING", (0, 0), (-1, -1), 2),
                                   ("TOPPADDING", (0, 0), (-1, -1), 2), ("BOTTOMPADDING", (0, 0), (-1, -1), 2)]))
        label = [kit.icon_badge(panel_icon(panel["name"]), 38, "#FFFFFF", foreground=tone["color"], ring=tone["color"]),
                 Paragraph(f"<para alignment='center'><font size='6.4' color='{ACCENT}'><b>{kit.text(panel['name']).upper()}"
                           "</b></font></para>", styles["small"])]
        row = Table([[label, table]], colWidths=[66, WIDTH - 66], hAlign="LEFT")
        row.setStyle(TableStyle([("VALIGN", (0, 0), (-1, -1), "TOP"), ("LINEAFTER", (0, 0), (0, -1), 0.6, kit.hex_color(kit.LINE)),
                                 ("LINEBELOW", (0, 0), (-1, -1), 0.4, kit.hex_color(kit.LINE)), ("BOTTOMPADDING", (0, 0), (-1, -1), 8)]))
        story.append(row)
    return story + [PageBreak()]


def _explained(view: dict[str, Any], styles) -> list:
    rows = [row for panel in view["panels"] for row in panel["rows"] if row["explanation"]["state"] == "EXPLAINED"]
    rows.sort(key=lambda row: kit.STATUS_ORDER.index(row["status"]))
    story = [Paragraph("Your results explained", styles["h1"]),
             Paragraph("Results outside the printed range come first.", styles["small"]), Spacer(1, 6)]
    for row in rows:
        meta = kit.status_meta(row["status"])
        head = [Paragraph(f"<font color='{ACCENT}' size='13'>{kit.text(kit.display_name(row))}</font>", styles["h3"]),
                Paragraph(f"Result: <font color='{meta['color']}'><b>{kit.value_with_unit(row)}</b></font> &nbsp; "
                          f"Range: <b>{kit.text(row['reference_range'], 'not stated')}</b>", styles["body"])]
        tube = kit.icon_badge("tube", 34, meta["tint"], foreground=meta["color"])
        body = kit.explanation_body(row, styles, ACCENT, WIDTH - 70, icon_size=13)
        block = kit.card([[tube, head + body]], WIDTH, background="#FFFFFF", border=kit.LINE, padding=8,
                         col_widths=[46, WIDTH - 46])
        story += [KeepTogether([block]), Spacer(1, 6)]
    return story + [PageBreak()]


def _clinical_data(view: dict[str, Any], styles) -> list:
    story = [Paragraph("Your clinical data", styles["h1"]),
             Paragraph("Every result exactly as printed by your laboratory, with a colour dot for how it compares "
                       "with the printed range.", styles["small"]), Spacer(1, 6)]
    for panel in view["panels"]:
        data = [[Paragraph(f"<font color='{ACCENT}'><b>{h}</b></font>", styles["tiny"]) for h in
                 ("TEST NAME (AS PRINTED)", "RESULT", "UNIT", "RANGE", "LEVEL")]]
        for row in panel["rows"]:
            data.append([Paragraph(kit.text(row["test_name"]), styles["small"]),
                         Paragraph(f"<b>{kit.text(row['value'])}</b>", styles["small"]),
                         Paragraph(kit.text(row["unit"], "-"), styles["small"]),
                         Paragraph(kit.text(row["reference_range"], "-"), styles["small"]),
                         kit.icon_badge(kit.status_meta(row["status"])["icon"], 10, kit.status_meta(row["status"])["color"])])
        table = Table(data, colWidths=[WIDTH * 0.42, WIDTH * 0.14, WIDTH * 0.14, WIDTH * 0.22, WIDTH * 0.08],
                      repeatRows=1, hAlign="LEFT")
        table.setStyle(TableStyle([("ROWBACKGROUNDS", (0, 1), (-1, -1), [kit.hex_color("#FFFFFF"), kit.hex_color("#F3F5F8")]),
                                   ("LINEBELOW", (0, 0), (-1, 0), 0.6, kit.hex_color(ACCENT)),
                                   ("VALIGN", (0, 0), (-1, -1), "MIDDLE"),
                                   ("TOPPADDING", (0, 0), (-1, -1), 2), ("BOTTOMPADDING", (0, 0), (-1, -1), 2)]))
        story += [Paragraph(kit.text(panel["name"]).upper(), styles["h3"]), table, Spacer(1, 8)]
    return story


def render(report_payload: dict[str, Any], output_path: str | Path) -> Path:
    view = build_report_view(report_payload)
    styles = kit.make_styles(ACCENT)
    story: list = [NextPageTemplate("body")]
    story += _cover(view, styles)
    story += _summary(view, styles)
    story += _tiles(view, styles)
    story += _explained(view, styles)
    story += _clinical_data(view, styles)
    story += kit.sources_section(view, styles, "References")
    story += kit.warnings_block(view, styles)
    story += kit.about_block(styles)
    painter = _painter(view)
    return kit.build_pdf(output_path, VARIANT, story, {"body": painter}, {"body": TOP}, bottom=16 * mm)

"""`vivid` variant: dashboard cover, traffic-light strips, big gauges, icon-led cards (FR-VIS-01).

Cover: status donut with counts, per-panel traffic-light strip (one square per
result, coloured by its status), list of results outside the printed range.
Then per panel: a coloured band with icon and intro, and one card per result
with a large linear gauge and a "YOU" pin (only when range_gauge allows one),
the one-line explanation, and icon-led explanation sections for results that
are outside the range or not classified. Drawn from the report view only.
"""
from __future__ import annotations

from pathlib import Path
from typing import Any

from reportlab.lib.units import mm
from reportlab.platypus import KeepTogether, NextPageTemplate, Paragraph, Spacer, Table, TableStyle

from app.services.report_generation import visual_kit as kit
from app.services.report_generation.icons import draw_icon, panel_icon
from app.services.report_generation.range_gauge import build_gauge
from app.services.report_generation.report_view import ResultStatus, build_report_view

VARIANT = "vivid"
ACCENT = "#5B3CC4"
ACCENT_2 = "#0E9CB5"
WIDTH = kit.CONTENT_WIDTH
TOP = 3 * mm + kit.BANNER_HEIGHT + 6 * mm


def _painter(view: dict[str, Any]):
    name = kit.patient_value(view, "patient_name")

    def paint(c, doc):
        c.saveState()
        c.setFillColor(kit.hex_color(ACCENT))
        c.rect(0, 0, 5, kit.PAGE_HEIGHT, stroke=0, fill=1)
        c.setFillColor(kit.hex_color(ACCENT_2))
        c.rect(5, 0, 2, kit.PAGE_HEIGHT, stroke=0, fill=1)
        c.restoreState()
        kit.draw_banner(c)
        label = f"vivid view{' | ' + name if name and doc.page > 1 else ''}"
        kit.draw_footer(c, doc.page, label)
    return paint


def _hero(view: dict[str, Any]) -> kit.Drawn:
    fields = kit.header_fields(view)

    def paint(c, w, h):
        steps = 24
        for index in range(steps):
            t = index / (steps - 1)
            r1, g1, b1 = 0x5B, 0x3C, 0xC4
            r2, g2, b2 = 0x0E, 0x9C, 0xB5
            color = f"#{int(r1 + (r2 - r1) * t):02X}{int(g1 + (g2 - g1) * t):02X}{int(b1 + (b2 - b1) * t):02X}"
            c.setFillColor(kit.hex_color(color))
            c.rect(w * index / steps, 0, w / steps + 1, h, stroke=0, fill=1)
        c.setFillColor(kit.hex_color("#FFFFFF"))
        c.setFillAlpha(0.08)
        for x, y, r in ((w * 0.86, h * 0.8, 60), (w * 0.95, h * 0.2, 38), (w * 0.72, h * 0.05, 26)):
            c.circle(x, y, r, stroke=0, fill=1)
        c.setFillAlpha(1)
        c.setFont("Helvetica-Bold", 22)
        c.drawString(16, h - 34, "Your lab results at a glance")
        c.setFont("Helvetica", 9.5)
        c.drawString(16, h - 50, "A visual, plain-language draft of the report your laboratory printed")
        x = 16
        for label, value in fields:
            chip = f"{label}: {value}"
            width = kit.stringWidth(chip, "Helvetica-Bold", 7.6) + 14
            c.setFillColor(kit.hex_color("#FFFFFF"))
            c.setFillAlpha(0.18)
            c.roundRect(x, 14, width, 16, 8, stroke=0, fill=1)
            c.setFillAlpha(1)
            c.setFont("Helvetica-Bold", 7.6)
            c.drawString(x + 7, 19.2, chip)
            x += width + 6
    return kit.Drawn(WIDTH, 96, paint)


def _kpis(view: dict[str, Any], styles) -> Table:
    overview = view["overview"]
    counts = [
        (ResultStatus.NORMAL.value, overview["normal"]),
        (ResultStatus.HIGH.value, overview["high"]),
        (ResultStatus.LOW.value, overview["low"]),
        (ResultStatus.UNCLASSIFIED.value, overview["unclassified"]),
    ]
    ring = kit.donut(counts, 150, str(overview["total_observations"]), "results")
    tiles = []
    for status, count in counts:
        meta = kit.status_meta(status)
        tiles.append([
            kit.icon_badge(meta["icon"], 26, meta["color"]),
            Paragraph(f"<font size='19' color='{meta['color']}'><b>{count}</b></font><br/>"
                      f"<font color='{kit.MUTED}'>{meta['label']}</font>", styles["small"]),
        ])
    grid = Table([[_tile(tiles[0]), _tile(tiles[1])], [_tile(tiles[2]), _tile(tiles[3])]],
                 colWidths=[(WIDTH - 175) / 2] * 2, hAlign="LEFT")
    grid.setStyle(TableStyle([("LEFTPADDING", (0, 0), (-1, -1), 3), ("RIGHTPADDING", (0, 0), (-1, -1), 3),
                              ("TOPPADDING", (0, 0), (-1, -1), 3), ("BOTTOMPADDING", (0, 0), (-1, -1), 3)]))
    table = Table([[ring, grid]], colWidths=[170, WIDTH - 170], hAlign="LEFT")
    table.setStyle(TableStyle([("VALIGN", (0, 0), (-1, -1), "MIDDLE"), ("LEFTPADDING", (0, 0), (-1, -1), 0)]))
    return table


def _tile(cells) -> Table:
    width = (WIDTH - 175) / 2 - 6
    return kit.card([cells], width, background=kit.SOFT, border=kit.LINE, padding=8, radius=10,
                    col_widths=[34, width - 34])


def _traffic_strip(view: dict[str, Any], styles) -> kit.Drawn:
    """One row per panel: icon, name, one square per result coloured by its status."""
    row_height = 21
    panels = view["panels"]

    def paint(c, w, h):
        for index, panel in enumerate(panels):
            y = h - (index + 1) * row_height
            if index % 2 == 0:
                c.setFillColor(kit.hex_color(kit.SOFT))
                c.roundRect(0, y + 1, w, row_height - 2, 5, stroke=0, fill=1)
            tone = kit.TONE_META[kit.panel_tone(panel)]
            c.setFillColor(kit.hex_color(tone["color"]))
            c.circle(12, y + row_height / 2, 8, stroke=0, fill=1)
            draw_icon(c, panel_icon(panel["name"]), 12, y + row_height / 2, 9, "#FFFFFF", hole=tone["color"])
            c.setFillColor(kit.hex_color(kit.INK))
            c.setFont("Helvetica-Bold", 8)
            c.drawString(26, y + row_height / 2 - 2.8, str(panel["name"])[:34])
            x = 190
            for row in panel["rows"]:
                if x > w - 92:
                    break
                c.setFillColor(kit.hex_color(kit.status_meta(row["status"])["color"]))
                c.roundRect(x, y + 5.5, 9, 10, 2, stroke=0, fill=1)
                x += 11.5
            c.setFillColor(kit.hex_color(tone["color"]))
            c.setFont("Helvetica", 6.8)
            counts = kit.panel_counts(panel)
            out = counts[ResultStatus.HIGH.value] + counts[ResultStatus.LOW.value]
            uncompared = counts[ResultStatus.UNCLASSIFIED.value]
            label = f"{out} outside range" if out else ("none outside range" if counts[ResultStatus.NORMAL.value] else "not compared")
            if uncompared and counts[ResultStatus.NORMAL.value] + out:
                label += f", {uncompared} not compared"
            c.drawRightString(w - 4, y + row_height / 2 - 2.5, label)
    return kit.Drawn(WIDTH, row_height * len(panels), paint)


def _flagged_list(view: dict[str, Any], styles) -> list:
    rows = kit.flagged_rows(view)
    if not rows:
        return [Paragraph("No numeric result is outside the range printed by your laboratory.", styles["body"])]
    data = []
    for row in rows:
        meta = kit.status_meta(row["status"])
        data.append([
            kit.icon_badge(meta["icon"], 16, meta["color"]),
            Paragraph(f"<b>{kit.text(kit.display_name(row))}</b>", styles["body"]),
            Paragraph(f"<font color='{meta['color']}'><b>{kit.value_with_unit(row)}</b></font>", styles["body"]),
            Paragraph(f"range {kit.text(row['reference_range'], 'not stated')}", styles["small"]),
        ])
    table = Table(data, colWidths=[24, WIDTH * 0.45, WIDTH * 0.25, WIDTH * 0.3 - 24], hAlign="LEFT")
    table.setStyle(TableStyle([
        ("VALIGN", (0, 0), (-1, -1), "MIDDLE"),
        ("LINEBELOW", (0, 0), (-1, -1), 0.4, kit.hex_color(kit.LINE)),
        ("TOPPADDING", (0, 0), (-1, -1), 2), ("BOTTOMPADDING", (0, 0), (-1, -1), 2),
    ]))
    return [table]


def _cover(view: dict[str, Any], styles) -> list:
    return [
        _hero(view), Spacer(1, 10),
        _kpis(view, styles), Spacer(1, 4),
        kit.status_legend(WIDTH), Spacer(1, 10),
        Paragraph("Every profile, every result", styles["h2"]),
        Paragraph("Each square is one result, coloured by how it compares with your lab's printed range.", styles["small"]),
        Spacer(1, 4), _traffic_strip(view, styles), Spacer(1, 10),
        KeepTogether([Paragraph("Results outside the printed range", styles["h2"]), *_flagged_list(view, styles)]),
    ]


def _panel_band(panel: dict[str, Any], styles) -> Table:
    tone = kit.TONE_META[kit.panel_tone(panel)]
    content = [[
        kit.icon_badge(panel_icon(panel["name"]), 38, "#FFFFFF", foreground=ACCENT),
        [Paragraph(f"<font color='#FFFFFF'>{kit.text(panel['name'])}</font>", styles["h2"]),
         Paragraph(f"<font color='#FFFFFF'><b>{kit.panel_summary(panel)}</b></font>", styles["small"])],
        kit.legend(10, []),
    ]]
    band = kit.card(content, WIDTH, background=ACCENT, border=ACCENT, padding=9, radius=12,
                    col_widths=[50, WIDTH - 70, 20])
    intro = Paragraph(kit.panel_intro_markup(panel), styles["body"])
    return Table([[band], [intro]], colWidths=[WIDTH], hAlign="LEFT", style=TableStyle([
        ("LEFTPADDING", (0, 0), (-1, -1), 0), ("RIGHTPADDING", (0, 0), (-1, -1), 0),
        ("TOPPADDING", (0, 1), (-1, 1), 5), ("LINEBELOW", (0, 1), (-1, 1), 2, kit.hex_color(tone["color"])),
        ("BOTTOMPADDING", (0, 1), (-1, 1), 6),
    ]))


def _result_card(row: dict[str, Any], styles) -> Table:
    meta = kit.status_meta(row["status"])
    inner = WIDTH - 22
    title = [Paragraph(f"<b>{kit.text(kit.display_name(row))}</b>", styles["h3"])]
    note = kit.printed_name_note(row)
    if note:
        title.append(Paragraph(kit.text(note), styles["tiny"]))
    value = Paragraph(f"<para alignment='right'><font size='17' color='{meta['color']}'><b>"
                      f"{kit.text(row['value'], '(not extracted)')}</b></font> <font color='{kit.MUTED}'>"
                      f"{kit.text(row['unit'])}</font></para>", styles["body"])
    head = Table([[title, value, kit.status_chip(row["status"], solid=True)]],
                 colWidths=[inner - 205, 115, 90], hAlign="LEFT")
    head.setStyle(TableStyle([("VALIGN", (0, 0), (-1, -1), "MIDDLE"), ("LEFTPADDING", (0, 0), (-1, -1), 0),
                              ("RIGHTPADDING", (0, 0), (-1, -1), 0)]))
    rows: list[list[Any]] = [[head]]
    gauge = build_gauge(row)
    if gauge:
        rows.append([kit.big_gauge(gauge, inner)])
    else:
        rows.append([Paragraph(
            f"<font color='{kit.MUTED}'>Range printed by your lab:</font> <b>{kit.text(row['reference_range'], 'not stated')}"
            "</b> <font color='#8391A2'>| no gauge: this result could not be compared with a numeric range</font>",
            styles["small"])])
    summary = kit.one_liner_markup(row)
    if summary:
        rows.append([Paragraph(summary, styles["lead"])])
    if row["status"] != ResultStatus.NORMAL.value or not summary:
        rows.extend([[flowable] for flowable in kit.explanation_body(
            row, styles, meta["color"], inner, icon_size=16,
            keys=("your_result", "why_it_matters", "may_indicate", "talk_to_doctor"))])
    elif row["explanation"]["sources"]:
        rows.append([Paragraph(kit.sources_markup(row["explanation"]["sources"]), styles["tiny"])])
    return kit.card(rows, WIDTH, background="#FFFFFF", border=meta["tint"], accent_bar=meta["color"],
                    padding=10, radius=10)


def render(report_payload: dict[str, Any], output_path: str | Path) -> Path:
    view = build_report_view(report_payload)
    styles = kit.make_styles(ACCENT)
    story: list = [NextPageTemplate("body")]
    story += _cover(view, styles)
    for panel in view["panels"]:
        ordered = sorted(panel["rows"], key=lambda row: kit.STATUS_ORDER.index(row["status"]))
        story.append(KeepTogether([Spacer(1, 14), _panel_band(panel, styles), Spacer(1, 6),
                                   _result_card(ordered[0], styles)]))
        for row in ordered[1:]:
            story += [Spacer(1, 6), KeepTogether([_result_card(row, styles)])]
    story += [Spacer(1, 12)]
    story += kit.sources_section(view, styles)
    story += kit.warnings_block(view, styles)
    story += kit.about_block(styles)
    painter = _painter(view)
    return kit.build_pdf(output_path, VARIANT, story, {"body": painter}, {"body": TOP}, bottom=15 * mm)

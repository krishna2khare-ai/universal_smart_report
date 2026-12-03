"""`clinic` variant: profile cards, per-test cards with segmented range bars (FR-VIS-01).

Pattern: a patient strip on every page; per panel a header card (icon, title,
plain intro); one card per result outside the printed range (name, value, status
chip, segmented low | normal | high bar with a "You" tag, what it may point to);
then compact tables of the results within range and of the results that could
not be classified. Drawn from the report view only.
"""
from __future__ import annotations

from pathlib import Path
from typing import Any

from reportlab.lib.units import mm
from reportlab.platypus import KeepTogether, NextPageTemplate, Paragraph, Spacer, Table, TableStyle

from app.services.report_generation import visual_kit as kit
from app.services.report_generation.icons import panel_icon
from app.services.report_generation.range_gauge import build_gauge
from app.services.report_generation.report_view import ResultStatus, build_report_view

VARIANT = "clinic"
ACCENT = "#1F6FC5"
ACCENT_SOFT = "#EAF3FC"
WIDTH = kit.CONTENT_WIDTH
HEADER_TOP = kit.BANNER_TOP - kit.BANNER_HEIGHT - 3 * mm
BODY_TOP = kit.PAGE_HEIGHT - HEADER_TOP + 30


def _wave(c, y_base: float, amplitude: float, color: str, flip: bool = False) -> None:
    """Decorative band across the page bottom (drawn in code)."""
    c.saveState()
    c.setFillColor(kit.hex_color(color))
    path = c.beginPath()
    w = kit.PAGE_WIDTH
    path.moveTo(0, 0)
    path.lineTo(0, y_base)
    path.curveTo(w * 0.25, y_base + amplitude, w * 0.45, y_base - amplitude, w * 0.62, y_base)
    path.curveTo(w * 0.78, y_base + amplitude * 0.8, w * 0.9, y_base + amplitude * 0.2, w, y_base + amplitude * 0.6)
    path.lineTo(w, 0)
    path.close()
    c.drawPath(path, stroke=0, fill=1)
    c.restoreState()


def _painter(view: dict[str, Any]):
    fields = kit.header_fields(view)

    def paint(c, doc):
        _wave(c, 4.2 * mm, 5, "#CFE3F7")
        _wave(c, 2.4 * mm, 4, ACCENT)
        kit.draw_banner(c)
        kit.draw_header_strip(c, fields, HEADER_TOP, ACCENT)
        kit.draw_footer(c, doc.page, "clinic view")
    return paint


def _summary(view: dict[str, Any], styles) -> list:
    overview = view["overview"]
    counts = [
        (ResultStatus.NORMAL.value, overview["normal"]),
        (ResultStatus.HIGH.value, overview["high"]),
        (ResultStatus.LOW.value, overview["low"]),
        (ResultStatus.UNCLASSIFIED.value, overview["unclassified"]),
    ]
    tiles = []
    for status, count in counts:
        meta = kit.status_meta(status)
        tiles.append(kit.card(
            [[Paragraph(f"<font size='18' color='{meta['color']}'><b>{count}</b></font>", styles["body"])],
             [Paragraph(f"<font color='{meta['color']}'><b>{meta['label']}</b></font>", styles["small"])]],
            WIDTH / 4 - 6, background=meta["tint"], border=meta["tint"], padding=7,
        ))
    tile_row = Table([tiles], colWidths=[WIDTH / 4] * 4, hAlign="LEFT")
    tile_row.setStyle(TableStyle([("LEFTPADDING", (0, 0), (-1, -1), 0), ("RIGHTPADDING", (0, 0), (-1, -1), 6)]))
    return [
        Paragraph("Your Smart Report", styles["h1"]),
        Paragraph(
            f"{overview['total_observations']} results from your laboratory report, grouped by profile and explained "
            "in plain words. Colours compare each number with the range printed by your laboratory.",
            styles["lead"],
        ),
        Spacer(1, 8),
        tile_row,
        Spacer(1, 6),
        kit.stacked_bar(counts, WIDTH - 6),
        Spacer(1, 4),
        kit.status_legend(WIDTH),
        Spacer(1, 10),
        _section_tabs(view, styles),
        Spacer(1, 4),
        Paragraph(
            "Only results that are numbers with a numeric printed range get a colour and a range bar. Words "
            "(for example NIL or POSITIVE) and results without a comparable range are shown exactly as printed, "
            "marked not classified.",
            styles["small"],
        ),
        Spacer(1, 10),
    ]


def _section_tabs(view: dict[str, Any], styles) -> Table:
    """One pill per panel: icon, name, panel summary; coloured by panel tone."""
    cells, row = [], []
    for panel in view["panels"]:
        tone = kit.TONE_META[kit.panel_tone(panel)]
        pill = Table(
            [[kit.icon_badge(panel_icon(panel["name"]), 18, tone["color"]),
              Paragraph(f"<b>{kit.text(panel['name'])}</b><br/><font size='6.5' color='{kit.MUTED}'>"
                        f"{kit.panel_summary(panel)}</font>", styles["small"])]],
            colWidths=[24, WIDTH / 3 - 34], hAlign="LEFT", cornerRadii=[9] * 4,
        )
        pill.setStyle(TableStyle([
            ("BACKGROUND", (0, 0), (-1, -1), kit.hex_color(tone["tint"])),
            ("VALIGN", (0, 0), (-1, -1), "MIDDLE"),
            ("LEFTPADDING", (0, 0), (-1, -1), 4),
            ("RIGHTPADDING", (0, 0), (-1, -1), 2),
            ("TOPPADDING", (0, 0), (-1, -1), 3),
            ("BOTTOMPADDING", (0, 0), (-1, -1), 3),
        ]))
        row.append(pill)
        if len(row) == 3:
            cells.append(row)
            row = []
    if row:
        cells.append(row + [""] * (3 - len(row)))
    table = Table(cells, colWidths=[WIDTH / 3] * 3, hAlign="LEFT")
    table.setStyle(TableStyle([
        ("LEFTPADDING", (0, 0), (-1, -1), 0),
        ("RIGHTPADDING", (0, 0), (-1, -1), 4),
        ("TOPPADDING", (0, 0), (-1, -1), 2),
        ("BOTTOMPADDING", (0, 0), (-1, -1), 2),
    ]))
    return table


def _panel_header(panel: dict[str, Any], styles) -> Table:
    tone = kit.TONE_META[kit.panel_tone(panel)]
    content = [[
        kit.icon_badge(panel_icon(panel["name"]), 40, ACCENT, ring=tone["color"]),
        [Paragraph(kit.text(panel["name"]), styles["h2"]),
         Paragraph(f"<font color='{tone['color']}'><b>{kit.panel_summary(panel)}</b></font>", styles["small"]),
         Spacer(1, 3),
         Paragraph(kit.panel_intro_markup(panel), styles["body"])],
    ]]
    return kit.card(content, WIDTH, background=ACCENT_SOFT, border=ACCENT_SOFT, padding=9, radius=9,
                    col_widths=[52, WIDTH - 52])


def _test_card(row: dict[str, Any], styles) -> Table:
    meta = kit.status_meta(row["status"])
    inner = WIDTH - 20
    title = Paragraph(
        f"<b>{kit.text(kit.display_name(row))}:</b> <font size='12'><b>{kit.text(row['value'], '(not extracted)')}"
        f"</b></font> <font size='7.5' color='{kit.MUTED}'>{kit.text(row['unit'])}</font>",
        styles["h3"],
    )
    head = Table([[title, kit.status_chip(row["status"])]], colWidths=[inner - 90, 90], hAlign="LEFT")
    head.setStyle(TableStyle([
        ("VALIGN", (0, 0), (-1, -1), "MIDDLE"),
        ("LEFTPADDING", (0, 0), (-1, -1), 0),
        ("RIGHTPADDING", (0, 0), (-1, -1), 0),
    ]))
    rows: list[list[Any]] = [[head]]
    note = kit.printed_name_note(row)
    if note:
        rows.append([Paragraph(kit.text(note), styles["tiny"])])
    summary = kit.one_liner_markup(row)
    if summary:
        rows.append([Paragraph(summary, styles["body"])])
    gauge = build_gauge(row)
    if gauge:
        rows.append([Spacer(1, 2)])
        rows.append([kit.segment_bar(gauge, inner * 0.82)])
    else:
        rows.append([Paragraph(f"Printed range: {kit.text(row['reference_range'], 'Not stated')}", styles["small"])])

    explanation = row["explanation"]
    may_indicate = (explanation.get("sections") or {}).get("may_indicate")
    if may_indicate:
        items = "<br/>".join(f"\N{BULLET} {kit.cited(item, explanation['sources'])}" for item in may_indicate)
        box = kit.card(
            [[kit.icon_badge("magnifier", 22, meta["color"]),
              Paragraph(f"<b>Results like this may point to</b> <font color='{kit.MUTED}'>(possibilities, not a "
                        f"diagnosis)</font><br/>{items}", styles["body"])]],
            inner, background=kit.WHITE, border=kit.LINE, padding=7, col_widths=[30, inner - 30],
        )
        rows.append([box])
    rows.extend([[flowable] for flowable in kit.explanation_body(
        row, styles, ACCENT, inner, icon_size=13, keys=(
            "what_it_is", "your_result", "why_it_matters",
            "how_it_may_affect_you", "talk_to_doctor"))])
    return kit.card(rows, WIDTH, background=kit.SOFT, border=kit.LINE, accent_bar=meta["color"], padding=10)


def _compact_table(rows: list[dict[str, Any]], styles, title: str, caption: str | None,
                   show_unexplained_note: bool = True) -> list:
    data = [[
        "",
        Paragraph("<b>Test name</b>", styles["small"]),
        Paragraph("<b>Result</b>", styles["small"]),
        Paragraph("<b>Range (as printed)</b>", styles["small"]),
    ]]
    for row in rows:
        meta = kit.status_meta(row["status"])
        name = f"<b>{kit.text(kit.display_name(row))}</b>"
        summary = kit.one_liner_markup(row)
        if summary:
            name += f"<br/><font size='6.8' color='{kit.MUTED}'>{summary}</font>"
        elif show_unexplained_note and row["explanation"]["state"] != "EXPLAINED":
            name += f"<br/><font size='6.4' color='{kit.MUTED}'><i>{kit.text(kit.unexplained_note(row))}</i></font>"
        note = kit.printed_name_note(row)
        if note:
            name += f"<br/><font size='6' color='{kit.MUTED}'>{kit.text(note)}</font>"
        data.append([
            kit.icon_badge(meta["icon"], 11, meta["color"]),
            Paragraph(name, styles["body"]),
            Paragraph(f"<b>{kit.value_with_unit(row)}</b>", styles["body"]),
            Paragraph(kit.text(row["reference_range"], "Not stated"), styles["body"]),
        ])
    table = Table(data, colWidths=[18, WIDTH * 0.56 - 18, WIDTH * 0.2, WIDTH * 0.24 - 2], repeatRows=1, hAlign="LEFT")
    table.setStyle(TableStyle([
        ("VALIGN", (0, 0), (-1, -1), "MIDDLE"),
        ("LINEBELOW", (0, 0), (-1, 0), 0.8, kit.hex_color(ACCENT)),
        ("LINEBELOW", (0, 1), (-1, -1), 0.4, kit.hex_color(kit.LINE)),
        ("ROWBACKGROUNDS", (0, 1), (-1, -1), [kit.hex_color(kit.WHITE), kit.hex_color("#F8FAFC")]),
        ("LEFTPADDING", (0, 0), (-1, -1), 4),
        ("RIGHTPADDING", (0, 0), (-1, -1), 4),
        ("TOPPADDING", (0, 0), (-1, -1), 3.5),
        ("BOTTOMPADDING", (0, 0), (-1, -1), 3.5),
    ]))
    heading = [Paragraph(f"<font color='{ACCENT}'><b>{kit.text(title)}</b></font>", styles["h3"])]
    if caption:
        heading.append(Paragraph(kit.text(caption), styles["small"]))
    heading.append(Spacer(1, 3))
    # Short tables move whole to the next page; long ones split with a repeated header row.
    return [KeepTogether(heading + [table])] if len(rows) <= 8 else heading + [table]


def _panel_section(panel: dict[str, Any], styles, show_unexplained_note: bool = True) -> list:
    flagged = [row for row in panel["rows"] if row["status"] in (ResultStatus.HIGH.value, ResultStatus.LOW.value)]
    normal = [row for row in panel["rows"] if row["status"] == ResultStatus.NORMAL.value]
    other = [row for row in panel["rows"] if row["status"] == ResultStatus.UNCLASSIFIED.value]
    story: list = [KeepTogether([_panel_header(panel, styles), Spacer(1, 8),
                                 *([_test_card(flagged[0], styles)] if flagged else [])])]
    for row in flagged[1:]:
        story += [Spacer(1, 7), KeepTogether([_test_card(row, styles)])]
    if normal:
        story += [Spacer(1, 9), *_compact_table(normal, styles, "Results within the normal range", None)]
    if other:
        story += [Spacer(1, 9), *_compact_table(
            other, styles, "Other results (not classified)",
            "Shown exactly as printed. These are words, or results without a range that can be compared, "
            "so they get no colour.", show_unexplained_note=show_unexplained_note)]
    story.append(Spacer(1, 16))
    return story


def render(report_payload: dict[str, Any], output_path: str | Path) -> Path:
    view = build_report_view(report_payload)
    styles = kit.make_styles(ACCENT)
    story: list = [NextPageTemplate("body")]
    story += _summary(view, styles)
    for panel in view["panels"]:
        story += _panel_section(panel, styles)
    story += kit.sources_section(view, styles)
    story += kit.warnings_block(view, styles)
    story += kit.about_block(styles)
    painter = _painter(view)
    return kit.build_pdf(output_path, VARIANT, story, {"body": painter}, {"body": BODY_TOP}, bottom=16 * mm)

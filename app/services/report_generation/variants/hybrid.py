"""Hybrid Smart Report: preserved dashboard, profile detail, full explanations and clinical appendix.

All medical values, statuses and explanation content are sourced from the shared
report view. Explanation cards omit repetitive profile lists and include only
knowledge-backed explanatory text.
"""
from __future__ import annotations

from pathlib import Path
from typing import Any

from reportlab.lib.units import mm
from reportlab.platypus import KeepTogether, NextPageTemplate, PageBreak, Paragraph, Spacer

from app.services.report_generation import visual_kit as kit
from app.services.report_generation.variants import clinic, health_picture, vivid
from app.services.report_generation.report_view import build_report_view

VARIANT = "hybrid"
ACCENT = clinic.ACCENT
WIDTH = kit.CONTENT_WIDTH
BODY_TOP = clinic.BODY_TOP

# Normal results that provide useful whole-panel context. Differential
# percentages/counts stay in their compact profile table rather than receiving
# another full explanation card.
CORE_ANCHORS = {
    "hemoglobin",
    "haemoglobin",
    "red blood cell count",
    "rbc count",
    "mean corpuscular volume",
    "mcv",
    "white blood cell count",
    "total leucocytes (wbc) count",
    "wbc",
    "platelet count",
}


def _is_core_anchor(row: dict[str, Any]) -> bool:
    names = {
        str(row.get("test_name") or "").strip().casefold(),
        str(row.get("normalized_test_name") or "").strip().casefold(),
        str(kit.display_name(row) or "").strip().casefold(),
    }
    return bool(names & CORE_ANCHORS)


def _painter(view: dict[str, Any]):
    fields = kit.header_fields(view)

    def paint(canvas, document):
        kit.draw_banner(canvas)
        kit.draw_header_strip(canvas, fields, clinic.HEADER_TOP, ACCENT)
        kit.draw_footer(canvas, document.page, "hybrid view")

    return paint


def _explained_cards(view: dict[str, Any], styles) -> list:
    """Detailed cards for normal anchor metrics only; abnormal results are already detailed in profile cards."""
    rows = [
        row
        for panel in view["panels"]
        for row in panel["rows"]
        if row["explanation"]["state"] == "EXPLAINED"
        and row["status"] == "NORMAL"
        and _is_core_anchor(row)
    ]
    rows.sort(key=lambda row: kit.STATUS_ORDER.index(row["status"]))

    heading = Paragraph("Your results explained", styles["h1"])
    introduction = Paragraph(
        "These explanations describe what each test measures, why it is used, and how to understand "
        "the laboratory comparison. Medical details are included only when supported by retrieved sources.",
        styles["small"],
    )
    cards = []
    for row in rows:
        meta = kit.status_meta(row["status"])
        head = [
            Paragraph(f"<font color='{ACCENT}' size='13'>{kit.text(kit.display_name(row))}</font>", styles["h3"]),
            Paragraph(
                f"Result: <font color='{meta['color']}'><b>{kit.value_with_unit(row)}</b></font> &nbsp; "
                f"Range: <b>{kit.text(row['reference_range'], 'not stated')}</b>",
                styles["body"],
            ),
        ]
        tube = kit.icon_badge("tube", 34, meta["tint"], foreground=meta["color"])
        body = kit.explanation_body(row, styles, ACCENT, WIDTH - 70, icon_size=13)
        cards.append(kit.card(
            [[tube, head + body]],
            WIDTH,
            background="#FFFFFF",
            border=kit.LINE,
            padding=8,
            col_widths=[46, WIDTH - 46],
        ))

    story = []
    if cards:
        # Keep the heading and first explanation together.
        story.append(KeepTogether([heading, introduction, Spacer(1, 6), cards[0]]))
        for block in cards[1:]:
            story.extend([Spacer(1, 6), KeepTogether([block])])
    else:
        story.extend([heading, introduction])
    return story + [PageBreak()]


def render(report_payload: dict[str, Any], output_path: str | Path) -> Path:
    """Render the preserved Hybrid layout with source-grounded explanations."""
    view = build_report_view(report_payload)
    styles = kit.make_styles(ACCENT)
    story: list = [NextPageTemplate("body")]

    # Page 1: retain the Hybrid dashboard and its flagged-result presentation.
    story += vivid._cover(view, styles)

    # Page 2: adopt the Health Picture health summary and profile map.
    story += health_picture._summary(view, styles)

    # Preserve Hybrid's source-faithful profile result cards and compact tables.
    for panel in view["panels"]:
        story += clinic._panel_section(panel, styles, show_unexplained_note=False)

    # Use Health Picture explanation cards without repetitive same-profile lists.
    story += _explained_cards(view, styles)

    # Preserve the full source-data table, references, warnings and draft notes.
    story += health_picture._clinical_data(view, styles)
    story += kit.sources_section(view, styles, "References")
    story += kit.warnings_block(view, styles)
    story += kit.about_block(styles)

    return kit.build_pdf(
        output_path,
        VARIANT,
        story,
        {"body": _painter(view)},
        {"body": BODY_TOP},
        bottom=16 * mm,
    )

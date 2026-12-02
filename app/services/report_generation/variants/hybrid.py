"""Hybrid Smart Report: dashboard + Health Picture summary/explanations + clinic result detail.

All medical values, statuses and explanation content are sourced from the shared
report view. Related-result context is limited to other extracted observations
in the same laboratory profile; it is not presented as a clinical association.
"""
from __future__ import annotations

from pathlib import Path
from typing import Any

from reportlab.lib.units import mm
from reportlab.platypus import KeepTogether, NextPageTemplate, PageBreak, Paragraph, Spacer, Table, TableStyle

from app.services.report_generation import visual_kit as kit
from app.services.report_generation.variants import clinic, health_picture, vivid
from app.services.report_generation.report_view import ResultStatus, build_report_view

VARIANT = "hybrid"
ACCENT = clinic.ACCENT
WIDTH = kit.CONTENT_WIDTH
BODY_TOP = clinic.BODY_TOP


def _painter(view: dict[str, Any]):
    fields = kit.header_fields(view)

    def paint(canvas, document):
        kit.draw_banner(canvas)
        kit.draw_header_strip(canvas, fields, clinic.HEADER_TOP, ACCENT)
        kit.draw_footer(canvas, document.page, "hybrid view")

    return paint


def _related_results(row: dict[str, Any], panel: dict[str, Any], styles) -> list:
    """Show same-profile values as context, without asserting clinical linkage."""
    siblings = [item for item in panel["rows"] if item.get("identity") != row.get("identity")]
    siblings = [item for item in siblings if item.get("value") not in (None, "")]
    if not siblings:
        return []

    data = [[Paragraph("<b>Other results in this profile</b>", styles["small"])]]
    for sibling in siblings[:5]:
        meta = kit.status_meta(sibling["status"])
        label = (
            f"<b>{kit.text(kit.display_name(sibling))}</b> — "
            f"{kit.text(kit.value_with_unit(sibling))} "
            f"<font color='{meta['color']}'><b>{meta['label']}</b></font>"
        )
        data.append([Paragraph(label, styles["small"])])
    if len(siblings) > 5:
        data.append([Paragraph(f"+ {len(siblings) - 5} more results in this profile", styles["tiny"])])
    context = kit.card(data, WIDTH - 62, background="#F4F7FA", border=kit.LINE, padding=6)
    note = Paragraph(
        "Same-profile context only; this list does not imply that the results are medically related.",
        styles["tiny"],
    )
    return [Spacer(1, 4), context, note]


def _explained_with_context(view: dict[str, Any], styles) -> list:
    """Health Picture explanation cards enriched with extracted profile context."""
    rows = []
    for panel in view["panels"]:
        for row in panel["rows"]:
            if row["explanation"]["state"] == "EXPLAINED":
                rows.append((row, panel))
    rows.sort(key=lambda pair: kit.STATUS_ORDER.index(pair[0]["status"]))

    story = [
        Paragraph("Your results explained", styles["h1"]),
        Paragraph(
            "Each explanation uses retrieved medical knowledge. Results outside the printed range come first. "
            "Related results shown below are other measurements from the same laboratory profile.",
            styles["small"],
        ),
        Spacer(1, 6),
    ]
    for row, panel in rows:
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
        body += _related_results(row, panel, styles)
        block = kit.card(
            [[tube, head + body]],
            WIDTH,
            background="#FFFFFF",
            border=kit.LINE,
            padding=8,
            col_widths=[46, WIDTH - 46],
        )
        story += [KeepTogether([block]), Spacer(1, 6)]
    return story + [PageBreak()]


def render(report_payload: dict[str, Any], output_path: str | Path) -> Path:
    """Render combined Hybrid + Health Picture design with balanced context."""
    view = build_report_view(report_payload)
    styles = kit.make_styles(ACCENT)
    story: list = [NextPageTemplate("body")]

    # Page 1: retain the Hybrid dashboard and its flagged-result presentation.
    story += vivid._cover(view, styles)

    # Page 2: adopt the Health Picture health summary and profile map.
    story += health_picture._summary(view, styles)

    # Preserve Hybrid's source-faithful profile result cards and compact tables.
    for panel in view["panels"]:
        story += clinic._panel_section(panel, styles)

    # Use the Health Picture explanation-card layout with same-profile context.
    story += _explained_with_context(view, styles)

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

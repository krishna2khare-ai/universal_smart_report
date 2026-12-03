"""Hybrid Smart Report: dashboard + Health Picture summary + concise clinic detail.

Flagged results receive detailed, cited cards; normal results remain in compact
panel tables. Unclassified results are retained in a review table without
repeated per-result missing-explanation messages.
"""
from __future__ import annotations

from pathlib import Path
from typing import Any

from reportlab.lib.units import mm
from reportlab.platypus import NextPageTemplate

from app.services.report_generation import visual_kit as kit
from app.services.report_generation.variants import clinic, health_picture, vivid
from app.services.report_generation.report_view import build_report_view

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


def render(report_payload: dict[str, Any], output_path: str | Path) -> Path:
    """Render concise Hybrid layout with detailed cards only for flagged results."""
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

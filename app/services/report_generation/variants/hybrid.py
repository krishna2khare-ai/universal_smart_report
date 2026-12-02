"""Hybrid Smart Report: vivid executive overview + clinic-style result detail.

The report view remains the single source of presentation data. This renderer
composes existing, tested visual components rather than recalculating statuses
or medical content.
"""
from __future__ import annotations

from pathlib import Path
from typing import Any

from reportlab.lib.units import mm
from reportlab.platypus import NextPageTemplate, Spacer

from app.services.report_generation import visual_kit as kit
from app.services.report_generation.variants import clinic, vivid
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
    """Render a polished overview followed by detailed, clinically legible panels."""
    view = build_report_view(report_payload)
    styles = kit.make_styles(ACCENT)
    story: list = [NextPageTemplate("body")]

    # Executive overview: visual KPI summary, profile map and flagged results.
    story += vivid._cover(view, styles)

    # Detailed result presentation: out-of-range cards, compact in-range tables,
    # and a separate section for qualitative/unclassified observations.
    for panel in view["panels"]:
        story += clinic._panel_section(panel, styles)

    story += kit.sources_section(view, styles)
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

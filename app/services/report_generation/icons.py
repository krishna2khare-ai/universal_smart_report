"""Icons drawn in code with ReportLab shapes (FR-VIS-03: no third-party artwork).

Every icon is a flat, single-colour glyph centred on (cx, cy) inside a square of
`size` points. `hole` is the colour used to cut details out of the glyph (the
background it sits on). Icons are decoration for a panel or a section heading;
they never encode a result.
"""
from __future__ import annotations

import math
from typing import Callable

from reportlab.lib import colors


def _color(value):
    return colors.HexColor(value) if isinstance(value, str) else value


def _polygon(c, points) -> None:
    path = c.beginPath()
    path.moveTo(*points[0])
    for point in points[1:]:
        path.lineTo(*point)
    path.close()
    c.drawPath(path, stroke=0, fill=1)


def _drop(c, cx, cy, u, hole):
    p = c.beginPath()
    p.moveTo(cx, cy + 0.95 * u)
    p.curveTo(cx + 0.1 * u, cy + 0.6 * u, cx + 0.62 * u, cy + 0.15 * u, cx + 0.62 * u, cy - 0.28 * u)
    p.curveTo(cx + 0.62 * u, cy - 0.62 * u, cx + 0.34 * u, cy - 0.9 * u, cx, cy - 0.9 * u)
    p.curveTo(cx - 0.34 * u, cy - 0.9 * u, cx - 0.62 * u, cy - 0.62 * u, cx - 0.62 * u, cy - 0.28 * u)
    p.curveTo(cx - 0.62 * u, cy + 0.15 * u, cx - 0.1 * u, cy + 0.6 * u, cx, cy + 0.95 * u)
    p.close()
    c.drawPath(p, stroke=0, fill=1)
    c.setFillColor(hole)
    c.circle(cx - 0.27 * u, cy - 0.35 * u, 0.13 * u, stroke=0, fill=1)


def _cells(c, cx, cy, u, hole):
    color = c._fillColorObj
    c.circle(cx - 0.32 * u, cy + 0.25 * u, 0.55 * u, stroke=0, fill=1)
    c.setFillColor(hole)
    c.circle(cx - 0.32 * u, cy + 0.25 * u, 0.22 * u, stroke=0, fill=1)
    c.circle(cx + 0.36 * u, cy - 0.3 * u, 0.64 * u, stroke=0, fill=1)
    c.setFillColor(color)
    c.circle(cx + 0.36 * u, cy - 0.3 * u, 0.55 * u, stroke=0, fill=1)
    c.setFillColor(hole)
    c.circle(cx + 0.36 * u, cy - 0.3 * u, 0.22 * u, stroke=0, fill=1)


def _white_cell(c, cx, cy, u, hole):
    c.circle(cx, cy, 0.85 * u, stroke=0, fill=1)
    c.setFillColor(hole)
    for dx, dy, r in ((-0.28, 0.12, 0.24), (0.05, 0.32, 0.22), (0.3, -0.05, 0.24), (-0.02, -0.3, 0.2)):
        c.circle(cx + dx * u, cy + dy * u, r * u, stroke=0, fill=1)


def _platelets(c, cx, cy, u, hole):
    for dx, dy, r in ((-0.45, 0.4, 0.3), (0.35, 0.5, 0.22), (0.4, -0.25, 0.34), (-0.35, -0.45, 0.24), (0.0, 0.05, 0.16)):
        c.circle(cx + dx * u, cy + dy * u, r * u, stroke=0, fill=1)


def _tube(c, cx, cy, u, hole):
    color = c._fillColorObj
    c.saveState()
    c.translate(cx, cy)
    c.rotate(-32)
    c.roundRect(-0.24 * u, -0.85 * u, 0.48 * u, 1.5 * u, 0.24 * u, stroke=0, fill=1)
    c.setFillColor(hole)
    c.rect(-0.13 * u, 0.0, 0.26 * u, 0.55 * u, stroke=0, fill=1)
    c.setFillColor(color)
    c.roundRect(-0.34 * u, 0.6 * u, 0.68 * u, 0.3 * u, 0.08 * u, stroke=0, fill=1)
    c.restoreState()


def _sugar(c, cx, cy, u, hole):
    _polygon(c, [
        (cx, cy + 0.85 * u), (cx + 0.78 * u, cy + 0.45 * u), (cx + 0.78 * u, cy - 0.45 * u),
        (cx, cy - 0.85 * u), (cx - 0.78 * u, cy - 0.45 * u), (cx - 0.78 * u, cy + 0.45 * u),
    ])
    c.setStrokeColor(hole)
    c.setLineWidth(0.12 * u)
    c.line(cx, cy + 0.05 * u, cx, cy - 0.85 * u)
    c.line(cx, cy + 0.05 * u, cx + 0.78 * u, cy + 0.45 * u)
    c.line(cx, cy + 0.05 * u, cx - 0.78 * u, cy + 0.45 * u)


def _heart(c, cx, cy, u, hole):
    p = c.beginPath()
    p.moveTo(cx, cy - 0.8 * u)
    p.curveTo(cx - 0.25 * u, cy - 0.55 * u, cx - 0.9 * u, cy - 0.15 * u, cx - 0.9 * u, cy + 0.25 * u)
    p.curveTo(cx - 0.9 * u, cy + 0.65 * u, cx - 0.6 * u, cy + 0.85 * u, cx - 0.42 * u, cy + 0.85 * u)
    p.curveTo(cx - 0.2 * u, cy + 0.85 * u, cx - 0.05 * u, cy + 0.7 * u, cx, cy + 0.55 * u)
    p.curveTo(cx + 0.05 * u, cy + 0.7 * u, cx + 0.2 * u, cy + 0.85 * u, cx + 0.42 * u, cy + 0.85 * u)
    p.curveTo(cx + 0.6 * u, cy + 0.85 * u, cx + 0.9 * u, cy + 0.65 * u, cx + 0.9 * u, cy + 0.25 * u)
    p.curveTo(cx + 0.9 * u, cy - 0.15 * u, cx + 0.25 * u, cy - 0.55 * u, cx, cy - 0.8 * u)
    p.close()
    c.drawPath(p, stroke=0, fill=1)


def _liver(c, cx, cy, u, hole):
    p = c.beginPath()
    p.moveTo(cx - 0.95 * u, cy + 0.35 * u)
    p.curveTo(cx - 0.6 * u, cy + 0.78 * u, cx + 0.4 * u, cy + 0.78 * u, cx + 0.95 * u, cy + 0.45 * u)
    p.curveTo(cx + 0.85 * u, cy + 0.05 * u, cx + 0.35 * u, cy - 0.45 * u, cx - 0.15 * u, cy - 0.7 * u)
    p.curveTo(cx - 0.55 * u, cy - 0.85 * u, cx - 0.95 * u, cy - 0.45 * u, cx - 0.95 * u, cy + 0.35 * u)
    p.close()
    c.drawPath(p, stroke=0, fill=1)
    c.setStrokeColor(hole)
    c.setLineWidth(0.1 * u)
    c.setLineCap(1)
    c.line(cx - 0.02 * u, cy + 0.6 * u, cx - 0.22 * u, cy - 0.1 * u)


def _kidney(c, cx, cy, u, hole):
    p = c.beginPath()
    p.moveTo(cx + 0.0 * u, cy + 0.85 * u)
    p.curveTo(cx - 0.6 * u, cy + 0.95 * u, cx - 0.85 * u, cy + 0.45 * u, cx - 0.85 * u, cy)
    p.curveTo(cx - 0.85 * u, cy - 0.45 * u, cx - 0.6 * u, cy - 0.95 * u, cx + 0.0 * u, cy - 0.85 * u)
    p.curveTo(cx + 0.45 * u, cy - 0.75 * u, cx + 0.55 * u, cy - 0.35 * u, cx + 0.25 * u, cy - 0.18 * u)
    p.curveTo(cx + 0.07 * u, cy - 0.08 * u, cx + 0.07 * u, cy + 0.08 * u, cx + 0.25 * u, cy + 0.18 * u)
    p.curveTo(cx + 0.55 * u, cy + 0.35 * u, cx + 0.45 * u, cy + 0.75 * u, cx + 0.0 * u, cy + 0.85 * u)
    p.close()
    c.drawPath(p, stroke=0, fill=1)
    c.setStrokeColor(c._fillColorObj)
    c.setLineWidth(0.16 * u)
    c.setLineCap(1)
    c.line(cx + 0.2 * u, cy, cx + 0.72 * u, cy - 0.7 * u)


def _thyroid(c, cx, cy, u, hole):
    for sign in (-1, 1):
        p = c.beginPath()
        p.moveTo(cx - sign * 0.12 * u, cy - 0.2 * u)
        p.curveTo(cx - sign * 0.2 * u, cy + 0.75 * u, cx - sign * 0.92 * u, cy + 0.95 * u, cx - sign * 0.88 * u, cy + 0.1 * u)
        p.curveTo(cx - sign * 0.84 * u, cy - 0.65 * u, cx - sign * 0.3 * u, cy - 0.9 * u, cx - sign * 0.12 * u, cy - 0.2 * u)
        p.close()
        c.drawPath(p, stroke=0, fill=1)
    c.roundRect(cx - 0.3 * u, cy - 0.42 * u, 0.6 * u, 0.3 * u, 0.12 * u, stroke=0, fill=1)


def _urine(c, cx, cy, u, hole):
    color = c._fillColorObj
    _polygon(c, [(cx - 0.58 * u, cy + 0.42 * u), (cx + 0.58 * u, cy + 0.42 * u),
                 (cx + 0.46 * u, cy - 0.9 * u), (cx - 0.46 * u, cy - 0.9 * u)])
    c.roundRect(cx - 0.68 * u, cy + 0.5 * u, 1.36 * u, 0.36 * u, 0.1 * u, stroke=0, fill=1)
    c.setFillColor(hole)
    c.rect(cx - 0.46 * u, cy - 0.1 * u, 0.92 * u, 0.4 * u, stroke=0, fill=1)
    c.setFillColor(color)
    c.rect(cx - 0.3 * u, cy + 0.02 * u, 0.6 * u, 0.08 * u, stroke=0, fill=1)
    c.rect(cx - 0.3 * u, cy + 0.15 * u, 0.4 * u, 0.06 * u, stroke=0, fill=1)


def _bolt(c, cx, cy, u, hole):
    _polygon(c, [(cx + 0.18 * u, cy + 0.95 * u), (cx - 0.58 * u, cy - 0.12 * u), (cx - 0.05 * u, cy - 0.12 * u),
                 (cx - 0.22 * u, cy - 0.95 * u), (cx + 0.58 * u, cy + 0.15 * u), (cx + 0.06 * u, cy + 0.15 * u)])


def _shield(c, cx, cy, u, hole):
    p = c.beginPath()
    p.moveTo(cx, cy + 0.92 * u)
    p.lineTo(cx + 0.78 * u, cy + 0.62 * u)
    p.curveTo(cx + 0.78 * u, cy - 0.2 * u, cx + 0.42 * u, cy - 0.7 * u, cx, cy - 0.95 * u)
    p.curveTo(cx - 0.42 * u, cy - 0.7 * u, cx - 0.78 * u, cy - 0.2 * u, cx - 0.78 * u, cy + 0.62 * u)
    p.close()
    c.drawPath(p, stroke=0, fill=1)
    c.setFillColor(hole)
    c.rect(cx - 0.09 * u, cy - 0.42 * u, 0.18 * u, 0.84 * u, stroke=0, fill=1)
    c.rect(cx - 0.4 * u, cy - 0.09 * u, 0.8 * u, 0.18 * u, stroke=0, fill=1)


def _flask(c, cx, cy, u, hole):
    c.rect(cx - 0.16 * u, cy + 0.3 * u, 0.32 * u, 0.5 * u, stroke=0, fill=1)
    c.roundRect(cx - 0.28 * u, cy + 0.74 * u, 0.56 * u, 0.16 * u, 0.06 * u, stroke=0, fill=1)
    _polygon(c, [(cx - 0.16 * u, cy + 0.35 * u), (cx + 0.16 * u, cy + 0.35 * u),
                 (cx + 0.8 * u, cy - 0.78 * u), (cx - 0.8 * u, cy - 0.78 * u)])
    c.setFillColor(hole)
    c.circle(cx - 0.2 * u, cy - 0.45 * u, 0.1 * u, stroke=0, fill=1)
    c.circle(cx + 0.15 * u, cy - 0.25 * u, 0.07 * u, stroke=0, fill=1)


def _info(c, cx, cy, u, hole):
    c.circle(cx, cy, 0.92 * u, stroke=0, fill=1)
    c.setFillColor(hole)
    c.circle(cx, cy + 0.45 * u, 0.13 * u, stroke=0, fill=1)
    c.roundRect(cx - 0.11 * u, cy - 0.55 * u, 0.22 * u, 0.75 * u, 0.06 * u, stroke=0, fill=1)


def _target(c, cx, cy, u, hole):
    color = c._fillColorObj
    for radius, paint in ((0.92, color), (0.66, hole), (0.44, color), (0.2, hole)):
        c.setFillColor(paint)
        c.circle(cx, cy, radius * u, stroke=0, fill=1)


def _star(c, cx, cy, u, hole):
    points = []
    for index in range(10):
        radius = 0.95 * u if index % 2 == 0 else 0.4 * u
        angle = math.radians(90 + index * 36)
        points.append((cx + radius * math.cos(angle), cy + radius * math.sin(angle) - 0.05 * u))
    _polygon(c, points)


def _magnifier(c, cx, cy, u, hole):
    color = c._fillColorObj
    c.circle(cx - 0.15 * u, cy + 0.15 * u, 0.6 * u, stroke=0, fill=1)
    c.setFillColor(hole)
    c.circle(cx - 0.15 * u, cy + 0.15 * u, 0.4 * u, stroke=0, fill=1)
    c.setStrokeColor(color)
    c.setLineWidth(0.26 * u)
    c.setLineCap(1)
    c.line(cx + 0.27 * u, cy - 0.27 * u, cx + 0.78 * u, cy - 0.78 * u)


def _chat(c, cx, cy, u, hole):
    c.roundRect(cx - 0.88 * u, cy - 0.42 * u, 1.76 * u, 1.22 * u, 0.32 * u, stroke=0, fill=1)
    _polygon(c, [(cx - 0.45 * u, cy - 0.4 * u), (cx - 0.62 * u, cy - 0.92 * u), (cx - 0.05 * u, cy - 0.4 * u)])
    c.setFillColor(hole)
    for dx in (-0.42, 0.0, 0.42):
        c.circle(cx + dx * u, cy + 0.19 * u, 0.11 * u, stroke=0, fill=1)


def _book(c, cx, cy, u, hole):
    c.roundRect(cx - 0.72 * u, cy - 0.85 * u, 1.44 * u, 1.7 * u, 0.12 * u, stroke=0, fill=1)
    c.setFillColor(hole)
    for dy in (0.42, 0.12, -0.18):
        c.rect(cx - 0.42 * u, cy + dy * u, 0.84 * u, 0.12 * u, stroke=0, fill=1)


def _person(c, cx, cy, u, hole):
    c.circle(cx, cy + 0.42 * u, 0.36 * u, stroke=0, fill=1)
    p = c.beginPath()
    p.moveTo(cx - 0.78 * u, cy - 0.88 * u)
    p.curveTo(cx - 0.78 * u, cy + 0.08 * u, cx + 0.78 * u, cy + 0.08 * u, cx + 0.78 * u, cy - 0.88 * u)
    p.close()
    c.drawPath(p, stroke=0, fill=1)


def _check(c, cx, cy, u, hole):
    c.setStrokeColor(c._fillColorObj)
    c.setLineWidth(0.28 * u)
    c.setLineCap(1)
    c.setLineJoin(1)
    p = c.beginPath()
    p.moveTo(cx - 0.55 * u, cy + 0.02 * u)
    p.lineTo(cx - 0.15 * u, cy - 0.4 * u)
    p.lineTo(cx + 0.6 * u, cy + 0.48 * u)
    c.drawPath(p, stroke=1, fill=0)


def _arrow_up(c, cx, cy, u, hole):
    _polygon(c, [(cx, cy + 0.8 * u), (cx - 0.62 * u, cy + 0.05 * u), (cx + 0.62 * u, cy + 0.05 * u)])
    c.rect(cx - 0.2 * u, cy - 0.78 * u, 0.4 * u, 0.88 * u, stroke=0, fill=1)


def _arrow_down(c, cx, cy, u, hole):
    _polygon(c, [(cx, cy - 0.8 * u), (cx - 0.62 * u, cy - 0.05 * u), (cx + 0.62 * u, cy - 0.05 * u)])
    c.rect(cx - 0.2 * u, cy - 0.1 * u, 0.4 * u, 0.88 * u, stroke=0, fill=1)


def _dash(c, cx, cy, u, hole):
    c.roundRect(cx - 0.58 * u, cy - 0.14 * u, 1.16 * u, 0.28 * u, 0.12 * u, stroke=0, fill=1)


def _clipboard(c, cx, cy, u, hole):
    color = c._fillColorObj
    c.roundRect(cx - 0.7 * u, cy - 0.92 * u, 1.4 * u, 1.72 * u, 0.15 * u, stroke=0, fill=1)
    c.setFillColor(hole)
    c.roundRect(cx - 0.52 * u, cy - 0.75 * u, 1.04 * u, 1.35 * u, 0.08 * u, stroke=0, fill=1)
    c.setFillColor(color)
    c.roundRect(cx - 0.3 * u, cy + 0.62 * u, 0.6 * u, 0.3 * u, 0.08 * u, stroke=0, fill=1)
    for dy in (0.25, -0.05, -0.35):
        c.circle(cx - 0.3 * u, cy + dy * u, 0.07 * u, stroke=0, fill=1)
        c.rect(cx - 0.16 * u, cy + (dy - 0.04) * u, 0.5 * u, 0.08 * u, stroke=0, fill=1)


ICONS: dict[str, Callable] = {
    "drop": _drop, "cells": _cells, "white_cell": _white_cell, "platelets": _platelets, "tube": _tube,
    "sugar": _sugar, "heart": _heart, "liver": _liver, "kidney": _kidney, "thyroid": _thyroid,
    "urine": _urine, "bolt": _bolt, "shield": _shield, "flask": _flask, "info": _info, "target": _target,
    "star": _star, "magnifier": _magnifier, "chat": _chat, "book": _book, "person": _person,
    "check": _check, "up": _arrow_up, "down": _arrow_down, "dash": _dash, "clipboard": _clipboard,
}

# Panel name keywords -> icon, checked in order (generic test families, BR-SR-14).
_PANEL_ICON_KEYWORDS: tuple[tuple[tuple[str, ...], str], ...] = (
    (("urin", "urine"), "urine"),
    (("differential", "leucocyte", "leukocyte", "wbc"), "white_cell"),
    (("platelet",), "platelets"),
    (("sedimentation", "esr"), "tube"),
    (("blood count", "cbc", "haemogram", "hemogram", "haematology", "hematology", "anaemia", "anemia", "iron"), "cells"),
    (("diabet", "glucose", "sugar", "hba1c", "glycated", "glycosylated"), "sugar"),
    (("lipid", "cholesterol"), "heart"),
    (("liver", "lft", "hepat", "bilirubin"), "liver"),
    (("kidney", "renal", "kft", "rft"), "kidney"),
    (("electrolyte",), "bolt"),
    (("thyroid",), "thyroid"),
    (("serolog", "immun", "infection", "antibod", "viral"), "shield"),
)


def panel_icon(panel_name: str) -> str:
    name = str(panel_name or "").casefold()
    for keywords, icon in _PANEL_ICON_KEYWORDS:
        if any(keyword in name for keyword in keywords):
            return icon
    return "flask"


def draw_icon(c, kind: str, cx: float, cy: float, size: float, color, hole="#FFFFFF") -> None:
    """Draw icon `kind` centred on (cx, cy) inside a size x size box."""
    painter = ICONS.get(kind, _flask)
    c.saveState()
    c.setFillColor(_color(color))
    painter(c, cx, cy, size / 2.0, _color(hole))
    c.restoreState()

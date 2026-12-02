"""Geometry for the range bars and gauges of the visual report variants (FR-VIS-03).

A bar is drawn ONLY when the printed value is a plain number, the laboratory's
printed reference range parses into bounds, and the producer already classified
the result (BR-SR-04: `range_comparison` NORMAL / HIGH / LOW). The marker
position is then checked against that classification: if this module would put
the marker in a different zone than the producer's status (unit suffix, odd
range wording, comparator), no bar is drawn at all. A bar can therefore never
contradict the status chip, and nothing here classifies a result on its own.

Positions are fractions of the bar width (0 = left end, 1 = right end).
"""
from __future__ import annotations

import re
from dataclasses import dataclass

from app.services.report_generation.report_view import ResultStatus

# Hyphen, en dash, em dash and minus sign (written as code points: no_slop hook).
_DASHES = "-" + chr(0x2013) + chr(0x2014) + chr(0x2212)
_LE, _GE = chr(0x2264), chr(0x2265)
# Thousands separators only in strict groups of three, so "4,5" never becomes 45.
_NUMBER = r"[-+]?(?:\d{1,3}(?:,\d{3})+|\d+)(?:\.\d+)?|[-+]?\.\d+"
_NUMBER_RE = re.compile(rf"^(?:{_NUMBER})$")
_BETWEEN_RE = re.compile(rf"^({_NUMBER})\s*(?:[{_DASHES}]|to)\s*({_NUMBER})$", re.IGNORECASE)
_UPPER_RE = re.compile(rf"^(<=|<|{_LE}|up\s*to|upto|less\s+than)\s*({_NUMBER})$", re.IGNORECASE)
_LOWER_RE = re.compile(rf"^(>=|>|{_GE}|more\s+than|greater\s+than)\s*({_NUMBER})$", re.IGNORECASE)

# Where the marker stops when the value lies far outside the drawn scale.
_EDGE = 0.035


@dataclass(frozen=True)
class Zone:
    status: str  # ResultStatus value the zone stands for
    label: str  # what is printed inside the zone
    start: float
    end: float


@dataclass(frozen=True)
class Gauge:
    zones: tuple[Zone, ...]
    marker: float
    status: str
    value_text: str
    clipped: bool  # the value lies beyond the drawn scale; the marker sits at the edge


@dataclass(frozen=True)
class ParsedRange:
    kind: str  # BETWEEN, UPPER (only an upper limit), LOWER (only a lower limit)
    low: float | None
    high: float | None
    low_text: str | None
    high_text: str | None
    inclusive: bool  # one-sided limits: is the limit itself inside the range


def parse_number(text: object) -> float | None:
    """A plain printed number ("12.5", "7,400"); comparators and words give None."""
    cleaned = " ".join(str(text if text is not None else "").split())
    if not cleaned or not _NUMBER_RE.match(cleaned):
        return None
    return float(cleaned.replace(",", ""))


def _strip_unit(reference: str, unit: str | None) -> str | None:
    """Drop a trailing unit the range repeats ("1-3/hpf", "70-100 mg/dL").

    A trailing "/xyz" suffix that differs from the result's unit means the range
    is in other units: no bar (None).
    """
    suffix = re.search(r"[\d.]\s*(/\s*[a-z]+)\s*$", reference, re.IGNORECASE)
    if suffix:
        printed = suffix.group(1).replace(" ", "")
        if unit and unit.replace(" ", "").casefold() != printed.casefold():
            return None
        return reference[: suffix.start(1)].strip()
    if unit and unit.strip() and reference.casefold().endswith(unit.strip().casefold()):
        return reference[: -len(unit.strip())].strip()
    return reference


def parse_range(reference_range: object, unit: str | None = None) -> ParsedRange | None:
    """Bounds of a simple printed range; None for anything multi-band or worded."""
    reference = " ".join(str(reference_range or "").split())
    if not reference:
        return None
    reference = _strip_unit(reference, unit)
    if not reference:
        return None

    match = _BETWEEN_RE.match(reference)
    if match:
        low, high = parse_number(match.group(1)), parse_number(match.group(2))
        if low is None or high is None or low > high:
            return None
        return ParsedRange("BETWEEN", low, high, match.group(1), match.group(2), True)
    match = _UPPER_RE.match(reference)
    if match:
        operator = match.group(1).casefold()
        strict = operator == "<" or operator.startswith("less")
        return ParsedRange("UPPER", None, parse_number(match.group(2)), None, match.group(2), not strict)
    match = _LOWER_RE.match(reference)
    if match:
        inclusive = match.group(1) in (">=", _GE)
        return ParsedRange("LOWER", parse_number(match.group(2)), None, match.group(2), None, inclusive)
    return None


def _zone_of(value: float, parsed: ParsedRange) -> str:
    if parsed.kind == "BETWEEN":
        if value < parsed.low:
            return ResultStatus.LOW.value
        if value > parsed.high:
            return ResultStatus.HIGH.value
        return ResultStatus.NORMAL.value
    if parsed.kind == "UPPER":
        within = value <= parsed.high if parsed.inclusive else value < parsed.high
        return ResultStatus.NORMAL.value if within else ResultStatus.HIGH.value
    within = value >= parsed.low if parsed.inclusive else value > parsed.low
    return ResultStatus.NORMAL.value if within else ResultStatus.LOW.value


def _clamp(position: float) -> tuple[float, bool]:
    if position < _EDGE:
        return _EDGE, True
    if position > 1 - _EDGE:
        return 1 - _EDGE, True
    return position, False


def _between_zones(value: float, parsed: ParsedRange, range_text: str) -> tuple[tuple[Zone, ...], float]:
    low, high = parsed.low, parsed.high
    span = (high - low) or max(abs(high), 1.0)
    high_label = f"Above {parsed.high_text}"
    if low <= 0 and value >= low:
        # Nothing can sit below a zero lower limit: two zones, normal | high.
        zones = (
            Zone(ResultStatus.NORMAL.value, range_text, 0.0, 0.5),
            Zone(ResultStatus.HIGH.value, high_label, 0.5, 1.0),
        )
        if value <= high:
            return zones, 0.5 * (value - low) / span
        return zones, 0.5 + 0.5 * (value - high) / span
    zones = (
        Zone(ResultStatus.LOW.value, f"Below {parsed.low_text}", 0.0, 1 / 3),
        Zone(ResultStatus.NORMAL.value, range_text, 1 / 3, 2 / 3),
        Zone(ResultStatus.HIGH.value, high_label, 2 / 3, 1.0),
    )
    if value < low:
        return zones, 1 / 3 - (low - value) / span / 3
    if value > high:
        return zones, 2 / 3 + (value - high) / span / 3
    return zones, 1 / 3 + (value - low) / span / 3


def _one_sided_zones(value: float, parsed: ParsedRange, range_text: str) -> tuple[tuple[Zone, ...], float]:
    limit = parsed.high if parsed.kind == "UPPER" else parsed.low
    scale = abs(limit) or 1.0
    if parsed.kind == "UPPER":
        zones = (
            Zone(ResultStatus.NORMAL.value, range_text, 0.0, 0.5),
            Zone(ResultStatus.HIGH.value, f"Above {parsed.high_text}", 0.5, 1.0),
        )
    else:
        zones = (
            Zone(ResultStatus.LOW.value, f"Below {parsed.low_text}", 0.0, 0.5),
            Zone(ResultStatus.NORMAL.value, range_text, 0.5, 1.0),
        )
    return zones, 0.5 + 0.5 * (value - limit) / scale


def build_gauge(row: dict) -> Gauge | None:
    """The bar for one report-view row, or None when the data does not support one."""
    status = str(row.get("status") or "")
    if status not in (ResultStatus.NORMAL.value, ResultStatus.HIGH.value, ResultStatus.LOW.value):
        return None
    value_type = row.get("value_type")
    if value_type and str(value_type).upper() != "NUMERIC":
        return None
    value = parse_number(row.get("value"))
    parsed = parse_range(row.get("reference_range"), row.get("unit"))
    if value is None or parsed is None:
        return None
    if _zone_of(value, parsed) != status:
        # The drawing would disagree with the producer's classification: draw nothing.
        return None

    range_text = " ".join(str(row.get("reference_range")).split())
    if parsed.kind == "BETWEEN":
        zones, position = _between_zones(value, parsed, range_text)
    else:
        zones, position = _one_sided_zones(value, parsed, range_text)
    marker, clipped = _clamp(position)
    return Gauge(zones, marker, status, " ".join(str(row.get("value")).split()), clipped)

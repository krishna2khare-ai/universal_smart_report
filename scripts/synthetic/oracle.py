"""Shared oracle rules for answer keys and scoring.

The COMPARISON RULE is the one written into the S1 hand-verified oracle
(storage/validation/expected/S1_58c919b7.expected.json): fold U+2013/U+2014 to
'-' and collapse runs of whitespace on both sides before comparing.
"""
from __future__ import annotations

import re

EN_DASH = chr(0x2013)
EM_DASH = chr(0x2014)
MICRO_SIGN = chr(0x00B5)

_WHITESPACE = re.compile(r"\s+")
_NUMBER = re.compile(r"^\d+(?:\.\d+)?$")
_GROUPED_NUMBER = re.compile(r"^\d{1,3}(?:,\d{2,3})+(?:\.\d+)?$")
_BETWEEN = re.compile(r"^(\d[\d,]*(?:\.\d+)?)\s*-\s*(\d[\d,]*(?:\.\d+)?)$")
_BELOW = re.compile(r"^<\s*(\d[\d,]*(?:\.\d+)?)$")
_ABOVE = re.compile(r"^>\s*(\d[\d,]*(?:\.\d+)?)$")

RANGE_COMPARISONS = ("NORMAL", "HIGH", "LOW", "UNCLASSIFIED")


def fold(text: str | None) -> str | None:
    """Apply the oracle COMPARISON RULE; None stays None."""
    if text is None:
        return None
    text = text.replace(EN_DASH, "-").replace(EM_DASH, "-")
    return _WHITESPACE.sub(" ", text).strip()


def same(a: str | None, b: str | None) -> bool:
    """Exact match after the COMPARISON RULE (None only matches None)."""
    return fold(a) == fold(b)


def parse_number(text: str) -> float | None:
    """A printed numeric value, allowing thousands separators (7,400 and 2,45,000); else None."""
    text = text.strip()
    if _NUMBER.match(text) or _GROUPED_NUMBER.match(text):
        return float(text.replace(",", ""))
    return None


def range_comparison(value: str, reference_range: str | None, value_type: str) -> str:
    """BR-SR-04: classify only a numeric value against a parseable printed range, else UNCLASSIFIED.

    Bounds of "a-b" are inclusive; "<x" is normal strictly below x; ">x" strictly above x.
    """
    if value_type != "numeric" or not reference_range:
        return "UNCLASSIFIED"
    number = parse_number(value)
    if number is None:
        return "UNCLASSIFIED"
    bounds = parse_reference(reference_range)
    if bounds is None:
        return "UNCLASSIFIED"
    shape, low, high = bounds
    if shape == "between":
        if number < low:
            return "LOW"
        return "HIGH" if number > high else "NORMAL"
    if shape == "below":
        return "NORMAL" if number < high else "HIGH"
    return "NORMAL" if number > low else "LOW"


def parse_reference(reference_range: str) -> tuple[str, float | None, float | None] | None:
    """("between", low, high), ("below", None, limit), ("above", limit, None), or None when not numeric."""
    ref = fold(reference_range)
    if match := _BETWEEN.match(ref):
        low, high = (float(g.replace(",", "")) for g in match.groups())
        return "between", low, high
    if match := _BELOW.match(ref):
        return "below", None, float(match.group(1).replace(",", ""))
    if match := _ABOVE.match(ref):
        return "above", float(match.group(1).replace(",", "")), None
    return None

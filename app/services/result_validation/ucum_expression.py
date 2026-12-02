"""UCUM expression validation using the ucumvert grammar implementation.

This module validates syntax/recognition only. It never converts or changes
reported laboratory values or source unit strings.
"""
from __future__ import annotations

from functools import lru_cache


@lru_cache(maxsize=1)
def _get_registry():
    """Build the UCUM-aware registry once per process."""
    from ucumvert import PintUcumRegistry
    return PintUcumRegistry()


def validate_ucum_expression(expression: str) -> dict:
    """Validate a UCUM expression and return a stable, JSON-safe result."""
    raw = str(expression or "").strip()
    if not raw:
        return {
            "status": "MISSING_OR_NOT_APPLICABLE",
            "validation_method": "UCUM_EXPRESSION_PARSER",
        }

    try:
        registry = _get_registry()
    except ImportError:
        return {
            "status": "PARSER_UNAVAILABLE",
            "validation_method": "UCUM_EXPRESSION_PARSER",
            "message": "Install the pinned ucumvert dependency.",
        }
    except Exception as exc:
        return {
            "status": "PARSER_UNAVAILABLE",
            "validation_method": "UCUM_EXPRESSION_PARSER",
            "error_type": type(exc).__name__,
        }

    try:
        # from_ucum parses the full UCUM expression and resolves it against
        # the UCUM unit definitions bundled with ucumvert.
        registry.from_ucum(raw)
        return {
            "status": "VALID_UCUM_EXPRESSION",
            "validation_method": "UCUMVERT_GRAMMAR_AND_DEFINITION_LOOKUP",
            "expression_type": "COMPOUND_OR_NON_CATALOGUE_EXPRESSION",
        }
    except Exception as exc:
        return {
            "status": "INVALID_UCUM_EXPRESSION",
            "validation_method": "UCUMVERT_GRAMMAR_AND_DEFINITION_LOOKUP",
            "error_type": type(exc).__name__,
        }


# Exact source-unit aliases observed in the current SQL Server LIS dataset.
# These mappings standardise notation only; they never rescale result values.
# The source string is always retained in validation output and in the PDF.
_SOURCE_UNIT_ALIASES = {
    "seconds": ("s", "Word unit name mapped to the UCUM second."),
    "millions/ul": (
        "10*6/uL",
        "Million counts per microlitre expressed as 10^6 per microlitre."
    ),
    "c/cmm": (
        "1/mm3",
        "Count per cubic millimetre expressed as inverse cubic millimetre."
    ),
    "lakh/cmm": (
        "10*5/mm3",
        "One lakh counts per cubic millimetre expressed as 10^5 per cubic millimetre."
    ),
    "gm/dl": (
        "g/dL",
        "Gram per decilitre expressed using UCUM gram and decilitre symbols."
    ),

    # NEW ALIASES
    "lakh/ul": (
        "10*5/uL",
        "One lakh counts per microlitre expressed as 10^5 per microlitre."
    ),
    "cells/ul": (
        "1/uL",
        "Cell count per microlitre expressed as inverse microlitre."
    ),
}


def normalise_source_unit(expression: str) -> dict:
    """Return a UCUM candidate for a known source notation, without conversion.

    Matching is exact after trimming and case-folding. Unknown units are passed
    unchanged to the UCUM parser; no fuzzy or inferred mappings are attempted.
    """
    raw = str(expression or "").strip()
    alias = _SOURCE_UNIT_ALIASES.get(raw.casefold())
    if alias is None:
        return {
            "source_value": raw,
            "normalized_value": raw,
            "normalization_status": "NOT_NEEDED_OR_NO_KNOWN_ALIAS",
            "normalization_method": "EXACT_CONFIGURED_ALIAS",
        }
    normalized, note = alias
    return {
        "source_value": raw,
        "normalized_value": normalized,
        "normalization_status": "NORMALIZED_ALIAS",
        "normalization_method": "EXACT_CONFIGURED_ALIAS",
        "normalization_note": note,
    }

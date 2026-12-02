"""Backward-compatible terminology matching API over ``normalizer``.

``find_mapping`` keeps its historical signature and result keys for existing
callers (``observation_adapter``, scripts). The concept dictionary and the LOINC
safety checks live in ``normalizer`` / ``loinc_mapping_config.json``; LOINC axes
for every configured candidate are carried in the config itself, so no
catalogue file under ``storage/`` is needed at runtime.
"""
from __future__ import annotations

import re
from typing import Any

from app.schemas.smart_report import PENDING_REVIEW
from app.services.observation_extraction.normalizer import (
    load_config,
    normalize_observation,
)

_SPECIMEN_ALIASES = {
    "blood": "BLOOD", "whole blood": "BLOOD", "bld": "BLOOD",
    "serum": "SERUM", "ser": "SERUM", "plasma": "PLASMA", "plas": "PLASMA",
    "ser/plas": "SERUM", "serum or plasma": "SERUM",
    "urine": "URINE", "urine sed": "URINE", "stool": "STOOL",
}


def load_mapping_config() -> dict:
    return load_config()


def load_candidate_catalogue() -> dict[str, dict]:
    """LOINC axes of every configured candidate, keyed by code."""
    catalogue: dict[str, dict] = {}
    for concept in load_config().get("concepts", []):
        for candidate in concept.get("loinc_candidates", []):
            catalogue[candidate["code"]] = {
                "loinc_code": candidate["code"],
                "component": concept["canonical_name"],
                "property": candidate["property"],
                "system": candidate["system"],
                "scale_type": candidate["scale"],
                "method_type": ", ".join(candidate.get("method_any_of", [])),
                "long_common_name": concept["canonical_name"],
                "example_ucum_units": "",
            }
    return catalogue


def normalize_test_name(name: str) -> str:
    """Normalize OCR spacing, punctuation and uppercase acronyms."""
    if not name:
        return ""
    name = re.sub(r"(?<=[A-Z])(?=[A-Z][a-z])", " ", name)
    name = re.sub(r"(?<=[a-z0-9])(?=[A-Z])", " ", name)
    name = re.sub(r"[^a-zA-Z0-9]+", " ", name)
    return " ".join(name.lower().split())


def find_mapping(
    original_test_name: str,
    context: dict | None = None,
    config: dict | None = None,
    catalogue: dict | None = None,
) -> dict[str, Any]:
    """Resolve a printed test name to a concept and (safely) a LOINC candidate.

    Supported context keys: specimen / system, unit, section_path, result,
    reference_range. Without specimen or unit evidence no LOINC code is attached.
    """
    context = context or {}
    specimen = context.get("specimen") or context.get("system")
    hint = _SPECIMEN_ALIASES.get(str(specimen).strip().casefold()) if specimen else None
    norm = normalize_observation(
        original_test_name or "",
        str(context.get("result") or ""),
        context.get("unit"),
        context.get("reference_range"),
        list(context.get("section_path") or []),
        specimen_hint=hint,
        config=config,
    )
    return {
        "original_test_name": original_test_name,
        "canonical_name": norm["normalized_test_name"],
        "candidate_loinc_codes": norm["candidate_loinc_codes"],
        "mapping_status": norm["mapping_status"],
        "loinc_code": norm["loinc_code"],
        "review_status": PENDING_REVIEW,
        "context_checks": {"supplied_context": dict(context), "specimen": norm["specimen"]},
        "reasons": [norm["mapping_reason"]] if norm["mapping_reason"] else [],
    }

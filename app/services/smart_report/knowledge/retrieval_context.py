"""Retrieval input built from one observation (amendment C keys, FR-RAG-02).

The context carries only test identity (names, aliases, validated LOINC,
specimen, panel, measurement type). It never carries patient identifiers,
values or ranges: retrieval is about the test, not the patient.
"""
from __future__ import annotations

import re
from dataclasses import dataclass, field
from enum import Enum
from typing import Any, Mapping


class Specimen(str, Enum):
    BLOOD = "BLOOD"
    SERUM = "SERUM"
    PLASMA = "PLASMA"
    URINE = "URINE"
    STOOL = "STOOL"
    OTHER = "OTHER"


BLOOD_FAMILY = frozenset({Specimen.BLOOD, Specimen.SERUM, Specimen.PLASMA})

_SPECIMEN_WORDS = {
    "blood": Specimen.BLOOD,
    "whole blood": Specimen.BLOOD,
    "serum": Specimen.SERUM,
    "plasma": Specimen.PLASMA,
    "urine": Specimen.URINE,
    "stool": Specimen.STOOL,
    "faeces": Specimen.STOOL,
    "feces": Specimen.STOOL,
    "other": Specimen.OTHER,
}

_MEASUREMENT_PHRASES = {
    "PERCENT": "percentage",
    "ABSOLUTE_COUNT": "absolute count",
}

_PARENTHETICAL = re.compile(r"\([^)]*\)")
_SPACES = re.compile(r"\s+")


def parse_specimen(value: Any) -> Specimen | None:
    """Map an amendment C specimen value (any case) to the closed vocabulary."""
    if value is None:
        return None
    text = str(value).strip().lower()
    if not text:
        return None
    return _SPECIMEN_WORDS.get(text)


def specimen_family(specimen: Specimen | None) -> str | None:
    """Blood, serum and plasma are one family for knowledge relevance."""
    if specimen is None:
        return None
    return "BLOOD" if specimen in BLOOD_FAMILY else specimen.value


def strip_method_text(name: str) -> str:
    """Drop parenthetical method/expansion text from a printed test name."""
    return _SPACES.sub(" ", _PARENTHETICAL.sub(" ", name or "")).strip(" ,;:-")


@dataclass(frozen=True)
class RetrievalContext:
    normalized_test_name: str | None
    original_test_name: str | None
    aliases: tuple[str, ...] = ()
    loinc_code: str | None = None
    specimen: Specimen | None = None
    panel: str | None = None
    measurement_type: str | None = None
    section_path: tuple[str, ...] = field(default_factory=tuple)

    @property
    def display_name(self) -> str:
        return (
            self.original_test_name
            or self.normalized_test_name
            or "Unlabelled test"
        )

    def test_terms(self) -> list[str]:
        """Names the observation is known by, most specific first, deduplicated."""
        terms: list[str] = []
        for candidate in (
            self.normalized_test_name,
            *self.aliases,
            strip_method_text(self.original_test_name or ""),
        ):
            text = _SPACES.sub(" ", str(candidate or "")).strip()
            if text and text.lower() not in {t.lower() for t in terms}:
                terms.append(text)
        return terms


def _first_text(sources: list[Mapping[str, Any]], *keys: str) -> str | None:
    for source in sources:
        for key in keys:
            value = source.get(key)
            if value is not None and str(value).strip():
                return str(value).strip()
    return None


def _first_list(sources: list[Mapping[str, Any]], key: str) -> list[str]:
    for source in sources:
        value = source.get(key)
        if isinstance(value, str) and value.strip():
            return [value.strip()]
        if isinstance(value, (list, tuple)) and value:
            return [str(item).strip() for item in value if str(item or "").strip()]
    return []


def context_from_observation(*sources: Mapping[str, Any] | None) -> RetrievalContext:
    """Build a context from one or more dicts holding amendment C keys.

    Sources are searched in order, so a caller can pass the full observation
    first and fall back to report-payload sub-dicts (``semantic_values``,
    ``source_values``) that carry a subset of the same keys.
    """
    dicts = [dict(source) for source in sources if isinstance(source, Mapping)]

    # FR-RAG-02: a LOINC code is retrieval input only when it was validated.
    mapping_status = (_first_text(dicts, "mapping_status") or "").upper()
    loinc_code = _first_text(dicts, "loinc_code") if mapping_status == "MATCHED" else None

    return RetrievalContext(
        normalized_test_name=_first_text(dicts, "normalized_test_name", "canonical_test_name"),
        original_test_name=_first_text(dicts, "original_test_name", "test_name", "name"),
        aliases=tuple(_first_list(dicts, "aliases") or _first_list(dicts, "test_aliases")),
        loinc_code=loinc_code,
        specimen=parse_specimen(_first_text(dicts, "specimen")),
        panel=_first_text(dicts, "panel"),
        measurement_type=(_first_text(dicts, "measurement_type") or None),
        section_path=tuple(_first_list(dicts, "section_path")),
    )


def build_query(context: RetrievalContext) -> str:
    """Natural-language retrieval query carrying every FR-RAG-02 field."""
    name = context.normalized_test_name or strip_method_text(context.original_test_name or "")
    parts = [name or context.display_name]

    others = [term for term in context.test_terms() if term.lower() != (name or "").lower()]
    if others:
        parts.append(f"({', '.join(others[:5])})")

    if context.measurement_type:
        phrase = _MEASUREMENT_PHRASES.get(context.measurement_type.upper())
        if phrase:
            parts.append(phrase)

    if context.specimen is not None:
        parts.append(f"{context.specimen.value.lower()} test")
    else:
        parts.append("laboratory test")

    if context.panel:
        parts.append(f"in {context.panel}")

    if context.loinc_code:
        parts.append(f"LOINC {context.loinc_code}")

    parts.append("- what it measures and what the results mean")
    return " ".join(part for part in parts if part).strip()

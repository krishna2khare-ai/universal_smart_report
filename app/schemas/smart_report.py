"""Smart Report observation contract (spec amendment 1, section C).

Producer: ``app/services/observation_extraction`` (lane sr-extract).
Consumers: retrieval, report generation, the extraction scorer.

The contract is ADDITIVE to the historical ``structured_observations.json``
shape: every pre-existing key keeps its meaning. Closed vocabularies are
``str`` Enums with UPPER_SNAKE values so they serialise as plain strings.
"""
from __future__ import annotations

from enum import Enum
from typing import Any, TypedDict


class ValueType(str, Enum):
    NUMERIC = "NUMERIC"
    QUALITATIVE = "QUALITATIVE"
    RANGE = "RANGE"
    TEXT = "TEXT"


class Specimen(str, Enum):
    BLOOD = "BLOOD"
    SERUM = "SERUM"
    PLASMA = "PLASMA"
    URINE = "URINE"
    STOOL = "STOOL"
    OTHER = "OTHER"


class MeasurementType(str, Enum):
    PERCENT = "PERCENT"
    ABSOLUTE_COUNT = "ABSOLUTE_COUNT"
    COUNT = "COUNT"
    CONCENTRATION = "CONCENTRATION"
    RATIO = "RATIO"
    PHYSICAL = "PHYSICAL"
    QUALITATIVE = "QUALITATIVE"
    INDEX = "INDEX"
    ACTIVITY = "ACTIVITY"
    SEMI_QUANTITATIVE = "SEMI_QUANTITATIVE"


class MappingStatus(str, Enum):
    """Terminology match outcome.

    MATCHED: one concept resolved (normalized name trusted). ``loinc_code`` is
    set only when exactly one configured LOINC candidate also agrees with the
    specimen, property/unit and scale evidence; otherwise it stays null and
    ``mapping_reason`` says why.
    AMBIGUOUS: several concepts fit and the context cannot separate them.
    UNMATCHED: no configured concept fits; the observation is still kept.
    """

    MATCHED = "MATCHED"
    AMBIGUOUS = "AMBIGUOUS"
    UNMATCHED = "UNMATCHED"


class RangeComparison(str, Enum):
    NORMAL = "NORMAL"
    HIGH = "HIGH"
    LOW = "LOW"
    UNCLASSIFIED = "UNCLASSIFIED"


class ExplanationStatus(str, Enum):
    EXPLAINED = "EXPLAINED"
    EXPLANATION_UNAVAILABLE = "EXPLANATION_UNAVAILABLE"
    SAFETY_BLOCKED = "SAFETY_BLOCKED"


PENDING_REVIEW = "PENDING_REVIEW"


class ProcessingWarning(TypedDict):
    stage: str
    message: str


class Observation(TypedDict, total=False):
    # Historical keys (meaning unchanged).
    test_name: str
    original_test_name: str
    result: str
    unit: str | None
    reference_range: str | None
    source_page: int
    extraction_method: str
    confidence: float | None
    source_bounding_boxes: dict[str, list[float] | None]
    candidate_loinc_codes: list[str]
    loinc_code: str | None
    mapping_status: str
    review_status: str
    source_line_numbers: list[int]
    # Amendment C keys.
    normalized_test_name: str | None
    method: str | None
    value_type: str
    specimen: str | None
    measurement_type: str | None
    section_path: list[str]
    panel: str
    aliases: list[str]
    mapping_reason: str
    range_comparison: str


class StructuredObservations(TypedDict, total=False):
    schema_version: str
    document_id: str
    original_filename: str | None
    total_pages: int
    total_observations: int
    review_status: str
    extraction_method: str
    observations: list[Observation]
    processing_warnings: list[ProcessingWarning]
    patient_metadata: dict[str, Any]


PATIENT_METADATA_KEYS: tuple[str, ...] = (
    "patient_name",
    "patient_id",
    "age",
    "age_unit",
    "sex",
    "report_date",
    "registered_datetime",
    "collected_datetime",
    "reported_datetime",
    "referred_by",
    "laboratory_name",
)


class ExplanationSource(TypedDict, total=False):
    chunk_id: str
    title: str | None
    url: str | None


class ExplanationRecord(TypedDict, total=False):
    explanation_status: str
    sources: list[ExplanationSource]


def warning(stage: str, message: str) -> ProcessingWarning:
    return {"stage": stage, "message": message}


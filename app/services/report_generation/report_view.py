"""Presentation model for the draft Smart Report.

Turns a report payload (observation-adapter hierarchy, the amendment C
observation record attached to each result, and the explanation records) into
patient fields, panels of rows, an overview and processing warnings. The PDF
renderer and the pipeline's JSON output both read this one model, so the counts
printed in the PDF are the counts written to the JSON.

Every field degrades gracefully: a key the producing lane has not delivered yet
falls back to the legacy payload location, and finally to "not available".
Nothing is inferred: a missing range comparison is UNCLASSIFIED (BR-SR-04) and a
missing explanation is EXPLANATION_UNAVAILABLE (BR-SR-07).
"""
from __future__ import annotations

from enum import Enum
from typing import Any

# BR-SR-01: the banner is rendered with U+2014 (EM DASH) on every page.
DRAFT_BANNER = "DRAFT \N{EM DASH} PENDING CLINICIAN REVIEW"
REPORT_STATUS = "DRAFT_PENDING_REVIEW"


class ResultStatus(str, Enum):
    """Amendment C `range_comparison` vocabulary (producer: sr-extract)."""

    NORMAL = "NORMAL"
    HIGH = "HIGH"
    LOW = "LOW"
    UNCLASSIFIED = "UNCLASSIFIED"


class ExplanationState(str, Enum):
    """Amendment C `explanation_status` vocabulary (producer: sr-retrieval).

    NOT_REQUESTED is display-only: the caller switched explanations off.
    """

    EXPLAINED = "EXPLAINED"
    EXPLANATION_UNAVAILABLE = "EXPLANATION_UNAVAILABLE"
    SAFETY_BLOCKED = "SAFETY_BLOCKED"
    NOT_REQUESTED = "NOT_REQUESTED"


# Legacy validator statuses (result_validation.validator) for payloads that
# predate amendment C, e.g. scripts/generate_extraction_draft.py.
_LEGACY_RANGE_STATUS = {
    "WITHIN_INTERVAL": ResultStatus.NORMAL,
    "BELOW_RANGE": ResultStatus.LOW,
    "ABOVE_RANGE": ResultStatus.HIGH,
}

# Legacy explanation record statuses (pre amendment C rag_report_integration).
_LEGACY_EXPLANATION_STATUS = {
    "DRAFT_PENDING_KNOWLEDGE_REVIEW": ExplanationState.EXPLAINED,
    "REVIEW_REQUIRED": ExplanationState.EXPLANATION_UNAVAILABLE,
}

PATIENT_FIELDS: tuple[tuple[str, str], ...] = (
    ("patient_name", "Patient name"),
    ("patient_id", "Patient ID"),
    ("age", "Age"),
    ("sex", "Sex"),
    ("referred_by", "Referred by"),
    ("laboratory_name", "Laboratory"),
    ("report_date", "Report date"),
    ("registered_datetime", "Registered"),
    ("collected_datetime", "Collected"),
    ("reported_datetime", "Reported"),
)

OTHER_PANEL = "Other Tests"
DEFAULT_PANEL = "Laboratory Results"


def present(value: Any) -> bool:
    """True when a value carries content ("0" counts, "" and None do not)."""
    if value is None:
        return False
    if isinstance(value, str):
        return bool(value.strip())
    if isinstance(value, (list, dict, tuple, set)):
        return bool(value)
    return True


def _first(*values: Any) -> Any:
    for value in values:
        if present(value):
            return value.strip() if isinstance(value, str) else value
    return None


def field_value(value: Any) -> Any:
    """Unwrap extractor field records ({"value": ..., "status": ...})."""
    if isinstance(value, dict):
        return _first(value.get("value"))
    return _first(value)


def walk_results(node: Any, found: list[dict[str, Any]] | None = None) -> list[dict[str, Any]]:
    """Collect result objects from every hierarchy branch, in presentation order."""
    if found is None:
        found = []
    if isinstance(node, dict):
        results = node.get("results")
        if isinstance(results, list):
            found.extend(item for item in results if isinstance(item, dict))
        for key, value in node.items():
            if key != "results":
                walk_results(value, found)
    elif isinstance(node, list):
        for item in node:
            walk_results(item, found)
    return found


def unique_results(hierarchy: dict[str, Any]) -> list[dict[str, Any]]:
    """One result per integration identity (profiles can repeat a result)."""
    unique: dict[str, dict[str, Any]] = {}
    for index, result in enumerate(walk_results(hierarchy)):
        identity = str(result.get("integration_identity") or f"fallback:{index}")
        unique.setdefault(identity, result)
    return list(unique.values())


def _identity(result: dict[str, Any], index: int) -> str:
    return str(result.get("integration_identity") or f"fallback:{index}")


def _result_status(result: dict[str, Any], observation: dict[str, Any]) -> ResultStatus:
    semantic = result.get("semantic_values") or {}
    raw = _first(observation.get("range_comparison"), semantic.get("range_comparison"))
    if raw is None:
        checks = (result.get("validation") or {}).get("checks") or {}
        legacy = (checks.get("range_comparison") or {}).get("status")
        status = _LEGACY_RANGE_STATUS.get(str(legacy or "").upper(), ResultStatus.UNCLASSIFIED)
    else:
        try:
            status = ResultStatus(str(raw).strip().upper())
        except ValueError:
            status = ResultStatus.UNCLASSIFIED

    # BR-SR-04 consumer guard: only numeric values are ever classified.
    value_type = _first(observation.get("value_type"), semantic.get("value_type"))
    if status is not ResultStatus.UNCLASSIFIED and value_type and str(value_type).upper() != "NUMERIC":
        return ResultStatus.UNCLASSIFIED
    return status


def _source_view(source: dict[str, Any], index: int) -> dict[str, Any]:
    url = _first(source.get("url"), source.get("source_url"))
    if url and not str(url).lower().startswith(("http://", "https://")):
        url = None
    return {
        "reference": _first(source.get("reference")) or f"[{index}]",
        "title": _first(source.get("title")) or "Untitled source",
        "url": url,
        "publisher": _first(source.get("publisher")),
        "chunk_id": _first(source.get("chunk_id")),
    }


# FR-EXP-01 structured sections, in reading order.
SECTION_KEYS = (
    "what_it_is", "your_result", "why_it_matters", "why_reassuring",
    "how_it_may_affect_you", "may_indicate", "if_abnormal", "talk_to_doctor",
)
_LIST_SECTION_KEYS = frozenset({"may_indicate", "if_abnormal"})
# Labels the classic renderer already recognises, used only when a record has
# sections but no legacy `explanation` text.
_LEGACY_SECTION_LABELS = {
    "what_it_is": "What it measures",
    "your_result": "Understanding your result",
    "why_it_matters": "Why it matters",
    "why_reassuring": "Why this is reassuring",
    "how_it_may_affect_you": "How it may affect your body",
    "may_indicate": "Possible reasons for this result",
    "if_abnormal": "If this result were outside range",
    "talk_to_doctor": "What to discuss next",
}



def _sections_view(raw: Any) -> dict[str, Any] | None:
    """Normalize structured explanation sections, preserving all supported fields."""
    if not isinstance(raw, dict):
        return None

    sections: dict[str, Any] = {}

    for key in SECTION_KEYS:
        value = raw.get(key)

        if key in _LIST_SECTION_KEYS:
            items = value if isinstance(value, list) else [value]
            sections[key] = [
                str(item).strip()
                for item in items
                if isinstance(item, str) and item.strip()
            ]
        else:
            sections[key] = (
                value.strip()
                if isinstance(value, str) and value.strip()
                else None
            )

    return sections if any(sections.values()) else None



def _joined_sections(sections: dict[str, Any]) -> str:
    lines = []
    for key in SECTION_KEYS:
        value = sections.get(key)
        if value:
            if key in _LIST_SECTION_KEYS:
                lines.append(f"{_LEGACY_SECTION_LABELS[key]}:")
                lines.extend(f"- {item}" for item in value)
            else:
                lines.append(f"{_LEGACY_SECTION_LABELS[key]}: {value}")
    return "\n".join(lines)


def _unexplained(state: ExplanationState) -> dict[str, Any]:
    return {"state": state.value, "text": None, "one_liner": None, "sections": None, "sources": []}



def explanation_view(record: dict[str, Any] | None, requested: bool) -> dict[str, Any]:
    """Normalize one explanation record without losing supported sections."""
    if not isinstance(record, dict):
        return _unexplained(
            ExplanationState.EXPLANATION_UNAVAILABLE
            if requested
            else ExplanationState.NOT_REQUESTED
        )

    raw_state = _first(record.get("explanation_status"))

    if raw_state is not None:
        try:
            state = ExplanationState(str(raw_state).upper())
        except ValueError:
            state = ExplanationState.EXPLANATION_UNAVAILABLE
    else:
        state = _LEGACY_EXPLANATION_STATUS.get(
            str(record.get("status") or "").upper(),
            ExplanationState.EXPLANATION_UNAVAILABLE,
        )

    sources = [
        _source_view(source, index)
        for index, source in enumerate(record.get("sources") or [], 1)
        if isinstance(source, dict)
    ]

    # Support both formats:
    # 1. Nested: {"sections": {"what_it_is": "..."}}
    # 2. Flat:   {"what_it_is": "...", "how_it_may_affect_you": "..."}
    raw_sections = record.get("sections")

    if not isinstance(raw_sections, dict):
        raw_sections = record

    sections = _sections_view(raw_sections)

    text = (
        _first(record.get("explanation"))
        or (_joined_sections(sections) if sections else None)
    )

    # Only show explanations with retrieved, cited knowledge.
    if state is ExplanationState.EXPLAINED and (not sources or not text):
        state = ExplanationState.EXPLANATION_UNAVAILABLE

    if state is not ExplanationState.EXPLAINED:
        return _unexplained(state)

    one_liner = record.get("one_liner")

    return {
        "state": state.value,
        "text": text,
        "one_liner": (
            one_liner.strip()
            if isinstance(one_liner, str) and one_liner.strip()
            else None
        ),
        "sections": sections,
        "sources": sources,
    }



def panel_intro_view(record: Any) -> dict[str, Any] | None:
    """FR-EXP-02 intro for one panel; shown only with its retrieved sources (BR-SR-07)."""
    if not isinstance(record, dict):
        return None
    text = _first(record.get("text"))
    sources = [
        _source_view(source, index)
        for index, source in enumerate(record.get("sources") or [], 1)
        if isinstance(source, dict)
    ]
    if not text or not sources:
        return None
    return {"text": str(text), "sources": sources}


def _attach_panel_intros(panels: list[dict[str, Any]], intros: Any) -> None:
    by_name = {str(name).strip().casefold(): value for name, value in intros.items()} if isinstance(intros, dict) else {}
    for panel in panels:
        panel["intro"] = panel_intro_view(by_name.get(str(panel["name"]).strip().casefold()))


def _row(result: dict[str, Any], index: int, explanation: dict[str, Any]) -> dict[str, Any]:
    observation = result.get("observation") or {}
    semantic = result.get("semantic_values") or {}
    source = result.get("source_values") or {}
    mapping_status = _first(
        observation.get("mapping_status"),
        result.get("mapping_status"),
        source.get("mapping_status"),
    )
    if result.get("unmatched_reason"):
        mapping_status = "UNMATCHED"
    return {
        "identity": _identity(result, index),
        "test_name": _first(
            observation.get("original_test_name"),
            source.get("original_test_name"),
            semantic.get("test_name"),
            observation.get("test_name"),
        ),
        "normalized_test_name": _first(observation.get("normalized_test_name")),
        "method": _first(observation.get("method")),
        "value": _first(observation.get("result"), semantic.get("result_value")),
        "unit": _first(observation.get("unit"), semantic.get("unit")),
        "reference_range": _first(observation.get("reference_range"), semantic.get("reference_range")),
        "value_type": _first(observation.get("value_type")),
        "specimen": _first(observation.get("specimen")),
        "panel": _first(observation.get("panel"), semantic.get("panel")),
        "section_path": observation.get("section_path") or [],
        "mapping_status": mapping_status,
        "source_page": _first(observation.get("source_page"), source.get("source_page")),
        "status": _result_status(result, observation).value,
        "explanation": explanation,
    }


def _legacy_unmatched(hierarchy: dict[str, Any], known: set[str]) -> list[dict[str, Any]]:
    """Unmatched results kept by the SQL-source integrator (excluded workflow)."""
    found = []
    integration = hierarchy.get("result_integration") or {}
    for index, item in enumerate(integration.get("unmatched_results") or []):
        result = item.get("result") if isinstance(item, dict) else None
        if not isinstance(result, dict):
            continue
        identity = str(result.get("integration_identity") or f"unmatched:{index}")
        if identity in known:
            continue
        known.add(identity)
        found.append({**result, "integration_identity": identity, "unmatched_reason": item.get("reason") or "UNMATCHED"})
    return found


def _profile_groups(hierarchy: dict[str, Any], rows: list[dict[str, Any]]) -> list[dict[str, Any]]:
    by_identity = {row["identity"]: row for row in rows}
    groups, assigned = [], set()
    for profile in hierarchy.get("profiles") or []:
        if not isinstance(profile, dict):
            continue
        identities = [_identity(result, index) for index, result in enumerate(walk_results(profile))]
        profile_rows = [by_identity[key] for key in dict.fromkeys(identities) if key in by_identity and key not in assigned]
        if profile_rows:
            groups.append({"name": _first(profile.get("name")) or "Profile", "rows": profile_rows})
            assigned.update(row["identity"] for row in profile_rows)
    rest = [row for row in rows if row["identity"] not in assigned]
    if rest:
        groups.append({"name": OTHER_PANEL if groups else DEFAULT_PANEL, "rows": rest})
    return groups


def group_rows(hierarchy: dict[str, Any], rows: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Panels in source order: amendment C `panel` first, legacy profiles second."""
    if any(row["panel"] for row in rows):
        panels: dict[str, list[dict[str, Any]]] = {}
        for row in rows:
            panels.setdefault(row["panel"] or OTHER_PANEL, []).append(row)
        return [{"name": name, "rows": panel_rows} for name, panel_rows in panels.items()]
    if hierarchy.get("profiles"):
        return _profile_groups(hierarchy, rows)
    return [{"name": DEFAULT_PANEL, "rows": rows}] if rows else []


def patient_view(patient_metadata: dict[str, Any] | None) -> list[dict[str, Any]]:
    """Patient/report fields exactly as extracted from the source (FR-EXT-06)."""
    patient = patient_metadata if isinstance(patient_metadata, dict) else {}
    fields = []
    for key, label in PATIENT_FIELDS:
        value = field_value(patient.get(key))
        if key == "age" and value is not None:
            unit = field_value(patient.get("age_unit"))
            if unit and str(unit).lower() not in str(value).lower():
                value = f"{value} {unit}"
        fields.append({"key": key, "label": label, "value": value})
    pid_no = field_value(patient.get("pid_no"))
    if pid_no is not None:
        fields.append({"key": "pid_no", "label": "PID No.", "value": pid_no})
    return fields


def _warnings(payload: dict[str, Any]) -> list[dict[str, str]]:
    warnings = []
    for item in payload.get("processing_warnings") or []:
        if isinstance(item, dict):
            message = _first(item.get("message"))
            if message:
                warnings.append({"stage": str(item.get("stage") or "processing"), "message": str(message)})
        elif present(item):
            warnings.append({"stage": "processing", "message": str(item).strip()})
    return warnings


def _overview(panels: list[dict[str, Any]], rows: list[dict[str, Any]]) -> dict[str, Any]:
    def count_status(status: ResultStatus) -> int:
        return sum(row["status"] == status.value for row in rows)

    def count_state(state: ExplanationState) -> int:
        return sum(row["explanation"]["state"] == state.value for row in rows)

    high, low = count_status(ResultStatus.HIGH), count_status(ResultStatus.LOW)
    return {
        "total_observations": len(rows),
        "panels": [{"name": panel["name"], "observation_count": len(panel["rows"])} for panel in panels],
        "normal": count_status(ResultStatus.NORMAL),
        "abnormal": high + low,
        "high": high,
        "low": low,
        "unclassified": count_status(ResultStatus.UNCLASSIFIED),
        "explained": count_state(ExplanationState.EXPLAINED),
        "explanation_unavailable": count_state(ExplanationState.EXPLANATION_UNAVAILABLE),
        "safety_blocked": count_state(ExplanationState.SAFETY_BLOCKED),
        "explanations_not_requested": count_state(ExplanationState.NOT_REQUESTED),
        "unmatched_tests": sum(str(row["mapping_status"] or "").upper() == "UNMATCHED" for row in rows),
    }


def build_report_view(payload: dict[str, Any]) -> dict[str, Any]:
    """Build the presentation model for one report payload."""
    if not isinstance(payload, dict):
        raise ValueError("report_payload must be a JSON object.")
    hierarchy = payload.get("hierarchy") or {}

    results = unique_results(hierarchy)
    known = {_identity(result, index) for index, result in enumerate(results)}
    results.extend(_legacy_unmatched(hierarchy, known))

    records = {
        str(item.get("integration_identity")): item
        for item in payload.get("test_explanations") or []
        if isinstance(item, dict) and item.get("integration_identity") is not None
    }
    requested = bool(payload.get("explanations_requested", "test_explanations" in payload))

    rows = []
    for index, result in enumerate(results):
        identity = _identity(result, index)
        rows.append(_row(result, index, explanation_view(records.get(identity), requested)))

    panels = group_rows(hierarchy, rows)
    _attach_panel_intros(panels, payload.get("panel_intros"))
    return {
        "banner": DRAFT_BANNER,
        "report_status": REPORT_STATUS,
        "patient": patient_view(payload.get("patient_metadata")),
        "panels": panels,
        "overview": _overview(panels, rows),
        "warnings": _warnings(payload),
    }

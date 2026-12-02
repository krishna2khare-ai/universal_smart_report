
from __future__ import annotations

from typing import Any

CONTRACT_KEYS = (
    "normalized_test_name",
    "method",
    "value_type",
    "specimen",
    "measurement_type",
    "section_path",
    "panel",
    "aliases",
    "mapping_reason",
    "range_comparison",
)


def build_report_payload_from_observations(
    extraction_payload: dict[str, Any],
    patient_metadata: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """
    Convert structured extraction JSON into the existing report hierarchy.

    Preserves original extracted values and provenance.
    Does not infer LOINC mappings, demographics, or clinical interpretations.
    """

    if not isinstance(extraction_payload, dict):
        raise TypeError("extraction_payload must be a dictionary.")

    observations = extraction_payload.get("observations")

    if not isinstance(observations, list) or not observations:
        raise ValueError("No structured observations were supplied.")

    document_id = extraction_payload.get("document_id")
    original_filename = extraction_payload.get("original_filename")

    # Load the existing project matcher once. Candidate generation is optional
    # at runtime, but missing configuration is recorded explicitly.
    mapping_config = None
    mapping_catalogue = None
    mapping_setup_error = None
    try:
        from app.services.observation_extraction.matcher import (
            find_mapping,
            load_mapping_config,
            load_candidate_catalogue,
        )
        mapping_config = load_mapping_config()
        mapping_catalogue = load_candidate_catalogue()
    except Exception as exc:
        find_mapping = None
        mapping_setup_error = f"{type(exc).__name__}: {exc}"

    def build_loinc_mapping(observation: dict[str, Any], test_name: str) -> dict[str, Any]:
        # Observations from the coordinate parser already carry the amendment C
        # normalization (specimen/unit-checked LOINC candidate); keep it as is.
        if "normalized_test_name" in observation and "mapping_reason" in observation:
            return {
                "original_test_name": observation.get("original_test_name"),
                "canonical_name": observation.get("normalized_test_name"),
                "mapping_status": observation.get("mapping_status"),
                "loinc_code": observation.get("loinc_code"),
                "candidate_loinc_codes": observation.get("candidate_loinc_codes") or [],
                "review_status": "PENDING_REVIEW",
                "reasons": [observation.get("mapping_reason")],
                "context_checks": {"specimen": observation.get("specimen")},
            }

        # Legacy payloads: only pass context explicitly present in the extraction payload.
        # In particular, do not infer specimen/method from a report section.
        context = {}
        for key in ("system", "specimen", "property", "scale_type", "method_type"):
            value = observation.get(key)
            if value not in (None, ""):
                context[key] = value

        # Unit compatibility is deliberately withheld from the exact-string
        # matcher until UCUM dimensional/scale compatibility is implemented.
        # The source unit remains preserved separately on the observation.
        if find_mapping is None:
            return {
                "mapping_status": "NOT_CONFIGURED",
                "loinc_code": None,
                "candidate_loinc_codes": observation.get("candidate_loinc_codes") or [],
                "reasons": [mapping_setup_error or "LOINC matcher unavailable."],
                "context_checks": {"supplied_context": context},
            }

        try:
            return find_mapping(
                test_name,
                context=context,
                config=mapping_config,
                catalogue=mapping_catalogue,
            )
        except Exception as exc:
            return {
                "mapping_status": "MAPPING_ERROR",
                "loinc_code": None,
                "candidate_loinc_codes": observation.get("candidate_loinc_codes") or [],
                "reasons": [f"{type(exc).__name__}: {exc}"],
                "context_checks": {"supplied_context": context},
            }

    results = []

    for index, observation in enumerate(observations):
        if not isinstance(observation, dict):
            raise ValueError(
                f"Observation at index {index} must be a dictionary."
            )

        test_name = (
            observation.get("original_test_name")
            or observation.get("test_name")
        )

        if not test_name:
            raise ValueError(
                f"Observation at index {index} has no test name."
            )

        loinc_mapping = build_loinc_mapping(observation, str(test_name))
        candidate_codes = loinc_mapping.get("candidate_loinc_codes") or (
            observation.get("candidate_loinc_codes") or []
        )
        candidate_details = []
        if mapping_catalogue:
            for code in candidate_codes:
                candidate = mapping_catalogue.get(code)
                if candidate:
                    candidate_details.append({
                        "loinc_code": code,
                        "component": candidate.get("component"),
                        "property": candidate.get("property"),
                        "system": candidate.get("system"),
                        "scale_type": candidate.get("scale_type"),
                        "method_type": candidate.get("method_type"),
                        "example_ucum_units": candidate.get("example_ucum_units"),
                        "long_common_name": candidate.get("long_common_name"),
                    })

        source_page = observation.get("source_page")
        source_lines = observation.get("source_line_numbers") or []

        # Stable identity within this extracted document.
        identity = (
            f"document:{document_id or 'unknown'}:"
            f"page:{source_page}:"
            f"lines:{','.join(map(str, source_lines))}:"
            f"index:{index}"
        )

        semantic_values = {
            "test_name": test_name,
            # Amendment C normalization (None for legacy payloads).
            **{key: observation.get(key) for key in CONTRACT_KEYS},
            "test_code": None,
            "result_value": observation.get("result"),
            "unit": observation.get("unit"),
            "reference_range": observation.get("reference_range"),
            # Only an explicitly extracted source date is propagated.
            "result_date": observation.get("result_date"),
        }
        # Preserve any source-supplied demographic variants or numeric limits
        # so the validator can assess ambiguity without inventing a selection.
        for key in (
            "reference_range_variants",
            "lower_reference_limit",
            "upper_reference_limit",
            "lower_reference_limit_variants",
            "upper_reference_limit_variants",
        ):
            if key in observation:
                semantic_values[key] = observation[key]

        # Keep extraction metadata and source traceability intact.
        source_values = {
            "document_id": document_id,
            "original_filename": original_filename,
            "source_page": source_page,
            "source_result_date": observation.get("result_date"),
            "extraction_method": observation.get("extraction_method"),
            "extraction_confidence": observation.get("confidence"),
            "source_bounding_boxes": (
                observation.get("source_bounding_boxes") or {}
            ),
            "source_line_numbers": source_lines,
            "original_test_name": observation.get("original_test_name"),
            "extraction_candidate_loinc_codes": observation.get("candidate_loinc_codes") or [],
            "loinc_code": loinc_mapping.get("loinc_code"),
            "mapping_status": loinc_mapping.get("mapping_status"),
            "loinc_mapping": loinc_mapping,
            "candidate_loinc_codes": candidate_codes,
            "candidate_loinc_details": candidate_details,
            "extraction_review_status": observation.get("review_status"),
        }

        results.append({
            "integration_identity": identity,
            "semantic_values": semantic_values,
            "source_values": source_values,
            "review_status": "PENDING_REVIEW",
            "mapping_status": loinc_mapping.get("mapping_status"),
            "loinc_mapping": loinc_mapping,
            "candidate_loinc_codes": candidate_codes,
            "candidate_loinc_details": candidate_details,
            "source_document_id": document_id,
        })

    hierarchy = {
        "canonical_tests": [],
        "canonical_subtests": [],
        "standalone_tests": [
            {
                "name": "Extracted Laboratory Observations",
                "code": None,
                "results": results,
            }
        ],
        "profiles": [],
        "result_integration": {
            "status": "EXTRACTION_ADAPTED",
            "results_received": len(results),
            "results_attached": 0,
            "results_unmatched": len(results),
            "unmatched_results": [],
            "loinc_mapping_summary": {
                "observations_with_candidates": sum(
                    bool((item.get("source_values") or {}).get("candidate_loinc_codes"))
                    for item in results
                ),
                "pending_review": sum(
                    (item.get("mapping_status") or "") in {
                        "MATCHED", "AMBIGUOUS", "MATCHED_CANDIDATE", "NOT_CONFIGURED", "MAPPING_ERROR"
                    }
                    for item in results
                ),
                "unmatched": sum(
                    (item.get("mapping_status") or "") == "UNMATCHED"
                    for item in results
                ),
                "confirmed": 0,
            },
            "note": (
                "Extracted observations have not been associated "
                "with a verified catalogue hierarchy."
            ),
        },
    }

    return {
        "report_schema_version": "1.0",
        "report_status": "DRAFT_PENDING_REVIEW",
        "patient_metadata": patient_metadata or {},
        "source_document": {
            "document_id": document_id,
            "original_filename": original_filename,
            "schema_version": extraction_payload.get("schema_version"),
        },
        "hierarchy": hierarchy,
        "processing_warnings": list(extraction_payload.get("processing_warnings") or []),
        "result_validation": {},
        "clinical_interpretation": None,
        "release_approved": False,
        "notice": (
            "Draft report. Extracted values, units, reference ranges "
            "and source provenance require verification by an "
            "authorised clinician."
        ),
    }

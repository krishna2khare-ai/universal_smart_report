"""
Universal result-to-catalogue hierarchy integration.

This module consumes:
1) the source-neutral hierarchy report returned by analyze_catalogue_hierarchy()
2) the patient retrieval payload returned by retrieve_patient_data()

Matching is explicit-code-only. It does not infer relationships from names,
code lengths, prefixes, source table names, or clinical values.
"""

from __future__ import annotations

from copy import deepcopy
from typing import Any, Iterable


DEFAULT_MIN_CONFIDENCE = 0.65


def _clean(value: Any) -> str | None:
    if value is None:
        return None
    value = str(value).strip()
    return value or None


def _semantic(result: dict) -> dict:
    value = result.get("semantic_values")
    return value if isinstance(value, dict) else {}


def _get_code(result: dict, direct_key: str, semantic_key: str) -> str | None:
    return _clean(result.get(direct_key) or _semantic(result).get(semantic_key))


def _result_confidence(result: dict) -> float:
    """
    Return explicit mapping confidence if supplied by a future adapter.
    Existing retriever payloads do not currently attach a code confidence,
    so they remain eligible for exact-code matching but stay pending review.
    """
    raw = result.get("mapping_confidence")
    if raw is None:
        raw = _semantic(result).get("test_code_confidence")
    try:
        return max(0.0, min(float(raw), 1.0))
    except (TypeError, ValueError):
        return 0.0


def _result_identity(result: dict, index: int) -> str:
    source = result.get("source_values")
    if isinstance(source, dict):
        # Stable enough within a single retrieved payload; avoids exposing values.
        for key in ("result_id", "NF_RESULTID", "NF_ID", "ID"):
            value = source.get(key)
            if value is not None and str(value).strip():
                return f"source:{key}:{value}"
    return f"row:{index}"


def _append_review(review: list[dict], result_index: int, code: str | None,
                   reason: str, confidence: float | None = None) -> None:
    item = {
        "result_index": result_index,
        "code": code,
        "reason": reason,
    }
    if confidence is not None:
        item["mapping_confidence"] = confidence
    review.append(item)


def _identifier_token(value: Any) -> str | None:
    """Normalise an identifier conservatively for exact equality only."""
    value = _clean(value)
    if value is None:
        return None
    if value.endswith(".0") and value[:-2].isdigit():
        value = value[:-2]
    return value.casefold()


def _order_identifier_values(record: dict) -> dict[str, str]:
    semantic = _semantic(record)
    variants = semantic.get("order_identifier_variants")
    values: dict[str, str] = {}
    if isinstance(variants, dict):
        for column, raw in variants.items():
            token = _identifier_token(raw)
            if token is not None:
                values[str(column)] = token
    selected = _identifier_token(semantic.get("order_identifier"))
    if selected is not None:
        values.setdefault("semantic_order_identifier", selected)
    return values


def _case_identifier_values(record: dict) -> dict[str, str]:
    """Return exact case/context identifiers retained by semantic profiling."""
    semantic = _semantic(record)
    variants = semantic.get("case_identifier_variants")
    values: dict[str, str] = {}
    if isinstance(variants, dict):
        for column, raw in variants.items():
            token = _identifier_token(raw)
            if token is not None:
                values[str(column)] = token
    selected = _identifier_token(semantic.get("case_identifier"))
    if selected is not None:
        values.setdefault("semantic_case_identifier", selected)
    return values


def _context_identifier_values(record: dict) -> dict[str, str]:
    """Combine exact order and case identifiers without fuzzy matching."""
    values = _order_identifier_values(record)
    for key, value in _case_identifier_values(record).items():
        values.setdefault(key, value)
    return values


def _resolve_profile_from_order_context(
    result: dict,
    retrieval_report: dict,
    profiles_by_code: dict[str, dict],
) -> tuple[dict | None, dict]:
    """Resolve one profile using exact patient + order evidence.

    A profile is returned only when both the result and order-context row
    identify the same patient, at least one exact order identifier matches,
    and exactly one catalogue profile is present in that order context.
    """
    patient = retrieval_report.get("patient") or {}
    patient_semantic = _semantic(patient)
    expected_patient = _identifier_token(patient_semantic.get("patient_identifier"))
    result_patient = _identifier_token(_semantic(result).get("patient_identifier"))

    if not expected_patient or not result_patient or result_patient != expected_patient:
        return None, {"reason": "RESULT_PATIENT_IDENTITY_NOT_VERIFIED"}

    order_records = retrieval_report.get("order_records") or []
    if not order_records:
        return None, {"reason": "ORDER_CONTEXT_NOT_AVAILABLE"}

    result_order_values = _context_identifier_values(result)
    if not result_order_values:
        return None, {"reason": "RESULT_ORDER_IDENTIFIER_MISSING"}

    matching_profiles: dict[str, dict] = {}
    matched_evidence: dict[str, list[dict]] = {}

    for order_record in order_records:
        if not isinstance(order_record, dict):
            continue
        order_semantic = _semantic(order_record)
        order_patient = _identifier_token(order_semantic.get("patient_identifier"))
        if not order_patient or order_patient != expected_patient:
            continue

        order_values = _context_identifier_values(order_record)
        common_values = set(result_order_values.values()) & set(order_values.values())
        if not common_values:
            continue

        profile_code = _clean(order_semantic.get("test_code"))
        if not profile_code or profile_code not in profiles_by_code:
            continue

        # An order/profile context row must be a group row, not a measured
        # result row. This prevents unrelated measured tests from defining
        # the profile association.
        order_result_value = order_semantic.get("result_value")
        if order_result_value is not None and str(order_result_value).strip():
            continue

        matching_profiles[profile_code] = profiles_by_code[profile_code]
        matched_evidence.setdefault(profile_code, []).append({
            "matched_context_identifiers": sorted(common_values),
            "order_test_code": profile_code,
            "order_test_name": order_semantic.get("test_name"),
            "order_source_values": deepcopy(order_record.get("source_values") or {}),
        })

    # A source adapter may provide a parent-profile hint derived from a
    # validated source-specific hierarchy rule. Use it only to disambiguate
    # profiles already supported by the exact patient + context match above.
    source_context = result.get("source_hierarchy_context")
    source_parent = None
    if isinstance(source_context, dict):
        source_parent = _clean(source_context.get("parent_profile_code"))

    if source_parent:
        if source_parent not in matching_profiles:
            return None, {
                "reason": "SOURCE_HIERARCHY_PARENT_NOT_CONFIRMED_BY_PATIENT_CONTEXT",
                "source_parent_profile_code": source_parent,
                "candidate_profile_codes": sorted(matching_profiles),
                "source_hierarchy_context": deepcopy(source_context),
            }
        matching_profiles = {source_parent: matching_profiles[source_parent]}
        matched_evidence = {source_parent: matched_evidence[source_parent]}

    if len(matching_profiles) != 1:
        return None, {
            "reason": (
                "AMBIGUOUS_PROFILE_ASSOCIATION"
                if len(matching_profiles) > 1
                else "NO_MATCHING_PATIENT_ORDER_PROFILE"
            ),
            "candidate_profile_codes": sorted(matching_profiles),
            "source_hierarchy_context": deepcopy(source_context) if source_parent else None,
        }

    profile_code, profile = next(iter(matching_profiles.items()))
    evidence = matched_evidence[profile_code]
    return profile, {
        "reason": "PATIENT_AND_ORDER_CONTEXT_MATCHED",
        "profile_code": profile_code,
        "patient_identifier_verified": True,
        "source_hierarchy_context": deepcopy(source_context) if source_parent else None,
        "order_evidence": evidence,
    }


def integrate_patient_results(
    hierarchy_report: dict,
    retrieval_report: dict,
    min_confidence: float = DEFAULT_MIN_CONFIDENCE,
) -> dict:
    """
    Attach retrieved results to canonical tests/subtests and profile views.

    Exact code matching is preferred. Unknown measured results may be attached
    as source-defined tests under a profile only when patient identity and an
    exact order-identifier match uniquely establish that profile association.
    Ambiguous or unsupported associations remain unmatched for review.

    Original result dictionaries are copied without changing source_values,
    semantic_values, units, reference-range variants, or flags.
    """
    if not isinstance(hierarchy_report, dict):
        raise TypeError("hierarchy_report must be a dictionary.")
    if not isinstance(retrieval_report, dict):
        raise TypeError("retrieval_report must be a dictionary.")

    output = deepcopy(hierarchy_report)
    review_required = list(output.get("review_required") or [])

    if not retrieval_report.get("found"):
        output["result_integration"] = {
            "status": "NO_PATIENT_RESULTS",
            "results_received": 0,
            "results_attached": 0,
            "profile_group_records": 0,
            "results_unmatched": 0,
            "results_pending_review": 0,
            "unmatched_results": [],
            "review_required": [],
        }
        return output

    raw_results = retrieval_report.get("results") or []
    if not isinstance(raw_results, list):
        raise TypeError("retrieval_report.results must be a list.")

    canonical_tests = output.get("canonical_tests") or []
    canonical_subtests = output.get("canonical_subtests") or []
    profiles = output.get("profiles") or []
    profiles_by_code = {
        _clean(item.get("code")): item
        for item in profiles
        if isinstance(item, dict) and _clean(item.get("code"))
    }
    standalone_tests = output.setdefault("standalone_tests", [])
    if not isinstance(standalone_tests, list):
        standalone_tests = []
        output["standalone_tests"] = standalone_tests

    tests_by_code = {
        _clean(item.get("code")): item
        for item in canonical_tests
        if isinstance(item, dict) and _clean(item.get("code"))
    }
    subtests_by_code = {
        _clean(item.get("code")): item
        for item in canonical_subtests
        if isinstance(item, dict) and _clean(item.get("code"))
    }

    # Reset result arrays so re-running integration is idempotent.
    for item in canonical_tests:
        if isinstance(item, dict):
            item["results"] = []
    for item in canonical_subtests:
        if isinstance(item, dict):
            item["results"] = []
    for item in profiles:
        if isinstance(item, dict):
            item["group_records"] = []
            item["source_defined_tests"] = []

    # Index profile-nested copies so shared tests receive the same result rows.
    nested_tests_by_code: dict[str, list[dict]] = {}
    for profile in profiles:
        if not isinstance(profile, dict):
            continue
        for test in profile.get("tests") or []:
            if isinstance(test, dict):
                code = _clean(test.get("code"))
                if code:
                    nested_tests_by_code.setdefault(code, []).append(test)
                test["results"] = []
                for subtest in test.get("subtests") or []:
                    if isinstance(subtest, dict):
                        subtest["results"] = []

    attached = 0
    group_records = 0
    source_defined_attached = 0
    unmatched: list[dict] = []
    pending_review = 0
    matched_identities: set[str] = set()

    for index, original in enumerate(raw_results):
        if not isinstance(original, dict):
            _append_review(review_required, index, None, "INVALID_RESULT_RECORD")
            pending_review += 1
            continue

        # Compute identity before using it; it is shared by every presentation
        # copy of this retrieved source row.
        identity = _result_identity(original, index)
        result = deepcopy(original)
        result["integration_identity"] = identity
        test_code = _get_code(result, "test_code", "test_code")
        subtest_code = _get_code(result, "subtest_code", "subtest_code")
        target_code = subtest_code or test_code
        confidence = _result_confidence(result)

        if not target_code:
            unmatched_item = {
                "result_index": index,
                "reason": "RESULT_TEST_CODE_MISSING",
                "result": result,
            }
            unmatched.append(unmatched_item)
            _append_review(review_required, index, None, "RESULT_TEST_CODE_MISSING")
            pending_review += 1
            continue

        if target_code in subtests_by_code:
            target = subtests_by_code[target_code]
            target["results"].append(result)
            # Also attach to profile-nested subtest representations.
            for profile in profiles:
                for nested_test in (profile.get("tests") or []) if isinstance(profile, dict) else []:
                    for nested_subtest in (nested_test.get("subtests") or []) if isinstance(nested_test, dict) else []:
                        if _clean(nested_subtest.get("code")) == target_code:
                            nested_subtest.setdefault("results", []).append(deepcopy(result))
            attached += 1
            matched_identities.add(identity)
        elif target_code in tests_by_code:
            target = tests_by_code[target_code]
            target["results"].append(result)
            for nested_test in nested_tests_by_code.get(target_code, []):
                nested_test["results"].append(deepcopy(result))
            attached += 1
            matched_identities.add(identity)
        elif target_code in profiles_by_code:
            semantic = result.get("semantic_values")
            semantic = semantic if isinstance(semantic, dict) else {}
            measured_value = semantic.get("result_value")
            unit_value = semantic.get("unit")
            has_measurement = (
                measured_value is not None and str(measured_value).strip() != ""
            ) or (
                unit_value is not None and str(unit_value).strip() != ""
            )
            profile = profiles_by_code[target_code]
            if not has_measurement:
                profile.setdefault("group_records", []).append(result)
                group_records += 1
                matched_identities.add(identity)
                continue

            # A catalogue row labelled as a profile may actually be a
            # standalone test in this source. Reclassify only when it has no
            # child tests and the retrieved result name exactly matches the
            # catalogue name. This is evidence-based and does not infer from
            # code length or prefixes.
            has_children = bool(
                profile.get("test_codes") or profile.get("tests")
            )
            catalogue_name = _clean(profile.get("name"))
            result_name = _clean(semantic.get("test_name"))
            names_match = bool(
                catalogue_name and result_name
                and catalogue_name.casefold() == result_name.casefold()
            )

            if not has_children and names_match:
                standalone = {
                    "code": profile.get("code"),
                    "name": profile.get("name"),
                    "source": deepcopy(profile.get("source") or {}),
                    "confidence": profile.get("confidence", 0.0),
                    "review_status": "PENDING_REVIEW",
                    "profile_codes": [],
                    "subtest_codes": [],
                    "subtests": [],
                    "results": [result],
                    "classification_evidence": {
                        "reclassified_from": "profile",
                        "reason": "NO_CHILD_TESTS_AND_EXACT_RESULT_NAME_MATCH",
                    },
                }
                # Remove the misclassified profile from the profile view.
                output["profiles"] = [
                    item for item in output.get("profiles", [])
                    if _clean(item.get("code")) != target_code
                ]
                profiles_by_code.pop(target_code, None)
                canonical_tests.append(standalone)
                tests_by_code[target_code] = standalone
                standalone_tests.append(standalone)
                attached += 1
                matched_identities.add(identity)
                _append_review(
                    review_required, index, target_code,
                    "PROFILE_RECLASSIFIED_AS_STANDALONE_TEST_PENDING_REVIEW",
                )
                pending_review += 1
            else:
                unmatched.append({
                    "result_index": index,
                    "code": target_code,
                    "reason": (
                        "PROFILE_CODE_HAS_CHILDREN_WITH_MEASURED_RESULT_REQUIRES_REVIEW"
                        if has_children
                        else "PROFILE_CODE_MEASURED_RESULT_NAME_MISMATCH_REQUIRES_REVIEW"
                    ),
                    "result": result,
                })
                _append_review(
                    review_required, index, target_code,
                    "PROFILE_CODE_MEASURED_RESULT_REQUIRES_REVIEW",
                )
                pending_review += 1
            continue
        else:
            profile, association = _resolve_profile_from_order_context(
                result, retrieval_report, profiles_by_code
            )
            if profile is not None:
                semantic = _semantic(result)
                result["catalogue_mapping_status"] = "NOT_MAPPED_SOURCE_DEFINED"
                result["profile_context_name"] = _clean(profile.get("name"))
                result["profile_association"] = deepcopy(association)
                result["review_status"] = "PENDING_REVIEW"
                source_defined = {
                    "code": target_code,
                    "name": _clean(semantic.get("test_name")) or f"Source test {target_code}",
                    "source": {
                        "kind": "patient_result_record",
                        "source_values": deepcopy(result.get("source_values") or {}),
                    },
                    "confidence": 1.0,
                    "review_status": "PENDING_REVIEW",
                    "catalogue_mapping_status": "NOT_MAPPED_SOURCE_DEFINED",
                    "profile_codes": [_clean(profile.get("code"))],
                    "subtest_codes": [],
                    "subtests": [],
                    "results": [result],
                    "profile_association": deepcopy(association),
                }
                profile.setdefault("source_defined_tests", []).append(source_defined)
                attached += 1
                source_defined_attached += 1
                matched_identities.add(identity)
                _append_review(
                    review_required, index, target_code,
                    "SOURCE_DEFINED_TEST_ATTACHED_BY_PATIENT_ORDER_CONTEXT_REQUIRES_REVIEW",
                )
                pending_review += 1
                continue
            else:
                reason = association.get("reason", "PROFILE_ASSOCIATION_NOT_VERIFIED")
                unmatched.append({
                    "result_index": index,
                    "code": target_code,
                    "reason": reason,
                    "association_diagnostics": association,
                    "result": result,
                })
                _append_review(
                    review_required, index, target_code, reason,
                    confidence if confidence else None,
                )
                pending_review += 1
                continue

        # Exact code matching is deterministic. Preserve any upstream review
        # state, but do not manufacture a low-confidence warning when the
        # existing retriever has not supplied a separate mapping score.
        source_review_status = str(original.get("review_status") or "").upper()
        if source_review_status in {"PENDING_REVIEW", "REVIEW_REQUIRED"}:
            pending_review += 1
        elif confidence and confidence < min_confidence:
            result["review_status"] = "PENDING_REVIEW"
            _append_review(
                review_required, index, target_code,
                "LOW_CONFIDENCE_RESULT_CODE_MAPPING",
                confidence,
            )
            pending_review += 1

    summary = {
        "results_received": len(raw_results),
        "results_attached": attached,
        "profile_group_records": group_records,
        "source_defined_results_attached": source_defined_attached,
        "results_unmatched": len(unmatched),
        "results_pending_review": pending_review,
        "unique_result_identities_attached": len(matched_identities),
    }

    output["summary"] = {
        **(output.get("summary") or {}),
        **summary,
        "review_items": len(review_required),
    }
    output["review_required"] = review_required
    output["result_integration"] = {
        "status": (
            "COMPLETED_WITH_REVIEW"
            if review_required or unmatched or pending_review
            else "COMPLETED"
        ),
        **summary,
        "unmatched_results": unmatched,
        "review_required": [
            item for item in review_required
            if item.get("result_index") is not None
        ],
        "notice": (
            "Catalogue results were attached by exact code. Uncatalogued "
            "results were placed under a profile only when patient identity "
            "and exact order context uniquely established the association. "
            "Source values and provenance were preserved. This is a draft "
            "data assembly step, not clinical validation or report approval."
        ),
    }
    return output


def build_report_payload(
    hierarchy_report: dict,
    retrieval_report: dict,
    patient_metadata: dict | None = None,
) -> dict:
    """
    Create a report-ready envelope without copying patient identifiers or
    demographic fields by default. Pass only explicitly approved metadata.
    """
    integrated = integrate_patient_results(hierarchy_report, retrieval_report)
    return {
        "report_schema_version": "1.0",
        "report_status": "DRAFT_PENDING_REVIEW",
        "patient_metadata": deepcopy(patient_metadata or {}),
        "hierarchy": integrated,
        "source_mapping": deepcopy(retrieval_report.get("source_mapping") or {}),
        "clinical_interpretation": None,
        "release_approved": False,
        "notice": (
            "Draft report data. Verify patient identity, result-to-catalogue "
            "mapping, units, reference ranges, and clinical content before "
            "any report is released."
        ),
    }

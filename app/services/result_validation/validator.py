"""
Universal result and reference-range quality validation.

This module does not diagnose, change source values, select a demographic
range without explicit evidence, or approve a report for release.
It adds validation metadata while preserving each original result record.
"""
from __future__ import annotations

import re
from typing import Any, Iterable


_EMPTY = (None, "")
_MISSING_UNIT_MARKERS = {"-", "—", "n/a", "na", "none", "null"}
_NUMERIC_RE = re.compile(
    r"^\s*(?P<operator><=|>=|<|>|≤|≥)?\s*"
    r"(?P<number>[+-]?(?:\d+(?:\.\d*)?|\.\d+))\s*$"
)
_RANGE_RE = re.compile(
    r"^\s*(?P<low>[+-]?(?:\d+(?:\.\d*)?|\.\d+))"
    r"\s*(?:-|–|—|to)\s*"
    r"(?P<high>[+-]?(?:\d+(?:\.\d*)?|\.\d+))\s*$",
    re.IGNORECASE,
)


def _clean(value: Any) -> str:
    if value is None:
        return ""
    return str(value).strip()


def _first_present(mapping: dict, *keys: str) -> Any:
    for key in keys:
        value = mapping.get(key)
        if value is not None and not (isinstance(value, str) and not value.strip()):
            return value
    return None


def _parse_numeric_result(value: Any) -> dict:
    if value is None or (isinstance(value, str) and not value.strip()):
        return {"kind": "MISSING", "numeric_value": None, "operator": None}

    if isinstance(value, bool):
        return {"kind": "NON_NUMERIC", "numeric_value": None, "operator": None}

    text = _clean(value).replace(",", "")
    match = _NUMERIC_RE.match(text)
    if match:
        return {
            "kind": "NUMERIC" if not match.group("operator") else "COMPARATOR_NUMERIC",
            "numeric_value": float(match.group("number")),
            "operator": match.group("operator"),
        }

    # Preserve qualitative values, including NIL, NEGATIVE, TRACE and NOT SEEN.
    return {"kind": "QUALITATIVE", "numeric_value": None, "operator": None}


def _parse_simple_range(value: Any) -> dict | None:
    text = _clean(value)
    if not text:
        return None
    # Laboratory reference intervals commonly use comma thousands separators
    # (for example, 4,000-11,000). Match the numeric-result parser convention.
    text = text.replace(",", "")

    match = _RANGE_RE.match(text)
    if match:
        low, high = float(match.group("low")), float(match.group("high"))
        if low > high:
            return {"status": "MALFORMED", "lower": low, "upper": high}
        return {"status": "PARSED", "lower": low, "upper": high}

    # One-sided thresholds are deliberately represented but not interpreted
    # as a full interval.
    threshold = _NUMERIC_RE.match(text)
    if threshold and threshold.group("operator"):
        return {
            "status": "ONE_SIDED",
            "operator": threshold.group("operator"),
            "threshold": float(threshold.group("number")),
        }
    return {"status": "UNPARSED", "raw": text}


def _range_candidates(semantic: dict) -> list[dict]:
    candidates: list[dict] = []
    variants = semantic.get("reference_range_variants")
    if isinstance(variants, dict):
        for source, value in variants.items():
            if _clean(value):
                candidates.append({"source": source, "value": value})

    if not candidates:
        value = semantic.get("reference_range")
        if _clean(value):
            candidates.append({"source": "reference_range", "value": value})

    return candidates


def _limits_candidates(semantic: dict) -> list[dict]:
    lowers = semantic.get("lower_reference_limit_variants")
    uppers = semantic.get("upper_reference_limit_variants")
    lowers = lowers if isinstance(lowers, dict) else {}
    uppers = uppers if isinstance(uppers, dict) else {}

    candidates = []
    for key in sorted(set(lowers) | set(uppers)):
        low, high = lowers.get(key), uppers.get(key)
        if low is not None or high is not None:
            candidates.append({"source": key, "lower": low, "upper": high})

    if not candidates and (
        semantic.get("lower_reference_limit") is not None
        or semantic.get("upper_reference_limit") is not None
    ):
        candidates.append({
            "source": "semantic_limits",
            "lower": semantic.get("lower_reference_limit"),
            "upper": semantic.get("upper_reference_limit"),
        })
    return candidates


def validate_result_record(
    record: dict,
    patient_metadata: dict | None = None,
    known_unit_codes: Iterable[str] | None = None,
) -> dict:
    """Return an augmented copy of one result record; never mutate source data."""
    source = record.get("source_values") if isinstance(record.get("source_values"), dict) else {}
    semantic = record.get("semantic_values") if isinstance(record.get("semantic_values"), dict) else {}
    patient_metadata = patient_metadata if isinstance(patient_metadata, dict) else {}

    # Preserve the distinction between an explicitly absent result (None)
    # and a present-but-empty result (""), which requires review.
    raw_result = semantic.get("result_value") if "result_value" in semantic else None
    parsed_result = _parse_numeric_result(raw_result)
    blank_result_needs_review = (
        isinstance(raw_result, str) and not raw_result.strip()
    )
    raw_unit = _first_present(semantic, "unit")
    unit_text = _clean(raw_unit)
    issues: list[dict] = []
    warnings: list[dict] = []
    checks: dict[str, Any] = {}

    if parsed_result["kind"] == "MISSING" and raw_result is None:
        checks["result_absence"] = {
            "status": "ABSENT",
            "source_value": raw_result,
            "note": "The source explicitly contains no result value.",
        }
    elif blank_result_needs_review:
        checks["result_absence"] = {
            "status": "MISSING",
            "source_value": raw_result,
            "note": "A result field is present but empty. Manual review is required.",
        }
        issues.append({
            "code": "MISSING_RESULT_VALUE",
            "severity": "REVIEW",
            "message": "The result field is present but empty; verify the source before report release.",
        })
    else:
        checks["result_absence"] = {
            "status": "PRESENT",
            "source_value": raw_result,
        }

    # Keep result-format information for every record, including missing values.
    checks["result_format"] = parsed_result

    if not unit_text or unit_text.casefold() in _MISSING_UNIT_MARKERS:
        checks["unit"] = {"status": "MISSING_OR_NOT_APPLICABLE", "source_value": raw_unit}
    elif known_unit_codes is None:
        checks["unit"] = {"status": "NOT_CHECKED", "source_value": raw_unit}
    else:
        from app.services.result_validation.ucum_expression import (
            normalise_source_unit, validate_ucum_expression,
        )

        normalization = normalise_source_unit(unit_text)
        normalized_unit = normalization["normalized_value"]
        known = known_unit_codes if isinstance(known_unit_codes, (set, frozenset)) else {
            str(item) for item in known_unit_codes
        }

        if normalized_unit in known:
            parser_check = {
                "status": "RECOGNISED",
                "validation_method": "EXACT_UCUM_CATALOGUE_MATCH",
                "expression_type": "ATOMIC_CODE",
            }
        else:
            parser_check = validate_ucum_expression(normalized_unit)

        unit_status = parser_check.get("status")
        if unit_status == "INVALID_UCUM_EXPRESSION":
            issues.append({"code": "INVALID_UCUM_EXPRESSION", "severity": "REVIEW"})
        elif unit_status == "PARSER_UNAVAILABLE":
            issues.append({"code": "UCUM_PARSER_UNAVAILABLE", "severity": "REVIEW"})

        checks["unit"] = {
            **parser_check,
            "source_value": raw_unit,
            "normalized_value": normalized_unit,
            "normalization_status": normalization["normalization_status"],
            "normalization_method": normalization["normalization_method"],
            **({"normalization_note": normalization["normalization_note"]}
               if normalization.get("normalization_note") else {}),
            "numeric_value_converted": False,
        }

    range_candidates = _range_candidates(semantic)
    parsed_ranges = []
    for item in range_candidates:
        parsed = _parse_simple_range(item["value"])
        parsed_ranges.append({**item, "parsed": parsed})

    limits_candidates = _limits_candidates(semantic)
    parsed_limits = []
    for item in limits_candidates:
        low, high = item.get("lower"), item.get("upper")
        if low is None and high is None:
            continue
        try:
            low_num = float(low) if low is not None else None
            high_num = float(high) if high is not None else None
        except (TypeError, ValueError):
            parsed_limits.append({**item, "status": "UNPARSED"})
            continue
        if low_num is not None and high_num is not None and low_num > high_num:
            parsed_limits.append({**item, "status": "MALFORMED"})
        elif low_num == 0 and high_num == 0:
            # A zero-zero pair may be a default/group-row placeholder.
            parsed_limits.append({**item, "status": "POSSIBLE_PLACEHOLDER"})
        else:
            parsed_limits.append({
                **item, "status": "PARTIAL" if low_num is None or high_num is None else "PARSED",
                "lower_numeric": low_num, "upper_numeric": high_num,
            })

    checks["reference_ranges"] = {
        "raw_variants": range_candidates,
        "parsed_variants": parsed_ranges,
        "limit_variants": parsed_limits,
    }

    usable_intervals = []
    for item in parsed_ranges:
        parsed = item["parsed"]
        if parsed and parsed.get("status") == "PARSED":
            usable_intervals.append((parsed["lower"], parsed["upper"], item["source"]))
    for item in parsed_limits:
        if item.get("status") == "PARSED":
            usable_intervals.append((item["lower_numeric"], item["upper_numeric"], item["source"]))

    distinct_intervals = {(low, high) for low, high, _ in usable_intervals}
    if len(distinct_intervals) > 1:
        # Different source columns can intentionally represent different
        # demographic groups. Without explicit mapping, do not call these conflicts.
        issues.append({"code": "MULTIPLE_REFERENCE_RANGE_VARIANTS_REQUIRE_SELECTION", "severity": "REVIEW"})
    if any(item["parsed"] and item["parsed"].get("status") == "MALFORMED" for item in parsed_ranges):
        issues.append({"code": "MALFORMED_REFERENCE_RANGE", "severity": "REVIEW"})
    if any(item.get("status") == "MALFORMED" for item in parsed_limits):
        issues.append({"code": "MALFORMED_NUMERIC_LIMITS", "severity": "REVIEW"})
    if any(item.get("status") == "POSSIBLE_PLACEHOLDER" for item in parsed_limits):
        issues.append({"code": "POSSIBLE_ZERO_ZERO_RANGE_PLACEHOLDER", "severity": "REVIEW"})

    # No demographic selection is attempted unless the source provides explicit
    # range-specific variants. We record available demographics for review only.
    checks["demographic_context"] = {
        "age": _first_present(patient_metadata, "age", "patient_age"),
        "sex": _first_present(patient_metadata, "sex", "patient_sex"),
        "range_selection": "NOT_PERFORMED_WITHOUT_EXPLICIT_RANGE_MAPPING",
    }

    # Compare only when the supplied source range is unambiguous. Multiple
    # columns that contain the same interval are equivalent; distinct intervals
    # remain unresolved because they may represent different demographics.
    range_comparison = {"status": "NOT_COMPARABLE"}
    distinct_interval_values = {(low, high) for low, high, _ in usable_intervals}

    if len(distinct_interval_values) > 1:
        range_comparison = {
            "status": "NOT_COMPARABLE_MULTIPLE_RANGE_VARIANTS",
            "available_intervals": [
                {"lower": low, "upper": high, "source": source_name}
                for low, high, source_name in usable_intervals
            ],
            "comparison_note": "Distinct source intervals were not selected automatically.",
        }
    elif len(distinct_interval_values) == 1:
        low, high = next(iter(distinct_interval_values))
        matching_sources = [
            source_name for item_low, item_high, source_name in usable_intervals
            if (item_low, item_high) == (low, high)
        ]
        range_source = matching_sources[0] if len(matching_sources) == 1 else matching_sources
        if parsed_result["kind"] == "NUMERIC":
            value = parsed_result["numeric_value"]
            comparison_status = (
                "BELOW_RANGE" if value < low
                else "ABOVE_RANGE" if value > high
                else "WITHIN_INTERVAL"
            )
            range_comparison = {
                "status": comparison_status,
                "numeric_value": value,
                "lower": low,
                "upper": high,
                "range_source": range_source,
                "comparison_note": "Quality check only; not a clinical interpretation.",
            }
        elif parsed_result["kind"] == "COMPARATOR_NUMERIC":
            operator = parsed_result["operator"]
            boundary = parsed_result["numeric_value"]
            # A comparator is classified only if every value it represents is
            # demonstrably outside the supplied interval.
            below = (operator == "<" and boundary <= low) or (operator == "<=" and boundary < low)
            above = (operator == ">" and boundary >= high) or (operator == ">=" and boundary > high)
            comparator_status = (
                "BELOW_RANGE" if below
                else "ABOVE_RANGE" if above
                else "COMPARATOR_OVERLAPS_OR_MAY_TOUCH_INTERVAL"
            )
            range_comparison = {
                "status": comparator_status,
                "operator": operator,
                "boundary": boundary,
                "lower": low,
                "upper": high,
                "range_source": range_source,
                "comparison_note": (
                    "Comparator classified only when its entire possible value set is outside "
                    "the supplied interval; quality check only, not a clinical interpretation."
                ),
            }
    elif parsed_result["kind"] == "NUMERIC":
        # A single-sided source limit supports only a threshold check, not a
        # full interval or a claim that a result is within the reference range.
        one_sided = [
            item["parsed"] for item in parsed_ranges
            if item.get("parsed") and item["parsed"].get("status") == "ONE_SIDED"
        ]
        if len(one_sided) == 1:
            threshold = one_sided[0]
            value = parsed_result["numeric_value"]
            operator, limit = threshold["operator"], threshold["threshold"]
            if operator in (">", ">="):
                below = value < limit or (operator == ">" and value == limit)
                status = "BELOW_THRESHOLD" if below else "MEETS_THRESHOLD"
            else:
                above = value > limit or (operator == "<" and value == limit)
                status = "ABOVE_THRESHOLD" if above else "MEETS_THRESHOLD"
            range_comparison = {
                "status": status,
                "numeric_value": value,
                "operator": operator,
                "threshold": limit,
                "range_source": next(
                    (item["source"] for item in parsed_ranges
                     if item.get("parsed") == threshold), None
                ),
                "comparison_note": "One-sided threshold check only; no full interval was supplied.",
            }
        elif parsed_limits and not usable_intervals:
            complete_candidates = [item for item in parsed_limits if item.get("status") in {"PARTIAL", "PARSED"}]
            if len(complete_candidates) == 1:
                item = complete_candidates[0]
                value = parsed_result["numeric_value"]
                lower, upper = item.get("lower_numeric"), item.get("upper_numeric")
                if lower is not None and value < lower:
                    status = "BELOW_RANGE"
                elif upper is not None and value > upper:
                    status = "ABOVE_RANGE"
                else:
                    status = "NOT_COMPARABLE_INCOMPLETE_RANGE"
                range_comparison = {
                    "status": status,
                    "numeric_value": value,
                    "lower": lower,
                    "upper": upper,
                    "range_source": item.get("source"),
                    "comparison_note": "Only supplied bound(s) were checked; completeness is unknown.",
                }
    elif parsed_result["kind"] == "COMPARATOR_NUMERIC" and not usable_intervals:
        range_comparison = {
            "status": "COMPARATOR_NOT_COMPARABLE_WITHOUT_UNAMBIGUOUS_INTERVAL"
        }

    if parsed_result["kind"] == "QUALITATIVE":
        range_comparison = {"status": "QUALITATIVE_NOT_NUMERICALLY_COMPARABLE"}

    checks["range_comparison"] = range_comparison

    # Preserve and evaluate source flag representations independently.
    text_flag = None
    boolean_flag = None
    for key, value in source.items():
        key_fold = key.casefold()
        if text_flag is None and ("sptest" in key_fold or "abnormal" in key_fold or "abflag" in key_fold):
            if isinstance(value, str) and value.strip():
                text_flag = value
        if boolean_flag is None and ("abflag" in key_fold or "abnormal" in key_fold):
            if isinstance(value, bool):
                boolean_flag = value

    semantic_flag = _first_present(semantic, "abnormal_flag", "abnormal", "result_flag")
    if text_flag is None and isinstance(semantic_flag, str):
        text_flag = semantic_flag
    if boolean_flag is None and isinstance(semantic_flag, bool):
        boolean_flag = semantic_flag

    checks["source_abnormal_flags"] = {
        "text_value": text_flag,
        "boolean_value": boolean_flag,
        "status": "PRESERVED_NOT_OVERRIDDEN",
    }

    text_normal_tokens = {"no", "normal", "n", "false", "0"}
    text_abnormal_tokens = {"yes", "abnormal", "high", "low", "h", "l", "true", "1"}
    token = str(text_flag).strip().casefold() if text_flag is not None else None

    # A textual flag and a boolean flag are two representations of the same
    # source assertion. Detect disagreement even when no reference interval
    # is available for an independent range comparison.
    text_boolean_conflict = (
        (token in text_normal_tokens and boolean_flag is True)
        or (token in text_abnormal_tokens and boolean_flag is False)
    )
    if text_boolean_conflict:
        conflict_record = {
            "code": "SOURCE_FLAG_REPRESENTATIONS_CONFLICT",
            "message": "The source text flag and boolean flag disagree; both original values are preserved.",
        }
        # A disagreement between two source flag encodings is a data-quality
        # warning, not a validation-blocking issue. Keep this classification
        # consistent whether or not a usable reference interval exists.
        warnings.append({**conflict_record, "severity": "WARNING"})

    if range_comparison.get("status") in {"WITHIN_INTERVAL", "BELOW_RANGE", "ABOVE_RANGE", "OUTSIDE_INTERVAL"}:
        calculated_abnormal = range_comparison.get("status") != "WITHIN_INTERVAL"
        # When the two source flag encodings already conflict, report that
        # single consolidated warning rather than duplicating it with per-flag
        # range mismatch warnings. The range comparison remains independent.
        if not text_boolean_conflict:
            if text_flag is not None:
                if (token in text_normal_tokens and calculated_abnormal) or (token in text_abnormal_tokens and not calculated_abnormal):
                    warnings.append({
                        "code": "SOURCE_TEXT_FLAG_RANGE_MISMATCH",
                        "severity": "WARNING",
                        "message": "The source text flag differs from the independent reference-range comparison.",
                    })
            if boolean_flag is not None and boolean_flag != calculated_abnormal:
                warnings.append({
                    "code": "SOURCE_BOOLEAN_FLAG_RANGE_MISMATCH",
                    "severity": "WARNING",
                    "message": "The source boolean flag differs from the independent reference-range comparison.",
                })

    status = (
        "REVIEW_REQUIRED"
        if blank_result_needs_review or issues
        else "ABSENT_RECORDED"
        if parsed_result["kind"] == "MISSING" and raw_result is None
        else "CHECKS_COMPLETED"
    )
    return {
        **record,
        "validation": {
            "status": status,
            "checks": checks,
            "issues": issues,
            "warnings": warnings,
            "source_values_preserved": True,
            "clinical_interpretation": None,
        },
    }


def _result_validation_key(record: dict) -> tuple[str, str]:
    """Return a stable key shared by canonical and nested copies of one source row."""
    identity = record.get("integration_identity")
    if identity is not None and str(identity).strip():
        return ("integration", str(identity))
    # Backward-compatible fallback for records created before integration_identity
    # was added. New integration runs always supply the stable identity.
    return ("object", str(id(record)))


def _walk_result_nodes(hierarchy: dict):
    """Yield each source result once across canonical and nested hierarchy views."""
    seen_records: set[tuple[str, str]] = set()
    seen_nodes: set[int] = set()

    def walk_node(node):
        if not isinstance(node, dict) or id(node) in seen_nodes:
            return
        seen_nodes.add(id(node))
        results = node.get("results")
        if isinstance(results, list):
            for result in results:
                if isinstance(result, dict):
                    key = _result_validation_key(result)
                    if key not in seen_records:
                        seen_records.add(key)
                        yield result
        for child_key in ("tests", "subtests", "source_defined_tests"):
            children = node.get(child_key)
            if isinstance(children, list):
                for child in children:
                    yield from walk_node(child)

    for key in ("canonical_tests", "canonical_subtests", "standalone_tests", "profiles"):
        nodes = hierarchy.get(key, [])
        if isinstance(nodes, list):
            for node in nodes:
                yield from walk_node(node)


def validate_report_hierarchy(
    hierarchy: dict,
    patient_metadata: dict | None = None,
    known_unit_codes: Iterable[str] | None = None,
) -> dict:
    """Validate attached results and return an augmented hierarchy copy."""
    if not isinstance(hierarchy, dict):
        raise TypeError("hierarchy must be a dictionary")

    validated_by_key = {}
    for result_record in _walk_result_nodes(hierarchy):
        key = _result_validation_key(result_record)
        validated_by_key[key] = validate_result_record(
            result_record, patient_metadata=patient_metadata,
            known_unit_codes=known_unit_codes,
        )

    def rebuild(node):
        if not isinstance(node, dict):
            return node
        output = dict(node)
        if isinstance(node.get("results"), list):
            rebuilt_results = []
            for item in node["results"]:
                if isinstance(item, dict):
                    rebuilt_results.append(
                        validated_by_key.get(_result_validation_key(item), item)
                    )
                else:
                    rebuilt_results.append(item)
            output["results"] = rebuilt_results
        for key in ("tests", "subtests", "source_defined_tests"):
            if isinstance(node.get(key), list):
                output[key] = [rebuild(child) for child in node[key]]
        return output

    result = dict(hierarchy)
    for key in ("canonical_tests", "canonical_subtests", "standalone_tests", "profiles"):
        if isinstance(hierarchy.get(key), list):
            result[key] = [rebuild(node) for node in hierarchy[key]]

    validated_records = list(validated_by_key.values())
    statuses = [item["validation"]["status"] for item in validated_records]
    issue_count = sum(len(item["validation"]["issues"]) for item in validated_records)
    warning_count = sum(len(item["validation"].get("warnings", [])) for item in validated_records)
    absent_count = sum(status == "ABSENT_RECORDED" for status in statuses)
    source_defined_keys = set()
    for profile in result.get("profiles", []) or []:
        for source_test in (profile.get("source_defined_tests") or []) if isinstance(profile, dict) else []:
            for source_result in (source_test.get("results") or []) if isinstance(source_test, dict) else []:
                if isinstance(source_result, dict):
                    source_defined_keys.add(_result_validation_key(source_result))
    source_defined_checked = sum(key in source_defined_keys for key in validated_by_key)
    result["result_validation"] = {
        "status": "COMPLETED_WITH_REVIEW" if issue_count else "COMPLETED",
        "results_checked": len(validated_records),
        "source_defined_results_checked": source_defined_checked,
        "absent_results": absent_count,
        "results_review_required": sum(status == "REVIEW_REQUIRED" for status in statuses),
        "issues_found": issue_count,
        "warnings_found": warning_count,
        "deduplication": "BY_INTEGRATION_IDENTITY",
        "unit_catalogue_check": "ENABLED" if known_unit_codes is not None else "NOT_CONFIGURED",
        "unit_expression_parser": "UCUMVERT" if known_unit_codes is not None else "NOT_CONFIGURED",
        "clinical_interpretation": None,
        "release_approved": False,
    }
    return result

"""
Universal catalogue hierarchy reconstruction.

This module deliberately does not infer hierarchy from code length, prefixes,
table names, or source-specific naming conventions. A source adapter must first
normalise catalogue rows into the neutral record contract documented below.

Neutral catalogue record:
{
    "code": "canonical/source code",
    "name": "display name",
    "level": "profile" | "test" | "subtest",
    "parent_code": "optional parent code",
    "profile_code": "optional profile membership",
    "test_code": "optional test membership",
    "confidence": 0.0 to 1.0,
    "source": {"schema": "...", "table": "..."}
}

A test may belong to more than one profile. Canonical test and subtest
definitions are stored once and referenced from each profile.
"""

from __future__ import annotations

from collections import defaultdict
from typing import Any, Iterable


SUPPORTED_LEVELS = {"profile", "test", "subtest"}
DEFAULT_MIN_CONFIDENCE = 0.65


def _clean_text(value: Any) -> str | None:
    if value is None:
        return None
    value = str(value).strip()
    return value if value else None


def _record_value(record: dict, key: str) -> Any:
    """Read a normalised field, including from semantic_values if present."""
    if key in record:
        return record.get(key)
    semantic = record.get("semantic_values")
    if isinstance(semantic, dict) and key in semantic:
        return semantic.get(key)
    return None


def _normalise_catalogue_record(record: dict, index: int) -> dict:
    code = _clean_text(_record_value(record, "code"))
    name = _clean_text(_record_value(record, "name"))
    level = _clean_text(_record_value(record, "level"))
    parent_code = _clean_text(_record_value(record, "parent_code"))
    profile_code = _clean_text(_record_value(record, "profile_code"))
    test_code = _clean_text(_record_value(record, "test_code"))

    # A source adapter may use "catalogue_level" instead of "level".
    if level is None:
        level = _clean_text(_record_value(record, "catalogue_level"))

    if level:
        level = level.casefold()

    try:
        confidence = float(_record_value(record, "confidence") or 0.0)
    except (TypeError, ValueError):
        confidence = 0.0

    return {
        "code": code,
        "name": name,
        "level": level,
        "parent_code": parent_code,
        "profile_code": profile_code,
        "test_code": test_code,
        "confidence": max(0.0, min(confidence, 1.0)),
        "source": record.get("source") if isinstance(record.get("source"), dict) else {},
        "source_record_index": index,
    }


def _new_definition(record: dict) -> dict:
    return {
        "code": record["code"],
        "name": record["name"],
        "source": record["source"],
        "confidence": record["confidence"],
        "review_status": "PENDING_REVIEW",
    }


def _add_review(review_items: list, code: str | None, reason: str, index: int | None = None):
    item = {"code": code, "reason": reason}
    if index is not None:
        item["source_record_index"] = index
    review_items.append(item)


def build_catalogue_hierarchy(
    catalogue_records: Iterable[dict],
    results: Iterable[dict] | None = None,
    min_confidence: float = DEFAULT_MIN_CONFIDENCE,
) -> dict:
    """
    Build a hierarchy from source-neutral catalogue records.

    This function does not guess missing parent links. Rows with missing,
    conflicting, unsupported, or low-confidence hierarchy metadata are
    reported in review_required.

    Results may be normalised records containing test_code or subtest_code.
    Raw patient values are passed through unchanged; this module does not
    interpret clinical values or ranges.
    """
    review_required: list[dict] = []
    normalised = [
        _normalise_catalogue_record(row, i)
        for i, row in enumerate(catalogue_records or [])
        if isinstance(row, dict)
    ]

    definitions: dict[str, dict] = {}
    records_by_code: dict[str, list[dict]] = defaultdict(list)

    for row in normalised:
        code = row["code"]
        if not code:
            _add_review(review_required, None, "MISSING_CATALOGUE_CODE", row["source_record_index"])
            continue
        if row["level"] not in SUPPORTED_LEVELS:
            _add_review(
                review_required, code, "MISSING_OR_UNSUPPORTED_HIERARCHY_LEVEL",
                row["source_record_index"],
            )
            continue
        if row["confidence"] < min_confidence:
            _add_review(review_required, code, "LOW_HIERARCHY_MAPPING_CONFIDENCE", row["source_record_index"])
            continue

        records_by_code[code].append(row)

        if code not in definitions:
            definitions[code] = _new_definition(row)
        else:
            existing = definitions[code]
            # Keep one canonical definition, but surface conflicting labels.
            if existing["name"] and row["name"] and existing["name"] != row["name"]:
                _add_review(review_required, code, "CONFLICTING_CATALOGUE_NAMES", row["source_record_index"])
            if row["confidence"] > existing["confidence"]:
                existing["confidence"] = row["confidence"]
                if row["name"]:
                    existing["name"] = row["name"]

    # A code assigned to multiple hierarchy levels is ambiguous.
    level_by_code: dict[str, str] = {}
    for code, rows in records_by_code.items():
        levels = {row["level"] for row in rows}
        if len(levels) != 1:
            _add_review(review_required, code, "CONFLICTING_HIERARCHY_LEVELS")
            continue
        level_by_code[code] = next(iter(levels))

    profiles: dict[str, dict] = {}
    tests: dict[str, dict] = {}
    subtests: dict[str, dict] = {}
    # Keep declared parent relationships separate from successfully resolved
    # memberships. A missing parent must not make a test look standalone.
    declared_profile_memberships: dict[str, set[str]] = defaultdict(set)
    profile_memberships: dict[str, set[str]] = defaultdict(set)
    test_subtests: dict[str, set[str]] = defaultdict(set)
    test_parent_candidates: dict[str, set[str]] = defaultdict(set)
    subtest_parent_candidates: dict[str, set[str]] = defaultdict(set)

    for code, definition in definitions.items():
        level = level_by_code.get(code)
        if level == "profile":
            profiles[code] = {
                **definition,
                "test_codes": [],
            }
        elif level == "test":
            tests[code] = {
                **definition,
                "profile_codes": [],
                "subtest_codes": [],
                "results": [],
            }
        elif level == "subtest":
            subtests[code] = {
                **definition,
                "test_code": None,
                "results": [],
            }

    for row in normalised:
        code = row["code"]
        if not code or code not in level_by_code:
            continue
        # Only accepted records may contribute hierarchy relationships.
        if row["confidence"] < min_confidence:
            continue

        level = level_by_code[code]
        parent_code = row["parent_code"]

        if level == "test":
            if row["profile_code"]:
                declared_profile_memberships[code].add(row["profile_code"])
                profile_memberships[code].add(row["profile_code"])
            if parent_code:
                # Parent of a test must be a profile.
                declared_profile_memberships[code].add(parent_code)
                test_parent_candidates[code].add(parent_code)

        elif level == "subtest":
            if row["test_code"]:
                subtest_parent_candidates[code].add(row["test_code"])
            if parent_code:
                subtest_parent_candidates[code].add(parent_code)

        elif level == "profile" and parent_code:
            _add_review(review_required, code, "PROFILE_HAS_PARENT_LINK", row["source_record_index"])

    # Resolve test -> profile links.
    for test_code, candidate_parents in test_parent_candidates.items():
        profile_memberships[test_code].update(candidate_parents)

    for test_code, parent_codes in profile_memberships.items():
        if len(parent_codes) > 1:
            # Multiple profile membership is valid; validate each target.
            pass
        for profile_code in parent_codes:
            if profile_code not in profiles:
                _add_review(review_required, test_code, "PROFILE_PARENT_NOT_FOUND")
                continue
            profiles[profile_code]["test_codes"].append(test_code)
            tests[test_code]["profile_codes"].append(profile_code)

    # Resolve subtest -> test links.
    for subtest_code, parent_codes in subtest_parent_candidates.items():
        if len(parent_codes) > 1:
            _add_review(review_required, subtest_code, "CONFLICTING_TEST_PARENTS")
            continue
        if not parent_codes:
            _add_review(review_required, subtest_code, "SUBTEST_PARENT_NOT_PROVIDED")
            continue
        test_code = next(iter(parent_codes))
        if test_code not in tests:
            _add_review(review_required, subtest_code, "TEST_PARENT_NOT_FOUND")
            continue
        subtests[subtest_code]["test_code"] = test_code
        tests[test_code]["subtest_codes"].append(subtest_code)
        test_subtests[test_code].add(subtest_code)

    # Attach results by explicit, normalised code only.
    result_count = 0
    unmatched_result_count = 0
    for result_index, result in enumerate(results or []):
        if not isinstance(result, dict):
            continue
        semantic = result.get("semantic_values")
        semantic = semantic if isinstance(semantic, dict) else {}

        test_code = _clean_text(
            result.get("test_code", semantic.get("test_code"))
        )
        subtest_code = _clean_text(
            result.get("subtest_code", semantic.get("subtest_code"))
        )
        target_code = subtest_code or test_code

        if target_code in subtests:
            subtests[target_code]["results"].append(result)
            result_count += 1
        elif target_code in tests:
            tests[target_code]["results"].append(result)
            result_count += 1
        else:
            unmatched_result_count += 1
            _add_review(review_required, target_code, "RESULT_NOT_MATCHED_TO_CATALOGUE", result_index)

    # A test is standalone only when it has no profile membership.
    # A profile-linked test may still have no subtests; that is a separate
    # classification and must not make it standalone.
    # A test is genuinely standalone only when the source did not declare
    # any profile parent. Missing/unresolved parents are tracked separately.
    standalone_tests = [
        code for code in tests
        if not declared_profile_memberships.get(code)
    ]
    tests_with_unresolved_profile = [
        code for code, declared_parents in declared_profile_memberships.items()
        if any(parent_code not in profiles for parent_code in declared_parents)
    ]

    tests_with_subtests = [
        code for code, item in tests.items()
        if item["subtest_codes"]
    ]
    tests_without_subtests = [
        code for code, item in tests.items()
        if not item["subtest_codes"]
    ]

    # Stable, deterministic output.
    for item in profiles.values():
        item["test_codes"] = sorted(set(item["test_codes"]))
    for item in tests.values():
        item["profile_codes"] = sorted(set(item["profile_codes"]))
        item["subtest_codes"] = sorted(set(item["subtest_codes"]))

    profile_output = []
    for profile_code in sorted(profiles):
        profile = profiles[profile_code]
        profile_output.append({
            **profile,
            "tests": [
                {
                    **tests[test_code],
                    "subtests": [
                        subtests[subtest_code]
                        for subtest_code in tests[test_code]["subtest_codes"]
                    ],
                }
                for test_code in profile["test_codes"]
            ],
        })

    return {
        "status": "COMPLETED_WITH_REVIEW" if review_required else "COMPLETED",
        "profiles": profile_output,
        "canonical_tests": [tests[key] for key in sorted(tests)],
        "canonical_subtests": [subtests[key] for key in sorted(subtests)],
        "standalone_tests": [tests[key] for key in sorted(standalone_tests)],
        "tests_with_unresolved_profile": [
            tests[key] for key in sorted(tests_with_unresolved_profile)
            if key in tests
        ],
        "summary": {
            "catalogue_records_received": len(normalised),
            "profiles": len(profiles),
            "tests": len(tests),
            "subtests": len(subtests),
            "standalone_tests": len(standalone_tests),
            "tests_with_unresolved_profile": len(tests_with_unresolved_profile),
            "tests_with_subtests": len(tests_with_subtests),
            "tests_without_subtests": len(tests_without_subtests),
            "results_attached": result_count,
            "results_unmatched": unmatched_result_count,
            "review_items": len(review_required),
        },
        "review_required": review_required,
        "notice": (
            "Hierarchy is based only on explicit normalised source metadata. "
            "No code-format or clinical interpretation has been inferred."
        ),
    }


def analyze_catalogue_hierarchy(
    catalogue_records: Iterable[dict],
    results: Iterable[dict] | None = None,
    min_confidence: float = DEFAULT_MIN_CONFIDENCE,
) -> dict:
    """Public alias for callers that use the analyzer naming convention."""
    return build_catalogue_hierarchy(
        catalogue_records=catalogue_records,
        results=results,
        min_confidence=min_confidence,
    )

"""
SQL Server catalogue source adapter.

Converts a discovered catalogue object into source-neutral hierarchy records.
Source-specific code conventions belong in this adapter, not in the universal
hierarchy analyzer.

Safety:
- SELECT-only access.
- Reads catalogue code/name fields only.
- Never reads patient-level results.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from typing import Any

from sqlalchemy import text
from sqlalchemy.engine import Engine


@dataclass(frozen=True)
class CodeHierarchyRule:
    level_by_length: dict[int, str]
    parent_prefix_length_by_length: dict[int, int]
    confidence: float = 0.95


# Validated only for the currently configured SQL Server source.
SOLAR_DB_CODE_RULE = CodeHierarchyRule(
    level_by_length={4: "profile", 6: "test", 8: "subtest"},
    parent_prefix_length_by_length={6: 4, 8: 6},
    confidence=0.95,
)

REJECTED_PRIMARY_ROLES = {
    "patient", "result", "reference_range", "order"
}


def _confidence(value: Any) -> float:
    try:
        return float(value or 0.0)
    except (TypeError, ValueError):
        return 0.0


def _role_confidence(item: dict, role: str) -> float:
    for candidate in item.get("candidate_roles", []) or []:
        if candidate.get("role") == role:
            return _confidence(candidate.get("confidence"))
    return 0.0


def _column_role_confidence(column: dict, role: str) -> float:
    return _role_confidence(column, role)


def _choose_column(
    columns: list[dict],
    role: str,
    minimum_confidence: float,
) -> dict | None:
    candidates = [
        (_column_role_confidence(column, role), column)
        for column in columns
        if _column_role_confidence(column, role) >= minimum_confidence
    ]
    if not candidates:
        return None
    candidates.sort(key=lambda pair: pair[0], reverse=True)
    return candidates[0][1]


def _qualified_table(engine: Engine, schema: str | None, table: str) -> str:
    preparer = engine.dialect.identifier_preparer
    qualified = preparer.quote(table)
    if schema:
        qualified = f"{preparer.quote_schema(schema)}.{qualified}"
    return qualified


def _normalise_code(value: Any) -> str | None:
    if value is None:
        return None
    code = str(value).strip()
    if not code:
        return None
    if re.fullmatch(r"\d+\.0+", code):
        code = code.split(".", 1)[0]
    return code


def _classify_code(
    code: str,
    rule: CodeHierarchyRule | None,
) -> tuple[str | None, str | None, float]:
    # No source-specific hierarchy is inferred for an unvalidated database.
    if rule is None:
        return None, None, 0.0
    if not code.isdigit():
        return None, None, 0.0
    level = rule.level_by_length.get(len(code))
    if level is None:
        return None, None, 0.0
    parent_length = rule.parent_prefix_length_by_length.get(len(code))
    parent = code[:parent_length] if parent_length else None
    return level, parent, rule.confidence


def _candidate_diagnostics(
    objects: list[dict],
    minimum_column_confidence: float,
) -> list[dict]:
    diagnostics = []
    for obj in objects:
        columns = obj.get("column_profiles", []) or []
        code_col = _choose_column(columns, "test_code", minimum_column_confidence)
        name_col = _choose_column(columns, "test_name", minimum_column_confidence)
        quality = obj.get("quality_signals", {}) or {}
        primary_role = obj.get("primary_candidate_role")
        primary_conf = _confidence(obj.get("primary_candidate_confidence"))
        catalogue_conf = _role_confidence(obj, "test_catalogue")
        range_conf = _role_confidence(obj, "reference_range")
        result_conf = _role_confidence(obj, "result")
        operational_penalty = 0.05 if quality.get("operational_indicator") else 0.0
        score = (
            primary_conf * 0.45
            + catalogue_conf * 0.25
            + (_column_role_confidence(code_col, "test_code") * 0.15 if code_col else 0)
            + (_column_role_confidence(name_col, "test_name") * 0.15 if name_col else 0)
            - operational_penalty
        )
        reasons = []
        eligible = True
        if primary_role != "test_catalogue":
            eligible = False
            reasons.append("PRIMARY_ROLE_IS_NOT_TEST_CATALOGUE")
        if primary_role in REJECTED_PRIMARY_ROLES:
            reasons.append("PRIMARY_ROLE_IS_NON_CATALOGUE")
        if not code_col:
            eligible = False
            reasons.append("NO_CONFIDENT_TEST_CODE_COLUMN")
        if not name_col:
            eligible = False
            reasons.append("NO_CONFIDENT_TEST_NAME_COLUMN")
        if quality.get("temporary_indicator"):
            eligible = False
            reasons.append("TEMPORARY_OBJECT")
        if quality.get("backup_indicator"):
            eligible = False
            reasons.append("BACKUP_OR_ARCHIVE_OBJECT")
        if quality.get("operational_indicator"):
            reasons.append("OPERATIONAL_OBJECT_PENALTY")
        if range_conf >= catalogue_conf and range_conf > 0:
            eligible = False
            reasons.append("REFERENCE_RANGE_EVIDENCE_EQUALS_OR_EXCEEDS_CATALOGUE")
        diagnostics.append({
            "schema": obj.get("schema"),
            "name": obj.get("name"),
            "object_type": obj.get("type"),
            "primary_candidate_role": primary_role,
            "primary_candidate_confidence": primary_conf,
            "test_catalogue_confidence": catalogue_conf,
            "reference_range_confidence": range_conf,
            "result_confidence": result_conf,
            "test_code_column": code_col.get("column_name") if code_col else None,
            "test_code_confidence": _column_role_confidence(code_col, "test_code") if code_col else 0.0,
            "test_name_column": name_col.get("column_name") if name_col else None,
            "test_name_confidence": _column_role_confidence(name_col, "test_name") if name_col else 0.0,
            "primary_key_columns": obj.get("primary_key", []),
            "quality_signals": quality,
            "selection_score": round(score, 4),
            "eligible": eligible,
            "reasons": reasons,
        })
    diagnostics.sort(key=lambda item: (item["eligible"], item["selection_score"]), reverse=True)
    return diagnostics


def _profile_candidate_structure(
    engine: Engine,
    objects: list[dict],
    diagnostics: list[dict],
    minimum_catalogue_confidence: float = 0.70,
    minimum_column_confidence: float = 0.65,
) -> None:
    """
    Add aggregate-only structural evidence to catalogue candidates.

    The query reads counts and distinctness only; it never returns source
    patient or result values.
    """
    object_lookup = {
        (obj.get("schema"), obj.get("name")): obj
        for obj in objects
    }
    quote = engine.dialect.identifier_preparer.quote

    for item in diagnostics:
        if not item.get("test_code_column") or not item.get("test_name_column"):
            continue
        if item.get("test_catalogue_confidence", 0) < minimum_catalogue_confidence:
            continue
        if item.get("primary_candidate_role") in {"patient", "result", "order"}:
            continue

        obj = object_lookup.get((item.get("schema"), item.get("name")))
        if not obj:
            continue

        table_sql = _qualified_table(engine, item.get("schema"), item["name"])
        code_sql = quote(item["test_code_column"])
        statement = text(
            f"SELECT COUNT(*) AS total_rows, "
            f"COUNT({code_sql}) AS non_null_code_rows, "
            f"COUNT(DISTINCT {code_sql}) AS distinct_code_count "
            f"FROM {table_sql}"
        )
        try:
            with engine.connect() as connection:
                row = connection.execute(statement).mappings().one()
            total = int(row["total_rows"] or 0)
            non_null = int(row["non_null_code_rows"] or 0)
            distinct = int(row["distinct_code_count"] or 0)
            uniqueness = (distinct / non_null) if non_null else 0.0
            pk_columns = set(obj.get("primary_key", []) or [])
            is_pk = item["test_code_column"] in pk_columns

            item["structural_evidence"] = {
                "total_rows": total,
                "non_null_code_rows": non_null,
                "distinct_code_count": distinct,
                "duplicate_code_rows": max(non_null - distinct, 0),
                "code_uniqueness_ratio": round(uniqueness, 6),
                "code_is_primary_key": is_pk,
                "status": "AVAILABLE",
            }
            # Structural evidence can promote a catalogue whose semantic
            # role was obscured by range columns, but cannot promote result,
            # patient, or order objects.
            item["structural_catalogue_evidence"] = bool(
                non_null > 0
                and uniqueness >= 0.98
                and (is_pk or uniqueness == 1.0)
            )
            item["selection_score"] = round(
                item.get("selection_score", 0)
                + (0.18 if is_pk else 0.0)
                + (0.12 * uniqueness)
                + (0.03 if total >= 100 else 0.0),
                4,
            )
        except Exception as exc:
            # Do not leak SQL text or source values in diagnostics.
            item["structural_evidence"] = {
                "status": "UNAVAILABLE",
                "error_type": type(exc).__name__,
            }
            item["structural_catalogue_evidence"] = False



def _refresh_candidate_eligibility(diagnostics: list[dict]) -> None:
    """
    Recalculate diagnostic eligibility using the same rules as final selection.

    A strong structural catalogue (unique code column, especially a PK) may
    legitimately have reference_range as its primary semantic role when the
    catalogue also stores reference ranges. Patient/result/order objects,
    temporary objects and backups remain excluded.
    """
    rejected_roles = {"patient", "result", "order"}

    for item in diagnostics:
        reasons = []
        role = item.get("primary_candidate_role")
        quality = item.get("quality_signals", {}) or {}
        structural_ok = bool(item.get("structural_catalogue_evidence"))

        if not item.get("test_code_column"):
            reasons.append("NO_CONFIDENT_TEST_CODE_COLUMN")
        if not item.get("test_name_column"):
            reasons.append("NO_CONFIDENT_TEST_NAME_COLUMN")
        if role in rejected_roles:
            reasons.append("PRIMARY_ROLE_IS_NON_CATALOGUE")
        if quality.get("temporary_indicator"):
            reasons.append("TEMPORARY_OBJECT")
        if quality.get("backup_indicator"):
            reasons.append("BACKUP_OR_ARCHIVE_OBJECT")
        if quality.get("operational_indicator"):
            reasons.append("OPERATIONAL_OBJECT_PENALTY")
        if not structural_ok:
            reasons.append("INSUFFICIENT_STRUCTURAL_CATALOGUE_EVIDENCE")

        eligible = (
            bool(item.get("test_code_column"))
            and bool(item.get("test_name_column"))
            and structural_ok
            and role not in rejected_roles
            and not quality.get("temporary_indicator")
            and not quality.get("backup_indicator")
        )

        item["eligible"] = eligible
        item["reasons"] = reasons


def load_catalogue_records(
    engine: Engine,
    profiling_report: dict,
    rule: CodeHierarchyRule | None = None,
    max_records: int = 20000,
    minimum_column_confidence: float = 0.65,
) -> dict:
    """
    Select a catalogue using semantic and aggregate structural evidence.

    Candidate profiling uses count-only SQL. The selected catalogue query
    reads only its code and name columns.
    """
    if max_records < 1:
        raise ValueError("max_records must be greater than zero.")

    # Preserve the validated Solar hierarchy for SQL Server only. Other
    # dialects require an explicitly reviewed CodeHierarchyRule.
    active_rule = rule
    if active_rule is None and engine.dialect.name == "mssql":
        active_rule = SOLAR_DB_CODE_RULE

    objects = profiling_report.get("profiled_objects", []) or []
    diagnostics = _candidate_diagnostics(objects, minimum_column_confidence)
    _profile_candidate_structure(
        engine=engine,
        objects=objects,
        diagnostics=diagnostics,
    )

    # Keep the human-readable candidate diagnostics consistent with the
    # exact eligibility rules used by the selector below.
    _refresh_candidate_eligibility(diagnostics)

    # A candidate must have code/name columns and convincing structural
    # evidence. Primary semantic role may be reference_range when the same
    # catalogue table also stores ranges; the uniqueness/PK evidence resolves
    # that ambiguity without relying on its table name.
    eligible = [item for item in diagnostics if item.get("eligible")]

    if not eligible:
        return {
            "status": "REVIEW_REQUIRED",
            "catalogue_object": None,
            "records": [],
            "summary": {
                "rows_read": 0, "records_emitted": 0, "profiles": 0,
                "tests": 0, "subtests": 0, "unclassified": 0,
                "review_items": 1, "truncated_possible": False,
            },
            "review_required": [{
                "reason": "NO_STRUCTURALLY_VALIDATED_CATALOGUE",
                "message": "No candidate had sufficiently unique catalogue codes and acceptable semantic evidence.",
            }],
            "catalogue_candidates": diagnostics,
            "notice": "Only aggregate metadata was queried; no catalogue rows were read.",
        }

    eligible.sort(
        key=lambda item: (
            item.get("structural_evidence", {}).get("code_is_primary_key", False),
            item.get("selection_score", 0),
        ),
        reverse=True,
    )
    if len(eligible) > 1:
        first, second = eligible[0], eligible[1]
        first_pk = first.get("structural_evidence", {}).get("code_is_primary_key", False)
        second_pk = second.get("structural_evidence", {}).get("code_is_primary_key", False)
        score_gap = first.get("selection_score", 0) - second.get("selection_score", 0)
        if first_pk == second_pk and score_gap < 0.04:
            return {
                "status": "REVIEW_REQUIRED",
                "catalogue_object": None,
                "records": [],
                "summary": {
                    "rows_read": 0, "records_emitted": 0, "profiles": 0,
                    "tests": 0, "subtests": 0, "unclassified": 0,
                    "review_items": 1, "truncated_possible": False,
                },
                "review_required": [{
                    "reason": "AMBIGUOUS_STRUCTURAL_CATALOGUE_SELECTION",
                    "message": "Multiple structurally valid catalogue candidates remain too close to select automatically.",
                }],
                "catalogue_candidates": diagnostics,
                "notice": "No catalogue rows were read because structural selection remains ambiguous.",
            }

    selected = eligible[0]
    catalogue_obj = next(
        obj for obj in objects
        if obj.get("schema") == selected["schema"]
        and obj.get("name") == selected["name"]
    )
    columns = catalogue_obj.get("column_profiles", []) or []
    code_column = _choose_column(columns, "test_code", minimum_column_confidence)
    name_column = _choose_column(columns, "test_name", minimum_column_confidence)

    table_sql = _qualified_table(engine, catalogue_obj.get("schema"), catalogue_obj["name"])
    quote = engine.dialect.identifier_preparer.quote
    code_sql = quote(code_column["column_name"])
    name_sql = quote(name_column["column_name"])

    if engine.dialect.name == "mssql":
        query = text(
            f"SELECT TOP ({int(max_records)}) "
            f"{code_sql} AS source_code, {name_sql} AS source_name FROM {table_sql}"
        )
    else:
        query = text(
            f"SELECT {code_sql} AS source_code, {name_sql} AS source_name "
            f"FROM {table_sql} LIMIT {int(max_records)}"
        )

    with engine.connect() as connection:
        rows = connection.execute(query).mappings().all()

    records: list[dict] = []
    review_items: list[dict] = []
    seen_codes: dict[str, str | None] = {}

    for index, row in enumerate(rows):
        code = _normalise_code(row.get("source_code"))
        name = str(row.get("source_name") or "").strip() or None
        if not code:
            review_items.append({"source_record_index": index, "reason": "MISSING_CATALOGUE_CODE"})
            continue

        level, parent_code, confidence = _classify_code(code, active_rule)
        record = {
            "code": code,
            "name": name,
            "level": level,
            "parent_code": parent_code,
            "confidence": confidence,
            "source": {
                "schema": catalogue_obj.get("schema"),
                "table": catalogue_obj["name"],
                "code_column": code_column["column_name"],
                "name_column": name_column["column_name"],
            },
        }
        if level is None:
            review_items.append({
                "code": code,
                "reason": "UNRECOGNISED_SOURCE_CODE_FORMAT",
                "source_record_index": index,
            })
        if code in seen_codes and seen_codes[code] != name:
            review_items.append({
                "code": code,
                "reason": "DUPLICATE_CODE_WITH_CONFLICTING_NAMES",
                "source_record_index": index,
            })
        else:
            seen_codes[code] = name
        records.append(record)

    known_codes = {record["code"] for record in records if record["level"]}
    for record in records:
        parent_code = record.get("parent_code")
        if parent_code and parent_code not in known_codes:
            review_items.append({
                "code": record["code"],
                "parent_code": parent_code,
                "reason": "PARENT_CODE_NOT_FOUND_IN_CATALOGUE",
            })

    return {
        "status": "COMPLETED_WITH_REVIEW" if review_items else "COMPLETED",
        "catalogue_object": {
            "schema": catalogue_obj.get("schema"),
            "name": catalogue_obj["name"],
            "semantic_confidence": selected["test_catalogue_confidence"],
            "structural_evidence": selected.get("structural_evidence"),
            "primary_candidate_role": catalogue_obj.get("primary_candidate_role"),
            "primary_candidate_confidence": _confidence(catalogue_obj.get("primary_candidate_confidence")),
            "code_column": code_column["column_name"],
            "name_column": name_column["column_name"],
        },
        "records": records,
        "summary": {
            "rows_read": len(rows),
            "records_emitted": len(records),
            "profiles": sum(record["level"] == "profile" for record in records),
            "tests": sum(record["level"] == "test" for record in records),
            "subtests": sum(record["level"] == "subtest" for record in records),
            "unclassified": sum(record["level"] is None for record in records),
            "review_items": len(review_items),
            "truncated_possible": len(rows) >= max_records,
        },
        "review_required": review_items,
        "catalogue_candidates": diagnostics,
        "notice": (
            "Only catalogue code and name columns were read. The configured "
            "code hierarchy is source-specific and must be validated before "
            "using the hierarchy for report generation."
        ),
    }


def annotate_result_profile_hints(
    retrieval_report: dict,
    profile_codes: set[str] | list[str] | tuple[str, ...],
    rule: CodeHierarchyRule = SOLAR_DB_CODE_RULE,
) -> dict:
    """Attach source-specific parent-profile hints to retrieved results.

    This convention is validated for this SQL Server source only. The hint
    is not sufficient by itself: the integrator also requires exact patient
    and case/order context to corroborate the profile.
    """
    if not isinstance(retrieval_report, dict):
        return retrieval_report

    known_profiles = {str(code).strip() for code in profile_codes if code is not None}
    for result in retrieval_report.get("results", []) or []:
        if not isinstance(result, dict):
            continue
        semantic = result.get("semantic_values")
        if not isinstance(semantic, dict):
            continue
        code = _normalise_code(semantic.get("test_code"))
        if not code:
            continue
        level, parent_code, confidence = _classify_code(code, rule)
        if level != "test" or not parent_code or parent_code not in known_profiles:
            continue
        result["source_hierarchy_context"] = {
            "parent_profile_code": parent_code,
            "source_rule": "SOLAR_DB_CODE_RULE",
            "classification_level": level,
            "classification_confidence": confidence,
            "evidence": "SOURCE_ADAPTER_CODE_HIERARCHY",
        }
    return retrieval_report

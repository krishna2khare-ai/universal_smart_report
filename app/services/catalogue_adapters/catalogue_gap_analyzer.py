"""
Aggregate-safe catalogue gap diagnostics.

Searches only structurally eligible catalogue candidates for exact missing
result codes and unresolved parent codes. It reads catalogue code/name fields
only; it never reads patient-level rows or attempts fuzzy auto-mapping.
"""
from __future__ import annotations

from typing import Any
from sqlalchemy import bindparam, text


def _clean(value: Any) -> str | None:
    if value is None:
        return None
    value = str(value).strip()
    return value or None


def _qualified_table(engine, schema: str | None, table: str) -> str:
    prep = engine.dialect.identifier_preparer
    name = prep.quote(table)
    return f"{prep.quote_schema(schema)}.{name}" if schema else name


def _column_confidence(obj: dict, role: str) -> tuple[str | None, float]:
    found = []
    for col in obj.get("column_profiles", []) or []:
        for candidate in col.get("candidate_roles", []) or []:
            if candidate.get("role") == role:
                try:
                    score = float(candidate.get("confidence") or 0)
                except (TypeError, ValueError):
                    score = 0.0
                found.append((score, col.get("column_name")))
    found.sort(reverse=True)
    if not found:
        return None, 0.0
    return found[0][1], found[0][0]


def diagnose_catalogue_gaps(
    engine,
    profiling_report: dict,
    catalogue_report: dict,
    retrieval_report: dict,
    minimum_column_confidence: float = 0.65,
) -> dict:
    """
    Look for exact code matches in other structurally eligible catalogue
    candidates. Matches in alternate snapshots are evidence only; they are
    not merged into the selected catalogue automatically.
    """
    objects = profiling_report.get("profiled_objects", []) or []
    by_key = {
        (obj.get("schema"), obj.get("name")): obj
        for obj in objects
    }

    selected = catalogue_report.get("catalogue_object") or {}
    selected_key = (selected.get("schema"), selected.get("name"))

    result_codes: set[str] = set()
    for row in retrieval_report.get("results", []) or []:
        if not isinstance(row, dict):
            continue
        semantic = row.get("semantic_values")
        semantic = semantic if isinstance(semantic, dict) else {}
        code = _clean(row.get("test_code") or semantic.get("test_code"))
        if code:
            result_codes.add(code)

    catalogue_review = catalogue_report.get("review_required", []) or []
    missing_parent_codes = {
        parent for item in catalogue_review
        if isinstance(item, dict)
        for parent in [_clean(item.get("parent_code"))]
        if parent
    }

    # Only search candidates that the catalogue adapter already deemed
    # structurally eligible. This excludes patient/result/order objects,
    # temporary tables, backups and operational tables.
    candidate_diagnostics = catalogue_report.get("catalogue_candidates", []) or []
    eligible_keys = {
        (item.get("schema"), item.get("name"))
        for item in candidate_diagnostics
        if item.get("eligible")
    }
    eligible_keys.add(selected_key)

    candidate_matches: dict[str, list[dict]] = {
        code: [] for code in sorted(result_codes | missing_parent_codes)
    }
    query_failures = []

    for key in sorted(eligible_keys, key=lambda x: (str(x[0]), str(x[1]))):
        obj = by_key.get(key)
        if not obj:
            continue
        code_col, code_conf = _column_confidence(obj, "test_code")
        name_col, name_conf = _column_confidence(obj, "test_name")
        if (
            not code_col or not name_col
            or code_conf < minimum_column_confidence
            or name_conf < minimum_column_confidence
        ):
            continue

        codes = sorted(candidate_matches)
        if not codes:
            break

        prep = engine.dialect.identifier_preparer
        code_sql = prep.quote(code_col)
        name_sql = prep.quote(name_col)
        table_sql = _qualified_table(engine, key[0], key[1])
        # CAST normalises numeric and string code columns for exact comparison.
        cast_expr = (
            f"CAST({code_sql} AS NVARCHAR(255))"
            if engine.dialect.name == "mssql"
            else f"CAST({code_sql} AS VARCHAR(255))"
        )
        stmt = text(
            f"SELECT DISTINCT {cast_expr} AS matched_code, "
            f"{name_sql} AS matched_name "
            f"FROM {table_sql} "
            f"WHERE {cast_expr} IN :codes"
        ).bindparams(bindparam("codes", expanding=True))

        try:
            with engine.connect() as connection:
                rows = connection.execute(stmt, {"codes": codes}).mappings().all()
            for row in rows:
                code = _clean(row.get("matched_code"))
                if code in candidate_matches:
                    candidate_matches[code].append({
                        "schema": key[0],
                        "catalogue_object": key[1],
                        "code_column": code_col,
                        "name_column": name_col,
                        "matched_name": _clean(row.get("matched_name")),
                        "is_selected_catalogue": key == selected_key,
                    })
        except Exception as exc:
            # Keep diagnostics safe: no SQL, credentials or row values.
            query_failures.append({
                "schema": key[0],
                "catalogue_object": key[1],
                "error_type": type(exc).__name__,
            })

    result_gap_report = []
    for code in sorted(result_codes):
        matches = candidate_matches.get(code, [])
        selected_match = any(m["is_selected_catalogue"] for m in matches)
        result_gap_report.append({
            "code": code,
            "selected_catalogue_match": selected_match,
            "alternate_catalogue_match_count": sum(
                not m["is_selected_catalogue"] for m in matches
            ),
            "matches": matches,
            "recommended_action": (
                "VERIFY_SELECTED_CATALOGUE_RECORD"
                if selected_match else
                "REVIEW_ALTERNATE_SNAPSHOT_BEFORE_ANY_MAPPING"
                if matches else
                "SOURCE_RESULT_CODE_NOT_FOUND_IN_DISCOVERED_CATALOGUES"
            ),
        })

    parent_gap_report = []
    for code in sorted(missing_parent_codes):
        matches = candidate_matches.get(code, [])
        selected_match = any(m["is_selected_catalogue"] for m in matches)
        parent_gap_report.append({
            "parent_code": code,
            "selected_catalogue_match": selected_match,
            "alternate_catalogue_match_count": sum(
                not m["is_selected_catalogue"] for m in matches
            ),
            "matches": matches,
            "recommended_action": (
                "VERIFY_SELECTED_CATALOGUE_PARENT"
                if selected_match else
                "REVIEW_ALTERNATE_SNAPSHOT_BEFORE_HIERARCHY_MERGE"
                if matches else
                "PARENT_DEFINITION_NOT_FOUND_IN_DISCOVERED_CATALOGUES"
            ),
        })

    return {
        "status": "COMPLETED_WITH_REVIEW" if (
            result_gap_report or parent_gap_report or query_failures
        ) else "COMPLETED",
        "selected_catalogue": {
            "schema": selected.get("schema"),
            "name": selected.get("name"),
        },
        "result_code_gaps": result_gap_report,
        "missing_parent_gaps": parent_gap_report,
        "query_failures": query_failures,
        "safety": (
            "Exact catalogue code/name metadata only. Alternate catalogue "
            "matches are diagnostic evidence and are not auto-merged or "
            "used to attach patient results."
        ),
    }

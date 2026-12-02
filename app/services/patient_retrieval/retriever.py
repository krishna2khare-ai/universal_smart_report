from __future__ import annotations

from typing import Any
from sqlalchemy import bindparam, text
from sqlalchemy.engine import Engine


MAX_RECORDS_HARD_LIMIT = 5000


def _role_confidence(candidates: list[dict] | None, role: str) -> float:
    for item in candidates or []:
        if item.get("role") == role:
            return float(item.get("confidence", 0) or 0)
    return 0.0


def _column_role_confidence(column: dict, role: str) -> float:
    return _role_confidence(column.get("candidate_roles"), role)


def _qualified_table(engine: Engine, schema: str | None, table: str) -> str:
    preparer = engine.dialect.identifier_preparer
    table_name = preparer.quote(table)
    if schema:
        return f"{preparer.quote_schema(schema)}.{table_name}"
    return table_name


def _quoted_column(engine: Engine, column: str) -> str:
    return engine.dialect.identifier_preparer.quote(column)





def _choose_object(
    objects: list[dict],
    role: str,
    minimum_confidence: float = 0.60,
) -> tuple[dict, dict] | None:

    candidates = []

    for obj in objects:
        role_confidence = _role_confidence(
            obj.get("candidate_roles"), role
        )

        if role_confidence < minimum_confidence:
            continue

        quality = obj.get("quality_signals", {})

        if quality.get("temporary_indicator"):
            continue

        if quality.get("backup_indicator"):
            continue

        columns = obj.get("column_profiles", [])

        identifier_columns = [
            col for col in columns
            if _column_role_confidence(
                col, "patient_identifier"
            ) >= 0.65
        ]

        if not identifier_columns:
            continue

        pk_columns = set(obj.get("primary_key", []) or [])

        if role == "patient":
            # A patient master should have supporting demographic
            # evidence, not merely an identifier-like column.
            demographic_roles = (
                "patient_name",
                "age",
                "sex",
            )

            demographic_evidence = sum(
                1 for col in columns
                if any(
                    _column_role_confidence(col, r) >= 0.65
                    for r in demographic_roles
                )
            )

            if demographic_evidence == 0:
                continue

            for identifier_col in identifier_columns:
                column_name = identifier_col.get("column_name")

                identifier_confidence = (
                    _column_role_confidence(
                        identifier_col, "patient_identifier"
                    )
                )

                primary_key_bonus = (
                    0.20 if column_name in pk_columns else 0.0
                )

                demographic_bonus = min(
                    demographic_evidence * 0.05, 0.15
                )

                operational_penalty = (
                    0.10
                    if quality.get("operational_indicator")
                    else 0.0
                )

                score = (
                    role_confidence * 0.45
                    + identifier_confidence * 0.20
                    + primary_key_bonus
                    + demographic_bonus
                    - operational_penalty
                )

                candidates.append(
                    (score, obj, identifier_col)
                )

        elif role == "result":
            value_columns = [
                col for col in columns
                if _column_role_confidence(
                    col, "result_value"
                ) >= 0.20
            ]

            test_columns = [
                col for col in columns
                if max(
                    _column_role_confidence(col, "test_name"),
                    _column_role_confidence(col, "test_code"),
                ) >= 0.50
            ]

            if not value_columns or not test_columns:
                continue

            value_confidence = max(
                _column_role_confidence(col, "result_value")
                for col in value_columns
            )

            test_confidence = max(
                max(
                    _column_role_confidence(col, "test_name"),
                    _column_role_confidence(col, "test_code"),
                )
                for col in test_columns
            )

            for identifier_col in identifier_columns:
                score = (
                    role_confidence * 0.65
                    + _column_role_confidence(
                        identifier_col, "patient_identifier"
                    ) * 0.10
                    + value_confidence * 0.15
                    + test_confidence * 0.10
                )

                if obj.get("primary_candidate_role") == role:
                    score += 0.10

                if quality.get("operational_indicator"):
                    score -= 0.05

                candidates.append(
                    (score, obj, identifier_col)
                )

        else:
            continue

    if not candidates:
        return None

    candidates.sort(
        key=lambda item: item[0],
        reverse=True,
    )

    _, best_object, best_identifier_column = candidates[0]

    return best_object, best_identifier_column





def _choose_order_objects(
    objects: list[dict],
    excluded_object: dict | None = None,
    minimum_confidence: float = 0.60,
    max_candidates: int = 12,
) -> list[tuple[dict, dict, list[dict]]]:
    """Discover ranked patient/order context objects using semantic metadata.

    Multiple candidates are retained because a database may expose order
    context through a detail table and one or more operational views. The
    caller must still verify exact patient + order + profile evidence before
    attaching any result.
    """
    candidates = []
    excluded_key = (
        (excluded_object or {}).get("schema"),
        (excluded_object or {}).get("name"),
    )

    for obj in objects:
        if (obj.get("schema"), obj.get("name")) == excluded_key:
            continue
        role_conf = _role_confidence(obj.get("candidate_roles"), "order")
        if role_conf < minimum_confidence:
            continue

        quality = obj.get("quality_signals", {}) or {}
        if quality.get("temporary_indicator") or quality.get("backup_indicator"):
            continue

        columns = obj.get("column_profiles", []) or []
        patient_columns = [
            col for col in columns
            if _column_role_confidence(col, "patient_identifier") >= 0.65
        ]
        order_columns = [
            col for col in columns
            if _column_role_confidence(col, "order_identifier") >= 0.65
        ]
        test_columns = [
            col for col in columns
            if _column_role_confidence(col, "test_code") >= 0.50
        ]
        if not patient_columns or not order_columns or not test_columns:
            continue

        patient_col = max(
            patient_columns,
            key=lambda col: _column_role_confidence(col, "patient_identifier"),
        )
        order_columns.sort(
            key=lambda col: _column_role_confidence(col, "order_identifier"),
            reverse=True,
        )
        test_conf = max(
            _column_role_confidence(col, "test_code") for col in test_columns
        )
        score = (
            role_conf * 0.55
            + _column_role_confidence(patient_col, "patient_identifier") * 0.20
            + max(
                _column_role_confidence(col, "order_identifier")
                for col in order_columns
            ) * 0.15
            + test_conf * 0.10
        )
        if quality.get("operational_indicator"):
            score -= 0.05
        if obj.get("primary_candidate_role") == "order":
            score += 0.05
        candidates.append((score, obj, patient_col, order_columns))

    candidates.sort(
        key=lambda item: (
            item[0],
            str(item[1].get("schema") or ""),
            str(item[1].get("name") or ""),
        ),
        reverse=True,
    )
    return [
        (obj, patient_col, order_columns)
        for _, obj, patient_col, order_columns in candidates[:max_candidates]
    ]


def _choose_order_object(
    objects: list[dict],
    excluded_object: dict | None = None,
    minimum_confidence: float = 0.60,
) -> tuple[dict, dict, list[dict]] | None:
    """Backward-compatible single-best candidate selector."""
    candidates = _choose_order_objects(
        objects,
        excluded_object=excluded_object,
        minimum_confidence=minimum_confidence,
        max_candidates=1,
    )
    return candidates[0] if candidates else None


def _fetch_matching_rows(
    engine: Engine,
    obj: dict,
    identifier_column: str,
    patient_identifier: str,
    limit: int,
) -> list[dict[str, Any]]:
    table_sql = _qualified_table(engine, obj.get("schema"), obj["name"])
    column_sql = _quoted_column(engine, identifier_column)
    query = text(
        f"SELECT TOP ({int(limit)}) * FROM {table_sql} "
        f"WHERE {column_sql} = :patient_identifier"
        if engine.dialect.name == "mssql"
        else f"SELECT * FROM {table_sql} "
             f"WHERE {column_sql} = :patient_identifier LIMIT {int(limit)}"
    ).bindparams(bindparam("patient_identifier", value=patient_identifier))

    with engine.connect() as connection:
        result = connection.execute(query)
        return [dict(row) for row in result.mappings().all()]



def _normalise_row(row: dict, column_profiles: list[dict]) -> dict:
    """
    Preserve every source value and create semantic projections.

    For fields with multiple possible source columns, retain all
    variants and select the first non-empty value for convenience.
    No demographic or clinical range selection is inferred here.
    """

    roles_by_column: dict[str, list[str]] = {}

    for column in column_profiles:
        name = column.get("column_name")

        if not name:
            continue

        roles = [
            candidate.get("role")
            for candidate in column.get("candidate_roles", [])
            if float(candidate.get("confidence", 0) or 0) >= 0.65
        ]

        if roles:
            roles_by_column[name] = roles

    def is_empty(value):
        return value is None or (
            isinstance(value, str) and not value.strip()
        )

    # Collect all values for each semantic role.
    role_values: dict[str, list[tuple[str, object]]] = {}

    for source_column, value in row.items():
        for role in roles_by_column.get(source_column, []):
            role_values.setdefault(role, []).append(
                (source_column, value)
            )

    semantic = {}

    # General semantic fields: select first non-empty value.
    for role, values in role_values.items():
        selected = next(
            (
                value
                for _, value in values
                if not is_empty(value)
            ),
            None,
        )

        semantic[role] = selected

    # Preserve all reference range variants, including NULL values.
    semantic["reference_range_variants"] = {
        column: value
        for column, value in role_values.get(
            "reference_range", []
        )
    }

    semantic["lower_reference_limit_variants"] = {
        column: value
        for column, value in role_values.get(
            "lower_reference_limit", []
        )
    }

    semantic["upper_reference_limit_variants"] = {
        column: value
        for column, value in role_values.get(
            "upper_reference_limit", []
        )
    }
    # Preserve every semantic order identifier. A result source may expose
    # multiple order keys while the order/context source exposes only one.
    semantic["order_identifier_variants"] = {
        column: value
        for column, value in role_values.get("order_identifier", [])
    }
    semantic["case_identifier_variants"] = {
        column: value
        for column, value in role_values.get("case_identifier", [])
    }

    return {
        "source_values": row,
        "semantic_values": semantic,
        "review_status": "PENDING_REVIEW",
    }


def retrieve_patient_data(
    engine: Engine,
    profiling_report: dict,
    patient_identifier: str,
    max_records: int = 1000,
) -> dict:
    """Retrieve a bounded patient record and associated result rows.

    This function returns source values without clinical interpretation.
    It does not modify the source database.
    """
    if not patient_identifier or not patient_identifier.strip():
        raise ValueError("A patient identifier is required.")

    limit = max(1, min(int(max_records), MAX_RECORDS_HARD_LIMIT))
    objects = profiling_report.get("profiled_objects", [])

    patient_choice = _choose_object(objects, "patient")
    if patient_choice is None:
        raise ValueError(
            "No sufficiently confident patient object and identifier column "
            "were discovered. Review the source schema mapping first."
        )

    patient_obj, patient_id_column = patient_choice
    patient_rows = _fetch_matching_rows(
        engine,
        patient_obj,
        patient_id_column["column_name"],
        patient_identifier.strip(),
        2,
    )

    if not patient_rows:
        return {
            "found": False,
            "message": "No matching patient record was found.",
            "patient": None,
            "results": [],
            "source_mapping": {
                "patient_object": patient_obj["name"],
                "patient_identifier_column": patient_id_column["column_name"],
            },
        }

    if len(patient_rows) > 1:
        raise ValueError(
            "The discovered patient identifier is not unique. "
            "Patient retrieval requires manual mapping review."
        )

    result_choice = _choose_object(objects, "result")
    if result_choice is None:
        raise ValueError(
            "No sufficiently confident result object was discovered. "
            "Review the source schema mapping before retrieving results."
        )

    result_obj, result_patient_column = result_choice
    result_rows = _fetch_matching_rows(
        engine,
        result_obj,
        result_patient_column["column_name"],
        patient_identifier.strip(),
        limit,
    )

    # Retrieve patient-scoped order/context rows independently. These rows
    # are used only to establish a profile association for otherwise unknown
    # result codes; they are never treated as measured results.
    order_choices = _choose_order_objects(
        objects,
        excluded_object=result_obj,
        max_candidates=12,
    )
    order_records = []
    order_sources = []
    order_context = {
        "available": False,
        "reason": "ORDER_CONTEXT_OBJECT_NOT_DISCOVERED",
        "candidate_objects_considered": 0,
    }

    for order_obj, order_patient_column, order_identifier_columns in order_choices:
        order_rows = _fetch_matching_rows(
            engine,
            order_obj,
            order_patient_column["column_name"],
            patient_identifier.strip(),
            limit,
        )
        normalised_rows = [
            _normalise_row(row, order_obj.get("column_profiles", []))
            for row in order_rows
        ]
        for record in normalised_rows:
            record["order_context_source"] = {
                "schema": order_obj.get("schema"),
                "name": order_obj.get("name"),
            }
        order_records.extend(normalised_rows)
        order_sources.append({
            "object": {
                "schema": order_obj.get("schema"),
                "name": order_obj.get("name"),
            },
            "patient_identifier_column": order_patient_column["column_name"],
            "order_identifier_columns": [
                col.get("column_name") for col in order_identifier_columns
            ],
            "records_retrieved": len(normalised_rows),
            "records_truncated_possible": len(normalised_rows) >= limit,
        })

    if order_sources:
        order_context = {
            "available": bool(order_records),
            "candidate_objects_considered": len(order_sources),
            "sources": order_sources,
            "records_retrieved": len(order_records),
            "records_truncated_possible": any(
                source["records_truncated_possible"] for source in order_sources
            ),
            "reason": None if order_records else "NO_PATIENT_ORDER_CONTEXT_ROWS",
        }

    return {
        "found": True,
        "patient": _normalise_row(
            patient_rows[0], patient_obj.get("column_profiles", [])
        ),
        "results": [
            _normalise_row(row, result_obj.get("column_profiles", []))
            for row in result_rows
        ],
        "order_records": order_records,
        "order_context": order_context,
        "result_count": len(result_rows),
        "result_limit": limit,
        "results_truncated_possible": len(result_rows) >= limit,
        "source_mapping": {
            "patient_object": {
                "schema": patient_obj.get("schema"),
                "name": patient_obj["name"],
                "identifier_column": patient_id_column["column_name"],
                "semantic_confidence": _role_confidence(
                    patient_obj.get("candidate_roles"), "patient"
                ),
            },
            "result_object": {
                "schema": result_obj.get("schema"),
                "name": result_obj["name"],
                "patient_identifier_column": result_patient_column["column_name"],
                "semantic_confidence": _role_confidence(
                    result_obj.get("candidate_roles"), "result"
                ),
            },
        },
        "clinical_interpretation": None,
        "report_status": "DRAFT_PENDING_REVIEW",
        "notice": (
            "Source values are preserved. This response is not a diagnosis "
            "or a clinically approved report."
        ),
    }

from sqlalchemy import text
from sqlalchemy.engine import Engine


def _qualified_table(engine: Engine, schema: str | None, table: str) -> str:
    preparer = engine.dialect.identifier_preparer
    quoted_table = preparer.quote(table)
    if schema:
        return f"{preparer.quote_schema(schema)}.{quoted_table}"
    return quoted_table


def _quoted_column(engine: Engine, column: str) -> str:
    return engine.dialect.identifier_preparer.quote(column)


def analyze_relationship(engine: Engine, candidate: dict) -> dict:
    """Validate a candidate with aggregate-only SQL; never return source values."""
    parent = candidate["parent"]
    child = candidate["child"]

    parent_table = _qualified_table(engine, parent.get("schema"), parent["table"])
    child_table = _qualified_table(engine, child.get("schema"), child["table"])
    parent_column = _quoted_column(engine, parent["column"])
    child_column = _quoted_column(engine, child["column"])

    query = f"""
        SELECT
            (SELECT COUNT(*) FROM {parent_table}
             WHERE {parent_column} IS NOT NULL) AS parent_non_null_rows,
            (SELECT COUNT(DISTINCT {parent_column}) FROM {parent_table}
             WHERE {parent_column} IS NOT NULL) AS parent_distinct_keys,
            (SELECT COUNT(*) FROM {parent_table}
             WHERE {parent_column} IS NULL) AS parent_null_rows,
            (SELECT COUNT(*) FROM {child_table}
             WHERE {child_column} IS NOT NULL) AS child_non_null_rows,
            (SELECT COUNT(DISTINCT {child_column}) FROM {child_table}
             WHERE {child_column} IS NOT NULL) AS child_distinct_keys,
            (SELECT COUNT(*) FROM {child_table}
             WHERE {child_column} IS NULL) AS child_null_rows,
            (SELECT COUNT(DISTINCT c.{child_column})
             FROM {child_table} AS c
             WHERE c.{child_column} IS NOT NULL
               AND EXISTS (
                   SELECT 1 FROM {parent_table} AS p
                   WHERE p.{parent_column} = c.{child_column}
               )) AS matched_child_keys,
            (SELECT COUNT(DISTINCT c.{child_column})
             FROM {child_table} AS c
             WHERE c.{child_column} IS NOT NULL
               AND NOT EXISTS (
                   SELECT 1 FROM {parent_table} AS p
                   WHERE p.{parent_column} = c.{child_column}
               )) AS unmatched_child_keys,
            (SELECT COUNT(*)
             FROM {child_table} AS c
             WHERE c.{child_column} IS NOT NULL
               AND EXISTS (
                   SELECT 1 FROM {parent_table} AS p
                   WHERE p.{parent_column} = c.{child_column}
               )) AS matched_child_rows
    """

    with engine.connect() as connection:
        row = connection.execute(text(query)).mappings().one()

    parent_rows = int(row["parent_non_null_rows"] or 0)
    parent_distinct = int(row["parent_distinct_keys"] or 0)
    parent_nulls = int(row["parent_null_rows"] or 0)
    child_rows = int(row["child_non_null_rows"] or 0)
    child_distinct = int(row["child_distinct_keys"] or 0)
    child_nulls = int(row["child_null_rows"] or 0)
    matched = int(row["matched_child_keys"] or 0)
    unmatched = int(row["unmatched_child_keys"] or 0)
    matched_rows = int(row["matched_child_rows"] or 0)

    parent_unique = parent_rows > 0 and parent_rows == parent_distinct
    key_match_rate = matched / child_distinct if child_distinct else 0.0
    row_match_rate = matched_rows / child_rows if child_rows else 0.0
    parent_null_rate = parent_nulls / (parent_rows + parent_nulls) if (
        parent_rows + parent_nulls
    ) else 0.0
    child_null_rate = child_nulls / (child_rows + child_nulls) if (
        child_rows + child_nulls
    ) else 0.0

    if parent_rows == 0 or child_rows == 0 or child_distinct == 0:
        status = "INSUFFICIENT_DATA"
        relationship_type = "UNKNOWN"
    elif not parent_unique:
        status = "REVIEW_REQUIRED"
        relationship_type = "PARENT_KEY_NOT_UNIQUE"
    elif key_match_rate >= 0.99 and row_match_rate >= 0.99:
        status = "STRONG_CANDIDATE"
        relationship_type = "ONE_TO_MANY_POSSIBLE"
    elif key_match_rate >= 0.80:
        status = "REVIEW_REQUIRED"
        relationship_type = "PARTIAL_MATCH"
    else:
        status = "WEAK_CANDIDATE"
        relationship_type = "LOW_MATCH"

    return {
        "semantic_role": candidate["semantic_role"],
        "parent": {
            "schema": parent.get("schema"),
            "table": parent["table"],
            "column": parent["column"],
            "non_null_rows": parent_rows,
            "distinct_keys": parent_distinct,
            "null_rows": parent_nulls,
            "null_rate": round(parent_null_rate, 4),
            "is_unique": parent_unique,
        },
        "child": {
            "schema": child.get("schema"),
            "table": child["table"],
            "column": child["column"],
            "non_null_rows": child_rows,
            "distinct_keys": child_distinct,
            "null_rows": child_nulls,
            "null_rate": round(child_null_rate, 4),
        },
        "validation": {
            "matched_child_keys": matched,
            "unmatched_child_keys": unmatched,
            "matched_child_rows": matched_rows,
            "key_match_rate": round(key_match_rate, 4),
            "row_match_rate": round(row_match_rate, 4),
            "match_rate": round(key_match_rate, 4),  # backward-compatible
            "relationship_type": relationship_type,
            "status": status,
            "requires_review": True,
        },
        "candidate_score": candidate["candidate_score"],
    }

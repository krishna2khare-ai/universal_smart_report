from __future__ import annotations

import argparse
import json
import os
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

MIGRATION = ROOT / "sql" / "knowledge" / "003_panel_membership_normalization.sql"

CONDITIONALITY = {
    "R": "Required",
    "O": "Optional",
    "C": "Conditional",
    "R-a": "Required with alternatives",
    "Rflx": "Reflex",
    "Rflx-a": "Reflex with alternatives",
}


def classify(raw_value):
    # Preserve the source string exactly. Only exact documented codes are recognised.
    if raw_value is None or raw_value == "":
        return None, "Unspecified in source", "UNSPECIFIED"
    if raw_value in CONDITIONALITY:
        return raw_value, CONDITIONALITY[raw_value], "RECOGNIZED"
    return None, "Unrecognized source value; manual review required", "UNRECOGNIZED"


def parse_payload(raw_notes):
    if raw_notes is None or raw_notes == "":
        return {}
    if isinstance(raw_notes, dict):
        return raw_notes
    try:
        value = json.loads(raw_notes)
    except (TypeError, json.JSONDecodeError) as exc:
        raise ValueError(f"Membership notes is not valid JSON: {exc}") from exc
    if not isinstance(value, dict):
        raise ValueError("Membership notes JSON must be an object.")
    return value


def prepare_rows(rows):
    output = []
    stats = {"RECOGNIZED": 0, "UNSPECIFIED": 0, "UNRECOGNIZED": 0}
    errors = []
    for row in rows:
        try:
            payload = parse_payload(row["notes"])
            raw_code = payload.get("observation_required_in_panel")
            # Do not trim or uppercase: raw source value is preserved for audit.
            normalized_code, description, status = classify(raw_code)
            sequence = payload.get("sequence")
            try:
                sequence_number = int(sequence) if sequence not in (None, "") else None
            except (TypeError, ValueError):
                sequence_number = None
                status = "UNRECOGNIZED"
                description = "Invalid sequence value; manual review required"
            output.append({
                "profile_concept_id": row["profile_concept_id"],
                "test_concept_id": row["test_concept_id"],
                "raw_conditionality_code": raw_code,
                "conditionality_code": normalized_code,
                "conditionality_description": description,
                "conditionality_status": status,
                "sequence_number": sequence_number,
                "entry_type": payload.get("entry_type"),
                "condition_for_inclusion": payload.get("condition_for_inclusion"),
                "allowable_alternative": payload.get("allowable_alternative"),
                "source_file": payload.get("source_file"),
                "source_version": payload.get("source_version"),
                "parent_loinc": payload.get("parent_loinc"),
                "child_loinc": payload.get("child_loinc"),
                "source_payload": payload,
            })
            stats[status] += 1
        except Exception as exc:
            errors.append({
                "profile_concept_id": str(row["profile_concept_id"]),
                "test_concept_id": str(row["test_concept_id"]),
                "error": str(exc),
            })
    return output, stats, errors


def main():
    parser = argparse.ArgumentParser(
        description="Normalize LOINC panel membership details without changing source membership rows."
    )
    parser.add_argument("--apply", action="store_true", help="Write normalized detail rows to PostgreSQL.")
    args = parser.parse_args()

    database_url = os.getenv("KNOWLEDGE_DATABASE_URL", "").strip()
    if not database_url:
        print("ERROR: KNOWLEDGE_DATABASE_URL is not set.", file=sys.stderr)
        return 1

    try:
        import psycopg
        from psycopg.types.json import Jsonb

        with psycopg.connect(database_url) as conn:
            with conn.cursor() as cur:
                cur.execute("""
                    SELECT profile_concept_id, test_concept_id, notes
                    FROM profile_test_memberships
                    ORDER BY profile_concept_id, test_concept_id
                """)
                rows = cur.fetchall()
                column_names = [item.name for item in cur.description]
                source_rows = [dict(zip(column_names, row)) for row in rows]
                prepared, stats, errors = prepare_rows(source_rows)

                print("LOINC PANEL MEMBERSHIP NORMALIZATION")
                print(f"Membership rows scanned : {len(source_rows)}")
                print(f"Prepared detail rows    : {len(prepared)}")
                print(f"Recognized codes        : {stats['RECOGNIZED']}")
                print(f"Unspecified codes       : {stats['UNSPECIFIED']}")
                print(f"Unrecognized values     : {stats['UNRECOGNIZED']}")
                print(f"Parsing errors          : {len(errors)}")
                for code, meaning in CONDITIONALITY.items():
                    count = sum(1 for item in prepared if item["raw_conditionality_code"] == code)
                    print(f"  {code:<7} {meaning:<34} {count}")
                anomalies = [
                    item for item in prepared
                    if item["conditionality_status"] == "UNRECOGNIZED"
                ]
                for item in anomalies[:20]:
                    print(
                        "REVIEW:",
                        f"raw={item['raw_conditionality_code']!r}",
                        f"parent={item['parent_loinc']}",
                        f"child={item['child_loinc']}",
                    )
                if errors:
                    for error in errors[:10]:
                        print("ERROR:", json.dumps(error, default=str))

                if not args.apply:
                    print("Mode                    : DRY RUN (no normalized rows written)")
                    return 0

                if errors:
                    print("Apply blocked: resolve parsing errors before writing.", file=sys.stderr)
                    return 2

                # Schema migration is applied only when the user explicitly opts in.
                cur.execute(MIGRATION.read_text(encoding="utf-8"))

                for item in prepared:
                    cur.execute("""
                        INSERT INTO profile_test_membership_details (
                            profile_concept_id, test_concept_id,
                            raw_conditionality_code, conditionality_code,
                            conditionality_description, conditionality_status,
                            sequence_number, entry_type, condition_for_inclusion,
                            allowable_alternative, source_file, source_version,
                            parent_loinc, child_loinc, source_payload,
                            normalization_version, normalized_at
                        ) VALUES (
                            %(profile_concept_id)s, %(test_concept_id)s,
                            %(raw_conditionality_code)s, %(conditionality_code)s,
                            %(conditionality_description)s, %(conditionality_status)s,
                            %(sequence_number)s, %(entry_type)s, %(condition_for_inclusion)s,
                            %(allowable_alternative)s, %(source_file)s, %(source_version)s,
                            %(parent_loinc)s, %(child_loinc)s, %(source_payload)s,
                            '1.0', NOW()
                        )
                        ON CONFLICT (profile_concept_id, test_concept_id) DO UPDATE SET
                            raw_conditionality_code = EXCLUDED.raw_conditionality_code,
                            conditionality_code = EXCLUDED.conditionality_code,
                            conditionality_description = EXCLUDED.conditionality_description,
                            conditionality_status = EXCLUDED.conditionality_status,
                            sequence_number = EXCLUDED.sequence_number,
                            entry_type = EXCLUDED.entry_type,
                            condition_for_inclusion = EXCLUDED.condition_for_inclusion,
                            allowable_alternative = EXCLUDED.allowable_alternative,
                            source_file = EXCLUDED.source_file,
                            source_version = EXCLUDED.source_version,
                            parent_loinc = EXCLUDED.parent_loinc,
                            child_loinc = EXCLUDED.child_loinc,
                            source_payload = EXCLUDED.source_payload,
                            normalization_version = EXCLUDED.normalization_version,
                            normalized_at = NOW()
                    """, {**item, "source_payload": Jsonb(item["source_payload"])})

                cur.execute("""
                    INSERT INTO knowledge_ingestion_runs
                    (run_type, status, records_seen, records_created, records_updated, errors, metadata, completed_at)
                    VALUES (
                        'LOINC_PANEL_MEMBERSHIP_NORMALIZATION',
                        'COMPLETED', %s, %s, 0, '[]'::jsonb,
                        %s, NOW()
                    )
                """, (
                    len(source_rows), len(prepared),
                    Jsonb({
                        "normalization_version": "1.0",
                        "recognized": stats["RECOGNIZED"],
                        "unspecified": stats["UNSPECIFIED"],
                        "unrecognized": stats["UNRECOGNIZED"],
                        "source_memberships_modified": False,
                    }),
                ))
            conn.commit()

        print("Database write          : COMPLETED")
        print("Original memberships    : UNCHANGED")
        print("Normalized rows         :", len(prepared))
        print("Review statuses         : UNCHANGED")
        print("Embeddings              : NOT CREATED")
        return 0

    except Exception as exc:
        print(f"Normalization failed: {type(exc).__name__}: {exc}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())

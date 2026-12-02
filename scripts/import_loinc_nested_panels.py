from __future__ import annotations

import argparse
import csv
import json
import os
import sys
from collections import Counter
from pathlib import Path

import psycopg
from psycopg.types.json import Jsonb

DEFAULT_INPUT = Path("data/reference/loinc/AccessoryFiles/PanelsAndForms/PanelsAndForms.csv")
SOURCE_KEY = "loinc_2_83"


def build_parser():
    parser = argparse.ArgumentParser(
        description="Import explicit LOINC nested panel-to-panel relationships."
    )
    parser.add_argument("--input", type=Path, default=DEFAULT_INPUT)
    parser.add_argument("--apply", action="store_true")
    parser.add_argument("--limit", type=int, default=None)
    return parser


def load_nested_rows(path: Path, limit: int | None):
    if not path.exists():
        raise FileNotFoundError(f"PanelsAndForms.csv not found: {path}")
    rows = []
    with path.open("r", encoding="utf-8-sig", newline="") as handle:
        reader = csv.DictReader(handle)
        required = {"ParentId", "ParentLoinc", "ParentName", "ID", "SEQUENCE", "Loinc", "LoincName"}
        missing = required - set(reader.fieldnames or [])
        if missing:
            raise ValueError(f"Missing required columns: {sorted(missing)}")
        for row in reader:
            parent_code = (row.get("ParentLoinc") or "").strip()
            child_code = (row.get("Loinc") or "").strip()
            if not parent_code or not child_code or parent_code == child_code:
                continue
            rows.append({
                "parent_loinc": parent_code,
                "parent_name": (row.get("ParentName") or "").strip(),
                "child_loinc": child_code,
                "child_name": (row.get("LoincName") or "").strip(),
                "parent_id": (row.get("ParentId") or "").strip(),
                "row_id": (row.get("ID") or "").strip(),
                "sequence": (row.get("SEQUENCE") or "").strip(),
                "entry_type": (row.get("EntryType") or "").strip() or None,
                "observation_required": (row.get("ObservationRequiredInPanel") or "").strip() or None,
                "condition": (row.get("ConditionForInclusion") or "").strip() or None,
                "allowable_alternative": (row.get("AllowableAlternative") or "").strip() or None,
            })
            if limit is not None and len(rows) >= limit:
                break
    return rows


def load_profile_map(conn):
    result = {}
    rows = conn.execute("""
        SELECT profile_concept_id, properties->>'loinc_code', canonical_name
        FROM laboratory_profile_concepts
        WHERE properties ? 'loinc_code'
    """).fetchall()
    for profile_id, code, name in rows:
        if code:
            result[code] = (profile_id, name)
    return result


def resolve_nested(rows, profiles):
    matched = []
    counts = Counter()
    for row in rows:
        parent = profiles.get(row["parent_loinc"])
        child = profiles.get(row["child_loinc"])
        if not parent:
            counts["parent_profile_not_found"] += 1
            continue
        if not child:
            counts["child_profile_not_found"] += 1
            continue
        if parent[0] == child[0]:
            counts["self_relationship_skipped"] += 1
            continue
        matched.append((row, parent, child))
        counts["matched_nested_profile_edge"] += 1
    return matched, counts


def check_table(conn):
    exists = conn.execute("""
        SELECT to_regclass('public.profile_profile_memberships')
    """).fetchone()[0]
    if not exists:
        raise RuntimeError(
            "profile_profile_memberships table is missing. "
            "Run sql/knowledge/002_nested_profile_memberships.sql in pgAdmin first."
        )


def get_source_id(conn):
    row = conn.execute(
        "SELECT source_id FROM knowledge_sources WHERE source_key=%s AND is_active=TRUE",
        (SOURCE_KEY,),
    ).fetchone()
    if not row:
        raise RuntimeError(f"Active knowledge source '{SOURCE_KEY}' not found.")
    return row[0]


def apply_rows(conn, source_id, matched, input_path, rows_seen, limit):
    run_id = conn.execute("""
        INSERT INTO knowledge_ingestion_runs
            (source_id, run_type, status, started_at, records_seen,
             records_created, records_updated, records_skipped, errors, metadata)
        VALUES (%s, 'LOINC_NESTED_PANEL_IMPORT', 'STARTED', now(),
                %s, 0, 0, 0, '[]'::jsonb, %s)
        RETURNING ingestion_run_id
    """, (
        source_id,
        rows_seen,
        Jsonb({
            "source_file": str(input_path.resolve()),
            "source_version": "2.83",
            "source_key": SOURCE_KEY,
            "relationship_source": "LOINC PanelsAndForms.csv",
            "relationship_semantics": "ParentLoinc -> nested child Loinc panel",
            "limit": limit,
            "review_status": "PENDING_REVIEW",
        }),
    )).fetchone()[0]

    created = skipped = 0
    errors = []
    for row, parent, child in matched:
        notes = {
            "source_file": "PanelsAndForms.csv",
            "source_version": "LOINC 2.83",
            "parent_loinc": row["parent_loinc"],
            "parent_name": row["parent_name"],
            "child_loinc": row["child_loinc"],
            "child_name": row["child_name"],
            "parent_id": row["parent_id"],
            "row_id": row["row_id"],
            "sequence": row["sequence"],
            "entry_type": row["entry_type"],
            "observation_required_in_panel": row["observation_required"],
            "condition_for_inclusion": row["condition"],
            "allowable_alternative": row["allowable_alternative"],
            "relationship_basis": "EXPLICIT_LOINC_PANELS_AND_FORMS_PARENT_CHILD",
        }
        try:
            with conn.transaction():
                inserted = conn.execute("""
                    INSERT INTO profile_profile_memberships
                        (parent_profile_id, child_profile_id, membership_source_id,
                         sequence_number, membership_confidence, review_status, notes)
                    VALUES (%s, %s, %s, %s, 0.950, 'PENDING_REVIEW', %s)
                    ON CONFLICT (parent_profile_id, child_profile_id, membership_source_id)
                    DO NOTHING
                    RETURNING profile_profile_membership_id
                """, (
                    parent[0],
                    child[0],
                    source_id,
                    int(row["sequence"]) if row["sequence"].isdigit() else None,
                    Jsonb(notes),
                )).fetchone()
                if inserted:
                    created += 1
                else:
                    skipped += 1
        except Exception as exc:
            errors.append({
                "parent_loinc": row["parent_loinc"],
                "child_loinc": row["child_loinc"],
                "error": str(exc),
            })

    status = "COMPLETED_WITH_WARNINGS" if errors else "COMPLETED"
    conn.execute("""
        UPDATE knowledge_ingestion_runs
        SET status=%s, completed_at=now(), records_seen=%s,
            records_created=%s, records_updated=0, records_skipped=%s, errors=%s
        WHERE ingestion_run_id=%s
    """, (status, rows_seen, created, skipped + len(errors), Jsonb(errors), run_id))
    return run_id, created, skipped, errors


def main():
    args = build_parser().parse_args()
    rows = load_nested_rows(args.input, args.limit)
    database_url = os.getenv("KNOWLEDGE_DATABASE_URL")
    if not database_url:
        raise ValueError("KNOWLEDGE_DATABASE_URL is not set.")

    with psycopg.connect(database_url) as conn:
        check_table(conn)
        profiles = load_profile_map(conn)
        matched, counts = resolve_nested(rows, profiles)

        print("LOINC NESTED PANEL IMPORT SUMMARY")
        print(f"Source rows examined (excluding self/root rows): {len(rows)}")
        print(f"LOINC profile concepts available: {len(profiles)}")
        print(f"Matched nested profile relationships: {len(matched)}")
        for key, value in sorted(counts.items()):
            print(f"{key}: {value}")
        print("New relationship review status: PENDING_REVIEW")
        print("Relationship confidence: 0.95 (explicit terminology hierarchy; local review still required)")

        if not args.apply:
            print("Mode: DRY RUN (no database writes)")
            print("To import matched nested relationships, rerun with --apply")
            return

        source_id = get_source_id(conn)
        run_id, created, skipped, errors = apply_rows(
            conn, source_id, matched, args.input, len(rows), args.limit
        )
        print(f"Nested profile relationships created: {created}")
        print(f"Existing relationships skipped: {skipped}")
        print(f"Row errors: {len(errors)}")
        print(f"Ingestion run ID: {run_id}")
        print(f"Status: {'COMPLETED_WITH_WARNINGS' if errors else 'COMPLETED'}")
        for error in errors[:10]:
            print(json.dumps(error, ensure_ascii=False))


if __name__ == "__main__":
    try:
        main()
    except Exception as exc:
        print(f"LOINC nested panel import failed: {type(exc).__name__}: {exc}", file=sys.stderr)
        sys.exit(1)

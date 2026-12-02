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

DEFAULT_INPUT = Path(
    "data/reference/loinc/AccessoryFiles/PanelsAndForms/PanelsAndForms.csv"
)
SOURCE_KEY = "loinc_2_83"
REQUIRED_COLUMNS = {"ParentId", "ParentLoinc", "ParentName", "ID", "SEQUENCE", "Loinc", "LoincName"}


def args_parser():
    p = argparse.ArgumentParser(
        description="Import LOINC PanelsAndForms parent-to-test memberships."
    )
    p.add_argument("--input", type=Path, default=DEFAULT_INPUT)
    p.add_argument("--apply", action="store_true", help="Write memberships and audit record.")
    p.add_argument("--limit", type=int, default=None)
    return p


def load_rows(path: Path, limit: int | None):
    if not path.exists():
        raise FileNotFoundError(
            f"PanelsAndForms.csv not found at {path}. Use --input with its actual path."
        )
    rows = []
    with path.open("r", encoding="utf-8-sig", newline="") as f:
        reader = csv.DictReader(f)
        missing = REQUIRED_COLUMNS - set(reader.fieldnames or [])
        if missing:
            raise ValueError(f"Missing required columns: {sorted(missing)}")
        for row in reader:
            parent_code = (row.get("ParentLoinc") or "").strip()
            child_code = (row.get("Loinc") or "").strip()
            if not parent_code or not child_code:
                continue
            # Root/self rows identify the panel itself, not a membership.
            if parent_code == child_code:
                continue
            rows.append({
                "parent_id": (row.get("ParentId") or "").strip(),
                "parent_loinc": parent_code,
                "parent_name": (row.get("ParentName") or "").strip(),
                "row_id": (row.get("ID") or "").strip(),
                "sequence": (row.get("SEQUENCE") or "").strip(),
                "child_loinc": child_code,
                "child_name": (row.get("LoincName") or "").strip(),
                "entry_type": (row.get("EntryType") or "").strip() or None,
                "observation_required": (row.get("ObservationRequiredInPanel") or "").strip() or None,
                "condition": (row.get("ConditionForInclusion") or "").strip() or None,
                "allowable_alternative": (row.get("AllowableAlternative") or "").strip() or None,
            })
            if limit is not None and len(rows) >= limit:
                break
    return rows


def get_source_id(conn):
    row = conn.execute(
        "SELECT source_id FROM knowledge_sources WHERE source_key=%s AND is_active=TRUE",
        (SOURCE_KEY,),
    ).fetchone()
    if not row:
        raise RuntimeError(f"Active source '{SOURCE_KEY}' not found in knowledge_sources.")
    return row[0]


def load_concept_maps(conn):
    profiles = {}
    for profile_id, code, name in conn.execute(
        """
        SELECT profile_concept_id, properties->>'loinc_code', canonical_name
        FROM laboratory_profile_concepts
        WHERE properties ? 'loinc_code'
        """
    ).fetchall():
        if code:
            profiles[code] = (profile_id, name)

    tests = {}
    for test_id, code, name in conn.execute(
        """
        SELECT test_concept_id, loinc_code, canonical_name
        FROM laboratory_test_concepts
        WHERE loinc_code IS NOT NULL
        """
    ).fetchall():
        if code:
            tests[code] = (test_id, name)
    return profiles, tests


def analyse(rows, profiles, tests):
    matched = []
    counts = Counter()
    for row in rows:
        parent = profiles.get(row["parent_loinc"])
        child = tests.get(row["child_loinc"])
        child_profile = profiles.get(row["child_loinc"])

        if not parent:
            counts["parent_profile_not_found"] += 1
            continue
        if child:
            matched.append((row, parent, child))
            counts["matched_parent_to_test"] += 1
        elif child_profile:
            counts["nested_panel_child_not_representable_in_membership_table"] += 1
        else:
            counts["child_test_concept_not_found"] += 1
    return matched, counts


def run_import(conn, source_id, matched, input_path, rows_seen, limit):
    run_id = conn.execute(
        """
        INSERT INTO knowledge_ingestion_runs
            (source_id, run_type, status, started_at, records_seen,
             records_created, records_updated, records_skipped, errors, metadata)
        VALUES (%s, 'LOINC_PANEL_MEMBERSHIP_IMPORT', 'STARTED', now(),
                %s, 0, 0, 0, '[]'::jsonb, %s)
        RETURNING ingestion_run_id
        """,
        (
            source_id,
            rows_seen,
            Jsonb({
                "source_file": str(input_path.resolve()),
                "source_version": "2.83",
                "source_key": SOURCE_KEY,
                "relationship_source": "LOINC PanelsAndForms.csv",
                "relationship_semantics": "ParentLoinc -> Loinc",
                "limit": limit,
                "review_policy": "PENDING_REVIEW",
                "nested_panel_edges": "not inserted; target table links profiles to tests only",
            }),
        ),
    ).fetchone()[0]

    created = skipped = 0
    errors = []
    for row, parent, child in matched:
        profile_id, _ = parent
        test_id, _ = child
        notes_data = {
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
                exists = conn.execute(
                    """
                    SELECT 1 FROM profile_test_memberships
                    WHERE profile_concept_id=%s AND test_concept_id=%s
                    LIMIT 1
                    """,
                    (profile_id, test_id),
                ).fetchone()
                if exists:
                    skipped += 1
                    continue
                conn.execute(
                    """
                    INSERT INTO profile_test_memberships
                        (profile_concept_id, test_concept_id, membership_source_id,
                         membership_confidence, review_status, notes)
                    VALUES (%s, %s, %s, %s, 'PENDING_REVIEW', %s)
                    """,
                    (
                        profile_id, test_id, source_id, 0.95,
                        json.dumps(notes_data, ensure_ascii=False),
                    ),
                )
                created += 1
        except Exception as exc:
            errors.append({
                "parent_loinc": row["parent_loinc"],
                "child_loinc": row["child_loinc"],
                "error": str(exc),
            })

    status = "COMPLETED_WITH_WARNINGS" if errors else "COMPLETED"
    conn.execute(
        """
        UPDATE knowledge_ingestion_runs
        SET status=%s, completed_at=now(), records_seen=%s,
            records_created=%s, records_updated=0, records_skipped=%s, errors=%s
        WHERE ingestion_run_id=%s
        """,
        (status, rows_seen, created, skipped + len(errors), Jsonb(errors), run_id),
    )
    return run_id, created, skipped, errors


def main():
    args = args_parser().parse_args()
    rows = load_rows(args.input, args.limit)
    database_url = os.getenv("KNOWLEDGE_DATABASE_URL")
    if not database_url:
        raise ValueError("KNOWLEDGE_DATABASE_URL is not set.")

    with psycopg.connect(database_url) as conn:
        source_id = get_source_id(conn)
        profiles, tests = load_concept_maps(conn)
        matched, counts = analyse(rows, profiles, tests)

        print("LOINC PANEL MEMBERSHIP IMPORT SUMMARY")
        print(f"Source rows examined (excluding self/root rows): {len(rows)}")
        print(f"LOINC profile concepts available: {len(profiles)}")
        print(f"LOINC test concepts available: {len(tests)}")
        print(f"Explicit parent-to-test memberships matched: {len(matched)}")
        for key, value in sorted(counts.items()):
            print(f"{key}: {value}")
        print("New membership review status: PENDING_REVIEW")
        print("Membership confidence: 0.95 (explicit source relationship; still requires local review)")
        print("Nested panel edges inserted: 0 (not representable in current profile_test_memberships schema)")

        if not args.apply:
            print("Mode: DRY RUN (no database writes)")
            print("To import matched memberships, rerun with --apply")
            return

        run_id, created, skipped, errors = run_import(
            conn, source_id, matched, args.input, len(rows), args.limit
        )
        print(f"Memberships created: {created}")
        print(f"Existing memberships skipped: {skipped}")
        print(f"Row errors: {len(errors)}")
        print(f"Ingestion run ID: {run_id}")
        print(f"Status: {'COMPLETED_WITH_WARNINGS' if errors else 'COMPLETED'}")
        if errors:
            for error in errors[:10]:
                print(json.dumps(error, ensure_ascii=False))


if __name__ == "__main__":
    try:
        main()
    except Exception as exc:
        print(f"LOINC panel membership import failed: {type(exc).__name__}: {exc}", file=sys.stderr)
        sys.exit(1)

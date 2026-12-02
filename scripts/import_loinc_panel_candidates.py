from __future__ import annotations

import argparse
import csv
import json
import os
import sys
from collections import Counter
from datetime import datetime, timezone
from pathlib import Path

import psycopg
from psycopg.types.json import Jsonb


DEFAULT_INPUT = Path("data/processed/loinc_tests.csv")
SOURCE_KEY = "loinc_2_83"

# Conservative starting set: laboratory-oriented LOINC panel classes.
# These are candidates only. Every imported profile remains PENDING_REVIEW.
DEFAULT_CLASSES = {
    "PANEL.ABXBACT",
    "PANEL.ALLERGY",
    "PANEL.BLDBK",
    "PANEL.BLDBK.GENOTYPE",
    "PANEL.CHEM",
    "PANEL.COAG",
    "PANEL.DRUG/TOX",
    "PANEL.HEM/BC",
    "PANEL.HLA",
    "PANEL.HNA",
    "PANEL.HPA",
    "PANEL.MICRO",
    "PANEL.MOLPATH",
    "PANEL.MOLPATH.PHARMG",
    "PANEL.PATH",
    "PANEL.SERO",
    "PANEL.UA",
    "PANEL.VACCIN",
    "PANEL.VITALS",
}


def parse_args():
    parser = argparse.ArgumentParser(
        description="Discover/import conservative LOINC laboratory panel candidates."
    )
    parser.add_argument("--input", type=Path, default=DEFAULT_INPUT)
    parser.add_argument(
        "--classes",
        default=",".join(sorted(DEFAULT_CLASSES)),
        help="Comma-separated exact LOINC CLASS values to include.",
    )
    parser.add_argument(
        "--apply",
        action="store_true",
        help="Write candidates to PostgreSQL. Without this flag, runs as dry-run.",
    )
    parser.add_argument("--limit", type=int, default=None)
    return parser.parse_args()


def load_candidates(path: Path, classes: set[str], limit: int | None):
    if not path.exists():
        raise FileNotFoundError(f"LOINC input file not found: {path}")

    candidates = []
    class_counts = Counter()
    total_panel_rows = 0
    with path.open("r", encoding="utf-8-sig", newline="") as f:
        reader = csv.DictReader(f)
        required = {"LOINC_NUM", "LONG_COMMON_NAME", "CLASS", "catalogue_scope_status"}
        missing = required - set(reader.fieldnames or [])
        if missing:
            raise ValueError(f"Missing required CSV columns: {sorted(missing)}")

        for row in reader:
            cls = (row.get("CLASS") or "").strip()
            if not cls.startswith("PANEL."):
                continue
            total_panel_rows += 1
            if cls not in classes:
                continue

            code = (row.get("LOINC_NUM") or "").strip()
            name = (row.get("LONG_COMMON_NAME") or row.get("SHORTNAME") or "").strip()
            if not code or not name:
                continue

            class_counts[cls] += 1
            candidates.append({
                "loinc_code": code,
                "canonical_name": name,
                "loinc_class": cls,
                "catalogue_scope_status": (row.get("catalogue_scope_status") or "").strip(),
                "short_name": (row.get("SHORTNAME") or "").strip() or None,
                "component": (row.get("COMPONENT") or "").strip() or None,
                "property": (row.get("PROPERTY") or "").strip() or None,
                "time_aspect": (row.get("TIME_ASPCT") or "").strip() or None,
                "system": (row.get("SYSTEM") or "").strip() or None,
                "scale_type": (row.get("SCALE_TYP") or "").strip() or None,
                "method_type": (row.get("METHOD_TYP") or "").strip() or None,
            })

    # Stable de-duplication by LOINC code.
    unique = {}
    for item in candidates:
        unique.setdefault(item["loinc_code"], item)
    candidates = list(unique.values())

    if limit is not None:
        candidates = candidates[:limit]

    return total_panel_rows, candidates, class_counts


def get_source_id(conn):
    row = conn.execute(
        "SELECT source_id FROM knowledge_sources WHERE source_key = %s AND is_active = TRUE",
        (SOURCE_KEY,),
    ).fetchone()
    if not row:
        raise RuntimeError(
            f"Active knowledge source '{SOURCE_KEY}' was not found. "
            "Check the LOINC source registration before importing."
        )
    return row[0]


def run_import(conn, source_id, candidates, metadata):
    run_id = conn.execute(
        """
        INSERT INTO knowledge_ingestion_runs
            (source_id, run_type, status, started_at, records_seen,
             records_created, records_updated, records_skipped, errors, metadata)
        VALUES (%s, 'LOINC_PANEL_CANDIDATE_IMPORT', 'STARTED', now(),
                %s, 0, 0, 0, '[]'::jsonb, %s)
        RETURNING ingestion_run_id
        """,
        (source_id, len(candidates), Jsonb(metadata)),
    ).fetchone()[0]

    created = updated = skipped = 0
    errors = []

    for item in candidates:
        try:
            # Savepoint keeps the outer ingestion transaction usable if one row fails.
            with conn.transaction():
                props = {
                    "loinc_code": item["loinc_code"],
                    "loinc_class": item["loinc_class"],
                    "source_key": SOURCE_KEY,
                    "source_version": "2.83",
                    "catalogue_scope_status": item["catalogue_scope_status"],
                    "classification_basis": "CONSERVATIVE_EXACT_CLASS_ALLOWLIST",
                    "review_note": (
                        "LOINC panel candidate only. Not approved as a local laboratory "
                        "profile. Verify intended use and panel membership before approval."
                    ),
                    "loinc_attributes": {
                        "component": item["component"],
                        "property": item["property"],
                        "time_aspect": item["time_aspect"],
                        "system": item["system"],
                        "scale_type": item["scale_type"],
                        "method_type": item["method_type"],
                    },
                }
                if item["short_name"]:
                    props["short_name"] = item["short_name"]

                existing = conn.execute(
                    """
                    SELECT profile_concept_id
                    FROM laboratory_profile_concepts
                    WHERE properties->>'loinc_code' = %s
                    LIMIT 1
                    """,
                    (item["loinc_code"],),
                ).fetchone()

                if existing:
                    # Refresh terminology metadata but preserve the human review decision.
                    conn.execute(
                        """
                        UPDATE laboratory_profile_concepts
                        SET canonical_name = %s,
                            category = 'LOINC_PANEL_CANDIDATE',
                            properties = properties || %s,
                            updated_at = now()
                        WHERE profile_concept_id = %s
                        """,
                        (item["canonical_name"], Jsonb(props), existing[0]),
                    )
                    updated += 1
                else:
                    conn.execute(
                        """
                        INSERT INTO laboratory_profile_concepts
                            (canonical_name, description, category, synonyms,
                             properties, review_status)
                        VALUES (%s, %s, 'LOINC_PANEL_CANDIDATE', %s, %s, 'PENDING_REVIEW')
                        """,
                        (
                            item["canonical_name"],
                            "LOINC panel candidate; local laboratory profile applicability requires review.",
                            Jsonb([item["short_name"]] if item["short_name"] else []),
                            Jsonb(props),
                        ),
                    )
                    created += 1
        except Exception as exc:
            errors.append({"loinc_code": item["loinc_code"], "error": str(exc)})
            skipped += 1

    status = "COMPLETED_WITH_WARNINGS" if errors else "COMPLETED"
    conn.execute(
        """
        UPDATE knowledge_ingestion_runs
        SET status = %s, completed_at = now(),
            records_seen = %s, records_created = %s,
            records_updated = %s, records_skipped = %s, errors = %s
        WHERE ingestion_run_id = %s
        """,
        (
            status, len(candidates), created, updated, skipped,
            Jsonb(errors), run_id,
        ),
    )
    return run_id, created, updated, skipped, errors


def main():
    args = parse_args()
    classes = {x.strip() for x in args.classes.split(",") if x.strip()}
    total_panels, candidates, class_counts = load_candidates(args.input, classes, args.limit)

    print("LOINC PANEL CANDIDATE IMPORT SUMMARY")
    print(f"Total PANEL.* rows in source: {total_panels}")
    print(f"Exact classes selected: {len(classes)}")
    print(f"Candidates selected (deduplicated): {len(candidates)}")
    print("Selected class counts:")
    for cls, count in sorted(class_counts.items()):
        print(f"  {cls}: {count}")
    print("Review status for new profiles: PENDING_REVIEW")
    print("Memberships created: 0 (no authoritative panel-component source used)")
    print("Embeddings: NOT CREATED")

    if not args.apply:
        print("Mode: DRY RUN (no database writes)")
        print("To import, rerun with --apply")
        return

    database_url = os.getenv("KNOWLEDGE_DATABASE_URL")
    if not database_url:
        raise ValueError("KNOWLEDGE_DATABASE_URL is not set.")

    metadata = {
        "source_file": str(args.input.resolve()),
        "source_version": "2.83",
        "source_key": SOURCE_KEY,
        "classification_basis": "CONSERVATIVE_EXACT_CLASS_ALLOWLIST",
        "selected_classes": sorted(classes),
        "limit": args.limit,
        "membership_imported": False,
    }

    with psycopg.connect(database_url) as conn:
        source_id = get_source_id(conn)
        run_id, created, updated, skipped, errors = run_import(
            conn, source_id, candidates, metadata
        )
        print(f"Database profiles created: {created}")
        print(f"Database profiles updated: {updated}")
        print(f"Records skipped: {skipped}")
        print(f"Ingestion run ID: {run_id}")
        print(f"Status: {'COMPLETED_WITH_WARNINGS' if errors else 'COMPLETED'}")
        if errors:
            print("First errors:")
            for error in errors[:10]:
                print(json.dumps(error, ensure_ascii=False))


if __name__ == "__main__":
    try:
        main()
    except Exception as exc:
        print(f"LOINC panel candidate import failed: {type(exc).__name__}: {exc}", file=sys.stderr)
        sys.exit(1)

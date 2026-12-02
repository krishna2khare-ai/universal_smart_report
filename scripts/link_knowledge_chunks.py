from __future__ import annotations

import argparse
import json
import os
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))


def read_jsonl(path: Path):
    rows = []
    with path.open("r", encoding="utf-8") as f:
        for n, line in enumerate(f, 1):
            if not line.strip():
                continue
            try:
                row = json.loads(line)
            except json.JSONDecodeError as exc:
                raise ValueError(f"Invalid JSONL line {n}: {exc}") from exc
            if not isinstance(row, dict):
                raise ValueError(f"Line {n} must be a JSON object.")
            rows.append(row)
    return rows


def validate_rows(rows):
    allowed_types = {"TEST", "PROFILE"}
    allowed_links = {
        "TEST": {"ABOUT", "RELATED", "PREPARATION", "INTERPRETATION", "LIMITATION"},
        "PROFILE": {"ABOUT", "RELATED", "COMPONENTS", "INTERPRETATION"},
    }
    for i, row in enumerate(rows, 1):
        required = {"chunk_id", "target_type", "link_type", "confidence"}
        missing = required - set(row)
        extra = set(row) - (required | {"loinc_code", "profile_concept_id"})
        if missing or extra:
            raise ValueError(f"Record {i}: missing={sorted(missing)}, unexpected={sorted(extra)}")
        typ = str(row["target_type"]).upper()
        if typ not in allowed_types:
            raise ValueError(f"Record {i}: target_type must be TEST or PROFILE.")
        row["target_type"] = typ
        if row["link_type"] not in allowed_links[typ]:
            raise ValueError(f"Record {i}: invalid link_type for {typ}.")
        try:
            confidence = float(row["confidence"])
        except (TypeError, ValueError):
            raise ValueError(f"Record {i}: confidence must be numeric.")
        if not 0 <= confidence <= 1:
            raise ValueError(f"Record {i}: confidence must be between 0 and 1.")
        if typ == "TEST":
            if not row.get("loinc_code") or row.get("profile_concept_id"):
                raise ValueError(f"Record {i}: TEST links require loinc_code only.")
        else:
            if not row.get("profile_concept_id") or row.get("loinc_code"):
                raise ValueError(f"Record {i}: PROFILE links require profile_concept_id only.")
    return rows


def main():
    p = argparse.ArgumentParser(description="Create explicit, pending-review links from knowledge chunks to canonical concepts.")
    p.add_argument("--input", required=True, help="JSONL file with explicit chunk-to-concept links.")
    p.add_argument("--dry-run", action="store_true")
    args = p.parse_args()
    try:
        rows = validate_rows(read_jsonl(Path(args.input)))
        print("KNOWLEDGE CHUNK LINK VALIDATION")
        print(f"Links supplied : {len(rows)}")
        print(f"Test links     : {sum(r['target_type']=='TEST' for r in rows)}")
        print(f"Profile links  : {sum(r['target_type']=='PROFILE' for r in rows)}")
        print("Review status  : PENDING_REVIEW")
        if args.dry_run:
            print("Mode           : DRY RUN (no database writes)")
            return 0

        url = os.getenv("KNOWLEDGE_DATABASE_URL", "").strip()
        if not url:
            raise ValueError("KNOWLEDGE_DATABASE_URL is not set.")
        import psycopg
        inserted = 0
        skipped = 0
        errors = []
        with psycopg.connect(url) as conn:
            with conn.cursor() as cur:
                for i, row in enumerate(rows, 1):
                    cur.execute("""
                        SELECT c.chunk_id, c.content_use_allowed, d.content_use_allowed,
                               d.review_status, d.content_use_policy
                        FROM knowledge_chunks c
                        JOIN knowledge_documents d ON d.document_id = c.document_id
                        WHERE c.chunk_id = %s
                    """, (row["chunk_id"],))
                    chunk = cur.fetchone()
                    if not chunk:
                        errors.append({"record": i, "error": "CHUNK_NOT_FOUND"})
                        continue
                    chunk_id, chunk_allowed, doc_allowed, doc_status, policy = chunk
                    if not chunk_allowed or not doc_allowed or policy not in (
                        "SHORT_EXCERPT", "FULL_TEXT_ALLOWED", "INTERNAL_LICENSED"
                    ):
                        errors.append({"record": i, "error": "CONTENT_NOT_AUTHORIZED_FOR_REUSE"})
                        continue
                    if row["target_type"] == "TEST":
                        cur.execute("""
                            SELECT test_concept_id FROM laboratory_test_concepts
                            WHERE loinc_code = %s
                        """, (row["loinc_code"],))
                        target = cur.fetchone()
                        if not target:
                            errors.append({"record": i, "error": "LOINC_TEST_NOT_FOUND"})
                            continue
                        cur.execute("""
                            INSERT INTO knowledge_chunk_test_links
                            (chunk_id, test_concept_id, link_type, confidence, review_status)
                            VALUES (%s,%s,%s,%s,'PENDING_REVIEW')
                            ON CONFLICT (chunk_id, test_concept_id, link_type) DO NOTHING
                        """, (chunk_id, target[0], row["link_type"], float(row["confidence"])))
                    else:
                        cur.execute("""
                            SELECT profile_concept_id FROM laboratory_profile_concepts
                            WHERE profile_concept_id = %s
                        """, (row["profile_concept_id"],))
                        target = cur.fetchone()
                        if not target:
                            errors.append({"record": i, "error": "PROFILE_NOT_FOUND"})
                            continue
                        cur.execute("""
                            INSERT INTO knowledge_chunk_profile_links
                            (chunk_id, profile_concept_id, link_type, confidence, review_status)
                            VALUES (%s,%s,%s,%s,'PENDING_REVIEW')
                            ON CONFLICT (chunk_id, profile_concept_id, link_type) DO NOTHING
                        """, (chunk_id, target[0], row["link_type"], float(row["confidence"])))
                    if cur.rowcount:
                        inserted += 1
                    else:
                        skipped += 1
                cur.execute("""
                    INSERT INTO knowledge_ingestion_runs
                    (run_type, status, records_seen, records_created, records_skipped, errors, metadata, completed_at)
                    VALUES ('KNOWLEDGE_CHUNK_CONCEPT_LINKING', %s, %s, %s, %s, %s, %s, NOW())
                """, (
                    "COMPLETED_WITH_WARNINGS" if errors else "COMPLETED",
                    len(rows), inserted, skipped, json.dumps(errors),
                    json.dumps({"review_status": "PENDING_REVIEW", "embedding_created": False})
                ))
            conn.commit()
        print("Database write : COMPLETED")
        print(f"Links inserted : {inserted}")
        print(f"Already linked : {skipped}")
        print(f"Rejected links : {len(errors)}")
        for e in errors[:20]:
            print(f"REVIEW record={e['record']} reason={e['error']}")
        print("Link status    : PENDING_REVIEW")
        print("Embeddings     : NOT CREATED")
        return 0 if not errors else 2
    except Exception as exc:
        print(f"Linking failed: {type(exc).__name__}: {exc}")
        return 1


if __name__ == "__main__":
    raise SystemExit(main())

#!/usr/bin/env python
"""Safely backfill missing cleaned_content for approved knowledge chunks.

Dry-run is the default. --apply updates only rows whose cleaned_content is NULL
or blank, using the project's existing clean_spacing() implementation.
Original content, review decisions, permissions, and embeddings are untouched.
"""
from __future__ import annotations

import argparse
import os
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SCRIPTS_DIR = ROOT / "scripts"
sys.path.insert(0, str(SCRIPTS_DIR))


def load_env() -> None:
    from dotenv import load_dotenv
    load_dotenv(ROOT / ".env", override=False)


def connect():
    import psycopg
    url = os.getenv("KNOWLEDGE_DATABASE_URL", "").strip()
    if not url:
        raise RuntimeError("KNOWLEDGE_DATABASE_URL is missing from project .env")
    return psycopg.connect(url)


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--apply", action="store_true", help="Write backfilled cleaned_content")
    parser.add_argument("--dry-run", action="store_true", help="Explicit read-only mode (default)")
    args = parser.parse_args()
    if args.apply and args.dry_run:
        parser.error("Choose either --apply or --dry-run")

    try:
        load_env()
        from chunk_medical_documents import clean_spacing
        conn = connect()
        try:
            with conn.cursor() as cur:
                cur.execute("""
                    SELECT chunk_id, content, cleaning_version
                    FROM knowledge_chunks
                    WHERE review_status = 'APPROVED'
                      AND is_embeddable = TRUE
                      AND content_use_allowed = TRUE
                      AND (cleaned_content IS NULL OR BTRIM(cleaned_content) = '')
                      AND content IS NOT NULL
                      AND BTRIM(content) <> ''
                    ORDER BY document_id, chunk_index
                """)
                rows = cur.fetchall()

            print("KNOWLEDGE CLEANED-CONTENT BACKFILL")
            print("==================================")
            print(f"Eligible approved chunks : {len(rows)}")
            print("Cleaning function        : scripts/chunk_medical_documents.py::clean_spacing")
            print("Original content         : PRESERVED")
            print("Review/permission fields : UNCHANGED")
            print("Existing embeddings      : PRESERVED")

            prepared = []
            for chunk_id, original, _old_version in rows:
                cleaned = clean_spacing(original)
                if not cleaned:
                    raise RuntimeError(f"Cleaning produced empty content for chunk {chunk_id}; aborting")
                prepared.append((chunk_id, cleaned))

            changed = sum(1 for _, cleaned in prepared if cleaned)
            if not args.apply:
                print(f"Chunks ready to backfill  : {changed}")
                print("Mode                      : READ_ONLY_DRY_RUN")
                print("PostgreSQL changes        : NONE")
                return 0

            updated = 0
            with conn.transaction():
                with conn.cursor() as cur:
                    for chunk_id, cleaned in prepared:
                        cur.execute("""
                            UPDATE knowledge_chunks
                            SET cleaned_content = %s,
                                cleaning_version = '1.2-backfill',
                                updated_at = NOW()
                            WHERE chunk_id = %s
                              AND review_status = 'APPROVED'
                              AND is_embeddable = TRUE
                              AND content_use_allowed = TRUE
                              AND (cleaned_content IS NULL OR BTRIM(cleaned_content) = '')
                        """, (cleaned, chunk_id))
                        updated += cur.rowcount

            # The earlier SELECT opened an outer transaction. The transaction
            # context above therefore used a savepoint; explicitly commit the
            # outer transaction so the updates survive connection.close().
            conn.commit()

            # Verify persisted values after the commit, not just cursor.rowcount.
            with conn.cursor() as cur:
                cur.execute("""
                    SELECT COUNT(*)
                    FROM knowledge_chunks
                    WHERE review_status = 'APPROVED'
                      AND is_embeddable = TRUE
                      AND content_use_allowed = TRUE
                      AND cleaned_content IS NOT NULL
                      AND BTRIM(cleaned_content) <> ''
                """)
                persisted_cleaned = cur.fetchone()[0]

            print("BACKFILL COMPLETED")
            print(f"Rows updated              : {updated}")
            print(f"Persisted cleaned chunks  : {persisted_cleaned}")
            print("Outer transaction         : COMMITTED")
            print("Original content          : PRESERVED")
            print("Embeddings                : NOT MODIFIED")
            return 0
        finally:
            conn.close()
    except Exception as exc:
        print(f"Backfill failed: {type(exc).__name__}: {exc}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())

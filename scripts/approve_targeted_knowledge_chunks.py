from __future__ import annotations

import argparse
import hashlib
import os
from collections import Counter
from pathlib import Path
from typing import Any

from dotenv import load_dotenv

ROOT = Path(__file__).resolve().parents[1]
load_dotenv(ROOT / ".env")
DATABASE_URL = os.getenv("KNOWLEDGE_DATABASE_URL", "").strip()
REVIEWER_DEFAULT = "targeted_knowledge_review_2026_11"
TARGET_SOURCE = "medlineplus_medical_tests"
ALLOWED_POLICIES = {"SHORT_EXCERPT", "FULL_TEXT_ALLOWED", "INTERNAL_LICENSED"}

# Conservative, explicit allowlist. Indexes are zero-based and refer to the
# reviewed chunk inventory. Result-interpretation, medication/preparation,
# symptom/indication, bibliography, and pending-parent sections are excluded.
TARGETS: dict[str, set[int]] = {
    "Aldosterone Test": {1, 3, 5},
    "Alkaline Phosphatase": {0, 1, 3, 5},
    "Alpha-Fetoprotein (AFP) Test": {0, 1, 3, 5},
    "Alpha Fetoprotein (AFP) Tumor Marker Test": {0, 1, 4, 6, 8},
    "ALT Blood Test": {0, 1, 3, 5},
    "AST Test": {0, 1},
    "Bacteria Culture Test": {0, 1, 3, 4, 5},
    "Blood Smear": {0, 1, 4},
    "Allergy Blood Test": {0, 1, 3, 5},
    "Ammonia Levels": {1, 5},
    "Blood Glucose Test": {0, 1, 2},
    "Antibody Serology Tests": {4},
    "Antineutrophil Cytoplasmic Antibodies (ANCA) Test": {4, 6},
    "Arterial Blood Gas (ABG) Test": {1},
    "Blood Differential": {1, 4, 6},
}


def connect():
    if not DATABASE_URL:
        raise RuntimeError("KNOWLEDGE_DATABASE_URL is missing from project .env")
    import psycopg
    from psycopg.rows import dict_row
    return psycopg.connect(DATABASE_URL, row_factory=dict_row)


def sha256_text(value: str) -> str:
    return hashlib.sha256(value.strip().encode("utf-8")).hexdigest()


def fetch_candidates(conn) -> list[dict[str, Any]]:
    with conn.cursor() as cur:
        cur.execute(
            """
            SELECT c.chunk_id, c.document_id, c.chunk_index, c.section_title,
                   c.content, c.content_hash, c.review_status AS chunk_status,
                   c.content_use_allowed AS chunk_allowed, c.is_embeddable,
                   c.embedding, d.title, d.review_status AS document_status,
                   d.content_use_allowed AS document_allowed,
                   d.content_use_policy, d.checksum_sha256,
                   s.source_key, s.content_use_allowed AS source_allowed,
                   s.is_active, s.permitted_use
            FROM knowledge_chunks c
            JOIN knowledge_documents d ON d.document_id = c.document_id
            JOIN knowledge_sources s ON s.source_id = d.source_id
            WHERE d.title = ANY(%s)
              AND c.chunk_index = ANY(%s)
            ORDER BY d.title, c.chunk_index
            """,
            (list(TARGETS), sorted({i for indexes in TARGETS.values() for i in indexes})),
        )
        rows = cur.fetchall()
    return [r for r in rows if r["chunk_index"] in TARGETS.get(r["title"], set())]


def assess(row: dict[str, Any]) -> tuple[bool, str]:
    if row["chunk_status"] != "PENDING_REVIEW":
        return False, f"CHUNK_STATUS_{row['chunk_status']}"
    if row["document_status"] != "APPROVED":
        return False, "PARENT_DOCUMENT_NOT_APPROVED"
    if row["source_key"] != TARGET_SOURCE:
        return False, "SOURCE_NOT_ALLOWLISTED"
    if not (row["source_allowed"] and row["is_active"] and row["document_allowed"] and row["chunk_allowed"]):
        return False, "SOURCE_OR_CONTENT_PERMISSION_BLOCKED"
    if row["content_use_policy"] not in ALLOWED_POLICIES or row["permitted_use"] not in ALLOWED_POLICIES:
        return False, "CONTENT_POLICY_NOT_ALLOWED"
    if not row["checksum_sha256"]:
        return False, "DOCUMENT_CHECKSUM_MISSING"
    content = (row["content"] or "").strip()
    if not content:
        return False, "EMPTY_CONTENT"
    if not row["content_hash"] or sha256_text(content) != str(row["content_hash"]).strip():
        return False, "CONTENT_HASH_MISMATCH"
    if row["is_embeddable"] or row["embedding"] is not None:
        return False, "ALREADY_EMBEDDABLE_OR_HAS_VECTOR"
    return True, "EXPLICITLY_ALLOWLISTED_EDUCATIONAL_SECTION_AND_ALL_LIVE_GATES_PASSED"


def main() -> int:
    parser = argparse.ArgumentParser(description="Targeted, audited approval of explicitly allowlisted MedlinePlus chunks.")
    parser.add_argument("--apply", action="store_true", help="Commit changes. Default is read-only dry-run.")
    parser.add_argument("--reviewer", default=REVIEWER_DEFAULT)
    args = parser.parse_args()

    conn = connect()
    try:
        rows = fetch_candidates(conn)
        decisions = []
        for row in rows:
            ok, reason = assess(row)
            decisions.append((row, ok, reason))

        print("TARGETED KNOWLEDGE CHUNK APPROVAL")
        print("Mode:", "APPLY" if args.apply else "READ-ONLY DRY RUN")
        print("=" * 76)
        counts = Counter()
        for row, ok, reason in decisions:
            status = "APPROVE" if ok else "KEEP PENDING"
            counts[status] += 1
            print(f"{status:13} | {row['title']} | chunk {row['chunk_index']} | {row['section_title']} | {reason}")

        found_keys = {(r["title"], r["chunk_index"]) for r, _, _ in decisions}
        missing = [(title, idx) for title, indexes in TARGETS.items() for idx in sorted(indexes) if (title, idx) not in found_keys]
        for title, idx in missing:
            print(f"NOT FOUND     | {title} | chunk {idx}")
        print("-" * 76)
        print("Candidates found:", len(rows))
        print("Eligible:", counts["APPROVE"])
        print("Kept pending:", counts["KEEP PENDING"])
        print("Missing allowlisted indexes:", len(missing))
        print("ChromaDB changes: NONE")

        if not args.apply:
            print("\nNo database changes made. Inspect this report before rerunning with --apply.")
            return 0

        eligible = [(r, reason) for r, ok, reason in decisions if ok]
        conn.commit()  # close preflight transaction before the write transaction
        with conn.transaction():
            with conn.cursor() as cur:
                for row, reason in eligible:
                    cur.execute(
                        """SELECT c.*, d.review_status AS document_status,
                                  d.content_use_allowed AS document_allowed,
                                  d.content_use_policy, s.source_key,
                                  s.content_use_allowed AS source_allowed,
                                  s.is_active, s.permitted_use,
                                  d.checksum_sha256
                           FROM knowledge_chunks c
                           JOIN knowledge_documents d ON d.document_id=c.document_id
                           JOIN knowledge_sources s ON s.source_id=d.source_id
                           WHERE c.chunk_id=%s
                           FOR UPDATE OF c,d""",
                        (row["chunk_id"],),
                    )
                    current = cur.fetchone()
                    if current is None:
                        raise RuntimeError(f"Chunk disappeared: {row['chunk_id']}")
                    ok, live_reason = assess({**current, "chunk_status": current["review_status"],
                                              "title": row["title"], "chunk_allowed": current["content_use_allowed"]})
                    if not ok:
                        raise RuntimeError(f"Live eligibility check failed for {row['chunk_id']}: {live_reason}")
                    cur.execute(
                        """INSERT INTO knowledge_chunk_review_events
                           (chunk_id, decision, reviewer_id, comments,
                            previous_review_status, resulting_review_status,
                            previous_is_embeddable, resulting_is_embeddable,
                            content_hash_at_review)
                           VALUES (%s,'APPROVED',%s,%s,'PENDING_REVIEW','APPROVED',FALSE,TRUE,%s)""",
                        (row["chunk_id"], args.reviewer,
                         "Targeted approval: explicitly allowlisted educational section; parent document, source permissions, policy and live content hash revalidated.",
                         current["content_hash"]),
                    )
                    cur.execute(
                        """UPDATE knowledge_chunks
                           SET review_status='APPROVED', is_embeddable=TRUE, updated_at=NOW()
                           WHERE chunk_id=%s AND review_status='PENDING_REVIEW'
                             AND is_embeddable=FALSE""",
                        (row["chunk_id"],),
                    )
                    if cur.rowcount != 1:
                        raise RuntimeError(f"Concurrent update detected for {row['chunk_id']}")
        print("\nPostgreSQL changes: COMMITTED")
        print("Approved chunks:", len(eligible))
        print("ChromaDB changes: NONE (run the embedding and sync steps separately)")
        return 0
    finally:
        conn.close()


if __name__ == "__main__":
    try:
        raise SystemExit(main())
    except Exception as exc:
        print(f"ERROR: {type(exc).__name__}: {exc}")
        print("Apply mode is transactional; a failure rolls back all writes.")
        raise SystemExit(1)

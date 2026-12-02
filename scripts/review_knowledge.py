from __future__ import annotations

import argparse
import json
import os
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from dotenv import load_dotenv
import psycopg
from psycopg.rows import dict_row
from psycopg.types.json import Jsonb

load_dotenv(ROOT / ".env")
DATABASE_URL = os.getenv("KNOWLEDGE_DATABASE_URL", "").strip()

ALLOWED_POLICIES = {
    "SHORT_EXCERPT",
    "FULL_TEXT_ALLOWED",
    "INTERNAL_LICENSED",
}


def connect():
    if not DATABASE_URL:
        raise RuntimeError("KNOWLEDGE_DATABASE_URL is missing from .env")
    return psycopg.connect(DATABASE_URL, row_factory=dict_row)


def ask_decision():
    while True:
        choice = input(
            "\nDecision [a=approve, r=reject, c=changes, "
            "s=defer, q=quit]: "
        ).strip().lower()
        if choice in {"a", "r", "c", "s", "q"}:
            return choice
        print("Invalid choice.")


def ask_comments():
    while True:
        value = input("Review comments (required): ").strip()
        if value:
            return value
        print("Comments cannot be empty.")


def map_decision(choice):
    return {
        "a": ("APPROVED", "APPROVED"),
        "r": ("REJECTED", "REJECTED"),
        "c": ("NEEDS_CHANGES", "PENDING_REVIEW"),
    }[choice]


def defer_document(document_id, reviewer):
    reason = input("Reason for deferring this document: ").strip()
    if not reason:
        print("A deferral reason is required. Document was not deferred.")
        return

    with connect() as conn:
        with conn.cursor() as cur:
            cur.execute(
                """
                SELECT review_status
                FROM knowledge_documents
                WHERE document_id = %s
                FOR UPDATE
                """,
                (document_id,),
            )
            row = cur.fetchone()
            if not row or row["review_status"] != "PENDING_REVIEW":
                print("Document is no longer pending; deferral not saved.")
                return

            cur.execute(
                """
                UPDATE knowledge_document_review_deferrals
                SET reviewer_id = %s,
                    reason = %s,
                    deferred_at = NOW()
                WHERE document_id = %s
                  AND is_active = TRUE
                """,
                (reviewer, reason, document_id),
            )

            if cur.rowcount == 0:
                cur.execute(
                    """
                    INSERT INTO knowledge_document_review_deferrals (
                        document_id, reviewer_id, reason
                    )
                    VALUES (%s, %s, %s)
                    """,
                    (document_id, reviewer, reason),
                )

    print("Document deferred. Its status remains PENDING_REVIEW.")


def document_review(limit, reviewer, include_deferred=False):
    with connect() as conn:
        with conn.cursor() as cur:
            cur.execute(
                """
                SELECT
                    d.document_id,
                    d.title,
                    d.external_id,
                    d.canonical_url,
                    d.document_type,
                    d.review_status,
                    d.content_use_policy,
                    d.content_use_allowed,
                    d.attribution_text,
                    d.checksum_sha256,
                    d.metadata,
                    s.source_key,
                    s.source_name,
                    s.publisher,
                    s.content_use_allowed AS source_allowed,
                    s.is_active,
                    s.permitted_use,
                    s.attribution_text AS source_attribution,
                    (
                        SELECT COUNT(*)
                        FROM knowledge_documents other
                        WHERE other.source_id = d.source_id
                          AND LOWER(TRIM(other.title)) = LOWER(TRIM(d.title))
                          AND other.document_id <> d.document_id
                    ) AS matching_documents,
                    (
                        SELECT COUNT(*)
                        FROM knowledge_documents other
                        WHERE other.source_id = d.source_id
                          AND LOWER(TRIM(other.title)) = LOWER(TRIM(d.title))
                          AND other.document_id <> d.document_id
                          AND other.review_status = 'APPROVED'
                    ) AS approved_duplicates,
                    (
                        SELECT COUNT(*)
                        FROM knowledge_chunks c
                        WHERE c.document_id = d.document_id
                    ) AS total_chunks
                FROM knowledge_documents d
                JOIN knowledge_sources s ON s.source_id = d.source_id
                WHERE d.review_status = 'PENDING_REVIEW'
                  AND s.source_key = 'medlineplus_medical_tests'
                  AND (
                      %s = TRUE
                      OR NOT EXISTS (
                          SELECT 1
                          FROM knowledge_document_review_deferrals df
                          WHERE df.document_id = d.document_id
                            AND df.is_active = TRUE
                      )
                  )
                ORDER BY d.title
                LIMIT %s
                """,
                (include_deferred, limit),
            )
            documents = cur.fetchall()

    if not documents:
        print("No pending documents found in this review queue.")
        return

    print(f"\nDocuments awaiting review: {len(documents)}")

    for index, doc in enumerate(documents, 1):
        print("\n" + "=" * 75)
        print(f"DOCUMENT {index}/{len(documents)}")
        print("=" * 75)
        print("Title:", doc["title"])
        print("External ID:", doc["external_id"])
        print("Document ID:", doc["document_id"])
        print("URL:", doc["canonical_url"])
        print("Source:", doc["source_name"])
        print("Publisher:", doc["publisher"])
        print("Policy:", doc["content_use_policy"])
        print("Document permission:", doc["content_use_allowed"])
        print("Source permission:", doc["source_allowed"])
        print("Source active:", doc["is_active"])
        print("Permitted use:", doc["permitted_use"])
        print("Attribution:", doc["attribution_text"] or doc["source_attribution"])
        print("Chunks:", doc["total_chunks"])
        print("Matching documents:", doc["matching_documents"])
        print("Approved duplicates:", doc["approved_duplicates"])

        if doc["approved_duplicates"] > 0:
            print(
                "\nWARNING: An approved document with the same title "
                "already exists. Compare versions before approving."
            )

        print("\nMetadata:")
        print(json.dumps(doc["metadata"], indent=2, default=str))

        choice = ask_decision()
        if choice == "q":
            break
        if choice == "s":
            defer_document(doc["document_id"], reviewer)
            continue

        decision, resulting_status = map_decision(choice)
        comments = ask_comments()

        with connect() as conn:
            with conn.cursor() as cur:
                cur.execute(
                    """
                    SELECT
                        d.*,
                        s.source_key,
                        s.source_name,
                        s.publisher,
                        s.content_use_allowed AS source_allowed,
                        s.is_active,
                        s.permitted_use,
                        s.attribution_text AS source_attribution
                    FROM knowledge_documents d
                    JOIN knowledge_sources s ON s.source_id = d.source_id
                    WHERE d.document_id = %s
                    FOR UPDATE OF d
                    """,
                    (doc["document_id"],),
                )
                current = cur.fetchone()

                if not current:
                    print("Document no longer exists. Skipping.")
                    continue
                if current["review_status"] != "PENDING_REVIEW":
                    print("Document status changed. Skipping.")
                    continue

                if decision == "APPROVED":
                    permission_ok = (
                        current["content_use_allowed"]
                        and current["source_allowed"]
                        and current["is_active"]
                        and current["content_use_policy"] in ALLOWED_POLICIES
                        and current["permitted_use"] in ALLOWED_POLICIES
                    )
                    if not permission_ok:
                        print(
                            "APPROVAL BLOCKED: document/source permission "
                            "or content policy does not allow indexing."
                        )
                        continue

                    cur.execute(
                        """
                        SELECT COUNT(*) AS duplicate_count
                        FROM knowledge_documents other
                        WHERE other.source_id = %s
                          AND LOWER(TRIM(other.title)) = LOWER(TRIM(%s))
                          AND other.document_id <> %s
                          AND other.review_status = 'APPROVED'
                        """,
                        (
                            current["source_id"],
                            current["title"],
                            current["document_id"],
                        ),
                    )
                    if cur.fetchone()["duplicate_count"] > 0:
                        print(
                            "APPROVAL BLOCKED: an approved document with "
                            "the same title exists. Compare versions first."
                        )
                        continue

                snapshot = {
                    "title": current["title"],
                    "external_id": current["external_id"],
                    "canonical_url": current["canonical_url"],
                    "document_type": current["document_type"],
                    "content_use_policy": current["content_use_policy"],
                    "content_use_allowed": current["content_use_allowed"],
                    "source_key": current["source_key"],
                    "source_name": current["source_name"],
                    "publisher": current["publisher"],
                    "source_allowed": current["source_allowed"],
                    "source_active": current["is_active"],
                    "permitted_use": current["permitted_use"],
                }

                cur.execute(
                    """
                    INSERT INTO knowledge_document_review_events (
                        document_id, decision, reviewer_id, comments,
                        previous_review_status, resulting_review_status,
                        document_checksum_at_review, document_snapshot
                    )
                    VALUES (%s, %s, %s, %s, %s, %s, %s, %s)
                    """,
                    (
                        current["document_id"],
                        decision,
                        reviewer,
                        comments,
                        current["review_status"],
                        resulting_status,
                        current["checksum_sha256"],
                        Jsonb(snapshot),
                    ),
                )

                cur.execute(
                    """
                    UPDATE knowledge_documents
                    SET review_status = %s, updated_at = NOW()
                    WHERE document_id = %s
                      AND review_status = 'PENDING_REVIEW'
                    """,
                    (resulting_status, current["document_id"]),
                )

                # Any previous deferral is resolved by a new review decision.
                cur.execute(
                    """
                    UPDATE knowledge_document_review_deferrals
                    SET is_active = FALSE,
                        resolved_at = NOW(),
                        resolved_by = %s,
                        resolution_note = %s
                    WHERE document_id = %s
                      AND is_active = TRUE
                    """,
                    (
                        reviewer,
                        f"Resolved through document review: {decision}",
                        current["document_id"],
                    ),
                )

        print("Document review saved:", resulting_status)
        print("Child chunks were NOT automatically approved.")


def chunk_review(limit, reviewer):
    with connect() as conn:
        with conn.cursor() as cur:
            cur.execute(
                """
                SELECT
                    c.chunk_id, c.document_id, c.chunk_index,
                    c.section_title, c.content, c.content_hash,
                    c.review_status, c.content_use_allowed,
                    d.title, d.review_status AS document_status,
                    d.content_use_allowed AS document_allowed,
                    d.content_use_policy,
                    s.source_key, s.source_name,
                    s.content_use_allowed AS source_allowed,
                    s.is_active, s.permitted_use
                FROM knowledge_chunks c
                JOIN knowledge_documents d ON d.document_id = c.document_id
                JOIN knowledge_sources s ON s.source_id = d.source_id
                WHERE c.review_status = 'PENDING_REVIEW'
                  AND d.review_status = 'APPROVED'
                  AND d.content_use_allowed = TRUE
                  AND c.content_use_allowed = TRUE
                  AND s.content_use_allowed = TRUE
                  AND s.is_active = TRUE
                  AND d.content_use_policy = ANY(%s)
                  AND s.permitted_use = ANY(%s)
                  AND s.source_key = 'medlineplus_medical_tests'
                ORDER BY d.title, c.chunk_index
                LIMIT %s
                """,
                (list(ALLOWED_POLICIES), list(ALLOWED_POLICIES), limit),
            )
            chunks = cur.fetchall()

    if not chunks:
        print("No eligible pending chunks found. Approve eligible documents first.")
        return

    print(f"\nChunks awaiting review: {len(chunks)}")

    for index, chunk in enumerate(chunks, 1):
        print("\n" + "=" * 75)
        print(f"CHUNK {index}/{len(chunks)}")
        print("=" * 75)
        print("Document:", chunk["title"])
        print("Document ID:", chunk["document_id"])
        print("Chunk ID:", chunk["chunk_id"])
        print("Chunk index:", chunk["chunk_index"])
        print("Section:", chunk["section_title"])
        print("Source:", chunk["source_name"])
        print("Content permission:", chunk["content_use_allowed"])
        print("\nCONTENT:\n")
        print(chunk["content"])

        choice = ask_decision()
        if choice == "q":
            break
        if choice == "s":
            print("Chunk skipped; it remains pending review.")
            continue

        decision, resulting_status = map_decision(choice)
        comments = ask_comments()

        with connect() as conn:
            with conn.cursor() as cur:
                cur.execute(
                    """
                    SELECT
                        c.*,
                        d.review_status AS document_status,
                        d.content_use_allowed AS document_allowed,
                        d.content_use_policy,
                        s.content_use_allowed AS source_allowed,
                        s.is_active,
                        s.permitted_use
                    FROM knowledge_chunks c
                    JOIN knowledge_documents d ON d.document_id = c.document_id
                    JOIN knowledge_sources s ON s.source_id = d.source_id
                    WHERE c.chunk_id = %s
                    FOR UPDATE OF c, d
                    """,
                    (chunk["chunk_id"],),
                )
                current = cur.fetchone()

                if not current:
                    print("Chunk no longer exists. Skipping.")
                    continue
                if current["review_status"] != "PENDING_REVIEW":
                    print("Chunk status changed. Skipping.")
                    continue
                if current["content_hash"] != chunk["content_hash"]:
                    print("CONTENT CHANGED during review. Skipping.")
                    continue

                embeddable = False
                if decision == "APPROVED":
                    permission_ok = (
                        current["document_status"] == "APPROVED"
                        and current["document_allowed"]
                        and current["content_use_allowed"]
                        and current["source_allowed"]
                        and current["is_active"]
                        and current["content_use_policy"] in ALLOWED_POLICIES
                        and current["permitted_use"] in ALLOWED_POLICIES
                    )
                    if not permission_ok:
                        print("APPROVAL BLOCKED: permissions are insufficient.")
                        continue
                    embeddable = True

                cur.execute(
                    """
                    INSERT INTO knowledge_chunk_review_events (
                        chunk_id, decision, reviewer_id, comments,
                        previous_review_status, resulting_review_status,
                        previous_is_embeddable, resulting_is_embeddable,
                        content_hash_at_review
                    )
                    VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s)
                    """,
                    (
                        current["chunk_id"], decision, reviewer, comments,
                        current["review_status"], resulting_status,
                        current["is_embeddable"], embeddable,
                        current["content_hash"],
                    ),
                )

                cur.execute(
                    """
                    UPDATE knowledge_chunks
                    SET review_status = %s,
                        is_embeddable = %s,
                        updated_at = NOW()
                    WHERE chunk_id = %s
                      AND review_status = 'PENDING_REVIEW'
                    """,
                    (resulting_status, embeddable, current["chunk_id"]),
                )

        print(
            "Chunk review saved:",
            resulting_status,
            "| Embeddable:",
            embeddable,
        )


def main():
    parser = argparse.ArgumentParser(
        description="Review medical knowledge documents and chunks."
    )
    parser.add_argument(
        "mode",
        choices=["documents", "chunks"],
        help="Choose document or chunk review.",
    )
    parser.add_argument("--reviewer", required=True, help="Reviewer identifier.")
    parser.add_argument(
        "--limit",
        type=int,
        default=10,
        help="Maximum number of records to review in this run.",
    )
    parser.add_argument(
        "--include-deferred",
        action="store_true",
        help="Include documents with active deferrals in the document queue.",
    )

    args = parser.parse_args()

    if not args.reviewer.strip():
        parser.error("Reviewer cannot be empty.")
    if args.limit < 1 or args.limit > 500:
        parser.error("Limit must be between 1 and 500.")

    if args.mode == "documents":
        document_review(
            args.limit,
            args.reviewer.strip(),
            include_deferred=args.include_deferred,
        )
    else:
        chunk_review(args.limit, args.reviewer.strip())


if __name__ == "__main__":
    main()

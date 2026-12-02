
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

# Reference-only sections are retained for provenance but never bulk-embedded.
REFERENCE_SECTION_SQL = (
    "LOWER(TRIM(COALESCE(c.section_title, ''))) !~ "
    "'^(references?|bibliography|sources?|citations?|works cited)(\\\\s|$|:)'"
)


def connect():
    if not DATABASE_URL:
        raise RuntimeError("KNOWLEDGE_DATABASE_URL is missing from .env")

    return psycopg.connect(DATABASE_URL, row_factory=dict_row)


def ask_decision():
    while True:
        choice = input(
            "\nDecision [a=approve, r=reject, c=needs changes, "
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


def confirm_bulk_approval(chunk_count):
    if chunk_count == 0:
        print("No pending chunks are available for bulk approval.")
        return False

    print(
        f"\nThere are {chunk_count} eligible pending chunks "
        "in this document."
    )

    print(
        "Approving these chunks will mark them APPROVED "
        "and set is_embeddable = TRUE."
    )

    choice = input(
        f"Approve all {chunk_count} eligible chunks? [y/N]: "
    ).strip().lower()

    return choice == "y"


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
                          AND LOWER(TRIM(other.title)) =
                              LOWER(TRIM(d.title))
                          AND other.document_id <> d.document_id
                    ) AS matching_documents,
                    (
                        SELECT COUNT(*)
                        FROM knowledge_documents other
                        WHERE other.source_id = d.source_id
                          AND LOWER(TRIM(other.title)) =
                              LOWER(TRIM(d.title))
                          AND other.document_id <> d.document_id
                          AND other.review_status = 'APPROVED'
                    ) AS approved_duplicates,
                    (
                        SELECT COUNT(*)
                        FROM knowledge_chunks c
                        WHERE c.document_id = d.document_id
                    ) AS total_chunks,
                    (
                        SELECT COUNT(*)
                        FROM knowledge_chunks c
                        WHERE c.document_id = d.document_id
                          AND c.review_status = 'PENDING_REVIEW'
                          AND c.content_use_allowed = TRUE
                    ) AS pending_allowed_chunks,
                    (
                        SELECT COUNT(*)
                        FROM knowledge_chunks c
                        WHERE c.document_id = d.document_id
                          AND c.review_status = 'PENDING_REVIEW'
                          AND c.content_use_allowed = TRUE
                          AND NOT (
                              LOWER(TRIM(COALESCE(c.section_title, ''))) ~
                              '^(references?|bibliography|sources?|citations?|works cited)(\\s|$|:)'
                          )
                    ) AS pending_substantive_chunks,
                    (
                        SELECT COUNT(*)
                        FROM knowledge_chunks c
                        WHERE c.document_id = d.document_id
                          AND c.review_status = 'PENDING_REVIEW'
                          AND c.content_use_allowed = TRUE
                          AND LOWER(TRIM(COALESCE(c.section_title, ''))) ~
                              '^(references?|bibliography|sources?|citations?|works cited)(\\s|$|:)'
                    ) AS pending_reference_chunks
                FROM knowledge_documents d
                JOIN knowledge_sources s
                  ON s.source_id = d.source_id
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
        print("No pending MedlinePlus documents found.")
        return

    print(f"\nDocuments awaiting review: {len(documents)}")

    stats = {
        "approved_documents": 0,
        "rejected_documents": 0,
        "needs_changes": 0,
        "deferred_documents": 0,
        "bulk_approved_chunks": 0,
    }

    for index, doc in enumerate(documents, 1):
        print("\n" + "=" * 85)
        print(f"DOCUMENT {index}/{len(documents)}")
        print("=" * 85)

        print("Title:", doc["title"])
        print("External ID:", doc["external_id"])
        print("Document ID:", doc["document_id"])
        print("URL:", doc["canonical_url"])
        print("Document type:", doc["document_type"])

        print("\nSOURCE AND PERMISSIONS")
        print("Source:", doc["source_name"])
        print("Publisher:", doc["publisher"])
        print("Policy:", doc["content_use_policy"])
        print("Document permission:", doc["content_use_allowed"])
        print("Source permission:", doc["source_allowed"])
        print("Source active:", doc["is_active"])
        print("Permitted use:", doc["permitted_use"])
        print(
            "Attribution:",
            doc["attribution_text"] or doc["source_attribution"],
        )

        print("\nDUPLICATE CHECK")
        print("Matching documents:", doc["matching_documents"])
        print("Approved duplicates:", doc["approved_duplicates"])

        print("\nCHUNK COUNTS")
        print("Total chunks:", doc["total_chunks"])
        print("Pending allowed chunks:", doc["pending_allowed_chunks"])
        print("Eligible substantive chunks:", doc["pending_substantive_chunks"])
        print("Reference-only chunks excluded:", doc["pending_reference_chunks"])

        print("\nMETADATA")
        print(json.dumps(doc["metadata"], indent=2, default=str))

        # Retrieve and display every chunk belonging to this document.
        with connect() as conn:
            with conn.cursor() as cur:
                cur.execute(
                    """
                    SELECT
                        chunk_id,
                        chunk_index,
                        section_title,
                        content,
                        review_status,
                        content_use_allowed,
                        is_embeddable
                    FROM knowledge_chunks
                    WHERE document_id = %s
                    ORDER BY chunk_index
                    """,
                    (doc["document_id"],),
                )

                chunks = cur.fetchall()

        print("\n" + "=" * 85)
        print("COMPLETE DOCUMENT CONTENT")
        print("=" * 85)

        for chunk in chunks:
            print("\n" + "-" * 85)
            print(
                f"CHUNK {chunk['chunk_index']} | "
                f"Status: {chunk['review_status']} | "
                f"Permission: {chunk['content_use_allowed']} | "
                f"Embeddable: {chunk['is_embeddable']}"
            )
            print("Chunk ID:", chunk["chunk_id"])
            print("Section:", chunk["section_title"] or "Unspecified")
            print("-" * 85)
            print(chunk["content"])

        print("\n" + "=" * 85)
        print("END OF DOCUMENT")
        print("=" * 85)

        choice = ask_decision()

        if choice == "q":
            print("Review stopped by reviewer.")
            break

        if choice == "s":
            reason = input(
                "Reason for deferring this document: "
            ).strip()

            if not reason:
                print("Deferral reason required. Nothing changed.")
                continue

            with connect() as conn:
                with conn.cursor() as cur:
                    cur.execute(
                        """
                        SELECT review_status
                        FROM knowledge_documents
                        WHERE document_id = %s
                        FOR UPDATE
                        """,
                        (doc["document_id"],),
                    )

                    current = cur.fetchone()

                    if (
                        not current
                        or current["review_status"] != "PENDING_REVIEW"
                    ):
                        print("Document is no longer pending.")
                        continue

                    cur.execute(
                        """
                        UPDATE knowledge_document_review_deferrals
                        SET reviewer_id = %s,
                            reason = %s,
                            deferred_at = NOW()
                        WHERE document_id = %s
                          AND is_active = TRUE
                        """,
                        (reviewer, reason, doc["document_id"]),
                    )

                    if cur.rowcount == 0:
                        cur.execute(
                            """
                            INSERT INTO knowledge_document_review_deferrals
                                (document_id, reviewer_id, reason)
                            VALUES (%s, %s, %s)
                            """,
                            (doc["document_id"], reviewer, reason),
                        )

            stats["deferred_documents"] += 1
            print("Document deferred.")
            continue

        decision_map = {
            "a": ("APPROVED", "APPROVED"),
            "r": ("REJECTED", "REJECTED"),
            "c": ("NEEDS_CHANGES", "PENDING_REVIEW"),
        }

        decision, resulting_status = decision_map[choice]
        comments = ask_comments()

        bulk_approve = False

        if decision == "APPROVED":
            permission_ok = (
                bool(doc["content_use_allowed"])
                and bool(doc["source_allowed"])
                and bool(doc["is_active"])
                and doc["content_use_policy"] in ALLOWED_POLICIES
                and doc["permitted_use"] in ALLOWED_POLICIES
            )

            if not permission_ok:
                print(
                    "APPROVAL BLOCKED: document or source "
                    "permissions do not allow indexing."
                )
                continue

            if doc["approved_duplicates"] > 0:
                print(
                    "APPROVAL BLOCKED: an approved document "
                    "with the same title already exists."
                )
                continue

            bulk_approve = confirm_bulk_approval(
                doc["pending_substantive_chunks"]
            )

        # Document review and optional chunk approval are saved
        # together in one database transaction.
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
                    JOIN knowledge_sources s
                      ON s.source_id = d.source_id
                    WHERE d.document_id = %s
                    FOR UPDATE OF d
                    """,
                    (doc["document_id"],),
                )

                current = cur.fetchone()

                if (
                    not current
                    or current["review_status"] != "PENDING_REVIEW"
                ):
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
                        print("Approval blocked by permission checks.")
                        continue

                    cur.execute(
                        """
                        SELECT COUNT(*) AS duplicate_count
                        FROM knowledge_documents other
                        WHERE other.source_id = %s
                          AND LOWER(TRIM(other.title)) =
                              LOWER(TRIM(%s))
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
                        print("Approval blocked by duplicate check.")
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
                        document_id,
                        decision,
                        reviewer_id,
                        comments,
                        previous_review_status,
                        resulting_review_status,
                        document_checksum_at_review,
                        document_snapshot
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
                    SET review_status = %s,
                        updated_at = NOW()
                    WHERE document_id = %s
                      AND review_status = 'PENDING_REVIEW'
                    """,
                    (resulting_status, current["document_id"]),
                )

                approved_chunk_count = 0

                if decision == "APPROVED" and bulk_approve:
                    # Lock only substantive pending chunks. Reference/bibliography
                    # sections remain pending and non-embeddable for provenance.
                    cur.execute(
                        """
                        SELECT c.*
                        FROM knowledge_chunks c
                        WHERE c.document_id = %s
                          AND c.review_status = 'PENDING_REVIEW'
                          AND c.content_use_allowed = TRUE
                          AND NOT (
                              LOWER(TRIM(COALESCE(c.section_title, ''))) ~
                              '^(references?|bibliography|sources?|citations?|works cited)(\\s|$|:)'
                          )
                        ORDER BY c.chunk_index
                        FOR UPDATE
                        """,
                        (current["document_id"],),
                    )

                    pending_chunks = cur.fetchall()

                    for chunk in pending_chunks:
                        if not chunk["content_use_allowed"]:
                            print(
                                "Skipping chunk with denied content permission:",
                                chunk["chunk_id"],
                            )
                            continue

                        cur.execute(
                            """
                            INSERT INTO knowledge_chunk_review_events (
                                chunk_id,
                                decision,
                                reviewer_id,
                                comments,
                                previous_review_status,
                                resulting_review_status,
                                previous_is_embeddable,
                                resulting_is_embeddable,
                                content_hash_at_review
                            )
                            VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s)
                            """,
                            (
                                chunk["chunk_id"],
                                "APPROVED",
                                reviewer,
                                (
                                    "Bulk approved after complete "
                                    "parent-document content review. "
                                    + comments
                                ),
                                chunk["review_status"],
                                "APPROVED",
                                chunk["is_embeddable"],
                                True,
                                chunk["content_hash"],
                            ),
                        )

                        cur.execute(
                            """
                            UPDATE knowledge_chunks
                            SET review_status = 'APPROVED',
                                is_embeddable = TRUE,
                                updated_at = NOW()
                            WHERE chunk_id = %s
                              AND review_status = 'PENDING_REVIEW'
                              AND content_use_allowed = TRUE
                            """,
                            (chunk["chunk_id"],),
                        )

                        if cur.rowcount == 1:
                            approved_chunk_count += 1

                # Resolve an earlier deferral after a review decision.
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

        if decision == "APPROVED":
            stats["approved_documents"] += 1
            stats["bulk_approved_chunks"] += approved_chunk_count

            print("\nDocument approved.")

            if bulk_approve:
                print(
                    "Substantive chunks approved with individual audit events:",
                    approved_chunk_count,
                )
                print(
                    "Reference-only chunks remain pending and non-embeddable."
                )
            else:
                print("Chunks remain pending review.")

        elif decision == "REJECTED":
            stats["rejected_documents"] += 1
            print("Document rejected. Child chunks were not modified.")

        else:
            stats["needs_changes"] += 1
            print("Document marked as needing changes.")

    print("\n" + "=" * 85)
    print("REVIEW SESSION SUMMARY")
    print("=" * 85)

    for key, value in stats.items():
        print(f"{key:30}: {value}")


def main():
    parser = argparse.ArgumentParser(
        description=(
            "Review complete MedlinePlus documents and optionally "
            "approve their eligible chunks in bulk."
        )
    )

    parser.add_argument(
        "--reviewer",
        required=True,
        help="Reviewer identifier.",
    )

    parser.add_argument(
        "--limit",
        type=int,
        default=10,
        help="Maximum number of documents in this session.",
    )

    parser.add_argument(
        "--include-deferred",
        action="store_true",
        help="Include documents with active deferrals.",
    )

    args = parser.parse_args()

    if not args.reviewer.strip():
        parser.error("Reviewer cannot be empty.")

    if args.limit < 1 or args.limit > 500:
        parser.error("Limit must be between 1 and 500.")

    document_review(
        args.limit,
        args.reviewer.strip(),
        include_deferred=args.include_deferred,
    )


if __name__ == "__main__":
    main()

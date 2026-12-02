from __future__ import annotations

import argparse
import os
import sys

import psycopg

def main() -> int:
    parser = argparse.ArgumentParser(description="Review one V1.2 chunk at a time.")
    parser.add_argument("--reviewer", required=True, help="Your reviewer identifier; do not use a patient identifier.")
    args = parser.parse_args()
    dsn = os.environ.get("KNOWLEDGE_DATABASE_URL")
    if not dsn:
        raise RuntimeError("Set KNOWLEDGE_DATABASE_URL in this PowerShell session.")

    with psycopg.connect(dsn) as conn:
        with conn.cursor() as cur:
            cur.execute(
                """SELECT chunk_id, title, chunk_index, section_title,
                          content, content_hash, review_status, is_embeddable,
                          content_use_allowed, document_content_use_allowed,
                          content_use_policy, canonical_url, attribution_text
                   FROM v_medlineplus_v12_review_queue
                   WHERE review_status = 'PENDING_REVIEW'
                   ORDER BY title, chunk_index"""
            )
            rows = cur.fetchall()

        if not rows:
            print("No pending V1.2 chunks.")
            return 0

        print(f"Pending V1.2 chunks: {len(rows)}")
        for row in rows:
            (chunk_id, title, index, section, content, content_hash,
             status, embeddable, chunk_allowed, doc_allowed, policy,
             url, attribution) = row
            print("\n" + "=" * 88)
            print(f"{title} | chunk {index} | {section}")
            print(f"Current status: {status} | embeddable: {embeddable}")
            print(f"Use permission: chunk={chunk_allowed}, document={doc_allowed}, policy={policy}")
            print(f"Source: {url}")
            print(f"Attribution: {attribution}")
            print("-" * 88)
            print(content)
            print("-" * 88)
            print("Decision: [a]pprove, [r]eject, [c]hanges needed, [s]kip, [q]uit")
            choice = input("Your decision: ").strip().lower()
            if choice == "q":
                break
            if choice == "s" or not choice:
                continue
            mapping = {"a": "APPROVED", "r": "REJECTED", "c": "NEEDS_CHANGES"}
            if choice not in mapping:
                print("Invalid choice; skipped.")
                continue
            decision = mapping[choice]
            comments = input("Review comments (required): ").strip()
            if not comments:
                print("Comments are required; skipped.")
                continue

            if decision == "APPROVED":
                if not (chunk_allowed and doc_allowed and policy == "FULL_TEXT_ALLOWED"):
                    print("Approval blocked: content-use permission is not confirmed on both chunk and document.")
                    continue
                new_status, new_embeddable = "APPROVED", True
            elif decision == "REJECTED":
                new_status, new_embeddable = "REJECTED", False
            else:
                new_status, new_embeddable = "PENDING_REVIEW", False

            with conn.transaction():
                with conn.cursor() as cur:
                    cur.execute(
                        """SELECT review_status, is_embeddable, content_hash
                           FROM knowledge_chunks WHERE chunk_id = %s FOR UPDATE""",
                        (chunk_id,),
                    )
                    current = cur.fetchone()
                    if not current or current[2].strip() != content_hash.strip():
                        raise RuntimeError("Chunk changed since it was displayed; review aborted.")
                    cur.execute(
                        """INSERT INTO knowledge_chunk_review_events
                           (chunk_id, decision, reviewer_id, comments,
                            previous_review_status, resulting_review_status,
                            previous_is_embeddable, resulting_is_embeddable,
                            content_hash_at_review)
                           VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s)""",
                        (chunk_id, decision, args.reviewer, comments,
                         current[0], new_status, current[1], new_embeddable,
                         content_hash.strip()),
                    )
                    cur.execute(
                        """UPDATE knowledge_chunks
                           SET review_status = %s, is_embeddable = %s, updated_at = now()
                           WHERE chunk_id = %s""",
                        (new_status, new_embeddable, chunk_id),
                    )
            print(f"Saved: {decision} for {title} / chunk {index}")

    print("\nReview session finished. Check the review summary SQL before embedding.")
    return 0

if __name__ == "__main__":
    raise SystemExit(main())

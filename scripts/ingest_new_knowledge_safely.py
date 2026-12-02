from __future__ import annotations
from dotenv import load_dotenv

import argparse
import hashlib
import os
import sys
from pathlib import Path

load_dotenv()

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

# Reuse the project's existing validation and chunking logic.
from ingest_knowledge_documents import (
    load_json,
    load_jsonl,
    validate_inputs,
)


def main():
    parser = argparse.ArgumentParser(
        description=(
            "Safely add new reference documents only. Existing documents "
            "and their reviewed chunks are never modified or deleted."
        )
    )
    parser.add_argument("--sources", required=True)
    parser.add_argument("--documents", required=True)
    parser.add_argument("--dry-run", action="store_true")
    args = parser.parse_args()

    sources = load_json(Path(args.sources))
    documents = load_jsonl(Path(args.documents))
    source_map, prepared_docs = validate_inputs(sources, documents)

    print("SAFE KNOWLEDGE INGESTION")
    print("Incoming sources:", len(source_map))
    print("Incoming documents:", len(prepared_docs))
    print("Mode:", "DRY RUN" if args.dry_run else "DATABASE WRITE")

    if args.dry_run:
        print(
            "Validation passed. Existing-document checks require a database "
            "connection and will be performed during the actual run."
        )
        return 0

    database_url = os.getenv("KNOWLEDGE_DATABASE_URL", "").strip()
    if not database_url:
        raise RuntimeError("KNOWLEDGE_DATABASE_URL is not configured.")

    import psycopg
    from psycopg.types.json import Jsonb

    inserted_sources = 0
    inserted_documents = 0
    skipped_documents = 0
    inserted_chunks = 0

    with psycopg.connect(database_url) as conn:
        with conn.cursor() as cur:
            source_ids = {}

            for key, source in source_map.items():
                cur.execute(
                    """
                    SELECT source_id, permitted_use, content_use_allowed
                    FROM knowledge_sources
                    WHERE source_key = %s
                    """,
                    (key,),
                )
                existing = cur.fetchone()

                if existing:
                    source_id, permitted_use, content_use_allowed = existing
                    if (
                        permitted_use != source.get("permitted_use", "LINK_ONLY")
                        or content_use_allowed != bool(source.get("content_use_allowed", False))
                    ):
                        raise RuntimeError(
                            f"Source permission mismatch for {key}. "
                            "Resolve it manually; this script will not alter source permissions."
                        )
                    source_ids[key] = source_id
                else:
                    cur.execute(
                        """
                        INSERT INTO knowledge_sources
                        (source_key, source_name, publisher, source_type, base_url,
                         license_name, license_url, attribution_text, permitted_use,
                         content_use_allowed, requires_attribution)
                        VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s)
                        RETURNING source_id
                        """,
                        (
                            key,
                            source["source_name"],
                            source.get("publisher"),
                            source["source_type"],
                            source.get("base_url"),
                            source.get("license_name"),
                            source.get("license_url"),
                            source.get("attribution_text"),
                            source.get("permitted_use", "LINK_ONLY"),
                            bool(source.get("content_use_allowed", False)),
                            bool(source.get("requires_attribution", True)),
                        ),
                    )
                    source_ids[key] = cur.fetchone()[0]
                    inserted_sources += 1

            for doc, chunks in prepared_docs:
                source_id = source_ids[doc["source_key"]]

                cur.execute(
                    """
                    SELECT document_id
                    FROM knowledge_documents
                    WHERE source_id = %s AND external_id = %s
                    """,
                    (source_id, doc["external_id"]),
                )
                if cur.fetchone():
                    skipped_documents += 1
                    continue

                policy = doc.get(
                    "content_use_policy",
                    source_map[doc["source_key"]].get("permitted_use", "LINK_ONLY"),
                )
                allowed = bool(
                    doc.get(
                        "content_use_allowed",
                        source_map[doc["source_key"]].get("content_use_allowed", False),
                    )
                )
                content = (doc.get("content") or "").strip()

                cur.execute(
                    """
                    INSERT INTO knowledge_documents
                    (source_id, external_id, title, canonical_url, document_type,
                     language_code, version_label, published_at, review_status,
                     content_use_policy, content_use_allowed, attribution_text,
                     checksum_sha256, metadata)
                    VALUES (
                        %s,%s,%s,%s,%s,%s,%s,%s,'PENDING_REVIEW',
                        %s,%s,%s,%s,%s
                    )
                    RETURNING document_id
                    """,
                    (
                        source_id,
                        doc["external_id"],
                        doc["title"],
                        doc.get("canonical_url"),
                        doc.get("document_type", "TEST_REFERENCE"),
                        doc.get("language_code", "en"),
                        doc.get("version_label"),
                        doc.get("published_at"),
                        policy,
                        allowed,
                        doc.get(
                            "attribution_text",
                            source_map[doc["source_key"]].get("attribution_text"),
                        ),
                        hashlib.sha256(content.encode("utf-8")).hexdigest() if content else None,
                        Jsonb(doc.get("metadata") or {}),
                    ),
                )
                document_id = cur.fetchone()[0]
                inserted_documents += 1

                for chunk in chunks:
                    cur.execute(
                        """
                        INSERT INTO knowledge_chunks
                        (document_id, chunk_index, section_title, content, content_hash,
                         language_code, review_status, content_use_allowed,
                         is_embeddable, embedding, embedding_model, embedding_dimension,
                         token_count, metadata)
                        VALUES (%s,%s,%s,%s,%s,%s,'PENDING_REVIEW',%s,
                                FALSE,NULL,NULL,NULL,%s,%s)
                        """,
                        (
                            document_id,
                            chunk.chunk_index,
                            chunk.section_title,
                            chunk.content,
                            chunk.content_hash,
                            doc.get("language_code", "en"),
                            allowed,
                            chunk.token_count_estimate,
                            Jsonb(chunk.metadata),
                        ),
                    )
                    inserted_chunks += 1

            cur.execute(
                """
                INSERT INTO knowledge_ingestion_runs
                (run_type, status, records_seen, records_created, records_skipped, metadata)
                VALUES (
                    'SAFE_NEW_REFERENCE_INGESTION',
                    'COMPLETED',
                    %s, %s, %s, %s
                )
                """,
                (
                    len(prepared_docs),
                    inserted_documents,
                    skipped_documents,
                    Jsonb({
                        "inserted_sources": inserted_sources,
                        "inserted_documents": inserted_documents,
                        "skipped_existing_documents": skipped_documents,
                        "inserted_chunks": inserted_chunks,
                        "review_status": "PENDING_REVIEW",
                        "embeddings_created": 0,
                    }),
                ),
            )

        conn.commit()

    print("\nINGESTION COMPLETED")
    print("New sources:", inserted_sources)
    print("New documents:", inserted_documents)
    print("Existing documents skipped:", skipped_documents)
    print("New chunks:", inserted_chunks)
    print("All new documents/chunks: PENDING_REVIEW")
    print("Existing documents/chunks: NOT MODIFIED")
    print("ChromaDB: NOT MODIFIED")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

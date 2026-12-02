
from __future__ import annotations

import argparse
import os
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]

if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from dotenv import load_dotenv

load_dotenv(ROOT / ".env")

import psycopg
from psycopg.rows import dict_row

from app.services.smart_report.knowledge.embeddings import (
    embed_documents,
    MODEL_NAME,
)

from app.services.smart_report.knowledge.vector_store import (
    upsert_chunks,
    get_collection_count,
)


ELIGIBLE_CHUNKS_SQL = """
SELECT
    c.chunk_id::text AS chunk_id,
    c.content,
    c.content_hash,
    c.section_title,
    c.language_code,
    c.metadata AS chunk_metadata,

    d.document_id::text AS document_id,
    d.title,
    d.canonical_url,
    d.document_type,
    d.content_use_policy,

    s.source_key,
    s.source_name,
    s.publisher,
    COALESCE(d.attribution_text, s.attribution_text)
        AS attribution_text

FROM knowledge_chunks c

JOIN knowledge_documents d
    ON d.document_id = c.document_id

JOIN knowledge_sources s
    ON s.source_id = d.source_id

WHERE
    c.review_status = 'APPROVED'
    AND c.is_embeddable = TRUE
    AND c.content_use_allowed = TRUE

    AND d.review_status = 'APPROVED'
    AND d.content_use_allowed = TRUE

    AND s.content_use_allowed = TRUE
    AND s.is_active = TRUE

    AND d.content_use_policy IN (
        'SHORT_EXCERPT',
        'FULL_TEXT_ALLOWED',
        'INTERNAL_LICENSED'
    )

    AND s.permitted_use IN (
        'SHORT_EXCERPT',
        'FULL_TEXT_ALLOWED',
        'INTERNAL_LICENSED'
    )

ORDER BY c.created_at, c.chunk_index;
"""


def sync(batch_size: int = 64, dry_run: bool = False):

    database_url = os.getenv("KNOWLEDGE_DATABASE_URL", "").strip()

    if not database_url:
        raise ValueError("KNOWLEDGE_DATABASE_URL is not configured.")

    if batch_size < 1 or batch_size > 512:
        raise ValueError("batch_size must be between 1 and 512.")

    print("APPROVED KNOWLEDGE -> CHROMADB")
    print("Embedding model:", MODEL_NAME)
    print("Batch size:", batch_size)

    processed = 0

    with psycopg.connect(
        database_url,
        row_factory=dict_row,
    ) as conn:

        with conn.cursor() as cursor:

            cursor.execute(ELIGIBLE_CHUNKS_SQL)

            while True:

                rows = cursor.fetchmany(batch_size)

                if not rows:
                    break

                processed += len(rows)

                if dry_run:
                    print(
                        f"Eligible batch: {len(rows)} "
                        f"| Total: {processed}"
                    )
                    continue

                texts = [row["content"] for row in rows]

                embeddings = embed_documents(texts)

                ids = [row["chunk_id"] for row in rows]

                documents = [row["content"] for row in rows]

                metadatas = []

                for row in rows:

                    metadata = {
                        "document_id": row["document_id"],
                        "title": row["title"],
                        "source_key": row["source_key"],
                        "source_name": row["source_name"],
                        "document_type": row["document_type"],
                        "language_code": row["language_code"],
                        "review_status": "APPROVED",
                        "content_use_policy": row["content_use_policy"],
                        "embedding_model": MODEL_NAME,
                    }

                    optional_fields = {
                        "canonical_url": row["canonical_url"],
                        "publisher": row["publisher"],
                        "attribution_text": row["attribution_text"],
                        "section_title": row["section_title"],
                        "content_hash": row["content_hash"],
                    }

                    for key, value in optional_fields.items():
                        if value is not None:
                            metadata[key] = str(value)

                    metadatas.append(metadata)

                upsert_chunks(
                    ids=ids,
                    documents=documents,
                    embeddings=embeddings,
                    metadatas=metadatas,
                )

                print(
                    f"Synced {len(rows)} chunks "
                    f"| Total processed: {processed}"
                )

    print("\nSYNC COMPLETED")
    print("Eligible chunks processed:", processed)

    if not dry_run:
        print("ChromaDB records:", get_collection_count())


def main():

    parser = argparse.ArgumentParser(
        description="Sync approved PostgreSQL knowledge chunks to ChromaDB."
    )

    parser.add_argument("--batch-size", type=int, default=64)
    parser.add_argument("--dry-run", action="store_true")

    args = parser.parse_args()

    sync(
        batch_size=args.batch_size,
        dry_run=args.dry_run,
    )


if __name__ == "__main__":
    main()

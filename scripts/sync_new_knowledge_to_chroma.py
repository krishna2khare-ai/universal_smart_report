
from __future__ import annotations

import os
import argparse
from pathlib import Path

import chromadb
import psycopg
from psycopg.rows import dict_row
from pgvector.psycopg import register_vector
from dotenv import load_dotenv


ROOT = Path(__file__).resolve().parents[1]
load_dotenv(ROOT / ".env")

COLLECTION_NAME = "medical_knowledge"
EXPECTED_MODEL = "BAAI/bge-small-en-v1.5"
EXPECTED_DIMENSION = 384


ELIGIBLE_SQL = """
SELECT
    c.chunk_id::text AS chunk_id,
    c.content,
    c.content_hash,
    c.section_title,
    c.language_code,
    c.embedding,
    c.embedding_model,
    c.embedding_dimension,
    d.document_id::text AS document_id,
    d.title,
    d.canonical_url,
    d.document_type,
    d.content_use_policy,
    COALESCE(d.attribution_text, s.attribution_text)
        AS attribution_text,
    s.source_key,
    s.source_name,
    s.publisher

FROM knowledge_chunks c

JOIN knowledge_documents d
    ON d.document_id = c.document_id

JOIN knowledge_sources s
    ON s.source_id = d.source_id

WHERE
    c.review_status = 'APPROVED'
    AND c.is_embeddable = TRUE
    AND c.content_use_allowed = TRUE
    AND c.embedding IS NOT NULL
    AND c.embedding_model = %s
    AND c.embedding_dimension = %s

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


def main():

    parser = argparse.ArgumentParser(
        description="Incrementally sync approved PostgreSQL chunks to ChromaDB."
    )

    parser.add_argument(
        "--apply",
        action="store_true",
        help="Insert missing records into ChromaDB."
    )

    args = parser.parse_args()

    database_url = os.getenv("KNOWLEDGE_DATABASE_URL", "").strip()

    if not database_url:
        raise RuntimeError("KNOWLEDGE_DATABASE_URL missing.")

    # Resolve ChromaDB path
    db_path = Path(
        os.getenv(
            "CHROMA_DB_PATH",
            str(ROOT / "data" / "vector_db" / "chroma")
        )
    )

    if not db_path.is_absolute():
        db_path = ROOT / db_path

    # Connect to ChromaDB
    client = chromadb.PersistentClient(
        path=str(db_path)
    )

    collection = client.get_or_create_collection(
        name=COLLECTION_NAME,
        metadata={
            "description": "Approved medical knowledge chunks",
            "embedding_model": EXPECTED_MODEL,
            "embedding_dimension": EXPECTED_DIMENSION,
            "hnsw:space": "cosine",
        },
    )

    # Fetch eligible PostgreSQL records.
    # Register pgvector before reading embedding values.
    with psycopg.connect(
        database_url,
        row_factory=dict_row
    ) as conn:

        register_vector(conn)

        with conn.cursor() as cur:

            cur.execute(
                ELIGIBLE_SQL,
                (
                    EXPECTED_MODEL,
                    EXPECTED_DIMENSION
                )
            )

            rows = cur.fetchall()

    # Connection is closed only after rows have been fetched.

    # Read existing ChromaDB IDs.
    existing_count = collection.count()

    existing_ids = set()

    for offset in range(0, existing_count, 500):

        result = collection.get(
            limit=500,
            offset=offset,
            include=[]
        )

        existing_ids.update(result["ids"])

    # Find records not yet present in ChromaDB.
    missing = [
        row for row in rows
        if row["chunk_id"] not in existing_ids
    ]

    print("\nINCREMENTAL POSTGRESQL -> CHROMADB SYNC")
    print("=======================================")

    print(f"PostgreSQL eligible chunks : {len(rows)}")
    print(f"Existing ChromaDB records  : {existing_count}")
    print(f"Missing ChromaDB records   : {len(missing)}")

    print(f"Expected model             : {EXPECTED_MODEL}")
    print(f"Expected dimensions        : {EXPECTED_DIMENSION}")

    if not args.apply:

        print("\nMode                       : READ_ONLY_DRY_RUN")
        print("ChromaDB changes           : NONE")

        return

    # Insert only missing records.
    synced = 0

    for start in range(0, len(missing), 32):

        batch = missing[start:start + 32]

        ids = []
        documents = []
        embeddings = []
        metadatas = []

        for row in batch:

            vector = row["embedding"]

            if hasattr(vector, "to_list"):
                vector = vector.to_list()

            elif hasattr(vector, "tolist"):
                vector = vector.tolist()

            else:
                raise TypeError(
                f"Unsupported embedding type: {type(vector).__name__}"
                )

            if len(vector) != EXPECTED_DIMENSION:
                raise ValueError(
                    f"Invalid vector dimension for {row['chunk_id']}: {len(vector)}"
                )

            if len(vector) != EXPECTED_DIMENSION:

                raise ValueError(
                    f"Invalid vector dimension for {row['chunk_id']}: "
                    f"{len(vector)}"
                )

            if row["embedding_model"] != EXPECTED_MODEL:
                raise ValueError(
                    f"Unexpected embedding model for {row['chunk_id']}"
                )

            ids.append(row["chunk_id"])

            documents.append(row["content"])

            embeddings.append(vector)

            metadata = {
                "document_id": row["document_id"],
                "title": row["title"],
                "source_key": row["source_key"],
                "source_name": row["source_name"],
                "document_type": row["document_type"],
                "language_code": row["language_code"],
                "review_status": "APPROVED",
                "content_use_policy": row["content_use_policy"],
                "embedding_model": EXPECTED_MODEL,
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

        # Recheck before insertion to avoid duplicate IDs.
        check = collection.get(
            ids=ids,
            include=[]
        )

        already_present = set(check["ids"])

        new_items = [
            i for i, chunk_id in enumerate(ids)
            if chunk_id not in already_present
        ]

        if new_items:

            collection.add(
                ids=[ids[i] for i in new_items],
                documents=[documents[i] for i in new_items],
                embeddings=[embeddings[i] for i in new_items],
                metadatas=[metadatas[i] for i in new_items],
            )

            synced += len(new_items)

        print(
            f"Processed batch | Newly inserted: {len(new_items)}"
        )

    print("\nSYNC COMPLETED")

    print("New records inserted :", synced)
    print("Final ChromaDB count :", collection.count())


if __name__ == "__main__":
    main()

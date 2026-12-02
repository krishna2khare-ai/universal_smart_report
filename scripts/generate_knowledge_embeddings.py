#!/usr/bin/env python
"""Generate BGE embeddings for approved Smart Report knowledge chunks.

Safety:
- Loads project-root .env before reading configuration.
- Uses the configured knowledge embedding model and dimension.
- Processes only approved, permitted, embeddable chunks with NULL embeddings.
- Never overwrites an existing vector.
- Dry-run is the default; database writes require --apply.
- Does not read patient data or modify ChromaDB.
"""
from __future__ import annotations

import argparse
import os
import sys
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[1]


def load_project_env() -> None:
    try:
        from dotenv import load_dotenv
    except ImportError as exc:
        raise RuntimeError(
            "python-dotenv is required. Install it with: "
            "python -m pip install python-dotenv"
        ) from exc
    load_dotenv(ROOT / ".env", override=False)


def get_settings() -> tuple[str, int]:
    model_name = os.getenv(
        "KNOWLEDGE_EMBEDDING_MODEL",
        "BAAI/bge-small-en-v1.5",
    ).strip()
    dimension_raw = os.getenv("KNOWLEDGE_EMBEDDING_DIMENSION", "384").strip()
    if not model_name:
        raise ValueError("KNOWLEDGE_EMBEDDING_MODEL cannot be empty.")
    try:
        dimension = int(dimension_raw)
    except ValueError as exc:
        raise ValueError(
            "KNOWLEDGE_EMBEDDING_DIMENSION must be an integer."
        ) from exc
    if dimension != 384:
        raise ValueError(
            f"Configured dimension is {dimension}; this knowledge collection "
            "is configured for 384 dimensions. Stop and reconcile the schema "
            "and vector store before embedding."
        )
    if model_name != "BAAI/bge-small-en-v1.5":
        raise ValueError(
            f"Configured model is {model_name!r}, but the current knowledge "
            "base is configured for 'BAAI/bge-small-en-v1.5'. Refusing to "
            "mix embedding models."
        )
    return model_name, dimension


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description="Generate embeddings for approved RAG knowledge chunks."
    )
    parser.add_argument(
        "--source-key",
        default=None,
        help="Optional source_key filter, e.g. medlineplus_medical_tests.",
    )
    parser.add_argument("--batch-size", type=int, default=16)
    parser.add_argument(
        "--limit",
        type=int,
        default=None,
        help="Optional maximum number of chunks, useful for testing.",
    )
    parser.add_argument(
        "--dry-run",
        action="store_true",
        help="Explicitly run a read-only precheck (also the default).",
    )
    parser.add_argument(
        "--apply",
        action="store_true",
        help="Generate and save embeddings. Required for all database writes.",
    )
    parser.add_argument(
        "--device",
        default="cpu",
        choices=["cpu"],
        help="This project currently uses CPU embeddings.",
    )
    args = parser.parse_args()
    if args.apply and args.dry_run:
        parser.error("Use either --apply or --dry-run, not both.")
    if args.batch_size < 1:
        parser.error("--batch-size must be at least 1.")
    if args.limit is not None and args.limit < 1:
        parser.error("--limit must be at least 1.")
    return args


def get_connection():
    database_url = os.getenv("KNOWLEDGE_DATABASE_URL", "").strip()
    if not database_url:
        raise ValueError("KNOWLEDGE_DATABASE_URL is not set in the project .env.")
    import psycopg
    from pgvector.psycopg import register_vector

    conn = psycopg.connect(database_url)
    register_vector(conn)
    return conn


def build_query(
    source_key: str | None,
    limit: int | None,
) -> tuple[str, list[Any]]:
    sql = """
        SELECT c.chunk_id, c.cleaned_content
        FROM knowledge_chunks AS c
        JOIN knowledge_documents AS d
          ON d.document_id = c.document_id
        JOIN knowledge_sources AS s
          ON s.source_id = d.source_id
        WHERE c.review_status = 'APPROVED'
          AND c.is_embeddable = TRUE
          AND c.content_use_allowed = TRUE
          AND c.cleaned_content IS NOT NULL
          AND BTRIM(c.cleaned_content) <> ''
          AND c.embedding IS NULL
          AND d.review_status = 'APPROVED'
          AND d.content_use_allowed = TRUE
          AND d.content_use_policy = ANY(%s)
          AND s.content_use_allowed = TRUE
          AND s.is_active = TRUE
          AND s.permitted_use = ANY(%s)
    """
    allowed_policies = [
        "SHORT_EXCERPT",
        "FULL_TEXT_ALLOWED",
        "INTERNAL_LICENSED",
    ]
    params: list[Any] = [allowed_policies, allowed_policies]
    if source_key:
        sql += " AND s.source_key = %s"
        params.append(source_key)
    sql += " ORDER BY s.source_key, d.title, c.chunk_index"
    if limit is not None:
        sql += " LIMIT %s"
        params.append(limit)
    return sql, params


def main() -> int:
    args = parse_args()
    conn = None
    try:
        load_project_env()
        model_name, expected_dimension = get_settings()

        conn = get_connection()
        sql, params = build_query(args.source_key, args.limit)
        with conn.cursor() as cur:
            cur.execute(sql, params)
            rows = cur.fetchall()

        # End the implicit transaction opened by the eligibility SELECT.
        # Otherwise conn.transaction() inside the batch loop becomes a
        # savepoint; closing the connection would roll back the outer
        # transaction and discard the apparently successful vector updates.
        conn.commit()

        eligible = len(rows)
        print("KNOWLEDGE EMBEDDING PRECHECK")
        print("============================")
        print(f"Eligible approved chunks : {eligible}")
        print(f"Model                    : {model_name}")
        print(f"Dimensions               : {expected_dimension}")
        print(f"Device                   : {args.device}")
        print("Existing vectors         : PRESERVED (embedding IS NULL filter)")
        if args.source_key:
            print(f"Source filter            : {args.source_key}")

        if not args.apply:
            print("Mode                     : READ_ONLY_DRY_RUN")
            print("PostgreSQL changes       : NONE")
            print("ChromaDB changes         : NONE")
            print("No model was loaded and no embeddings were written.")
            return 0

        if not rows:
            print("No eligible chunks found. Nothing to embed.")
            return 0

        from sentence_transformers import SentenceTransformer

        model = SentenceTransformer(model_name, device=args.device)
        model_dimension = model.get_sentence_embedding_dimension()
        if model_dimension != expected_dimension:
            raise ValueError(
                f"Loaded model reports {model_dimension} dimensions; "
                f"expected {expected_dimension}. No vectors were written."
            )

        embedded = 0
        for start in range(0, len(rows), args.batch_size):
            batch = rows[start : start + args.batch_size]
            ids = [row[0] for row in batch]
            texts = [row[1] for row in batch]

            vectors = model.encode(
                texts,
                batch_size=args.batch_size,
                convert_to_numpy=True,
                normalize_embeddings=True,
                show_progress_bar=False,
            )

            if len(vectors.shape) != 2 or vectors.shape[1] != expected_dimension:
                raise ValueError(
                    f"Model returned shape {getattr(vectors, 'shape', None)}; "
                    f"expected (*, {expected_dimension})."
                )
            if len(vectors) != len(ids):
                raise ValueError("Embedding count does not match chunk count.")

            batch_embedded = 0
            with conn.transaction():
                with conn.cursor() as cur:
                    for chunk_id, vector in zip(ids, vectors):
                        cur.execute(
                            """
                            UPDATE knowledge_chunks AS c
                            SET embedding = %s,
                                embedding_model = %s,
                                embedding_dimension = %s,
                                updated_at = NOW()
                            FROM knowledge_documents AS d
                            JOIN knowledge_sources AS s
                              ON s.source_id = d.source_id
                            WHERE c.chunk_id = %s
                              AND d.document_id = c.document_id
                              AND c.review_status = 'APPROVED'
                              AND c.is_embeddable = TRUE
                              AND c.content_use_allowed = TRUE
                              AND c.embedding IS NULL
                              AND d.review_status = 'APPROVED'
                              AND d.content_use_allowed = TRUE
                              AND d.content_use_policy = ANY(%s)
                              AND s.content_use_allowed = TRUE
                              AND s.is_active = TRUE
                              AND s.permitted_use = ANY(%s)
                            """,
                            (
                                vector.tolist(),
                                model_name,
                                expected_dimension,
                                chunk_id,
                                [
                                    "SHORT_EXCERPT",
                                    "FULL_TEXT_ALLOWED",
                                    "INTERNAL_LICENSED",
                                ],
                                [
                                    "SHORT_EXCERPT",
                                    "FULL_TEXT_ALLOWED",
                                    "INTERNAL_LICENSED",
                                ],
                            ),
                        )
                        batch_embedded += cur.rowcount
            embedded += batch_embedded
            print(
                f"Processed {min(start + len(batch), eligible)}/{eligible} "
                f"| newly saved in batch: {batch_embedded}"
            )

        print("EMBEDDING COMPLETED")
        print(f"New embeddings created  : {embedded}")
        print(f"Model                   : {model_name}")
        print(f"Dimensions              : {expected_dimension}")
        print("Existing vectors        : NOT OVERWRITTEN")
        print("ChromaDB changes        : NONE")
        return 0

    except Exception as exc:
        if conn is not None:
            conn.rollback()
        print(
            f"Embedding failed: {type(exc).__name__}: {exc}",
            file=sys.stderr,
        )
        return 1
    finally:
        if conn is not None:
            conn.close()


if __name__ == "__main__":
    raise SystemExit(main())

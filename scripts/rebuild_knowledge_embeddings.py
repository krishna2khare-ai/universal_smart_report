#!/usr/bin/env python
"""Back up existing knowledge vectors and rebuild approved vectors with BGE.

Dry-run is the default. --apply performs one PostgreSQL transaction that:
1) creates a durable backup table if needed,
2) backs up every current non-NULL vector (idempotently),
3) replaces vectors for all currently eligible approved chunks with BGE vectors.

This script does not touch ChromaDB. Rebuild/sync Chroma only after verification.
"""
from __future__ import annotations

import argparse
import os
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
MODEL = "BAAI/bge-small-en-v1.5"
DIMENSION = 384
ALLOWED = ["SHORT_EXCERPT", "FULL_TEXT_ALLOWED", "INTERNAL_LICENSED"]


def load_env() -> None:
    from dotenv import load_dotenv
    load_dotenv(ROOT / ".env", override=False)


def connect():
    import psycopg
    from pgvector.psycopg import register_vector
    url = os.getenv("KNOWLEDGE_DATABASE_URL", "").strip()
    if not url:
        raise RuntimeError("KNOWLEDGE_DATABASE_URL is missing from project .env")
    conn = psycopg.connect(url)
    register_vector(conn)
    return conn


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--apply", action="store_true", help="Back up old vectors and replace with BGE")
    parser.add_argument("--dry-run", action="store_true", help="Explicit read-only mode (default)")
    parser.add_argument("--batch-size", type=int, default=16)
    parser.add_argument("--device", choices=["cpu"], default="cpu")
    args = parser.parse_args()
    if args.apply and args.dry_run:
        parser.error("Choose either --apply or --dry-run")
    if args.batch_size < 1:
        parser.error("--batch-size must be at least 1")

    conn = None
    try:
        load_env()
        configured_model = os.getenv("KNOWLEDGE_EMBEDDING_MODEL", MODEL).strip()
        configured_dim = int(os.getenv("KNOWLEDGE_EMBEDDING_DIMENSION", str(DIMENSION)))
        if configured_model != MODEL or configured_dim != DIMENSION:
            raise RuntimeError(f"Expected {MODEL}/{DIMENSION}; found {configured_model}/{configured_dim}")

        conn = connect()
        with conn.cursor() as cur:
            cur.execute("""
                SELECT c.chunk_id, c.cleaned_content
                FROM knowledge_chunks c
                JOIN knowledge_documents d ON d.document_id = c.document_id
                JOIN knowledge_sources s ON s.source_id = d.source_id
                WHERE c.review_status = 'APPROVED'
                  AND c.is_embeddable = TRUE
                  AND c.content_use_allowed = TRUE
                  AND c.cleaned_content IS NOT NULL
                  AND BTRIM(c.cleaned_content) <> ''
                  AND d.review_status = 'APPROVED'
                  AND d.content_use_allowed = TRUE
                  AND d.content_use_policy = ANY(%s)
                  AND s.content_use_allowed = TRUE
                  AND s.is_active = TRUE
                  AND s.permitted_use = ANY(%s)
                ORDER BY s.source_key, d.title, c.chunk_index
            """, (ALLOWED, ALLOWED))
            rows = cur.fetchall()
            cur.execute("SELECT COUNT(*) FROM knowledge_chunks WHERE embedding IS NOT NULL")
            existing_count = cur.fetchone()[0]
            cur.execute("""
                SELECT embedding_model, embedding_dimension, COUNT(*)
                FROM knowledge_chunks WHERE embedding IS NOT NULL
                GROUP BY embedding_model, embedding_dimension
                ORDER BY embedding_model, embedding_dimension
            """)
            model_rows = cur.fetchall()
            cur.execute("""
                SELECT COUNT(*)
                FROM knowledge_chunks c
                JOIN knowledge_documents d ON d.document_id = c.document_id
                JOIN knowledge_sources s ON s.source_id = d.source_id
                WHERE c.review_status = 'APPROVED' AND c.is_embeddable = TRUE
                  AND c.content_use_allowed = TRUE
                  AND (c.cleaned_content IS NULL OR BTRIM(c.cleaned_content) = '')
                  AND d.review_status = 'APPROVED' AND d.content_use_allowed = TRUE
                  AND d.content_use_policy = ANY(%s)
                  AND s.content_use_allowed = TRUE AND s.is_active = TRUE
                  AND s.permitted_use = ANY(%s)
            """, (ALLOWED, ALLOWED))
            missing_clean = cur.fetchone()[0]

        print("KNOWLEDGE BGE REBUILD PRECHECK")
        print("==============================")
        print(f"Eligible approved chunks : {len(rows)}")
        print(f"Eligible missing cleaning : {missing_clean}")
        print(f"Existing vectors          : {existing_count} (will be backed up before replacement)")
        print(f"Existing model breakdown  : {model_rows}")
        print(f"Target model              : {MODEL}")
        print(f"Dimensions                : {DIMENSION}")
        print(f"Device                    : {args.device}")
        print("ChromaDB changes          : NONE")

        if missing_clean:
            raise RuntimeError("Some approved embeddable chunks still lack cleaned_content. Run and verify backfill first.")
        if not rows:
            raise RuntimeError("No eligible chunks found; refusing an empty rebuild.")
        if not args.apply:
            print("Mode                      : READ_ONLY_DRY_RUN")
            print("PostgreSQL changes        : NONE")
            print("No model loaded; no vectors changed.")
            return 0

        from sentence_transformers import SentenceTransformer
        model = SentenceTransformer(MODEL, device=args.device)
        if model.get_sentence_embedding_dimension() != DIMENSION:
            raise RuntimeError("Loaded BGE model dimension does not match 384")

        vectors = []
        for start in range(0, len(rows), args.batch_size):
            batch = rows[start:start + args.batch_size]
            encoded = model.encode(
                [r[1] for r in batch], batch_size=args.batch_size,
                convert_to_numpy=True, normalize_embeddings=True,
                show_progress_bar=True,
            )
            if encoded.ndim != 2 or encoded.shape != (len(batch), DIMENSION):
                raise RuntimeError(f"Unexpected embedding shape: {encoded.shape}")
            vectors.extend((rows[start + i][0], encoded[i].tolist()) for i in range(len(batch)))

        # Close the implicit read transaction opened by the precheck SELECTs.
        # Otherwise conn.transaction() would create only a savepoint, and the
        # outer transaction could be rolled back when the connection closes.
        conn.commit()

        # Backup and replacement are atomic: a failed update rolls back both.
        # This is now an outer transaction and commits on successful exit.
        with conn.transaction():
            with conn.cursor() as cur:
                cur.execute("""
                    CREATE TABLE IF NOT EXISTS knowledge_chunk_embedding_backup (
                        chunk_id UUID PRIMARY KEY,
                        old_embedding VECTOR(384) NOT NULL,
                        old_embedding_model TEXT,
                        old_embedding_dimension INTEGER,
                        backed_up_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
                    )
                """)
                cur.execute("""
                    INSERT INTO knowledge_chunk_embedding_backup
                        (chunk_id, old_embedding, old_embedding_model, old_embedding_dimension)
                    SELECT chunk_id, embedding, embedding_model, embedding_dimension
                    FROM knowledge_chunks
                    WHERE embedding IS NOT NULL
                    ON CONFLICT (chunk_id) DO NOTHING
                """)
                for chunk_id, vector in vectors:
                    cur.execute("""
                        UPDATE knowledge_chunks c
                        SET embedding = %s,
                            embedding_model = %s,
                            embedding_dimension = %s,
                            updated_at = NOW()
                        FROM knowledge_documents d
                        JOIN knowledge_sources s ON s.source_id = d.source_id
                        WHERE c.chunk_id = %s
                          AND d.document_id = c.document_id
                          AND c.review_status = 'APPROVED'
                          AND c.is_embeddable = TRUE
                          AND c.content_use_allowed = TRUE
                          AND c.cleaned_content IS NOT NULL
                          AND BTRIM(c.cleaned_content) <> ''
                          AND d.review_status = 'APPROVED'
                          AND d.content_use_allowed = TRUE
                          AND d.content_use_policy = ANY(%s)
                          AND s.content_use_allowed = TRUE
                          AND s.is_active = TRUE
                          AND s.permitted_use = ANY(%s)
                    """, (vector, MODEL, DIMENSION, chunk_id, ALLOWED, ALLOWED))
                    if cur.rowcount != 1:
                        raise RuntimeError(f"Eligibility changed while rebuilding chunk {chunk_id}; transaction aborted")

        print("BGE REBUILD COMPLETED")
        print(f"Vectors written           : {len(vectors)}")
        print(f"Old vectors backed up     : {existing_count}")
        with conn.cursor() as cur:
            cur.execute("SELECT COUNT(*) FROM knowledge_chunk_embedding_backup")
            backup_count = cur.fetchone()[0]
            cur.execute("""
                SELECT COUNT(*)
                FROM knowledge_chunks
                WHERE review_status = 'APPROVED'
                  AND is_embeddable = TRUE
                  AND embedding_model = %s
                  AND embedding_dimension = %s
                  AND embedding IS NOT NULL
            """, (MODEL, DIMENSION))
            verified_count = cur.fetchone()[0]
        conn.commit()
        print(f"Backup table rows         : {backup_count}")
        print(f"Verified BGE vectors      : {verified_count}")
        if verified_count != len(vectors):
            raise RuntimeError(f"Post-write verification expected {len(vectors)} BGE vectors, found {verified_count}")
        print("PostgreSQL changes        : COMMITTED")
        print("ChromaDB changes          : NONE")
        return 0
    except Exception as exc:
        if conn is not None:
            conn.rollback()
        print(f"BGE rebuild failed: {type(exc).__name__}: {exc}", file=sys.stderr)
        return 1
    finally:
        if conn is not None:
            conn.close()


if __name__ == "__main__":
    raise SystemExit(main())

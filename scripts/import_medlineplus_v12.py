from __future__ import annotations

import argparse
import hashlib
import json
import os
from pathlib import Path
from typing import Any

import psycopg
from psycopg.types.json import Jsonb

SOURCE_KEY = "medlineplus_medical_tests"
VERSION_SUFFIX = ":chunker-v1.2"
EXPECTED_TITLES = {
    "17-Hydroxyprogesterone Test",
    "Acetaminophen Level",
    "Acid-Fast Bacillus (AFB) Tests",
    "Adrenocorticotropic Hormone (ACTH)",
}

def sha256_text(value: str) -> str:
    return hashlib.sha256(value.encode("utf-8")).hexdigest()

def load_jsonl(path: Path) -> list[dict[str, Any]]:
    rows = []
    with path.open("r", encoding="utf-8") as handle:
        for line_no, line in enumerate(handle, 1):
            if not line.strip():
                continue
            try:
                row = json.loads(line)
            except json.JSONDecodeError as exc:
                raise ValueError(f"Invalid JSON at line {line_no}: {exc}") from exc
            rows.append(row)
    return rows

def validate_chunks(rows: list[dict[str, Any]]) -> None:
    if len(rows) != 32:
        raise ValueError(f"Expected 32 V1.2 chunks; found {len(rows)}")
    titles = {r.get("title") for r in rows}
    if titles != EXPECTED_TITLES:
        raise ValueError(f"Unexpected document titles: {sorted(str(x) for x in titles)}")
    seen = set()
    for i, row in enumerate(rows):
        required = ("title", "external_id", "canonical_url", "section_title",
                    "content", "word_count", "content_use_policy",
                    "content_use_allowed", "attribution_text", "metadata")
        missing = [key for key in required if key not in row]
        if missing:
            raise ValueError(f"Chunk {i} missing fields: {missing}")
        if not isinstance(row["content"], str) or not row["content"].strip():
            raise ValueError(f"Chunk {i} has empty content")
        if row["word_count"] != len(row["content"].split()):
            raise ValueError(f"Chunk {i} word_count mismatch")
        if row["metadata"].get("chunking_version") != "1.2":
            raise ValueError(f"Chunk {i} is not chunking_version 1.2")
        if row["content_use_policy"] != "FULL_TEXT_ALLOWED" or row["content_use_allowed"] is not True:
            raise ValueError(f"Chunk {i} does not carry the expected permitted-use metadata")
        if row["section_title"].strip().lower() == "references":
            raise ValueError("Reference chunks must not be imported")
        key = (row["title"], row["chunk_index"])
        if key in seen:
            raise ValueError(f"Duplicate document/chunk index: {key}")
        seen.add(key)

def main() -> int:
    parser = argparse.ArgumentParser(description="Import MedlinePlus V1.2 chunks as pending review; never embeds.")
    parser.add_argument("--input", required=True)
    parser.add_argument("--dry-run", action="store_true")
    args = parser.parse_args()

    dsn = os.environ.get("KNOWLEDGE_DATABASE_URL")
    if not dsn:
        raise RuntimeError("Set KNOWLEDGE_DATABASE_URL in this PowerShell session.")
    rows = load_jsonl(Path(args.input))
    validate_chunks(rows)

    by_title: dict[str, list[dict[str, Any]]] = {}
    for row in rows:
        by_title.setdefault(row["title"], []).append(row)

    with psycopg.connect(dsn) as conn:
        with conn.cursor() as cur:
            cur.execute(
                "SELECT source_id FROM knowledge_sources WHERE source_key = %s AND is_active = true",
                (SOURCE_KEY,),
            )
            source = cur.fetchone()
            if not source:
                raise RuntimeError(f"Active source not found: {SOURCE_KEY}")
            source_id = source[0]

            if args.dry_run:
                print("V1.2 IMPORT DRY RUN")
                print(f"Chunks validated : {len(rows)}")
                print(f"Documents        : {len(by_title)}")
                print("Review status    : PENDING_REVIEW")
                print("Embeddings       : NONE")
                print("Database writes  : NONE")
                return 0

            cur.execute(
                """INSERT INTO knowledge_ingestion_runs
                   (source_id, run_type, status, started_at, records_seen,
                    records_created, records_updated, records_skipped, errors, metadata)
                   VALUES (%s, 'REFERENCE_KNOWLEDGE_INGESTION_V1_2', 'STARTED',
                           now(), %s, 0, 0, 0, %s, %s)
                   RETURNING ingestion_run_id""",
                (source_id, len(rows), Jsonb([]), Jsonb({"chunking_version": "1.2", "source_key": SOURCE_KEY})),
            )
            run_id = cur.fetchone()[0]
            created_docs = created_chunks = skipped_chunks = 0

            for title, doc_rows in by_title.items():
                first = doc_rows[0]
                original_external_id = first["external_id"]
                versioned_external_id = original_external_id + VERSION_SUFFIX
                doc_text_hash = sha256_text("\n".join(
                    r["content"] for r in sorted(doc_rows, key=lambda x: x["chunk_index"])
                ))
                doc_metadata = {
                    "original_external_id": original_external_id,
                    "chunking_version": "1.2",
                    "ingestion_run_id": str(run_id),
                    "supersedes_version": "legacy-crawler-chunks",
                    "document_identity_versioned": True,
                }

                cur.execute(
                    """INSERT INTO knowledge_documents
                       (source_id, external_id, title, canonical_url, document_type,
                        language_code, version_label, retrieved_at, review_status,
                        content_use_policy, content_use_allowed, attribution_text,
                        checksum_sha256, metadata)
                       VALUES (%s, %s, %s, %s, 'TEST_REFERENCE', 'en',
                               'Chunker v1.2 | Crawled 2026-11-20', now(),
                               'PENDING_REVIEW', 'FULL_TEXT_ALLOWED', true,
                               %s, %s, %s)
                       ON CONFLICT (source_id, external_id) DO NOTHING
                       RETURNING document_id""",
                    (source_id, versioned_external_id, title, first["canonical_url"],
                     first["attribution_text"], doc_text_hash, Jsonb(doc_metadata)),
                )
                inserted = cur.fetchone()
                if inserted:
                    document_id = inserted[0]
                    created_docs += 1
                else:
                    cur.execute(
                        """SELECT document_id, checksum_sha256
                           FROM knowledge_documents
                           WHERE source_id = %s AND external_id = %s""",
                        (source_id, versioned_external_id),
                    )
                    existing = cur.fetchone()
                    if not existing:
                        raise RuntimeError(f"Could not resolve versioned document: {versioned_external_id}")
                    document_id = existing[0]
                    if (existing[1] or "").strip() != doc_text_hash:
                        raise RuntimeError(
                            f"Versioned document already exists with different content: {versioned_external_id}. "
                            "Do not overwrite; inspect and create a new version suffix."
                        )

                for row in doc_rows:
                    content = row["content"]
                    content_hash = sha256_text(content)
                    chunk_metadata = dict(row["metadata"])
                    chunk_metadata.update({
                        "source_external_id": original_external_id,
                        "chunking_version": "1.2",
                        "ingestion_run_id": str(run_id),
                    })
                    cur.execute(
                        """INSERT INTO knowledge_chunks
                           (document_id, chunk_index, section_title, content, content_hash,
                            language_code, review_status, content_use_allowed,
                            is_embeddable, embedding, embedding_model, embedding_dimension,
                            token_count, metadata, cleaned_content, cleaning_version)
                           VALUES (%s, %s, %s, %s, %s, 'en', 'PENDING_REVIEW',
                                   true, false, NULL, NULL, NULL, NULL, %s, %s, '1.2')
                           ON CONFLICT (document_id, chunk_index) DO NOTHING
                           RETURNING chunk_id""",
                        (document_id, row["chunk_index"], row["section_title"], content,
                         content_hash, Jsonb(chunk_metadata), content),
                    )
                    if cur.fetchone():
                        created_chunks += 1
                    else:
                        cur.execute(
                            """SELECT content_hash FROM knowledge_chunks
                               WHERE document_id = %s AND chunk_index = %s""",
                            (document_id, row["chunk_index"]),
                        )
                        existing_hash = cur.fetchone()
                        if not existing_hash or existing_hash[0].strip() != content_hash:
                            raise RuntimeError(
                                f"Chunk index conflict with different content: {title} #{row['chunk_index']}"
                            )
                        skipped_chunks += 1

            cur.execute(
                """UPDATE knowledge_ingestion_runs
                   SET status = 'COMPLETED', completed_at = now(),
                       records_created = %s, records_skipped = %s,
                       metadata = metadata || %s
                   WHERE ingestion_run_id = %s""",
                (created_chunks, skipped_chunks, Jsonb({
                    "documents_created": created_docs,
                    "chunks_created": created_chunks,
                    "chunks_skipped": skipped_chunks,
                    "chunking_version": "1.2",
                    "embeddings_created": 0,
                }), run_id),
            )

    print("V1.2 IMPORT COMPLETED")
    print(f"Documents created : {created_docs}")
    print(f"Chunks created    : {created_chunks}")
    print(f"Chunks skipped    : {skipped_chunks}")
    print("Review status     : PENDING_REVIEW")
    print("Embeddings        : NONE")
    return 0

if __name__ == "__main__":
    raise SystemExit(main())

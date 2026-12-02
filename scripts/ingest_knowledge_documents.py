from __future__ import annotations

import argparse
import hashlib
import json
import os
import sys
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from app.services.smart_report.knowledge_ingestion.ingestion import (
    prepare_chunks, validate_content_permission,
)

SOURCE_FIELDS = {
    "source_key", "source_name", "publisher", "source_type", "base_url",
    "license_name", "license_url", "attribution_text", "permitted_use",
    "content_use_allowed", "requires_attribution",
}
DOCUMENT_FIELDS = {
    "source_key", "external_id", "title", "canonical_url", "document_type",
    "language_code", "version_label", "published_at", "content_use_policy",
    "content_use_allowed", "attribution_text", "metadata", "content",
}


def load_json(path: Path):
    data = json.loads(path.read_text(encoding="utf-8"))
    if not isinstance(data, list):
        raise ValueError(f"{path} must contain a JSON array.")
    return data


def load_jsonl(path: Path):
    rows = []
    with path.open("r", encoding="utf-8") as handle:
        for line_no, line in enumerate(handle, 1):
            if line.strip():
                try:
                    rows.append(json.loads(line))
                except json.JSONDecodeError as exc:
                    raise ValueError(f"Invalid JSON on line {line_no}: {exc}") from exc
    return rows


def validate_inputs(sources: list[dict], documents: list[dict]):
    source_map = {}
    for index, source in enumerate(sources, 1):
        extra = set(source) - SOURCE_FIELDS
        missing = {"source_key", "source_name", "source_type"} - set(source)
        if extra or missing:
            raise ValueError(f"Source #{index}: missing={sorted(missing)}, unexpected={sorted(extra)}")
        key = str(source["source_key"]).strip()
        if not key or key in source_map:
            raise ValueError(f"Source #{index}: source_key is blank or duplicated.")
        policy = source.get("permitted_use", "LINK_ONLY")
        allowed = bool(source.get("content_use_allowed", False))
        validate_content_permission(policy, allowed, None)
        source_map[key] = source

    prepared_docs = []
    for index, doc in enumerate(documents, 1):
        extra = set(doc) - DOCUMENT_FIELDS
        missing = {"source_key", "external_id", "title"} - set(doc)
        if extra or missing:
            raise ValueError(f"Document #{index}: missing={sorted(missing)}, unexpected={sorted(extra)}")
        key = str(doc["source_key"]).strip()
        if key not in source_map:
            raise ValueError(f"Document #{index}: source_key '{key}' is not registered in sources JSON.")
        source_policy = source_map[key].get("permitted_use", "LINK_ONLY")
        source_allowed = bool(source_map[key].get("content_use_allowed", False))
        policy = doc.get("content_use_policy", source_policy)
        allowed = bool(doc.get("content_use_allowed", source_allowed))
        content = (doc.get("content") or "").strip()
        if content and not source_allowed:
            raise ValueError(
                f"Document #{index}: source '{key}' is not authorised for reusable content."
            )
        if allowed and not source_allowed:
            raise ValueError(
                f"Document #{index}: document-level permission cannot override source-level restrictions."
            )
        validate_content_permission(policy, allowed, content)
        if not str(doc["external_id"]).strip():
            raise ValueError(f"Document #{index}: external_id must be stable and non-empty.")
        if not str(doc["title"]).strip():
            raise ValueError(f"Document #{index}: title must be non-empty.")
        chunks = prepare_chunks(content) if content else []
        prepared_docs.append((doc, chunks))
    return source_map, prepared_docs


def main():
    parser = argparse.ArgumentParser(
        description="Register approved knowledge sources and ingest permission-checked reference documents."
    )
    parser.add_argument("--sources", required=True, help="JSON array containing source registrations.")
    parser.add_argument("--documents", required=True, help="JSONL file containing document metadata and permitted content.")
    parser.add_argument("--dry-run", action="store_true")
    args = parser.parse_args()

    try:
        sources = load_json(Path(args.sources))
        documents = load_jsonl(Path(args.documents))
        source_map, prepared_docs = validate_inputs(sources, documents)
        total_chunks = sum(len(chunks) for _, chunks in prepared_docs)
        print("KNOWLEDGE INGESTION VALIDATION")
        print(f"Sources supplied       : {len(source_map)}")
        print(f"Documents supplied     : {len(prepared_docs)}")
        print(f"Content chunks prepared: {total_chunks}")
        print(f"Metadata-only documents: {sum(not (d.get('content') or '').strip() for d, _ in prepared_docs)}")
        if args.dry_run:
            print("Mode                   : DRY RUN (no database writes)")
            for doc, chunks in prepared_docs[:10]:
                print(f"- {doc['source_key']} | {doc['title']} | chunks={len(chunks)}")
            return 0

        database_url = os.getenv("KNOWLEDGE_DATABASE_URL", "").strip()
        if not database_url:
            raise ValueError("KNOWLEDGE_DATABASE_URL is not set.")
        import psycopg
        from psycopg.types.json import Jsonb

        with psycopg.connect(database_url) as conn:
            with conn.cursor() as cur:
                source_ids = {}
                for key, source in source_map.items():
                    cur.execute("""
                        INSERT INTO knowledge_sources
                        (source_key, source_name, publisher, source_type, base_url,
                         license_name, license_url, attribution_text, permitted_use,
                         content_use_allowed, requires_attribution)
                        VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s)
                        ON CONFLICT (source_key) DO UPDATE SET
                          source_name=EXCLUDED.source_name,
                          publisher=EXCLUDED.publisher,
                          source_type=EXCLUDED.source_type,
                          base_url=EXCLUDED.base_url,
                          license_name=EXCLUDED.license_name,
                          license_url=EXCLUDED.license_url,
                          attribution_text=EXCLUDED.attribution_text,
                          permitted_use=EXCLUDED.permitted_use,
                          content_use_allowed=EXCLUDED.content_use_allowed,
                          requires_attribution=EXCLUDED.requires_attribution,
                          updated_at=NOW()
                        RETURNING source_id
                    """, (
                        key, source["source_name"], source.get("publisher"),
                        source["source_type"], source.get("base_url"),
                        source.get("license_name"), source.get("license_url"),
                        source.get("attribution_text"),
                        source.get("permitted_use", "LINK_ONLY"),
                        bool(source.get("content_use_allowed", False)),
                        bool(source.get("requires_attribution", True)),
                    ))
                    source_ids[key] = cur.fetchone()[0]

                for doc, chunks in prepared_docs:
                    source_id = source_ids[doc["source_key"]]
                    policy = doc.get("content_use_policy", source_map[doc["source_key"]].get("permitted_use", "LINK_ONLY"))
                    allowed = bool(doc.get("content_use_allowed", source_map[doc["source_key"]].get("content_use_allowed", False)))
                    content = (doc.get("content") or "").strip()
                    checksum = hashlib.sha256(content.encode("utf-8")).hexdigest() if content else None
                    cur.execute("""
                        INSERT INTO knowledge_documents
                        (source_id, external_id, title, canonical_url, document_type,
                         language_code, version_label, published_at, review_status,
                         content_use_policy, content_use_allowed, attribution_text,
                         checksum_sha256, metadata)
                        VALUES (%s,%s,%s,%s,%s,%s,%s,%s,'PENDING_REVIEW',%s,%s,%s,%s,%s)
                        ON CONFLICT (source_id, external_id) DO UPDATE SET
                          title=EXCLUDED.title,
                          canonical_url=EXCLUDED.canonical_url,
                          document_type=EXCLUDED.document_type,
                          language_code=EXCLUDED.language_code,
                          version_label=EXCLUDED.version_label,
                          published_at=EXCLUDED.published_at,
                          content_use_policy=EXCLUDED.content_use_policy,
                          content_use_allowed=EXCLUDED.content_use_allowed,
                          attribution_text=EXCLUDED.attribution_text,
                          checksum_sha256=EXCLUDED.checksum_sha256,
                          metadata=EXCLUDED.metadata,
                          updated_at=NOW()
                        RETURNING document_id
                    """, (
                        source_id, doc["external_id"], doc["title"], doc.get("canonical_url"),
                        doc.get("document_type", "TEST_REFERENCE"), doc.get("language_code", "en"),
                        doc.get("version_label"), doc.get("published_at"), policy, allowed,
                        doc.get("attribution_text", source_map[doc["source_key"]].get("attribution_text")),
                        checksum, Jsonb(doc.get("metadata") or {}),
                    ))
                    document_id = cur.fetchone()[0]
                    # Replace this document's chunks atomically. All new chunks await review.
                    cur.execute("DELETE FROM knowledge_chunks WHERE document_id=%s", (document_id,))
                    for chunk in chunks:
                        cur.execute("""
                            INSERT INTO knowledge_chunks
                            (document_id, chunk_index, section_title, content, content_hash,
                             language_code, review_status, content_use_allowed,
                             is_embeddable, embedding, embedding_model, embedding_dimension,
                             token_count, metadata)
                            VALUES (%s,%s,%s,%s,%s,%s,'PENDING_REVIEW',%s,FALSE,NULL,NULL,NULL,%s,%s)
                        """, (
                            document_id, chunk.chunk_index, chunk.section_title,
                            chunk.content, chunk.content_hash, doc.get("language_code", "en"),
                            allowed, chunk.token_count_estimate, Jsonb(chunk.metadata),
                        ))

                cur.execute("""
                    INSERT INTO knowledge_ingestion_runs
                    (run_type, status, records_seen, records_created, metadata)
                    VALUES ('REFERENCE_KNOWLEDGE_INGESTION','COMPLETED',%s,%s,%s)
                """, (len(prepared_docs), len(prepared_docs), Jsonb({
                    "source_keys": sorted(source_map),
                    "documents": len(prepared_docs),
                    "chunks": total_chunks,
                    "embeddings_created": 0,
                    "review_status": "PENDING_REVIEW",
                })))
            conn.commit()

        print("Database write          : COMPLETED")
        print("Document/chunk status   : PENDING_REVIEW")
        print("Embeddings              : NOT CREATED")
        print("Patient data            : NOT ACCEPTED BY THIS IMPORTER")
        return 0
    except Exception as exc:
        print(f"Ingestion failed: {type(exc).__name__}: {exc}")
        return 1


if __name__ == "__main__":
    raise SystemExit(main())

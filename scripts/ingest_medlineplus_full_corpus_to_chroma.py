#!/usr/bin/env python
"""
Bulk ingest the prepared MedlinePlus JSONL corpus into the existing ChromaDB.

Expected project layout:
  project_root/
    app/services/smart_report/knowledge/vector_store.py
    scripts/ingest_medlineplus_full_corpus_to_chroma.py
    data/knowledge_crawler/output_medlineplus_bulk/
      medlineplus_full_corpus_for_ingestion.jsonl

Safety / behavior:
- Dry-run by default. Use --apply to write to ChromaDB.
- Uses the project's existing vector_store.get_collection().
- Uses BAAI/bge-small-en-v1.5 and verifies 384 dimensions.
- Preserves all input metadata, including review/triage states and provenance.
- Skips IDs already present in ChromaDB; never overwrites existing records.
- Does not modify PostgreSQL or review-event tables.
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

DEFAULT_INPUT = (
    ROOT
    / "data"
    / "knowledge_crawler"
    / "output_medlineplus_bulk"
    / "medlineplus_full_corpus_for_ingestion.jsonl"
)
EXPECTED_MODEL = "BAAI/bge-small-en-v1.5"
EXPECTED_DIMENSION = 384


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description="Bulk ingest MedlinePlus chunks into the existing ChromaDB collection."
    )
    parser.add_argument("--input", type=Path, default=DEFAULT_INPUT)
    parser.add_argument("--batch-size", type=int, default=32)
    parser.add_argument(
        "--apply",
        action="store_true",
        help="Actually generate embeddings and write to ChromaDB. Without this flag, runs a read-only precheck.",
    )
    parser.add_argument(
        "--device",
        choices=["cpu"],
        default="cpu",
        help="This project uses CPU embeddings.",
    )
    args = parser.parse_args()
    if args.batch_size < 1:
        parser.error("--batch-size must be >= 1")
    return args


def load_records(path: Path) -> list[dict[str, Any]]:
    if not path.exists():
        raise FileNotFoundError(
            f"Input JSONL not found: {path}\n"
            "Copy medlineplus_full_corpus_for_ingestion.jsonl into the configured input folder "
            "or pass --input with its actual path."
        )

    records: list[dict[str, Any]] = []
    seen: set[str] = set()

    with path.open("r", encoding="utf-8") as f:
        for line_number, raw in enumerate(f, start=1):
            if not raw.strip():
                continue
            try:
                obj = json.loads(raw)
            except json.JSONDecodeError as exc:
                raise ValueError(f"Invalid JSON on line {line_number}: {exc}") from exc

            chunk_id = str(obj.get("id") or "").strip()
            text = str(obj.get("text") or "").strip()
            metadata = obj.get("metadata")

            if not chunk_id:
                raise ValueError(f"Missing id on line {line_number}.")
            if not text:
                raise ValueError(f"Empty text for id {chunk_id} on line {line_number}.")
            if not isinstance(metadata, dict):
                raise ValueError(f"metadata must be an object for id {chunk_id}.")
            if chunk_id in seen:
                raise ValueError(f"Duplicate chunk ID in input JSONL: {chunk_id}")
            seen.add(chunk_id)

            # Chroma metadata accepts scalar values, not None or nested objects.
            clean_metadata: dict[str, str | int | float | bool] = {}
            for key, value in metadata.items():
                if value is None:
                    continue
                if isinstance(value, (str, int, float, bool)):
                    clean_metadata[str(key)] = value
                else:
                    clean_metadata[str(key)] = json.dumps(
                        value, ensure_ascii=False, sort_keys=True
                    )

            model_name = clean_metadata.get("embedding_model", EXPECTED_MODEL)
            dimension = clean_metadata.get("embedding_dimension", EXPECTED_DIMENSION)
            if model_name != EXPECTED_MODEL:
                raise ValueError(
                    f"Unexpected embedding model for {chunk_id}: {model_name!r}"
                )
            if int(dimension) != EXPECTED_DIMENSION:
                raise ValueError(
                    f"Unexpected embedding dimension for {chunk_id}: {dimension!r}"
                )

            records.append(
                {
                    "id": chunk_id,
                    "text": text,
                    "metadata": clean_metadata,
                }
            )

    if not records:
        raise ValueError("No records found in the input JSONL.")
    return records


def main() -> int:
    args = parse_args()

    try:
        input_path = args.input.expanduser().resolve()
        records = load_records(input_path)

        # Import the exact project vector-store module.
        from app.services.smart_report.knowledge.vector_store import get_collection

        collection = get_collection()
        existing_count = collection.count()

        # Query existing IDs in batches to avoid overwriting current vectors.
        existing_ids: set[str] = set()
        all_input_ids = [r["id"] for r in records]
        for start in range(0, len(all_input_ids), 500):
            batch_ids = all_input_ids[start : start + 500]
            result = collection.get(ids=batch_ids, include=[])
            existing_ids.update(result.get("ids", []))

        new_records = [r for r in records if r["id"] not in existing_ids]
        skipped_existing = len(records) - len(new_records)

        print("MEDLINEPLUS CHROMADB INGESTION PRECHECK")
        print("=======================================")
        print(f"Input file                 : {input_path}")
        print(f"Input records              : {len(records)}")
        print(f"Unique input IDs           : {len(set(all_input_ids))}")
        print(f"Existing collection        : {collection.name}")
        print(f"Existing ChromaDB records  : {existing_count}")
        print(f"IDs already in ChromaDB    : {skipped_existing} (will be skipped)")
        print(f"New records to ingest      : {len(new_records)}")
        print(f"Embedding model            : {EXPECTED_MODEL}")
        print(f"Dimensions                 : {EXPECTED_DIMENSION}")
        print(f"Batch size                 : {args.batch_size}")

        if not args.apply:
            print("Mode                       : DRY RUN (no writes)")
            print("ChromaDB changes           : NONE")
            print("\nIf the counts look correct, rerun with --apply.")
            return 0

        if not new_records:
            print("\nNo new records to ingest. Existing vectors were left untouched.")
            return 0

        from sentence_transformers import SentenceTransformer

        print("\nLoading embedding model...")
        model = SentenceTransformer(EXPECTED_MODEL, device=args.device)
        actual_dimension = model.get_sentence_embedding_dimension()
        if actual_dimension != EXPECTED_DIMENSION:
            raise ValueError(
                f"Loaded model dimension is {actual_dimension}; "
                f"expected {EXPECTED_DIMENSION}. No records were written."
            )

        inserted = 0
        for start in range(0, len(new_records), args.batch_size):
            batch = new_records[start : start + args.batch_size]
            ids = [r["id"] for r in batch]
            texts = [r["text"] for r in batch]
            metadatas = [r["metadata"] for r in batch]

            vectors = model.encode(
                texts,
                batch_size=args.batch_size,
                convert_to_numpy=True,
                normalize_embeddings=True,
                show_progress_bar=False,
            )

            if len(vectors.shape) != 2 or vectors.shape[1] != EXPECTED_DIMENSION:
                raise ValueError(
                    f"Unexpected embedding output shape: {getattr(vectors, 'shape', None)}"
                )
            if len(vectors) != len(ids):
                raise ValueError("Embedding count does not match input batch size.")

            # Re-check for IDs immediately before writing. Chroma upsert is
            # intentionally avoided for existing IDs; collection.add inserts new IDs only.
            check = collection.get(ids=ids, include=[])
            just_existing = set(check.get("ids", []))
            add_positions = [
                i for i, chunk_id in enumerate(ids) if chunk_id not in just_existing
            ]
            if not add_positions:
                print(
                    f"Batch {start // args.batch_size + 1}: all IDs appeared concurrently; skipped."
                )
                continue

            collection.add(
                ids=[ids[i] for i in add_positions],
                documents=[texts[i] for i in add_positions],
                embeddings=[vectors[i].tolist() for i in add_positions],
                metadatas=[metadatas[i] for i in add_positions],
            )
            inserted += len(add_positions)
            print(
                f"Processed {min(start + len(batch), len(new_records))}/{len(new_records)} "
                f"| inserted this batch: {len(add_positions)}"
            )

        final_count = collection.count()

        # Verify every input ID is now present (including IDs that existed before).
        missing_after: list[str] = []
        for start in range(0, len(all_input_ids), 500):
            batch_ids = all_input_ids[start : start + 500]
            result = collection.get(ids=batch_ids, include=[])
            present = set(result.get("ids", []))
            missing_after.extend([x for x in batch_ids if x not in present])

        print("\nINGESTION RESULT")
        print("================")
        print(f"New records inserted       : {inserted}")
        print(f"Existing records preserved : {skipped_existing}")
        print(f"Final collection count     : {final_count}")
        print(f"Input IDs missing after    : {len(missing_after)}")
        if missing_after:
            print("First missing IDs          :", ", ".join(missing_after[:10]))
            return 2

        print("Verification               : PASSED")
        print("PostgreSQL changes         : NONE")
        return 0

    except Exception as exc:
        print(f"Ingestion failed: {type(exc).__name__}: {exc}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())

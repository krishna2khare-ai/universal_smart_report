# CR-0003 - Brief grant: read-only ChromaDB open in vector_store.py

Status: approved (CEO, 2026-12-01)
Surface: app/services/smart_report/knowledge/vector_store.py (frozen)
Granted to: lane sr-retrieval only (company/briefs/brief-sr-retrieval.md)

Change allowed: FR-ENV-03 - read paths use get_collection (never get_or_create_collection), no collection.modify,
no mkdir on read; a missing store/collection raises a clear error naming the path. Collection name
(medical_knowledge), embedding model (BAAI/bge-small-en-v1.5) and dimension (384) stay unchanged.
Write helpers used only by owner-authorized sync scripts may remain but must not be reachable from the report path.

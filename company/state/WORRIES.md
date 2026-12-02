# WORRIES - maintained by the company. Open risks and unknowns, worst first.

P | Worry | What | Logic
--|--|--|--
P0 | PostgreSQL knowledge DB is not available on this Mac | Homebrew postgresql@18 links dangle (Cellar removed), no server, no dump in project. `24576.zip` is only `base/24576` of a Windows cluster (no global/, pg_xact, WAL) - not restorable. | PG-authoritative review status, PG-Chroma consistency counts, keyword search and deterministic test links cannot be verified here. Needs an owner-supplied `pg_dump` (see DECISIONS).
P1 | 94% of indexed knowledge is PENDING_REVIEW | Chroma: 2,448 vectors; 136 legacy `review_status=APPROVED`, 2,312 `chunk_review_status_at_export` (2,310 PENDING_REVIEW, 2 APPROVED). | Under the review policy most explanations will be draft-only-labelled or unavailable. Not fixable by code.
P1 | Read path can write ChromaDB | `vector_store.get_collection()` uses `get_or_create_collection` + `collection.modify` (vector_store.py:29,65). | A wrong path silently creates an empty collection; metadata drift writes to the store. Owner explicitly forbade both.
P1 | Unknown writer touched chroma.sqlite3 on 2026-12-01 18:28 | Live sqlite hash differs from `data/vector_db.zip` (HNSW files identical). | Pristine copy of the live state taken to `~/smart_report_backups/chroma-20261201-pre-program/`; chroma-integrity gate now detects further writes.
P1 | Medical safety gate not on the production path | `_SAFETY_RULES` live in `rag_pipeline.py` / `rag_pipeline_hybrid.py`; API uses `rag_report_integration.py` -> `retriever_hybrid`. | generate-from-file may lack the diagnosis/emergency gate. Verify, then wire.
P1 | Tests depend on real patient data | `tests/test_coordinate_reextract_report.py`, `tests/phase1/test_observation_adapter.py`, `tests/phase1/test_smart_report_validation.py` read `storage/processed/<doc>/`. | Green only where real data exists; real data must not become committed fixtures.
P2 | LLM receives observation data | Groq via `llm_client.py`. | Must carry no patient identifiers - verify `prompt_builder.py` / `rag_report_integration.py`.
P2 | `.env.example` contents unverified | Read is denied by settings; excluded from git via `.env.*`. | Might hold real values or be stale. New committed template will be `env.example`.
P2 | Two writers of `structured_observations.json` | `parser.py:512` and `scripts/reextract_coordinate_observations.py:90`. | Outputs can diverge; the parser must become the single writer.
P2 | Duplicate migration numbers | `sql/knowledge/002_*` x2, `003_*` x2. | Apply order ambiguous on a fresh restore.
P3 | Stray artifacts | `app/services/smart_report/New Text Document.txt`, `app/*.zip`, `24576.zip`, `chroma_indexed_records.json`. | Confuse search; owner rule forbids zips in project. Not deleted without owner OK.
P3 | `/admin` unauthenticated, CORS `*` with credentials | `app/main.py`, `app/api/admin.py`. | Out of scope (no deployment work now).

# Phase 4 — Permission-aware knowledge ingestion

## Purpose
Register reusable reference sources and ingest authorised knowledge documents into the dedicated PostgreSQL knowledge database. Patient data is out of scope.

## Safety and content-use rules
- `LINK_ONLY` and `METADATA_ONLY`: metadata and links only; no document text or chunks.
- `SHORT_EXCERPT`, `FULL_TEXT_ALLOWED`, `INTERNAL_LICENSED`: text may be stored only when `content_use_allowed=true` is explicitly supported by the source's terms or written permission.
- Every document and chunk starts as `PENDING_REVIEW`.
- This phase does not create embeddings. Embedding is a later phase after review and approval.
- Do not ingest Mayo PDFs or MedlinePlus excerpts as reusable text without permission. MedlinePlus Connect remains metadata/link-only.
- Never place patient names, IDs, reports, results, or other patient-specific information in these input files.

## Files
- `scripts/ingest_knowledge_documents.py`
- `app/services/smart_report/knowledge_ingestion/ingestion.py`
- `data/knowledge_ingestion/sources.example.json`
- `data/knowledge_ingestion/documents.example.jsonl`

## Step 1 — Install dependency if needed
The project already uses `psycopg[binary]`. If it is missing:
```powershell
pip install "psycopg[binary]>=3.1"
```

## Step 2 — Set the database URL
Use the same PowerShell session in which `KNOWLEDGE_DATABASE_URL` was configured:
```powershell
$env:KNOWLEDGE_DATABASE_URL = "postgresql://postgres:URL_ENCODED_PASSWORD@localhost:5432/smart_report_knowledge"
```
Do not share the password in chat or commit it to source control.

## Step 3 — Validate the examples (no database writes)
From the project root:
```powershell
python scripts/ingest_knowledge_documents.py --sources data/knowledge_ingestion/sources.example.json --documents data/knowledge_ingestion/documents.example.jsonl --dry-run
```
This validates the source/document contracts. The example text is placeholder content, not medical guidance.

## Step 4 — Prepare real source files
Copy the examples to working files:
```powershell
Copy-Item data/knowledge_ingestion/sources.example.json data/knowledge_ingestion/sources.json
Copy-Item data/knowledge_ingestion/documents.example.jsonl data/knowledge_ingestion/documents.jsonl
```
Replace the example source with a real source only after checking its licence and reuse terms. Set `content_use_allowed=true` only when permission is documented. For a link-only source, omit `content` entirely.

## Step 5 — Dry run, then import
```powershell
python scripts/ingest_knowledge_documents.py --sources data/knowledge_ingestion/sources.json --documents data/knowledge_ingestion/documents.jsonl --dry-run
```
Review counts and document titles. Then:
```powershell
python scripts/ingest_knowledge_documents.py --sources data/knowledge_ingestion/sources.json --documents data/knowledge_ingestion/documents.jsonl
```

## Step 6 — Verify in pgAdmin
```sql
SELECT source_key, source_name, permitted_use, content_use_allowed
FROM knowledge_sources
ORDER BY source_key;

SELECT d.title, d.document_type, d.content_use_policy, d.content_use_allowed,
       d.review_status, COUNT(c.chunk_id) AS chunk_count
FROM knowledge_documents d
LEFT JOIN knowledge_chunks c ON c.document_id = d.document_id
GROUP BY d.document_id
ORDER BY d.created_at DESC;

SELECT run_type, status, records_seen, records_created, started_at
FROM knowledge_ingestion_runs
ORDER BY started_at DESC
LIMIT 10;
```

## Expected behaviour
- Example source registry: two sources.
- Example documents: one authorised-content placeholder with chunks, one MedlinePlus metadata-only record with zero chunks.
- All documents/chunks are `PENDING_REVIEW`.
- No embeddings are created.
- No patient data is accepted by this workflow.

## Important
The importer upserts sources and documents by stable keys. It replaces the chunks belonging to a document when that document is re-imported. Use stable `external_id` values and keep a version label. A new source edition should normally use a new `external_id` or explicit versioned document identity so prior versions can be retained.

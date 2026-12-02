# RAG Knowledge Foundation – Phase 1

## Scope

This phase creates the separate PostgreSQL + pgvector schema for reusable medical reference knowledge. It does not change the existing report generation, SQL Server source retrieval, OCR, validation, or PDF workflow.

**Patient-level data is prohibited in this database.** Do not insert patient identifiers, patient reports, individual results, prescriptions, or consultation transcripts.

## Tables

| Table | Purpose |
|---|---|
| `knowledge_sources` | Publisher, source identity, attribution, licence and permitted use |
| `knowledge_documents` | Source documents, URLs, versions, dates and review state |
| `laboratory_test_concepts` | Canonical laboratory tests, LOINC and synonyms |
| `laboratory_profile_concepts` | Canonical profiles/panels |
| `profile_test_memberships` | Profile-to-test membership with source and review confidence |
| `knowledge_chunks` | Approved reusable text chunks and 384-dimensional embeddings |
| `knowledge_chunk_test_links` | Links chunks to test concepts |
| `knowledge_chunk_profile_links` | Links chunks to profile concepts |
| `knowledge_ingestion_runs` | Import audit and error summary |

## Content governance

A chunk can only be marked embeddable when both conditions hold:
1. `review_status = 'APPROVED'`
2. `content_use_allowed = TRUE`

The database also checks this rule. The embedding column is `vector(384)` for `sentence-transformers/all-MiniLM-L6-v2`.

MedlinePlus Connect is seeded with `METADATA_ONLY` and `content_use_allowed = FALSE`. Keep its title, link, attribution and permitted metadata; do not embed its display excerpt or assume API access grants a right to copy full page content.

## PostgreSQL setup

Create a dedicated database, for example `smart_report_knowledge`. Do not reuse the SQL Server source database and do not put patient/report tables in this database.

Install packages in the project's active Python 3.11 environment:

```powershell
pip install "psycopg[binary]>=3.1"
```

Set the connection string for the current PowerShell session (replace credentials and host):

```powershell
$env:KNOWLEDGE_DATABASE_URL = "postgresql://USERNAME:PASSWORD@localhost:5432/smart_report_knowledge"
```

Test PostgreSQL and pgvector availability:

```powershell
python scripts/init_knowledge_db.py --check
```

Apply the migration:

```powershell
python scripts/init_knowledge_db.py
```

The database role needs permission to create the `vector` extension and tables. If the extension is unavailable, install the pgvector extension for your PostgreSQL distribution or use a PostgreSQL provider that supports it. Do not proceed by silently removing vector support.

## Verify tables

In `psql`:

```sql
SELECT table_name
FROM information_schema.tables
WHERE table_schema = 'public'
  AND table_name LIKE 'knowledge_%'
ORDER BY table_name;
```

Check pgvector:

```sql
SELECT extname, extversion
FROM pg_extension
WHERE extname = 'vector';
```

Check MedlinePlus policy:

```sql
SELECT source_key, permitted_use, content_use_allowed
FROM knowledge_sources
WHERE source_key = 'medlineplus_connect';
```

Expected: `METADATA_ONLY`, `false`.

## Next phase

After the user confirms the database migration:
1. Add a controlled source/document ingestion service.
2. Import LOINC test concepts and profile concepts as terminology records (not as clinical guidance).
3. Add licensed/reviewed medical reference documents.
4. Chunk only permitted content.
5. Generate embeddings only for approved, permitted chunks.
6. Implement hybrid retrieval with source citations.
7. Connect retrieval to the LLM explanation layer with strict grounding.

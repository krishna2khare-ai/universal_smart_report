# Databases: PostgreSQL knowledge DB and ChromaDB

The project has two knowledge stores. Neither holds patient data.

| Store | What | Configured by | Used by |
|---|---|---|---|
| PostgreSQL `smart_report_knowledge` | authoritative knowledge: sources, documents, chunks, LOINC test/profile concepts, links, review events | `KNOWLEDGE_DATABASE_URL` | knowledge scripts in `scripts/` (import, review, embedding, sync). The report pipeline on main does not connect to it. |
| ChromaDB, collection `medical_knowledge` | vector index of knowledge chunks for retrieval | `CHROMA_DB_PATH` (default `data/vector_db/chroma`) | report explanations (`app/services/smart_report/knowledge/`) |

**Owner rule: never write to either store without explicit owner approval, and back up first.**
Scripts that write are listed in `CLAUDE.md` (`init_knowledge_db`, `import_*`, `ingest_*`, `normalize_*`,
`link_knowledge_chunks`, `backfill_*`, `approve_*`, `review_*`, `generate_knowledge_embeddings`,
`rebuild_knowledge_embeddings`, `sync_*_to_chroma`, and others).

## PostgreSQL

### Connection

`KNOWLEDGE_DATABASE_URL` is a standard PostgreSQL URL:

```
postgresql://USER:PASSWORD@HOST:5432/smart_report_knowledge
```

URL-encode special characters in the password. Put it in `.env` (project root) or the shell; never commit it.
The schema (`sql/knowledge/001_create_knowledge_foundation.sql`) uses the `vector` extension (pgvector), so
the PostgreSQL server must have pgvector installed.

### Backup (logical dump)

Always use a logical dump. **Never copy the PostgreSQL raw data directory** (for example
`.../PostgreSQL/<version>/data`): it is tied to the exact server version, platform and shutdown state, and a
copy taken while the server runs is corrupt.

macOS / Linux:

```bash
pg_dump -Fc --no-owner -d "$KNOWLEDGE_DATABASE_URL" -f smart_report_knowledge.dump
pg_restore -l smart_report_knowledge.dump | head      # check the dump is readable
```

Windows PowerShell (not tested yet):

```powershell
pg_dump -Fc --no-owner -d $env:KNOWLEDGE_DATABASE_URL -f smart_report_knowledge.dump
pg_restore -l smart_report_knowledge.dump | Select-Object -First 10
```

`-Fc` is the custom compressed format that `pg_restore` reads. Store dumps outside the project folder; they
are not in git and must not go into a source export.

### Restore

1. Install PostgreSQL with pgvector on the target. `pg_restore` must be the same major version as the
   `pg_dump` that made the file, or newer.
2. Create an empty database, then restore into it:

```bash
createdb -h localhost -U postgres smart_report_knowledge
pg_restore --no-owner -d "postgresql://USER:PASSWORD@localhost:5432/smart_report_knowledge" smart_report_knowledge.dump
```

3. Check it: compare row counts of a few tables (for example `knowledge_sources`, `knowledge_documents`,
   `knowledge_chunks`) between source and target with `psql -d "<url>" -c "SELECT count(*) FROM knowledge_chunks;"`.
4. Point `KNOWLEDGE_DATABASE_URL` at the restored database.

Do not run `scripts/init_knowledge_db.py` on a restored database; the dump already contains the schema.

## ChromaDB

### Facts that must not change

- Library: `chromadb==1.5.9` (pinned in `requirements.txt`; this version wrote the store on disk).
- Collection: `medical_knowledge`, cosine distance.
- Embedding model: `BAAI/bge-small-en-v1.5`, 384 dimensions (`app/services/smart_report/knowledge/embeddings.py`).
  Queries must use the same model or retrieval silently degrades.
- Location: `data/vector_db/chroma` under the project root, or `CHROMA_DB_PATH`
  (a relative value is resolved from the project root).

### Backup

The store is a plain folder: `chroma.sqlite3` plus one subfolder of HNSW index files (the six files listed in `company/chroma-baseline.sha256`). To back it up:

1. Stop everything that may open it: the API (uvicorn), report generation, any script.
2. Copy the whole `data/vector_db/chroma` folder somewhere outside the project.
3. Verify the copy against the approved baseline manifest `company/chroma-baseline.sha256`.

macOS:

```bash
PROJECT="$(pwd)"                                   # run from the project root
BACKUP=~/smart_report_backups/chroma-$(date +%Y%m%d)
cp -R data/vector_db/chroma "$BACKUP"
(cd "$BACKUP" && shasum -a 256 -c "$PROJECT/company/chroma-baseline.sha256")
```

Windows PowerShell (not tested yet), run from the project root:

```powershell
$store = "data\vector_db\chroma"
Get-Content company\chroma-baseline.sha256 | ForEach-Object {
    $expected, $rel = $_ -split '\s+', 2
    $actual = (Get-FileHash -Algorithm SHA256 (Join-Path $store $rel)).Hash.ToLower()
    if ($actual -eq $expected) { "OK       $rel" } else { "MISMATCH $rel" }
}
```

Every line must be OK. A mismatch means the store changed since the baseline: stop and restore from a backup.
On the development Mac the pristine pre-program copy is `~/smart_report_backups/chroma-20261201-pre-program/`,
and the gate `chroma-integrity` in `bash company/run-gates.sh` runs this same check.

Report generation never writes to the store: `app/services/smart_report/knowledge/vector_store.py` opens it
read-only (no `mkdir`, no `get_or_create_collection`, no metadata changes) and reads through a private temporary
snapshot, because chromadb 1.5.9 records a row in `chroma.sqlite3` on every client open. A missing store or
collection raises `KnowledgeStoreUnavailable` naming the path instead of silently creating an empty one.
Scripts that call `chromadb.PersistentClient` directly on the real folder do change it; verify against the
baseline after running any of them.

### Restore

Stop everything, replace the `data/vector_db/chroma` folder with the backup copy, verify against
`company/chroma-baseline.sha256`.

### Rebuild (last resort)

The vectors can in principle be rebuilt from PostgreSQL: `scripts/generate_knowledge_embeddings.py` /
`scripts/rebuild_knowledge_embeddings.py` write BGE vectors into PostgreSQL and
`scripts/sync_approved_knowledge_to_chroma.py` embeds eligible chunks and upserts them into ChromaDB. All three WRITE and need
owner approval. A rebuild produces different bytes, so it will never match `company/chroma-baseline.sha256`;
replacing that manifest needs an owner-approved change request. The rebuild path has not been exercised in this
program. Prefer restoring a verified folder backup.

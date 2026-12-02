# RAG Embedding Phase 1

## What this adds
`scripts/generate_knowledge_embeddings.py` generates 384-dimensional embeddings for approved knowledge chunks and stores them in the existing `knowledge_chunks.embedding` vector column.

## Safety and selection rules
The script processes only rows satisfying all of these:
- `review_status = 'APPROVED'`
- `is_embeddable = TRUE`
- `cleaned_content` is not null or blank
- `embedding IS NULL`

It reads only the knowledge tables (`knowledge_chunks`, `knowledge_documents`, `knowledge_sources`). It does not read patient/report tables.

## Install
From the project root:
```powershell
pip install -r requirements-rag-embeddings.txt
```

## Dry run
Check the eligible count without loading the model or writing embeddings:
```powershell
python scripts/generate_knowledge_embeddings.py --source-key medlineplus_medical_tests --dry-run
```

## Generate
Only after a qualified human has reviewed the content and explicitly approved eligible chunks:
```powershell
python scripts/generate_knowledge_embeddings.py --source-key medlineplus_medical_tests
```

Optional small test:
```powershell
python scripts/generate_knowledge_embeddings.py --source-key medlineplus_medical_tests --limit 5
```

## Model
- `sentence-transformers/all-MiniLM-L6-v2`
- 384 dimensions
- CPU
- L2-normalized vectors

The script does not overwrite existing embeddings. It records `embedding_model`, `embedding_dimension`, and `updated_at`. It uses the installed pgvector Python adapter for psycopg.

## Important
A clean extraction is not clinical approval. Keep chunks `PENDING_REVIEW` until content has been reviewed. Do not approve all content merely to make the embedding count nonzero.

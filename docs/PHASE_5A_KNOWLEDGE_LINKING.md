# Phase 5A — Explicit knowledge-to-concept linking

This additive phase links an existing reusable knowledge chunk to an existing canonical test or profile concept. It does not create test/profile concepts, alter memberships, approve content, or generate embeddings.

## Important controls
- Test links resolve by exact LOINC code only.
- Profile links resolve by exact profile UUID only; profile names are not assumed unique.
- The chunk must exist and both chunk/document must permit content reuse.
- Document policy must be SHORT_EXCERPT, FULL_TEXT_ALLOWED, or INTERNAL_LICENSED.
- Every new link is PENDING_REVIEW.
- Existing links are not overwritten; duplicate links are skipped.
- No patient-specific data belongs in this workflow.

## Files
- `scripts/link_knowledge_chunks.py`
- `data/knowledge_linking/links.example.jsonl`

## Prepare input
Copy the example:
```powershell
New-Item -ItemType Directory -Force data/knowledge_linking
Copy-Item data/knowledge_linking/links.example.jsonl data/knowledge_linking/links.jsonl
```
Replace placeholders with real chunk UUIDs and either an exact LOINC code or profile UUID. Do not use both target identifiers in one row.

Allowed test link types: ABOUT, RELATED, PREPARATION, INTERPRETATION, LIMITATION.
Allowed profile link types: ABOUT, RELATED, COMPONENTS, INTERPRETATION.

## Dry-run
```powershell
python scripts/link_knowledge_chunks.py --input data/knowledge_linking/links.jsonl --dry-run
```

## Apply
Only after checking the dry-run and confirming the content has reuse permission:
```powershell
python scripts/link_knowledge_chunks.py --input data/knowledge_linking/links.jsonl
```

The script writes to the existing `knowledge_chunk_test_links` and `knowledge_chunk_profile_links` tables. It records an ingestion-run audit row. It never changes review status from PENDING_REVIEW and does not embed content.

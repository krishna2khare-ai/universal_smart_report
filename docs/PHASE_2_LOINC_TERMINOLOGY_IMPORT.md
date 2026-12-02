# Phase 2 – LOINC terminology import

This importer loads terminology only. It does not import clinical explanations or create embeddings.

Input: `data/processed/loinc_tests.csv`
Required columns: `LOINC_NUM`, `LONG_COMMON_NAME` (or `SHORTNAME`), `catalogue_scope_status`.
Filter: only `LAB_CANDIDATE`.
Target: `laboratory_test_concepts`.
Source: `knowledge_sources.source_key = loinc_2_83`.
New concepts: `PENDING_REVIEW`.
Patient-level data: none.

## Smoke test

From the project root:

```powershell
python scripts/import_loinc_knowledge.py --dry-run --limit 5
```

Inspect the five displayed codes and names.

## Import a small batch

```powershell
python scripts/import_loinc_knowledge.py --limit 25
```

Verify in pgAdmin:

```sql
SELECT COUNT(*) FROM laboratory_test_concepts;

SELECT loinc_code, canonical_name, review_status
FROM laboratory_test_concepts ORDER BY loinc_code LIMIT 25;
```

Only after the 25-record test is correct, run the full import:

```powershell
python scripts/import_loinc_knowledge.py
```

The import is idempotent by LOINC code. It preserves existing review status on updates. LOINC is treated as terminology, not medical advice or explanatory knowledge.

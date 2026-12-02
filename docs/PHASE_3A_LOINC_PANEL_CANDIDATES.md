# Phase 3A — LOINC panel candidate discovery/import

## Purpose
Register a conservative subset of LOINC panel concepts as *candidates* in
`laboratory_profile_concepts`. This is not approval that a LOINC panel is a
profile used by the local laboratory.

## Safety and scope
- Uses exact `CLASS` values from `data/processed/loinc_tests.csv`.
- Default allowlist is limited to laboratory-oriented panel classes.
- All new profile concepts are `PENDING_REVIEW`.
- Existing review status is preserved on re-import.
- LOINC source code, class, version, scope status and attributes are stored in JSONB `properties`.
- Does not create `profile_test_memberships`: LOINC part links describe concept attributes,
  not panel-to-component membership.
- Does not create embeddings.
- Does not modify the existing report-generation pipeline or patient data.

## Install requirement
`psycopg[binary]` must already be installed as part of the RAG foundation.

## Run from project root
Dry run (default):
```powershell
python scripts/import_loinc_panel_candidates.py
```

Small dry-run sample:
```powershell
python scripts/import_loinc_panel_candidates.py --limit 20
```

Import only after reviewing the selected classes/counts:
```powershell
python scripts/import_loinc_panel_candidates.py --apply
```

The command requires `KNOWLEDGE_DATABASE_URL` for `--apply`.

## Custom class selection
Pass exact comma-separated LOINC class values:
```powershell
python scripts/import_loinc_panel_candidates.py --classes "PANEL.CHEM,PANEL.MICRO,PANEL.HEM/BC"
```

## Verification
```sql
SELECT COUNT(*) AS profile_candidates
FROM laboratory_profile_concepts
WHERE category = 'LOINC_PANEL_CANDIDATE';

SELECT
    properties->>'loinc_class' AS loinc_class,
    review_status,
    COUNT(*)
FROM laboratory_profile_concepts
WHERE category = 'LOINC_PANEL_CANDIDATE'
GROUP BY properties->>'loinc_class', review_status
ORDER BY loinc_class, review_status;

SELECT *
FROM knowledge_ingestion_runs
WHERE run_type = 'LOINC_PANEL_CANDIDATE_IMPORT'
ORDER BY started_at DESC
LIMIT 5;
```

Memberships remain empty until an authoritative panel-to-component relationship
source is identified and validated.

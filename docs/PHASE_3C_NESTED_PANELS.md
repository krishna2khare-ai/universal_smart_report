# Phase 3C — Nested LOINC panel relationships

## What this adds
A dedicated `profile_profile_memberships` table to represent explicit
LOINC panel-to-panel edges. The existing `profile_test_memberships` table
and all 12,766 imported rows remain unchanged.

## Step 1: Apply migration
Open `sql/knowledge/002_nested_profile_memberships.sql` in pgAdmin and execute
it against `smart_report_knowledge`. It is idempotent and creates indexes,
foreign keys, a self-edge guard and a confidence check.

## Step 2: Dry run
From project root:
```powershell
python scripts/import_loinc_nested_panels.py --input "data/reference/loinc/AccessoryFiles/PanelsAndForms/PanelsAndForms.csv"
```
The script requires `KNOWLEDGE_DATABASE_URL` and reads PostgreSQL to resolve
profile LOINC codes. Dry-run performs SELECTs only.

Optional small sample:
```powershell
python scripts/import_loinc_nested_panels.py --limit 100
```

## Step 3: Apply after reviewing dry-run counts
```powershell
python scripts/import_loinc_nested_panels.py --input "data/reference/loinc/AccessoryFiles/PanelsAndForms/PanelsAndForms.csv" --apply
```

## Behaviour
- Uses exact ParentLoinc -> Loinc edges from LOINC PanelsAndForms 2.83.
- Both parent and child must resolve to existing profile concepts.
- New edges are PENDING_REVIEW, confidence 0.950.
- Sequence and optionality/condition metadata are stored in JSONB notes.
- Idempotent on (parent_profile_id, child_profile_id, membership_source_id).
- Audit statuses match the existing DB constraint: STARTED, COMPLETED,
  COMPLETED_WITH_WARNINGS.
- Does not update or delete the existing profile-to-test memberships.
- Does not create embeddings or touch patient data.

## Verification
```sql
SELECT review_status, COUNT(*)
FROM profile_profile_memberships
GROUP BY review_status;

SELECT COUNT(*) AS loinc_nested_edges
FROM profile_profile_memberships
WHERE membership_source_id = (
  SELECT source_id FROM knowledge_sources WHERE source_key = 'loinc_2_83'
);

SELECT run_type, status, records_seen, records_created, records_skipped, errors
FROM knowledge_ingestion_runs
WHERE run_type = 'LOINC_NESTED_PANEL_IMPORT'
ORDER BY started_at DESC
LIMIT 5;
```

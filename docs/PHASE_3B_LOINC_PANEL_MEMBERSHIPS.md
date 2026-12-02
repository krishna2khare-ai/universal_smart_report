# Phase 3B — LOINC Panels and Forms membership import

## Important schema limitation
The current `profile_test_memberships` table connects one profile concept to
one test concept. It cannot represent a panel nested inside another panel.
This importer therefore imports only explicit parent-to-child rows where the
parent resolves to an existing `laboratory_profile_concepts` record and the
child resolves to an existing `laboratory_test_concepts` record. Nested panel
children and unresolved concepts are counted, not forced into the wrong table.

## Dry run
From the project root:
```powershell
python scripts/import_loinc_panel_memberships.py --input "data/reference/loinc/AccessoryFiles/PanelsAndForms/PanelsAndForms.csv"
```
The importer requires `KNOWLEDGE_DATABASE_URL` even for dry-run because it
must resolve LOINC codes against the imported PostgreSQL concepts. Dry-run
performs SELECTs only and creates no audit row or memberships.

Small sample:
```powershell
python scripts/import_loinc_panel_memberships.py --limit 100
```

## Apply
Only after reviewing the dry-run counts:
```powershell
python scripts/import_loinc_panel_memberships.py --input "data/reference/loinc/AccessoryFiles/PanelsAndForms/PanelsAndForms.csv" --apply
```

## Behaviour
- Uses exact `ParentLoinc` -> `Loinc` relationship from the official PanelsAndForms file.
- Excludes self/root rows where ParentLoinc equals Loinc.
- Resolves parent via `laboratory_profile_concepts.properties->>'loinc_code'`.
- Resolves child via `laboratory_test_concepts.loinc_code`.
- Creates memberships as `PENDING_REVIEW`.
- Preserves sequence and panel-specific fields in membership notes JSON text.
- Uses the LOINC source row as membership_source_id.
- Uses allowed ingestion statuses STARTED, COMPLETED, COMPLETED_WITH_WARNINGS.
- Idempotency check skips an existing profile/test pair.
- No embeddings and no patient data are involved.

## Verification SQL
```sql
SELECT review_status, COUNT(*)
FROM profile_test_memberships
GROUP BY review_status;

SELECT COUNT(*) AS loinc_memberships
FROM profile_test_memberships
WHERE membership_source_id = (
  SELECT source_id FROM knowledge_sources WHERE source_key = 'loinc_2_83'
);

SELECT *
FROM knowledge_ingestion_runs
WHERE run_type = 'LOINC_PANEL_MEMBERSHIP_IMPORT'
ORDER BY started_at DESC
LIMIT 5;
```

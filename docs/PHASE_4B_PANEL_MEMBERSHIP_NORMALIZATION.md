# Phase 4B — LOINC panel membership normalization

## Purpose
Create a separate, queryable normalized representation of the existing LOINC
panel membership details. The original `profile_test_memberships` rows and
their `notes` text are never rewritten. Membership review statuses are not
changed. No patient data or embeddings are involved.

## Files
- `sql/knowledge/003_panel_membership_normalization.sql`
- `scripts/normalize_loinc_panel_memberships.py`

## Conditionality values
Meanings follow the LOINC Users' Guide, section 7.4:
- `R`: Required
- `O`: Optional
- `C`: Conditional
- `R-a`: Required with alternatives
- `Rflx`: Reflex
- `Rflx-a`: Reflex with alternatives
- Empty: Unspecified in source; it is not automatically an error.
- Any other value: Unrecognized; preserve exact raw value and flag for review.

References:
- https://loinc.org/kb/users-guide/panels/representing-conditionality
- https://loinc.org/kb/users-guide/additional-content-in-the-loinc-distribution/panels-and-forms-file

## Step 1 — Dry run
From the project root, with `KNOWLEDGE_DATABASE_URL` set:
```powershell
python scripts/normalize_loinc_panel_memberships.py
```
Dry-run performs SELECTs only. It does not create the new table or write data.

Expected counts based on the currently observed database:
- Total rows: 12,766
- Recognized: 4,793
- Unspecified: 7,972
- Unrecognized: 1 (`r`)
The exact count is recomputed from the live database. If counts differ, inspect the output before applying.

## Step 2 — Apply
Only after reviewing dry-run output:
```powershell
python scripts/normalize_loinc_panel_memberships.py --apply
```
This creates `profile_test_membership_details` and upserts one normalized row per existing membership. It also writes an ingestion audit row.

## Data preservation
- `raw_conditionality_code` preserves the exact original code, including lowercase `r`.
- `conditionality_code` is populated only for exact recognized codes; unknown values are not uppercased or guessed.
- Blank values become `UNSPECIFIED`, not `REQUIRED`.
- Original notes, source metadata, membership confidence and review status remain unchanged.
- `condition_for_inclusion`, `allowable_alternative`, sequence, entry type, source file/version, and parent/child LOINC codes are copied into separate queryable fields while the full source payload is retained as JSONB.
- All normalized records are descriptive metadata; they do not approve or determine a local laboratory's panel composition.

## Verify in pgAdmin
```sql
SELECT conditionality_status, COUNT(*)
FROM profile_test_membership_details
GROUP BY conditionality_status
ORDER BY conditionality_status;

SELECT raw_conditionality_code, conditionality_code,
       conditionality_description, COUNT(*)
FROM profile_test_membership_details
GROUP BY 1, 2, 3
ORDER BY 1 NULLS FIRST;

SELECT raw_conditionality_code, parent_loinc, child_loinc, source_payload
FROM profile_test_membership_details
WHERE conditionality_status = 'UNRECOGNIZED';

SELECT COUNT(*) AS original_memberships
FROM profile_test_memberships;

SELECT COUNT(*) AS normalized_memberships
FROM profile_test_membership_details;

SELECT review_status, COUNT(*)
FROM profile_test_memberships
GROUP BY review_status;
```

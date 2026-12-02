# BRIEF: sr-extract

_Type: program-workstream (Wave 1, speed mode). Date: 2026-12-01._

**Spec: `company/specs/spec-smart-report-v1.md` + `company/specs/spec-smart-report-v1-amendment-1.md` (amendment wins)** - read both in full, and `company/specs/owner-request-2026-12-01.md`. This file only says which paths are yours.

> Frozen `surfaces[]` are judged at commit (guard_commit). `always[]` paths are hard-blocked. Do not hand-edit `company/witnesses.json`.

## You own
- `app/core/` (new paths module) and `app/schemas/smart_report.py` (new: the amendment C contract as str Enums / TypedDicts)
- `app/services/observation_extraction/` (parser.py, matcher.py, loinc_mapping_config.json, ...)
- `app/services/ingestion/`, `app/services/patient_metadata/`, `app/services/unified_extraction/`, `app/services/result_validation/`
- `app/services/smart_report/observation_adapter.py`
- `scripts/reextract_coordinate_observations.py`, `scripts/build_unified_extraction.py`
- `tests/extraction/` (new), `tests/conftest.py` (new), and the three storage-reading tests:
  `tests/test_coordinate_reextract_report.py`, `tests/phase1/test_observation_adapter.py`, `tests/phase1/test_smart_report_validation.py`

FRs: FR-ENV-02, FR-EXT-01..10 (FR-EXT-07: provide the detection helpers - non-PDF, unreadable, generated Smart Report,
zero observations - callable by the Wave 2 endpoint), FR-NORM-01..08, amendment C (producer). Target: S1 40/40 per the S1
answer key; the existing synthetic test pack per its ground_truth.json.

Nothing else. Anything not listed is read-only to you; report needed changes outside it.

## Done
The FRs in your paths are true in code with tests. Evidence floor (amendment A.2 - speed mode): `bash company/run-gates.sh`
green from your worktree; `git diff --name-only main...HEAD` inside your paths; commits conventional with trailer
`Task: sr-extract`, explicit paths staged, using `git -C "<literal worktree path>" commit`. Report: what changed, pasted gate
ladder, FR checklist (done / partial / not done - honest), measured numbers, worries.

# BRIEF: sr-ganesh

_Type: feature lane (speed mode). Date: 2026-12-01._

**Spec: `company/specs/spec-smart-report-v1.md` + amendments `-amendment-1.md` and `-amendment-2.md` (latest wins)** - read all three.

## You own
- `app/services/ingestion/`, `app/services/observation_extraction/`, `app/services/patient_metadata/`, `app/services/unified_extraction/`
- `tests/extraction/`

FRs: FR-EXT-11, FR-EXT-12 (keep S1 40/40 and the synthetic scores - run scripts/synthetic/score_extraction.py before and after). Nothing else is yours; report needed changes outside these paths.

## Done
FRs true in code with tests; `bash company/run-gates.sh` green from your worktree; commits with trailer `Task: sr-ganesh`,
explicit paths, via `git -C "<literal worktree path>" commit`. Report: changed paths, gate ladder, FR checklist, image
paths you looked at, worries.

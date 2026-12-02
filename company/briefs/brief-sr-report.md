# BRIEF: sr-report

_Type: program-workstream (Wave 2 started early against the pinned contract, speed mode). Date: 2026-12-01._

**Spec: `company/specs/spec-smart-report-v1.md` + `company/specs/spec-smart-report-v1-amendment-1.md` (amendment wins)** - read both in full, and `company/specs/owner-request-2026-12-01.md`. This file only says which paths are yours.

> Frozen `surfaces[]` are judged at commit (guard_commit). `always[]` paths are hard-blocked. Do not hand-edit `company/witnesses.json`.

## You own
- `app/api/reports.py`
- `app/services/report_generation/` (pdf_generator.py and helpers)
- `app/services/smart_report/pipeline.py` (new: the one generate-from-PDF service used by the endpoint and the CLI)
- `scripts/generate_smart_report.py` (new CLI: one PDF or a folder -> draft Smart Report PDF + JSON)
- `tests/e2e/` (new)

FRs: FR-PDF-01..07, FR-EXT-07 wiring at the endpoint/pipeline (use sr-extract's detection helpers once merged; until then
implement the checks inside pipeline.py and keep them swappable), BR-SR-01 (banner on every page, rendered with U+2014;
write it in code as an escape), OQ-SR-07 (stamp a generated-report marker into PDF metadata), FR-QA-02, FR-QA-03,
amendment A.1 (no pending-review labels). Lanes sr-extract (observations, metadata) and sr-retrieval (explanations) are
being built in parallel: code against the amendment C keys with fixtures; integration happens when they merge.

Nothing else. Anything not listed is read-only to you; report needed changes outside it.

## Done
The FRs in your paths are true in code with tests. Evidence floor (speed mode): `bash company/run-gates.sh` green from your
worktree; `git diff --name-only main...HEAD` inside your paths; commits conventional with trailer `Task: sr-report`,
explicit paths staged, using `git -C "<literal worktree path>" commit`. Report: what changed, pasted gate ladder, FR
checklist (done / partial / not done), a rendered page image path you looked at, worries.

# BRIEF: sr-explain

_Type: feature lane (speed mode). Date: 2026-12-01._

**Spec: `company/specs/spec-smart-report-v1.md` + amendments `-amendment-1.md` and `-amendment-2.md` (latest wins)** - read all three.

## You own
- `app/services/smart_report/generation/` (prompts, structured sections, panel intros, safety/grounding on sections)
- `app/services/smart_report/knowledge/` (only if panel-level retrieval needs a helper)
- `tests/retrieval/`

FRs: FR-EXP-01, FR-EXP-02. Nothing else is yours; report needed changes outside these paths.

## Done
FRs true in code with tests; `bash company/run-gates.sh` green from your worktree; commits with trailer `Task: sr-explain`,
explicit paths, via `git -C "<literal worktree path>" commit`. Report: changed paths, gate ladder, FR checklist, image
paths you looked at, worries.

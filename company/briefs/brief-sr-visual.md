# BRIEF: sr-visual

_Type: feature lane (speed mode). Date: 2026-12-01._

**Spec: `company/specs/spec-smart-report-v1.md` + amendments `-amendment-1.md` and `-amendment-2.md` (latest wins)** - read all three.

## You own
- `app/services/report_generation/` (variants as new modules; keep `classic` = today's pdf_generator output)
- `app/services/smart_report/pipeline.py` (variant parameter only), `app/api/reports.py` (variant form field only)
- `scripts/generate_smart_report.py` (--variant), `tests/e2e/` (new variant tests; keep existing ones green)

FRs: FR-VIS-01, FR-VIS-02, FR-VIS-03; render FR-EXP-01 sections / FR-EXP-02 panel intros when present, fall back when absent. Nothing else is yours; report needed changes outside these paths.

## Done
FRs true in code with tests; `bash company/run-gates.sh` green from your worktree; commits with trailer `Task: sr-visual`,
explicit paths, via `git -C "<literal worktree path>" commit`. Report: changed paths, gate ladder, FR checklist, image
paths you looked at, worries.

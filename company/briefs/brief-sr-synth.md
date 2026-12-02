# BRIEF: sr-synth

_Type: program-workstream (Wave 1, speed mode). Date: 2026-12-01._

**Spec: `company/specs/spec-smart-report-v1.md` + `company/specs/spec-smart-report-v1-amendment-1.md` (amendment wins)** - read both in full, and `company/specs/owner-request-2026-12-01.md`. This file only says which paths are yours.

> Frozen `surfaces[]` are judged at commit (guard_commit). `always[]` paths are hard-blocked. Do not hand-edit `company/witnesses.json`.

## You own
- `scripts/synthetic/` (new)
- `tests/fixtures/synthetic_lab_reports/` (new: the 20 PDFs, answer keys, manifest)
- `tests/synthetic/` (new: tests that each generated PDF's text layer / page images agree with its answer key)

FRs: FR-SYN-01..04. Visual reference for the S1 layout: render pages of
`/Volumes/AMZ/universal_smart_report 2/storage/ingested/58c919b7-08be-4d44-a1f3-89916ea1107c.pdf` to PNG under /tmp and
look at them (real patient data: view only, never copy its identities or values into fixtures). Other layouts:
`test_documents/smart_report_test_pack/`.

Nothing else. Anything not listed is read-only to you; report needed changes outside it.

## Done
The FRs in your paths are true in code with tests. Evidence floor (amendment A.2 - speed mode): `bash company/run-gates.sh`
green from your worktree; `git diff --name-only main...HEAD` inside your paths; commits conventional with trailer
`Task: sr-synth`, explicit paths staged, using `git -C "<literal worktree path>" commit`. Report: what changed, pasted gate
ladder, FR checklist (done / partial / not done - honest), measured numbers, worries.

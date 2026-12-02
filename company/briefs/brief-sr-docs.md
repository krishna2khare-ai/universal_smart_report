# BRIEF: sr-docs

_Type: program-workstream (Wave 3, speed mode). Date: 2026-12-01._

**Spec: `company/specs/spec-smart-report-v1.md` + `company/specs/spec-smart-report-v1-amendment-1.md`** - read both. This file only says which paths are yours.

## You own
- `docs/SETUP_MACOS.md`, `docs/SETUP_WINDOWS.md`, `docs/DATABASES.md`, `docs/EXPORT_TO_WINDOWS.md` (new)
- `env.example` (new, project root; names + comments only, no values)
- `README.md` (new, project root; short: what it is, where the docs are, how to generate a report)

FRs: FR-ENV-04, FR-WIN-01, FR-WIN-02, FR-WIN-03. Nothing else is yours.

## Done
Docs match the code on main (verify every command and env var name by grep, do not invent). Gates green; commit with
`Task: sr-docs` via `git -C "<literal worktree path>" commit`, explicit paths. Report: files, gate ladder, anything unverifiable.

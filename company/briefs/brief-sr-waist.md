# BRIEF: sr-waist

_Type: program-workstream (Wave 0 - narrow waist + structure). Date: 2026-12-01._

**Spec: `company/specs/spec-smart-report-v1.md`** - read it in full, and before it the owner's text
`company/specs/owner-request-2026-12-01.md`. The spec is your requirement. This file only says which
paths are yours and what Wave 0 must leave behind.

> Frozen `surfaces[]` are judged at commit: `guard_commit` BLOCKs an
> UNDECLARED change to a matching path (the path matches AND no file in
> `company/change-requests/` names it). Unrecoverable `always[]` artifacts
> (.env, evidence, witnesses, accepted ADRs) stay hard-BLOCK mid-flight.
> Do not hand-edit `company/witnesses.json`.

## You own
- `app/core/` (new) - the project-paths module (FR-ENV-02)
- `app/schemas/smart_report.py` (new) - the shared observation / report payload contract and its str Enums
- `tests/contract/` (new) and `tests/conftest.py` (new)
- Path-resolution edits ONLY (replace cwd-relative / hardcoded path building with the paths module, no behavior change)
  in: `app/api/`, `app/services/` (all packages), `scripts/reextract_coordinate_observations.py`,
  `scripts/build_unified_extraction.py`, `scripts/generate_extraction_draft.py`, `scripts/evaluate_rag_retrieval.py`,
  and the three storage-reading tests (`tests/test_coordinate_reextract_report.py`, `tests/phase1/test_observation_adapter.py`,
  `tests/phase1/test_smart_report_validation.py`). EXCLUDED: `app/services/smart_report/knowledge/vector_store.py` (frozen;
  the retrieval lane owns FR-ENV-03 there).
- Architecture docs: `company/specs/ownership-smart-report-v1.md`, `company/specs/waves-smart-report-v1.md`,
  `company/adr/` (proposed ADRs + README index).

Nothing else. Anything not listed is read-only to you. If the fix you need lives outside these paths,
report it; do not make it.

## Done
1. The contract is LANDED IN CODE, additive to today's JSON shapes (`structured_observations.json`, the report payload built
   by `observation_adapter.py` / `rag_report_integration.py` / consumed by `pdf_generator.py`): existing keys keep their
   meaning; new keys and Enums cover every field the spec's FR-EXT / FR-NORM / FR-RAG / FR-PDF requirements need to pass
   between lanes. Contract tests fail if a lane invents a second shape.
2. FR-ENV-02 true: one paths module; the gate's `SMART_REPORT_STORAGE_DIR` / `SMART_REPORT_DATA_DIR` env vars honoured; the
   three storage-reading tests pass from a worktree (no `storage/` there) via the env vars.
3. Wave 0 acceptance test (committed): the EXISTING pipeline functions run one synthetic digital document from the test pack
   end to end into the contract and a draft PDF, with retrieval and LLM stubbed. It may assert little about accuracy - its
   job is to prove the contract carries a real happy path before Wave 1.
4. Ownership map: Wave 1+ lanes -> exact owned paths, disjoint, with the shared (read-only) surfaces named. Starting point
   to validate or overrule with reasons: lane `sr-extract` (extraction + normalization + panels: `observation_extraction/`,
   `ingestion/`, `patient_metadata/`, `unified_extraction/`, `smart_report/observation_adapter.py`), lane `sr-retrieval`
   (`smart_report/knowledge/` incl. the vector_store.py grant, `smart_report/generation/`, consistency/sync scripts), lane
   `sr-report` (Wave 2: `app/api/reports.py`, `report_generation/`, pipeline service + CLI, e2e/validation), lane `sr-docs`
   (Wave 3: `docs/`, `env.example`).
5. Wave plan with hard, testable exit criteria per wave; frozen-surface proposals as exact JSON for the CEO; proposed ADRs
   for the waist, the single-writer rule for `structured_observations.json`, and the paths module.
6. Real-data rule for lanes: no lane writes into the main checkout's `storage/`; define how a lane runs real samples
   (lane-private storage dir outside the project via the paths module env vars).

Owner constraint on your options memo: no rewrite of the application; options differ only in how the waist is shaped and
placed inside the existing architecture. Keep the memo short.

Evidence floor, not negotiable:
- `bash company/run-gates.sh` green - run it yourself before reporting (from your worktree)
- no edits outside your paths (`git diff --name-only main...HEAD`)
- tests added for the behavior you built; existing 71 tests + 21 subtests still pass
- `MODULE.md` in `app/core/`
- commits per `company/GIT.md`: conventional, `Task: sr-waist` trailer, explicit paths staged
- report per `company/templates/REPORT-TEMPLATE.md`

## Report back
Facts: what changed (paths), gate ladder (pasted), which FRs you made true, ownership diff, CRs filed, frozen-surface JSON
proposals, where you exercised judgment and why, worries for the CEO.

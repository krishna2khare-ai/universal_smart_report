# BRIEF: sr-retrieval

_Type: program-workstream (Wave 1, speed mode). Date: 2026-12-01._

**Spec: `company/specs/spec-smart-report-v1.md` + `company/specs/spec-smart-report-v1-amendment-1.md` (amendment wins)** - read both in full, and `company/specs/owner-request-2026-12-01.md`. This file only says which paths are yours.

> Frozen `surfaces[]` are judged at commit (guard_commit). `always[]` paths are hard-blocked. Do not hand-edit `company/witnesses.json`.

## You own
- `app/services/smart_report/knowledge/` INCLUDING the frozen `app/services/smart_report/knowledge/vector_store.py`
  (brief grant, CR-0003: FR-ENV-03 read-only open only - keep collection name, model, dimension unchanged)
- `app/services/smart_report/generation/`
- `scripts/evaluate_rag_retrieval.py`, `scripts/knowledge_consistency_report.py` (new), `scripts/knowledge_sync_dry_run.py` (new)
- `tests/retrieval/` (new), `test_rag_safety_gate.py`, `tests/test_rag_pipeline_safety.py`

FRs: FR-ENV-03, FR-RAG-01..04, 06, 08, 09, 10 (05 and 07 per amendment A.1), FR-SYNC-01..03 (read-only; PostgreSQL side
reports "unreachable" when KNOWLEDGE_DATABASE_URL is not reachable), FR-KNOW-01..03 for the S1 observations, amendment C
(explanation record). Inputs follow the amendment C observation keys; until sr-extract merges, build against those key names
with fixtures. Real retrieval runs use a lane-private Chroma copy (amendment D).

Nothing else. Anything not listed is read-only to you; report needed changes outside it.

## Done
The FRs in your paths are true in code with tests. Evidence floor (amendment A.2 - speed mode): `bash company/run-gates.sh`
green from your worktree; `git diff --name-only main...HEAD` inside your paths; commits conventional with trailer
`Task: sr-retrieval`, explicit paths staged, using `git -C "<literal worktree path>" commit`. Report: what changed, pasted gate
ladder, FR checklist (done / partial / not done - honest), measured numbers, worries.

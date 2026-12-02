# DECISIONS - maintained by the company. Durable choices and their rationale.

## 2026-12-01 - Owner scope decision (from the /company request)
- Single objective: original lab PDF -> accurate, patient-friendly draft Smart Report PDF, knowledge from PostgreSQL + ChromaDB.
- SQL-based patient-data injection pipeline excluded from the active workflow; isolate, do not delete without approval.
- PostgreSQL = authoritative knowledge + review status; ChromaDB = vectors; original PDF = only source of patient data and reference ranges.
- No DB/Chroma modification without explicit authorization; prepare dry-run sync instead. Proceed with existing knowledge if no authorization.
- Cross-platform (macOS dev -> Windows). Owner authorized: fresh macOS env, requirements completion, git baseline excluding sensitive data.

## 2026-12-01 - CEO defaults applied at adoption (owner may veto)
1. Git baseline `85de6b6` excludes `.env*`, `storage/`, `test_documents/*.pdf`, all `*.zip`, `data/vector_db`, `data/reference`, large `data/processed`. Reason: patient data, secrets, licensed or binary data.
2. macOS venv at `~/.venvs/universal_smart_report` (outside the project, never exported); Windows `.venv/` untouched.
3. `requirements.txt` pinned to the exact Windows venv versions; SQL drivers moved to `requirements-legacy-sql.txt` (CR-0001).
4. Byte-exact Chroma backup at `~/smart_report_backups/chroma-20261201-pre-program/`; `chroma-integrity` gate enforces no writes.
5. New env template will be `env.example` (no leading dot) because `.env.*` is read/edit-denied and unverifiable.
6. Frozen: `sql/**`, `company/chroma-baseline.sha256`, `test_documents/**`, `vector_store.py`, `requirements.txt`; hard-blocked: `data/vector_db/**`, `storage/ingested/**`, `data/reference/**`.

## 2026-12-01 - Owner decisions (second and third /company requests)
1. "do it faster skip most checks" -> speed mode: architect layer dropped (CEO pinned the contract in spec amendment 1),
   developers dispatched directly (no tech leads), no ADRs / MODULE.md / QA screenshot bundles / per-merge audits; one audit
   at the end. Kept (owner's own standing rules, seconds of cost): gates, draft banner, no DB/Chroma writes, no patient
   identifiers to the LLM, no diagnosis, source-only values and ranges.
2. "All the embeddings that are present in the Chroma DB are approved and good to use. Do not care about the pending
   approval part" -> every Chroma chunk is usable; no pending-review gating or labels. Overrides BR-SR-05/06, FR-RAG-05/07,
   OQ-SR-01/03 (amendment 1 A.1). PostgreSQL status resolver deferred. Explicit REJECTED/SUPERSEDED still excluded (none exist).
3. "Generate synthetic patient reports similar to the existing patient report ... matching those with the other multiple
   laptops [read as: layouts / lab tests] ... up to 20" -> FR-SYN-01..04: 20 synthetic PDFs (>=10 in S1 layout, rest in the
   other project layouts and test families, >=3 scanned, >=1 mixed) with answer keys + scorer, committed under
   tests/fixtures/synthetic_lab_reports/.
4. Groq usage (prompt = test name, value, unit, printed range, knowledge excerpts; no identifiers): proceeding - owner did not object.
5. PostgreSQL dump / Homebrew install: no answer yet -> PostgreSQL-side checks stay "not verified".

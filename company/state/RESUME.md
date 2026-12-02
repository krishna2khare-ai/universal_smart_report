# RESUME - maintained by the company. Where we are and what happens next.

## Spawn facts (every spawn prompt needs these)
- Project root: /Volumes/AMZ/universal_smart_report 2 (exFAT external drive; symlinks work; AppleDouble `._*` files are noise, gitignored).
- Python: ~/.venvs/universal_smart_report/bin/python (3.12.14). Run from the project root (or worktree root).
- Tests: `$PY -m pytest tests test_rag_safety_gate.py -q -p no:cacheprovider`. Gates: `bash company/run-gates.sh` (models, compile, chroma-integrity, tests).
- Real data (gitignored) exists ONLY in the main checkout: storage/, test_documents/*.pdf, data/vector_db, data/reference, data/processed/*.csv.
  Gates pass SMART_REPORT_STORAGE_DIR / SMART_REPORT_DATA_DIR pointing at the main checkout.
- PostgreSQL knowledge DB: NOT available on this Mac (WORRIES P0). ChromaDB: available, 2,448 vectors, read-only by rule.
- Groq key and DB URL live in .env (read-denied). Never print or copy them.

## Done
- 2026-12-01 Adoption: git baseline 85de6b6; macOS venv; requirements pinned (CR-0001); gates wired and GREEN
  (models, compile, chroma-integrity, tests: 71 passed + 21 subtests on macOS); frozen surfaces; CLAUDE.md conventions;
  Chroma backup ~/smart_report_backups/chroma-20261201-pre-program/ (+ .sha256).

## Done (program smart-report-v1, speed mode)
- Merged to main: sr-synth (20 synthetic reports + keys + scorer), sr-report (pipeline/CLI/PDF/rejection), sr-extract
  (S1 40/40, synthetic 388/388 rows), sr-retrieval (read-only Chroma snapshot, relevance-checked cited RAG; S1 28/40
  explained, 0 wrong), glue-paths, sr-docs (setup/Windows/DB/export docs, env.example), cleanup (b66418e). Gates green.
- Not done: FR-SYNC-01/02 scripts, FR-KNOW-03 gap-sources doc, PostgreSQL side (no DB on Mac), final auditor pass.

## Running (amendment 2 - owner 2026-12-01: NirogGyan/Health-Vectors patterns, extremely visual, variants, simpler explanations)
- sr-visual (variants classic/clinic/health-picture/vivid), sr-explain (one_liner + sections + panel intros, gpt-oss
  reasoning_effort/pacing), sr-ganesh (garbled text layer decode/OCR + Rashi layout). Worktrees .claude/worktrees/<slug>.
- S3 = storage/samples/S3_ganesh_lab_report.pdf (pages 22-31 of Mr_GANESH_SHR.pdf); key storage/validation/expected/S3_ganesh.expected.json (70 obs, CEO).
- S1 re-run with explanations in progress (storage/runs/S1_rerun.log); Groq model is openai/gpt-oss-120b (reasoning) - TPM throttling.
- Real sample run so far: S1 generated (40 obs), S2 generated (20), R1/R2 rejected correctly; 20 synthetic generated, 388/388 rows.

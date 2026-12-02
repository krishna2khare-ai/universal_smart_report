<!-- claude-company:begin -->
## claude-company

This project runs **claude-company**, a hierarchical SDLC system for Claude Code.

- Main sessions act as CEO: drive the project through `/company` and `COMPANY.md`.
- Subagents obey their brief plus `company/METHOD.md` - the brief is the contract.
- Gates are the definition of done and are hook-enforced. Red stays red until proven green.
- Run gates with `company/run-gates.sh`; configure them in `company/gates.config`.
- Frozen surfaces (`company/frozen-surfaces.json`) change only via a change request in `company/change-requests/`.
- Project state lives in `company/state/` (STATUS, RESUME, WORRIES, DECISIONS).

New to this project, or adopting an existing codebase? Run `/company-init`. Then `/company`.
<!-- claude-company:end -->

## Project: Universal Smart Report Generator (conventions from the 2026-12-01 adoption audit)

**Scope (owner, 2026-12-01).** One workflow: an original medical laboratory PDF ->
extraction -> observation normalization / LOINC / panels -> knowledge retrieval
(PostgreSQL authoritative + ChromaDB vectors) -> grounded LLM explanation ->
draft Smart Report PDF. The SQL-based patient-data source pipeline
(`/api/v1/sources/*`, `/api/v1/patients/retrieve`, `/reports/generate-from-source`,
`app/services/{schema_discovery,relationship_validation,patient_retrieval,catalogue_adapters}`,
`app/connectors/`) is EXCLUDED from the active workflow: isolate, never extend,
never delete without owner approval. Active entry point: `POST /api/v1/reports/generate-from-file`.

**Environment.**
- Dev venv (macOS): `~/.venvs/universal_smart_report` (Python 3.12.14 via `uv`). It lives outside the
  project on purpose so it is never exported. The in-project `.venv/` is the owner's Windows venv - never touch it.
- Run everything from the project root. Tests: `~/.venvs/universal_smart_report/bin/python -m pytest tests test_rag_safety_gate.py`.
  Never bare `pytest` at the root: `scripts/test_*.py` are ad-hoc scripts (some call Groq / Chroma).
- Dependencies are pinned in `requirements.txt` to the Windows venv versions (chromadb 1.5.9 wrote the on-disk store).
  Legacy SQL drivers: `requirements-legacy-sql.txt`.
- The owner works on Windows: instructions for them are PowerShell (`$env:PYTHONPATH = "."`, `python scripts\x.py`).
  Code must be cross-platform: `pathlib`, no absolute paths, paths resolved from the project root, CPU-only defaults.

**Data locations (gitignored, real data, exist only in the main checkout).**
`storage/` (uploaded patient PDFs + derived artifacts), `test_documents/*.pdf` (real report copies),
`data/vector_db/chroma` (ChromaDB), `data/reference/` (licensed LOINC/UCUM), `data/processed/*.csv`.
Gates export `SMART_REPORT_STORAGE_DIR` / `SMART_REPORT_DATA_DIR` pointing at the main checkout so worktrees can test.
`test_documents/smart_report_test_pack/` is synthetic and committed.

**Database safety (owner rule - never relaxed).**
- Never write to the PostgreSQL knowledge DB (`smart_report_knowledge`, env `KNOWLEDGE_DATABASE_URL`) or ChromaDB
  (collection `medical_knowledge`, `BAAI/bge-small-en-v1.5`, 384-d) without explicit owner approval; back up first.
- Mutating scripts (do not run without approval): `init_knowledge_db`, `import_*`, `ingest_*`, `normalize_*`, `link_knowledge_chunks`,
  `backfill_*`, `chunk_medical_documents`, `approve_*`, `automated_knowledge_approval`, `bulk_review_documents`, `review_*`,
  `prepare_medlineplus_120_review`, `crawl_*`, `generate_knowledge_embeddings`, `rebuild_knowledge_embeddings`, `sync_*_to_chroma`.
- The `chroma-integrity` gate fails if the Chroma store differs from `company/chroma-baseline.sha256`.
  Pristine backup: `~/smart_report_backups/chroma-20261201-pre-program/`.
- Read paths must not create or modify collections (`get_or_create_collection` / `collection.modify` on a read path is a bug).

**Patient data.** Never commit patient PDFs, extracted patient data or generated reports; never put real patient data in
test fixtures; never send patient identifiers (name, ID, DOB, phone, address, lab IDs) to the LLM or any external service.

**Medical safety invariants (never weakened).** Every report is a draft: "DRAFT - PENDING CLINICIAN REVIEW",
`report_status=DRAFT_PENDING_REVIEW`, observations `review_status=PENDING_REVIEW`. No diagnosis, no treatment advice,
no explanation without retrieved, permitted knowledge. The source lab's reference range is the only range shown or used.
Knowledge is embeddable/active only when `review_status='APPROVED'` and `content_use_allowed=TRUE`; pending knowledge is never
presented as approved. Rejected/superseded knowledge is never used. Licensing: Labcorp and Mayo excluded; MedlinePlus Connect
is metadata-only; ICMR full text off until rights are checked.

**Code conventions.** Absolute imports (`from app.services... import`); scripts put the project root on `sys.path`.
Closed vocabularies are `class X(str, Enum)` with UPPER_SNAKE values (`app/services/smart_report/knowledge/schema.py`).
Settings via `os.getenv` + `python-dotenv`. Modern type hints. No lint config exists; the `compile` gate is the syntax floor.
Source files may not contain literal em/en dashes or smart quotes (no_slop hook): write `"\u2014"` (escape) in Python strings.

**History.** Changes used to ship as zip drops and one-shot patch scripts; those scripts and snapshots were removed in the
2026-12-01 cleanup (archives that held data moved to `~/smart_report_backups/project-archives/`). Since 2026-12-01 all
change goes through git branches.

# macOS setup

How to set up, test and run the Universal Smart Report Generator on macOS.
For Windows see `docs/SETUP_WINDOWS.md`. For PostgreSQL and ChromaDB see `docs/DATABASES.md`.

Run every command from the project root (the folder that contains `app/`, `scripts/` and `requirements.txt`).

## 1. Python 3.12 virtual environment (uv)

The development venv lives OUTSIDE the project, at `~/.venvs/universal_smart_report`, so it is never
copied or exported with the source. Do not use or modify the in-project `.venv/` folder: it is the Windows venv.

```bash
# install uv first if needed: https://docs.astral.sh/uv/
uv venv --python 3.12 --seed ~/.venvs/universal_smart_report
~/.venvs/universal_smart_report/bin/python -V        # expect Python 3.12.x
```

`--seed` puts `pip` into the venv. Without it, use `uv pip install` instead of `pip install` below.

## 2. Install dependencies

```bash
~/.venvs/universal_smart_report/bin/python -m pip install -r requirements.txt
```

`requirements.txt` pins the versions of the original Windows environment (chromadb 1.5.9 wrote the
existing vector store, so keep that pin). Optional extras, not needed for the report workflow:

- `requirements-legacy-sql.txt`: SQL Server / MySQL drivers for the excluded patient-source pipeline.
- `requirements-crawler.txt`: the medical knowledge crawler.

The first report run WITH explanations downloads the embedding model `BAAI/bge-small-en-v1.5` from
Hugging Face into the local Hugging Face cache, so it needs internet access once.

## 3. Configuration

Create a `.env` file in the project root using the names in `env.example` (names and comments only).
The variables that matter for the report workflow:

| Variable | Needed for |
|---|---|
| `GROQ_API_KEY` | explanations (LLM). Not needed with `--no-explanations`. |
| `CHROMA_DB_PATH` | optional; default `data/vector_db/chroma` |
| `SMART_REPORT_STORAGE_DIR` | optional; default `storage/` |
| `KNOWLEDGE_DATABASE_URL` | knowledge scripts only (PostgreSQL); the report pipeline does not use it |

Never commit `.env`.

## 4. Run the tests

```bash
~/.venvs/universal_smart_report/bin/python -m pytest tests test_rag_safety_gate.py
```

Do not run bare `pytest` at the project root: `scripts/test_*.py` are ad-hoc scripts, and some of them
call Groq or open ChromaDB.

Some tests read real data that is not in git (for example the answer key
`storage/validation/expected/S1_58c919b7.expected.json` and the licensed LOINC catalogue under `storage/`).
They fail, not skip, when that data is missing. Keep `storage/` in the project root or point
`SMART_REPORT_STORAGE_DIR` at it:

```bash
SMART_REPORT_STORAGE_DIR=/path/to/storage ~/.venvs/universal_smart_report/bin/python -m pytest tests test_rag_safety_gate.py
```

The project gate ladder (syntax, ChromaDB integrity, tests) runs with:

```bash
bash company/run-gates.sh
```

## 5. Start the API

```bash
~/.venvs/universal_smart_report/bin/python -m uvicorn app.main:app --host 127.0.0.1 --port 8000
```

- Health check: `curl http://127.0.0.1:8000/health`
- Interactive API docs (FastAPI): http://127.0.0.1:8000/docs
- Generate a report from a PDF (the active entry point):

```bash
curl -F "file=@/path/to/lab_report.pdf" \
     -F "include_test_explanations=true" \
     http://127.0.0.1:8000/api/v1/reports/generate-from-file
```

Set `include_test_explanations=false` to skip knowledge retrieval and the LLM.

## 6. Generate reports from the command line

`scripts/generate_smart_report.py` runs the same pipeline as the API endpoint on one PDF, a folder of PDFs,
or several of either.

```bash
# one PDF
~/.venvs/universal_smart_report/bin/python scripts/generate_smart_report.py path/to/report.pdf

# a folder, without explanations (no Groq key, no ChromaDB needed), with a JSON run summary
~/.venvs/universal_smart_report/bin/python scripts/generate_smart_report.py \
    test_documents/smart_report_test_pack/test --no-explanations --summary run_summary.json
```

- Output: a draft PDF plus its JSON payload under `<storage>/generated_reports/`
  (`<storage>` is `storage/` or `SMART_REPORT_STORAGE_DIR`).
- Each input ends GENERATED, REJECTED with a reason (image, unreadable PDF, an already generated Smart Report,
  no laboratory observations) or FAILED at a named stage.
- Exit code: 0 when every input was generated or rejected with a reason, 1 when any input failed,
  2 when no input file was found.
- Sample inputs committed to git (synthetic, no real patients): `test_documents/smart_report_test_pack/`
  and `tests/fixtures/synthetic_lab_reports/`.

Every generated report is a draft: "DRAFT - PENDING CLINICIAN REVIEW" (the banner in the PDF uses an em dash).

## 7. Data safety reminders

- Generating reports reads ChromaDB; it must never write to it. Before the first run with explanations on a
  new machine, back up the Chroma folder and verify it against `company/chroma-baseline.sha256` afterwards
  (see `docs/DATABASES.md`). The report path opens the store read-only through a temporary snapshot.
- Do not run the knowledge scripts that write to PostgreSQL or ChromaDB (`init_knowledge_db`, `import_*`,
  `ingest_*`, `normalize_*`, `link_knowledge_chunks`, `backfill_*`, `approve_*`, `review_*`, `crawl_*`,
  `generate_knowledge_embeddings`, `rebuild_knowledge_embeddings`, `sync_*_to_chroma`, and the others listed in
  `CLAUDE.md`) without owner approval and a fresh backup.
- Never commit patient PDFs, extracted patient data or generated reports.

# Windows setup (PowerShell)

How to set up, test and run the Universal Smart Report Generator on Windows.

**Status: these steps have NOT been tested on Windows yet.** They were written on macOS from the code and
mirror `docs/SETUP_MACOS.md`. The original project did run on Windows (Python 3.12.10, the versions pinned in
`requirements.txt`), but this exported, git-based layout has not been executed there. Report anything that
does not work.

To move the project from the Mac first, follow `docs/EXPORT_TO_WINDOWS.md`.
For PostgreSQL and ChromaDB see `docs/DATABASES.md`.

Run every command from the project root (the folder that contains `app\`, `scripts\` and `requirements.txt`).

## 1. Python 3.12 virtual environment

Install Python 3.12 (64-bit) from python.org with the `py` launcher, then:

```powershell
py -3.12 -m venv .venv
# if activation is blocked by the execution policy, allow it for this window only:
Set-ExecutionPolicy -Scope Process -ExecutionPolicy Bypass
.\.venv\Scripts\Activate.ps1
python -V          # expect Python 3.12.x
```

Activate the venv in every new PowerShell window before running the commands below.

## 2. Install dependencies

```powershell
python -m pip install --upgrade pip
python -m pip install -r requirements.txt
```

Keep the pins as they are (chromadb 1.5.9 wrote the existing vector store). Optional extras, not needed for
the report workflow: `requirements-legacy-sql.txt` (excluded SQL patient-source pipeline) and
`requirements-crawler.txt` (knowledge crawler).

The first report run WITH explanations downloads the embedding model `BAAI/bge-small-en-v1.5` from
Hugging Face into the local Hugging Face cache, so it needs internet access once.

## 3. Configuration

Create a `.env` file in the project root with the names from `env.example` and your own values, or set them
for the current window:

```powershell
$env:PYTHONPATH = "."
$env:GROQ_API_KEY = "<your key>"                          # only for explanations
$env:CHROMA_DB_PATH = "data\vector_db\chroma"             # optional, this is the default
$env:SMART_REPORT_STORAGE_DIR = "storage"                 # optional, this is the default
$env:KNOWLEDGE_DATABASE_URL = "postgresql://USER:PASSWORD@localhost:5432/smart_report_knowledge"  # knowledge scripts only
```

Relative paths in `CHROMA_DB_PATH` and `SMART_REPORT_STORAGE_DIR` are resolved from the project root.
Never commit `.env`.

## 4. Run the tests

```powershell
$env:PYTHONPATH = "."
python -m pytest tests test_rag_safety_gate.py
```

Do not run bare `pytest` at the project root: `scripts\test_*.py` are ad-hoc scripts, and some of them call
Groq or open ChromaDB.

Some tests read real data that is not in git (the answer key
`storage\validation\expected\S1_58c919b7.expected.json` and the licensed LOINC catalogue under `storage\`).
They fail, not skip, when that data is missing. Copy `storage\` into the project root (see
`docs/EXPORT_TO_WINDOWS.md`) or set `$env:SMART_REPORT_STORAGE_DIR` to where it is.

`company/run-gates.sh` is a bash script for the macOS development setup; it is not meant for Windows.

## 5. Start the API

```powershell
$env:PYTHONPATH = "."
python -m uvicorn app.main:app --host 127.0.0.1 --port 8000
```

- Health check: open http://127.0.0.1:8000/health
- Interactive API docs (FastAPI): http://127.0.0.1:8000/docs (the "generate-from-file" endpoint can be tried there)
- From PowerShell, use `curl.exe` (plain `curl` is an alias of `Invoke-WebRequest` in Windows PowerShell 5):

```powershell
curl.exe -F "file=@C:\path\to\lab_report.pdf" -F "include_test_explanations=true" `
    http://127.0.0.1:8000/api/v1/reports/generate-from-file
```

## 6. Generate reports from the command line

```powershell
$env:PYTHONPATH = "."

# one PDF
python scripts\generate_smart_report.py path\to\report.pdf

# a folder, without explanations (no Groq key, no ChromaDB needed), with a JSON run summary
python scripts\generate_smart_report.py test_documents\smart_report_test_pack\test --no-explanations --summary run_summary.json
```

- Output: a draft PDF plus its JSON payload under `<storage>\generated_reports\`.
- Each input ends GENERATED, REJECTED with a reason, or FAILED at a named stage.
- Exit code: 0 when every input was generated or rejected with a reason, 1 when any input failed,
  2 when no input file was found (`$LASTEXITCODE` in PowerShell).
- Synthetic sample inputs (no real patients): `test_documents\smart_report_test_pack\` and
  `tests\fixtures\synthetic_lab_reports\`.

Every generated report is a draft pending clinician review.

## 7. Data safety reminders

- Before the first run with explanations, back up `data\vector_db\chroma` and verify it afterwards against
  `company\chroma-baseline.sha256` (PowerShell check in `docs/DATABASES.md`).
- Do not run the knowledge scripts that write to PostgreSQL or ChromaDB (see the list in `CLAUDE.md`) without
  owner approval and a fresh backup.
- Never commit patient PDFs, extracted patient data or generated reports.

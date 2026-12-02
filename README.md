# Universal Smart Report Generator

Turns an original medical laboratory report PDF into a **draft** Smart Report PDF:
extraction -> observation normalization (LOINC, panels) -> knowledge retrieval (ChromaDB, with PostgreSQL as the
authoritative knowledge store) -> grounded LLM explanation -> draft PDF.

Every report is a draft pending clinician review. It shows only the patient data and reference ranges printed
on the source report, gives no diagnosis or treatment advice, and explains a test only from retrieved knowledge.

## Generate a report

```bash
# macOS (venv at ~/.venvs/universal_smart_report, see docs/SETUP_MACOS.md)
~/.venvs/universal_smart_report/bin/python scripts/generate_smart_report.py path/to/report.pdf
```

```powershell
# Windows PowerShell (not tested yet, see docs/SETUP_WINDOWS.md)
$env:PYTHONPATH = "."
python scripts\generate_smart_report.py path\to\report.pdf
```

Add `--no-explanations` to skip retrieval and the LLM. Output goes to `storage/generated_reports/`
(or `SMART_REPORT_STORAGE_DIR`). The API equivalent is `POST /api/v1/reports/generate-from-file`
(`uvicorn app.main:app`).

## Docs

- `docs/SETUP_MACOS.md`: venv, install, tests, API, report generation on macOS
- `docs/SETUP_WINDOWS.md`: the same in PowerShell (Windows execution has NOT been tested yet)
- `docs/DATABASES.md`: PostgreSQL knowledge DB and ChromaDB: configuration, backup, restore, verification
- `docs/EXPORT_TO_WINDOWS.md`: moving the source with `git archive`, and data separately
- `env.example`: every environment variable the code reads (names only)
- `CLAUDE.md`: project rules (data safety, medical safety, conventions)

Never commit patient PDFs, generated reports, `.env`, database dumps or the ChromaDB folder.

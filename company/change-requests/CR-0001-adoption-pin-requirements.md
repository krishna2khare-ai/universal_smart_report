# CR-0001 - Pin requirements at adoption

Status: approved (CEO, adoption pass 2026-12-01)
Surface: requirements.txt (frozen at adoption)

Change: replace the unpinned requirements.txt with exact pins taken from the owner's Windows venv
(Python 3.12.10), add chromadb, sentence-transformers, torch, groq, python-dotenv, rapidocr_onnxruntime,
onnxruntime, Pillow, httpx, requests, pytest; move pyodbc / PyMySQL to requirements-legacy-sql.txt.

Why: owner asked for a fresh macOS environment, completed requirements and reproducible versions;
chromadb must stay 1.5.9 to read the existing on-disk store. Verified: installed into
~/.venvs/universal_smart_report, baseline suite 71 passed / 21 subtests passed on macOS.

Blast radius: dependency set only. PyMuPDF pin moves from ">=1.24,<2" to "2.2" (the version actually
installed and used on Windows).

"""Project path resolution (FR-ENV-02).

Every path is resolved from the project root (the directory holding ``app/``),
never from the current working directory, so the pipeline behaves the same on
macOS and Windows and from any cwd. Environment overrides:

- ``SMART_REPORT_STORAGE_DIR``: uploaded PDFs and derived artefacts (``storage/``)
- ``SMART_REPORT_DATA_DIR``: catalogues and reference data (``data/``)
- ``CHROMA_DB_PATH``: the ChromaDB persistent store (``data/vector_db/chroma``)

Functions read the environment on every call so tests and worktrees can point
the pipeline at a private copy without re-importing modules.
"""
from __future__ import annotations

import os
from pathlib import Path

_PROJECT_ROOT = Path(__file__).resolve().parents[2]


def _env_path(name: str) -> Path | None:
    value = os.getenv(name)
    if value is None or not value.strip():
        return None
    path = Path(value.strip()).expanduser()
    if not path.is_absolute():
        # FR-ENV-02: relative overrides resolve from the project root, never the cwd.
        path = _PROJECT_ROOT / path
    return path.resolve()


def project_root() -> Path:
    return _PROJECT_ROOT


def storage_dir() -> Path:
    return _env_path("SMART_REPORT_STORAGE_DIR") or _PROJECT_ROOT / "storage"


def data_dir() -> Path:
    return _env_path("SMART_REPORT_DATA_DIR") or _PROJECT_ROOT / "data"


def chroma_dir() -> Path:
    return _env_path("CHROMA_DB_PATH") or data_dir() / "vector_db" / "chroma"


def ingested_dir() -> Path:
    return storage_dir() / "ingested"


def processed_dir() -> Path:
    return storage_dir() / "processed"


def validation_expected_dir() -> Path:
    return storage_dir() / "validation" / "expected"

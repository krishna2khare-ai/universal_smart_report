"""ChromaDB access for the medical knowledge collection.

FR-ENV-03 / CR-0003: every read path leaves the configured store byte-identical.
Nothing here creates a directory, creates a collection or modifies collection
metadata, and a missing store or collection raises ``KnowledgeStoreUnavailable``
naming the resolved path.

Why read paths open a snapshot: chromadb 1.5.x inserts a row into its
``acquire_write`` table every time a ``PersistentClient`` opens a store, even
when the caller only reads. Opening the real store therefore changes
``chroma.sqlite3`` (and fails the chroma-integrity gate). Read paths instead
open a private temporary copy of the store, made once per process and removed
at exit. Only the owner-authorized write helper opens the store itself.

The collection name, embedding model and dimension are load-bearing for the
stored vectors and must not change without an owner-approved CR.
"""
from __future__ import annotations

import atexit
import os
import shutil
import tempfile
from pathlib import Path

COLLECTION_NAME = "medical_knowledge"
EMBEDDING_MODEL = "BAAI/bge-small-en-v1.5"
EMBEDDING_DIMENSION = 384

_PROJECT_ROOT = Path(__file__).resolve().parents[4]
_SQLITE_FILE = "chroma.sqlite3"

# Source store path -> private read snapshot directory (one per process).
_SNAPSHOTS: dict[str, Path] = {}


class KnowledgeStoreUnavailable(RuntimeError):
    """The configured ChromaDB store or collection does not exist."""


def chroma_db_path() -> Path:
    """Resolve the ChromaDB directory from the project root, never the cwd."""
    try:
        from app.core.paths import chroma_dir  # owned by lane sr-extract
    except ImportError:
        chroma_dir = None

    if chroma_dir is not None:
        return Path(chroma_dir())

    # Fallback until app.core.paths lands: same env contract (amendment C).
    configured = os.getenv("CHROMA_DB_PATH", "").strip()
    if configured:
        path = Path(configured).expanduser()
        return path if path.is_absolute() else _PROJECT_ROOT / path
    return _PROJECT_ROOT / "data" / "vector_db" / "chroma"


def _require_store(db_path: Path) -> None:
    if not (db_path / _SQLITE_FILE).is_file():
        raise KnowledgeStoreUnavailable(
            f"ChromaDB store not found at {db_path} (expected {_SQLITE_FILE}). "
            "Set CHROMA_DB_PATH to the knowledge store directory; "
            "a new empty store is never created on a read path."
        )


def _read_snapshot(db_path: Path) -> Path:
    """Private copy of the store for this process; the original is only read."""
    key = str(db_path.resolve())
    snapshot = _SNAPSHOTS.get(key)
    if snapshot is not None and (snapshot / _SQLITE_FILE).is_file():
        return snapshot

    snapshot = Path(tempfile.mkdtemp(prefix="chroma-read-snapshot-"))
    # "._*" are macOS AppleDouble files on non-HFS volumes, not store data.
    shutil.copytree(db_path, snapshot, dirs_exist_ok=True,
                    ignore=shutil.ignore_patterns("._*"))
    atexit.register(shutil.rmtree, snapshot, True)
    _SNAPSHOTS[key] = snapshot
    return snapshot


def get_chroma_client():
    """Read-only client: opens a private snapshot, never the configured store."""
    db_path = chroma_db_path()
    _require_store(db_path)

    import chromadb

    return chromadb.PersistentClient(path=str(_read_snapshot(db_path)))


def get_collection():
    """Return the existing ``medical_knowledge`` collection for reading."""
    return _open_collection(get_chroma_client())


def _open_collection(client):
    try:
        collection = client.get_collection(name=COLLECTION_NAME)
    except Exception as exc:  # chromadb raises NotFoundError / ValueError by version
        raise KnowledgeStoreUnavailable(
            f"Collection '{COLLECTION_NAME}' not found in ChromaDB store "
            f"{chroma_db_path()}: {type(exc).__name__}: {exc}"
        ) from exc

    _check_embedding_metadata(collection)
    return collection


def _check_embedding_metadata(collection) -> None:
    """Refuse a collection recorded with a different embedding model or size."""
    metadata = dict(collection.metadata or {})
    model = metadata.get("embedding_model")
    dimension = metadata.get("embedding_dimension")
    if model is not None and str(model) != EMBEDDING_MODEL:
        raise KnowledgeStoreUnavailable(
            f"Collection '{COLLECTION_NAME}' was built with embedding model "
            f"{model!r}; this code queries with {EMBEDDING_MODEL!r}."
        )
    if dimension is not None and int(dimension) != EMBEDDING_DIMENSION:
        raise KnowledgeStoreUnavailable(
            f"Collection '{COLLECTION_NAME}' records dimension {dimension}; "
            f"expected {EMBEDDING_DIMENSION}."
        )


def get_collection_count() -> int:
    return get_collection().count()


def upsert_chunks(
    ids: list[str],
    documents: list[str],
    embeddings: list[list[float]],
    metadatas: list[dict],
):
    """Write helper for owner-authorized sync scripts only (BR-SR-09).

    Not reachable from the report path: no module under
    ``app/services/smart_report/generation`` or the retrievers imports it.
    It opens the configured store itself (not a snapshot), writes only into
    the existing collection and never creates one.
    """
    if not ids:
        return

    if not (
        len(ids) == len(documents)
        == len(embeddings) == len(metadatas)
    ):
        raise ValueError("Vector storage inputs have different lengths.")

    db_path = chroma_db_path()
    _require_store(db_path)

    import chromadb

    collection = _open_collection(chromadb.PersistentClient(path=str(db_path)))
    collection.upsert(
        ids=ids,
        documents=documents,
        embeddings=embeddings,
        metadatas=metadatas,
    )

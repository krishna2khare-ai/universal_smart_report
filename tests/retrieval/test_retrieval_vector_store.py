"""FR-ENV-03 / CR-0003: opening ChromaDB on a read path never creates or modifies anything."""
from __future__ import annotations

import chromadb
import pytest

from app.services.smart_report.knowledge import vector_store
from app.services.smart_report.knowledge.vector_store import (
    COLLECTION_NAME,
    EMBEDDING_DIMENSION,
    EMBEDDING_MODEL,
    KnowledgeStoreUnavailable,
)


def test_missing_store_raises_naming_the_path_and_creates_nothing(tmp_path, monkeypatch):
    """Old code ran mkdir + get_or_create_collection: an empty store appeared silently."""
    store = tmp_path / "no_store_here"
    monkeypatch.setenv("CHROMA_DB_PATH", str(store))

    with pytest.raises(KnowledgeStoreUnavailable, match="no_store_here"):
        vector_store.get_collection()

    assert not store.exists()


def test_empty_existing_directory_is_left_untouched(tmp_path, monkeypatch):
    monkeypatch.setenv("CHROMA_DB_PATH", str(tmp_path))

    with pytest.raises(KnowledgeStoreUnavailable):
        vector_store.get_collection()

    assert list(tmp_path.iterdir()) == []


def test_store_without_the_collection_raises_and_does_not_create_it(tmp_path, monkeypatch):
    chromadb.PersistentClient(path=str(tmp_path)).create_collection("some_other_collection")
    monkeypatch.setenv("CHROMA_DB_PATH", str(tmp_path))

    with pytest.raises(KnowledgeStoreUnavailable, match=COLLECTION_NAME):
        vector_store.get_collection()

    names = [c.name for c in chromadb.PersistentClient(path=str(tmp_path)).list_collections()]
    assert names == ["some_other_collection"]


def test_existing_collection_metadata_is_not_modified(tmp_path, monkeypatch):
    """Old code called collection.modify() to rewrite the description on every open."""
    metadata = {
        "description": "owner-written description",
        "embedding_model": EMBEDDING_MODEL,
        "embedding_dimension": EMBEDDING_DIMENSION,
    }
    chromadb.PersistentClient(path=str(tmp_path)).create_collection(COLLECTION_NAME, metadata=metadata)
    monkeypatch.setenv("CHROMA_DB_PATH", str(tmp_path))

    collection = vector_store.get_collection()

    assert collection.name == COLLECTION_NAME
    reopened = chromadb.PersistentClient(path=str(tmp_path)).get_collection(COLLECTION_NAME)
    assert reopened.metadata == metadata


def test_collection_built_with_another_embedding_model_is_refused(tmp_path, monkeypatch):
    chromadb.PersistentClient(path=str(tmp_path)).create_collection(
        COLLECTION_NAME, metadata={"embedding_model": "some-other-model", "embedding_dimension": 768},
    )
    monkeypatch.setenv("CHROMA_DB_PATH", str(tmp_path))

    with pytest.raises(KnowledgeStoreUnavailable, match="some-other-model"):
        vector_store.get_collection()


def test_relative_store_path_resolves_from_project_root_not_cwd(tmp_path, monkeypatch):
    monkeypatch.setenv("CHROMA_DB_PATH", "data/vector_db/chroma")
    monkeypatch.chdir(tmp_path)

    resolved = vector_store.chroma_db_path()

    assert resolved.is_absolute()
    assert tmp_path not in resolved.parents
    assert resolved.parts[-3:] == ("data", "vector_db", "chroma")


def _store_digest(directory):
    import hashlib

    return {
        str(path.relative_to(directory)): hashlib.sha256(path.read_bytes()).hexdigest()
        for path in sorted(directory.rglob("*")) if path.is_file()
    }


def test_reading_and_querying_leaves_the_store_byte_identical(tmp_path, monkeypatch):
    """chromadb inserts an acquire_write row on every PersistentClient open; reads must use a snapshot."""
    from chromadb.api.client import SharedSystemClient

    store = tmp_path / "store"
    seed = chromadb.PersistentClient(path=str(store)).create_collection(
        COLLECTION_NAME, metadata={"embedding_model": EMBEDDING_MODEL, "embedding_dimension": EMBEDDING_DIMENSION},
    )
    seed.add(ids=["a", "b"], embeddings=[[1.0] + [0.0] * 383, [0.0, 1.0] + [0.0] * 382],
             documents=["alpha", "beta"], metadatas=[{"title": "A"}, {"title": "B"}])
    SharedSystemClient.clear_system_cache()
    before = _store_digest(store)
    monkeypatch.setenv("CHROMA_DB_PATH", str(store))

    collection = vector_store.get_collection()
    assert collection.count() == 2
    hits = collection.query(query_embeddings=[[1.0] + [0.0] * 383], n_results=1)
    assert hits["ids"][0] == ["a"]
    SharedSystemClient.clear_system_cache()

    assert _store_digest(store) == before

"""Fixtures for the Smart Report end-to-end tests.

lane_storage points every pipeline stage at a fresh temporary storage dir, so a
test run never writes into a real storage/ tree (the gates export
SMART_REPORT_STORAGE_DIR as the main checkout's storage). stub_knowledge
replaces knowledge retrieval and the LLM, records every prompt, and trips on
any attempt to reach ChromaDB or Groq.
"""
from __future__ import annotations

import os
import shutil
from dataclasses import dataclass, field
from pathlib import Path

import pytest

from e2e_helpers import PROJECT_ROOT

LOINC_CATALOGUE = Path("processed") / "loinc_observation_candidates_v2.csv"

# Stage modules that still build storage paths from module constants. The
# env override covers stages already moved to app/core/paths.py.
_LEGACY_STORAGE_CONSTANTS = (
    ("app.services.ingestion.document_ingestion", "STORAGE_DIR", "ingested"),
    ("app.services.ingestion.document_ingestion", "METADATA_DIR", "ingested/metadata"),
    ("app.services.ingestion.page_processor", "INGESTED_DIR", "ingested"),
    ("app.services.ingestion.page_processor", "METADATA_DIR", "ingested/metadata"),
    ("app.services.ingestion.page_processor", "PROCESSED_DIR", "processed"),
    ("app.services.ingestion.ocr_router", "PROCESSED_DIR", "processed"),
    ("app.services.unified_extraction.adapter", "PROCESSED_ROOT", "processed"),
    ("app.services.observation_extraction.parser", "PROCESSED_ROOT", "processed"),
    ("app.services.observation_extraction.matcher", "CATALOGUE_PATH", str(LOINC_CATALOGUE)),
)


@pytest.fixture
def lane_storage(tmp_path, monkeypatch) -> Path:
    """A private storage dir that every pipeline stage reads and writes."""
    source_storage = Path(os.environ.get("SMART_REPORT_STORAGE_DIR") or PROJECT_ROOT / "storage")
    storage = tmp_path / "storage"
    (storage / "processed").mkdir(parents=True)

    # The LOINC candidate catalogue is licensed real data (gitignored); the
    # extraction matcher needs it, so copy it in when the source storage has it.
    catalogue = source_storage / LOINC_CATALOGUE
    if catalogue.is_file():
        shutil.copy2(catalogue, storage / LOINC_CATALOGUE)

    monkeypatch.setenv("SMART_REPORT_STORAGE_DIR", str(storage))
    import importlib

    for module_name, attribute, relative in _LEGACY_STORAGE_CONSTANTS:
        module = importlib.import_module(module_name)
        monkeypatch.setattr(module, attribute, storage / relative, raising=False)
    return storage


@dataclass
class KnowledgeStub:
    queries: list[str] = field(default_factory=list)
    prompts: list[str] = field(default_factory=list)

    def search(self, query: str = "", *args, **kwargs) -> list[dict]:
        query = str(query or kwargs.get("query") or "")
        self.queries.append(query)
        # Echo the query so name-based relevance checks see the test name.
        return [{
            "chunk_id": f"stub-chunk-{len(self.queries)}",
            "document_id": f"stub-document-{len(self.queries)}",
            "title": f"Synthetic knowledge: {query[:60]}",
            "text": f"Synthetic educational knowledge chunk. {query}",
            "content": f"Synthetic educational knowledge chunk. {query}",
            "source_url": f"https://medlineplus.gov/lab-tests/stub-{len(self.queries)}/",
            "url": f"https://medlineplus.gov/lab-tests/stub-{len(self.queries)}/",
            "publisher": "Synthetic test fixture",
            "similarity": 0.95,
            "review_status": "APPROVED",
            "source_review_status": "APPROVED",
            "content_use_allowed": True,
            "content_use_policy": "FULL_TEXT_ALLOWED",
            "source_key": "medlineplus_medical_tests",
        }]

    def complete(self, system_prompt: str = "", user_prompt: str = "", *args, **kwargs) -> str:
        self.prompts.append(f"{system_prompt}\n{user_prompt}")
        return (
            "What it measures: This test measures a component described in the source [1].\n"
            "Why it matters: Clinicians use it to look at one aspect of health [1].\n"
            "Understanding your result: The result is shown exactly as reported by the laboratory [1].\n"
            "What to discuss next: Ask a qualified healthcare professional what the result means for you.\n"
            "Limitations: A single laboratory result cannot diagnose a condition [1]."
        )


def _tripwire(name: str):
    def fail(*args, **kwargs):
        raise AssertionError(f"{name} must not be reached from the Smart Report tests")
    return fail


@pytest.fixture
def stub_knowledge(monkeypatch, tmp_path) -> KnowledgeStub:
    stub = KnowledgeStub()
    monkeypatch.setenv("CHROMA_DB_PATH", str(tmp_path / "no-chroma-here"))
    monkeypatch.setenv("GROQ_API_KEY", "")

    import app.services.smart_report.generation.explanation_generator as explanation_generator
    import app.services.smart_report.generation.llm_client as llm_client
    import app.services.smart_report.generation.rag_report_integration as integration
    import app.services.smart_report.knowledge.retriever_hybrid as retriever_hybrid
    import app.services.smart_report.knowledge.vector_store as vector_store

    for module in (integration, retriever_hybrid):
        monkeypatch.setattr(module, "search_knowledge", stub.search, raising=False)
    for module in (llm_client, explanation_generator):
        monkeypatch.setattr(module, "generate_completion", stub.complete, raising=False)

    # Tripwires: a renamed seam must fail loudly, never reach the real services.
    for module in (vector_store, retriever_hybrid):
        monkeypatch.setattr(module, "get_collection", _tripwire("ChromaDB"), raising=False)
    monkeypatch.setattr(vector_store, "get_chroma_client", _tripwire("ChromaDB"), raising=False)
    monkeypatch.setattr(llm_client, "get_groq_client", _tripwire("Groq"), raising=False)
    return stub


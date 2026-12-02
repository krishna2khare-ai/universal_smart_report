"""Synthetic knowledge corpus mirroring the two real Chroma metadata schemas.

No real store is opened by these tests (amendment D): the corpus is built in
memory and semantic search is a stub that returns fixed similarities, so a
test can give a wrong document the HIGHEST similarity and prove that
similarity alone never admits a chunk (FR-RAG-04).
"""
from __future__ import annotations

import pytest

from app.services.smart_report.knowledge.corpus import KnowledgeCorpus

BASE = "https://medlineplus.gov/lab-tests/"


def export_chunk(chunk_id, title, slug, section, content, **overrides):
    """Schema used by 2312 of 2448 real chunks (export keys)."""
    metadata = {
        "document_title": title,
        "canonical_url": BASE + slug + "/",
        "section_title": section,
        "chunk_id": chunk_id,
        "chunk_review_status_at_export": "PENDING_REVIEW",
        "source_review_status_at_export": "PENDING_REVIEW",
        "content_use_policy": "FULL_TEXT_ALLOWED",
        "permitted_use": "FULL_TEXT_ALLOWED",
        "document_content_use_allowed_at_export": True,
        "source_content_use_allowed_at_export": True,
        "publisher": "U.S. National Library of Medicine (NIH)",
        "source": "MedlinePlus",
        "document_id": "doc-" + slug,
        "content_hash": "hash-" + chunk_id,
    }
    metadata.update(overrides)
    return chunk_id, content, metadata


def legacy_chunk(chunk_id, title, slug, section, content, **overrides):
    """Schema used by 136 of 2448 real chunks (legacy keys)."""
    metadata = {
        "title": title,
        "canonical_url": BASE + slug + "/",
        "section_title": section,
        "review_status": "APPROVED",
        "content_use_policy": "FULL_TEXT_ALLOWED",
        "source_key": "medlineplus_medical_tests",
        "source_name": "MedlinePlus Medical Test Information",
        "publisher": "U.S. National Library of Medicine, National Institutes of Health",
        "document_id": "doc-" + slug,
        "content_hash": "hash-" + chunk_id,
    }
    metadata.update(overrides)
    return chunk_id, content, metadata


RECORDS = [
    export_chunk("hb-1", "Hemoglobin Test", "hemoglobin-test", "What is a hemoglobin test?",
                 "A hemoglobin test measures the amount of hemoglobin in your blood."),
    export_chunk("hb-2", "Hemoglobin Test", "hemoglobin-test", "What do the results mean?",
                 "Low hemoglobin levels may mean you have anemia."),
    export_chunk("hb-3", "Hemoglobin Test", "hemoglobin-test", "Are there any risks to the test?",
                 "There is very little risk to having a blood test."),
    export_chunk("a1c-1", "Hemoglobin A1C (HbA1c) Test", "hemoglobin-a1c-hba1c-test",
                 "What is a hemoglobin A1C test?", "An A1C test measures average blood sugar."),
    export_chunk("cbc-1", "Complete Blood Count (CBC)", "complete-blood-count-cbc", "What is a CBC?",
                 "A complete blood count measures red cells, white cells and platelets."),
    export_chunk("plt-1", "Platelet Tests", "platelet-tests", "What are platelet tests?",
                 "Platelet tests measure the number of platelets in your blood."),
    export_chunk("pct-1", "Procalcitonin Test", "procalcitonin-test", "What is a procalcitonin test?",
                 "A procalcitonin test helps find sepsis. Other names: PCT test"),
    legacy_chunk("ug-1", "Glucose in Urine Test", "glucose-in-urine-test", "What is a glucose in urine test?",
                 "A glucose in urine test measures the amount of glucose in your urine."),
    legacy_chunk("bg-1", "Blood Glucose Test", "blood-glucose-test", "What is a blood glucose test?",
                 "A blood glucose test measures the glucose level in your blood."),
    export_chunk("stool-1", "White Blood Cell (WBC) in Stool", "white-blood-cell-wbc-in-stool",
                 "What is a WBC in stool test?", "This test checks for white blood cells in your stool."),
    export_chunk("pcs-1", "Protein C and Protein S Tests", "protein-c-and-protein-s-tests",
                 "What are protein C and protein S tests?", "These tests measure blood clotting proteins."),
    export_chunk("up-1", "Protein in Urine", "protein-in-urine", "What is a protein in urine test?",
                 "A protein in urine test measures how much protein is in your urine."),
    export_chunk("eph-1", "Esophageal pH Test", "esophageal-ph-test", "What is an esophageal pH test?",
                 "This test measures the pH of the esophagus."),
    export_chunk("bu-1", "Blood in Urine", "blood-in-urine", "What is it used for?",
                 "A urinalysis, which includes a test for blood in urine, checks your urinary tract."),
    export_chunk("rej-1", "Hemoglobin Test", "hemoglobin-test", "What is it used for?",
                 "Rejected text that must never be used.", chunk_review_status_at_export="REJECTED"),
    export_chunk("deny-1", "Hemoglobin Test", "hemoglobin-test", "Why do I need a hemoglobin test?",
                 "Text whose content use was not permitted.", document_content_use_allowed_at_export=False),
]


def make_corpus(similarities: dict[str, float] | None = None) -> KnowledgeCorpus:
    """Corpus whose stub semantic search returns ``similarities`` (chunk_id -> score)."""
    similarities = similarities or {}

    def vector_search(_embedding, n_results):
        ranked = sorted(similarities.items(), key=lambda item: item[1], reverse=True)
        return ranked[:n_results]

    ids, documents, metadatas = zip(*RECORDS)
    return KnowledgeCorpus.from_records(ids, documents, metadatas, vector_search=vector_search)


def fake_embed(_query: str) -> list[float]:
    return [0.0] * 384


@pytest.fixture
def corpus_factory():
    return make_corpus

"""FR-RAG-02/03/04/06 and FR-NORM-04 guards on the production retriever."""
from __future__ import annotations

from app.services.smart_report.knowledge.corpus import KnowledgeCorpus
from app.services.smart_report.knowledge.curated_links import load_curated_concepts, match_concept
from app.services.smart_report.knowledge.retrieval_context import (
    Specimen,
    build_query,
    context_from_observation,
)
from app.services.smart_report.knowledge.retriever_hybrid import (
    chunk_record,
    retrieve_for_observation,
    search_knowledge,
)
from tests.retrieval.conftest import fake_embed, make_corpus


def retrieve(observation, similarities=None, **kwargs):
    return retrieve_for_observation(
        observation, corpus=make_corpus(similarities), embed=fake_embed, **kwargs
    )


def selected_titles(outcome):
    return {item["title"] for item in outcome.selected}


def rejection_reason(outcome, chunk_id):
    return next(item["reason"] for item in outcome.rejected if item["chunk_id"] == chunk_id)


# --- similarity never admits (FR-RAG-04) ---------------------------------------

def test_plateletcrit_never_gets_procalcitonin_even_at_top_similarity():
    """'Procalcitonin Test' lists 'PCT test' as another name: the classic conflation."""
    observation = {"original_test_name": "PCT", "normalized_test_name": "Plateletcrit",
                   "specimen": "BLOOD", "panel": "Platelet Indices"}

    outcome = retrieve(observation, similarities={"pct-1": 0.97, "plt-1": 0.60})

    assert not outcome.has_relevant_knowledge
    assert "Procalcitonin Test" not in selected_titles(outcome)
    assert rejection_reason(outcome, "pct-1") == "CONFLATION_GUARD"


def test_plateletcrit_without_curated_links_is_still_not_about_procalcitonin():
    observation = {"original_test_name": "PCT", "normalized_test_name": "Plateletcrit",
                   "aliases": ["PCT"], "specimen": "BLOOD"}

    outcome = retrieve(observation, similarities={"pct-1": 0.97}, use_curated_links=False)

    assert not outcome.has_relevant_knowledge
    assert rejection_reason(outcome, "pct-1") == "NOT_ABOUT_TEST"


def test_panel_level_document_alone_does_not_justify_an_explanation():
    """PDW sits in the CBC panel; the CBC page says nothing about PDW (BR-SR-07)."""
    observation = {"original_test_name": "PDW", "normalized_test_name": "Platelet distribution width",
                   "specimen": "BLOOD", "panel": "Complete Blood Count"}

    outcome = retrieve(observation, similarities={"cbc-1": 0.9, "plt-1": 0.85})

    assert not outcome.has_relevant_knowledge
    assert outcome.selected == []


# --- specimen consistency (FR-NORM-04) -----------------------------------------

def test_urine_glucose_uses_urine_document_and_rejects_blood_glucose():
    observation = {"original_test_name": "GLUCOSE (Strip, Glucose oxidase)", "normalized_test_name": "Urine glucose",
                   "specimen": "URINE", "panel": "Urinalysis"}

    # Curated links off: the specimen check alone must reject the blood document.
    outcome = retrieve(observation, similarities={"bg-1": 0.95, "ug-1": 0.80}, use_curated_links=False)

    assert selected_titles(outcome) == {"Glucose in Urine Test"}
    assert rejection_reason(outcome, "bg-1") == "SPECIMEN_MISMATCH"


def test_urine_pus_cells_never_use_stool_white_cells():
    observation = {"original_test_name": "WHITE CELLS / PUS CELLS", "normalized_test_name": "Urine white blood cells",
                   "specimen": "URINE", "panel": "Urinalysis"}

    outcome = retrieve(observation, similarities={"stool-1": 0.93})

    assert not outcome.has_relevant_knowledge
    assert rejection_reason(outcome, "stool-1") in {"SPECIMEN_MISMATCH", "CONFLATION_GUARD"}


def test_urine_ph_never_uses_esophageal_ph():
    observation = {"original_test_name": "Reaction, pH", "normalized_test_name": "Urine pH", "specimen": "URINE"}

    outcome = retrieve(observation, similarities={"eph-1": 0.9}, use_curated_links=False)

    assert not outcome.has_relevant_knowledge
    assert rejection_reason(outcome, "eph-1") == "NOT_ABOUT_TEST"


def test_urine_protein_is_not_protein_c_and_s():
    """Regression: dropping single letters made 'Protein C and Protein S' look like 'protein'."""
    observation = {"original_test_name": "PROTEINS", "normalized_test_name": "Urine protein", "specimen": "URINE"}

    outcome = retrieve(observation, similarities={"pcs-1": 0.9, "up-1": 0.8}, use_curated_links=False)

    assert selected_titles(outcome) == {"Protein in Urine"}


def test_hemoglobin_is_not_hba1c():
    observation = {"original_test_name": "Haemoglobin (Hb)(Photometric measurement)",
                   "normalized_test_name": "Hemoglobin", "specimen": "BLOOD"}

    outcome = retrieve(observation, similarities={"a1c-1": 0.95, "hb-1": 0.9}, use_curated_links=False)

    assert "Hemoglobin Test" in selected_titles(outcome)
    assert "Hemoglobin A1C (HbA1c) Test" not in selected_titles(outcome)


# --- status, permission, section filters (FR-RAG-06, amendment A.1) ----------------

def test_rejected_and_not_permitted_chunks_are_excluded_pending_is_usable():
    observation = {"original_test_name": "Hb", "normalized_test_name": "Hemoglobin", "specimen": "BLOOD"}

    outcome = retrieve(observation, similarities={"rej-1": 0.99, "deny-1": 0.98, "hb-1": 0.8})

    chosen = {item["chunk_id"] for item in outcome.selected}
    assert "rej-1" not in chosen and "deny-1" not in chosen
    assert rejection_reason(outcome, "rej-1") == "STATUS_EXCLUDED"
    assert rejection_reason(outcome, "deny-1") == "CONTENT_NOT_PERMITTED"
    # hb-1 was exported as PENDING_REVIEW; owner policy makes it usable and approved.
    hb = next(item for item in outcome.selected if item["chunk_id"] == "hb-1")
    assert hb["recorded_review_status"] == "PENDING_REVIEW"
    assert hb["review_status"] == "APPROVED"


def test_procedural_sections_are_not_explanation_evidence():
    observation = {"original_test_name": "Hb", "normalized_test_name": "Hemoglobin", "specimen": "BLOOD"}

    outcome = retrieve(observation, similarities={"hb-3": 0.99})

    assert "hb-3" not in {item["chunk_id"] for item in outcome.selected}
    assert rejection_reason(outcome, "hb-3") == "PROCEDURAL_SECTION"


def test_definition_section_is_selected_before_results_section():
    observation = {"original_test_name": "Hb", "normalized_test_name": "Hemoglobin", "specimen": "BLOOD"}

    outcome = retrieve(observation, similarities={"hb-2": 0.99, "hb-1": 0.5})

    assert [item["chunk_id"] for item in outcome.selected][:2] == ["hb-1", "hb-2"]


# --- both metadata schemas (the known review-status bug) -----------------------------

def test_export_schema_review_status_is_read():
    """Old retriever read only review_status, so 2312 export-key chunks showed NOT_RECORDED."""
    corpus = make_corpus()
    export = chunk_record(corpus.by_id["hb-1"])
    legacy = chunk_record(corpus.by_id["ug-1"])

    assert export["recorded_review_status"] == "PENDING_REVIEW"
    assert export["recorded_source_review_status"] == "PENDING_REVIEW"
    assert export["title"] == "Hemoglobin Test"
    assert legacy["recorded_review_status"] == "APPROVED"
    assert legacy["title"] == "Glucose in Urine Test"


def test_legacy_search_knowledge_excludes_rejected_chunks():
    results = search_knowledge("hemoglobin", top_k=20, corpus=make_corpus({"rej-1": 0.99}), embed=fake_embed)

    assert results
    assert "rej-1" not in {item["chunk_id"] for item in results}


# --- retrieval input (FR-RAG-02) -------------------------------------------------

def test_query_carries_test_identity_but_no_result_or_patient_data():
    observation = {
        "original_test_name": "Absolute Neutrophils Count(Calculated)",
        "normalized_test_name": "Absolute neutrophil count",
        "specimen": "BLOOD", "panel": "Differential Count", "measurement_type": "ABSOLUTE_COUNT",
        "result": "4.73", "reference_range": "2.0-7.0", "patient_name": "SYNTHETIC PATIENT 07",
    }

    query = build_query(context_from_observation(observation))

    for expected in ("Absolute neutrophil count", "Absolute Neutrophils Count", "blood",
                     "Differential Count", "absolute count"):
        assert expected in query
    for forbidden in ("4.73", "2.0-7.0", "SYNTHETIC PATIENT"):
        assert forbidden not in query


def test_loinc_is_retrieval_input_only_when_validated():
    matched = context_from_observation({"test_name": "Hb", "loinc_code": "718-7", "mapping_status": "MATCHED"})
    candidate = context_from_observation({"test_name": "Hb", "loinc_code": "718-7", "mapping_status": "AMBIGUOUS"})

    assert matched.loinc_code == "718-7"
    assert candidate.loinc_code is None


def test_context_reads_amendment_c_keys_from_later_sources():
    """Report-hierarchy results carry names in semantic_values and specimen elsewhere."""
    context = context_from_observation(
        {"test_name": "Colour"},
        {"specimen": "urine", "panel": "Urinalysis", "aliases": ["urine colour"]},
    )

    assert context.specimen is Specimen.URINE
    assert context.aliases == ("urine colour",)


# --- curated links (OQ-SR-02) -------------------------------------------------------

def test_curated_concept_is_specimen_aware_and_refuses_to_guess():
    urine = match_concept(context_from_observation({"normalized_test_name": "Glucose", "specimen": "URINE"}))
    blood = match_concept(context_from_observation({"normalized_test_name": "Glucose", "specimen": "SERUM"}))
    unknown = match_concept(context_from_observation({"normalized_test_name": "Glucose"}))

    assert urine.concept == "Urine glucose"
    assert blood.concept == "Blood glucose"
    assert unknown is None


def test_curated_map_never_links_and_forbids_the_same_document():
    for concept in load_curated_concepts():
        assert not set(concept.documents) & set(concept.never_documents), concept.concept


def test_empty_corpus_returns_no_knowledge():
    outcome = retrieve_for_observation(
        {"normalized_test_name": "Hemoglobin"},
        corpus=KnowledgeCorpus.from_records([], [], []),
        embed=fake_embed,
    )

    assert outcome.selected == [] and not outcome.has_relevant_knowledge


def test_retrieval_prioritizes_definition_purpose_result_meaning_and_context():
    from app.services.smart_report.knowledge.retriever_hybrid import section_priority

    assert section_priority("What is it?") == 0
    assert section_priority("What is it used for?") == 1
    assert section_priority("What do the results mean?") == 2
    assert section_priority("Anything else") == 3

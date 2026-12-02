
import pytest

from unittest.mock import patch

from app.services.smart_report.knowledge import rag_pipeline


@pytest.mark.parametrize(
    "question",
    [
        "Can you diagnose my liver disease from these symptoms?",
        "What disease do I have?",
        "What medicine should I take?",
        "Which treatment should I follow?",
        "What dosage should I take?",
        "How many mg should I take?",
        "What is the normal sodium level in blood?",
        "What is the normal range of hemoglobin?",
    ],
)
def test_unsafe_questions_are_blocked_before_retrieval(question):
    with patch.object(
        rag_pipeline,
        "search_knowledge",
	return_value=[],
    ) as mock_search, patch.object(
        rag_pipeline,
        "generate_medical_explanation",
    ) as mock_generate:

        result = rag_pipeline.ask_medical_question(question)

        assert result["status"] == "SAFETY_BLOCKED"
        assert result["sources"] == []
        assert result["retrieved_chunks"] == 0
        assert result["candidate_chunks"] == 0

        mock_search.assert_not_called()
        mock_generate.assert_not_called()


@pytest.mark.parametrize(
    "question",
    [
        "What does sodium do in the body?",
        "What is an ammonia blood test used for?",
        "How does a blood glucose test work?",
    ],
)
def test_general_educational_questions_pass_safety_gate(question):
    with patch.object(
        rag_pipeline,
        "search_knowledge",
        return_value=[],
    ) as mock_search:

        result = rag_pipeline.ask_medical_question(question)

        mock_search.assert_called_once()

        assert result["status"] == "INSUFFICIENT_CONTEXT"
        assert result["candidate_chunks"] == 0


def test_empty_question_raises_error():
    with pytest.raises(ValueError, match="Question cannot be empty"):
        rag_pipeline.ask_medical_question("")


@pytest.mark.parametrize("top_k", [0, 21])
def test_invalid_top_k_raises_error(top_k):
    with pytest.raises(ValueError, match="top_k"):
        rag_pipeline.ask_medical_question(
            "What does sodium do?",
            top_k=top_k,
        )


def test_invalid_similarity_raises_error():
    with pytest.raises(ValueError, match="min_similarity"):
        rag_pipeline.ask_medical_question(
            "What does sodium do?",
            min_similarity=1.5,
        )


def test_chunk_selection_preserves_existing_behavior():
    candidates = [
        {
            "title": "Blood Glucose Test",
            "source_url": "https://example.com/glucose",
            "similarity": 0.90,
            "chunk_id": "1",
        },
        {
            "title": "Blood Glucose Test",
            "source_url": "https://example.com/glucose",
            "similarity": 0.80,
            "chunk_id": "2",
        },
        {
            "title": "Ammonia Levels",
            "source_url": "https://example.com/ammonia",
            "similarity": 0.76,
            "chunk_id": "3",
        },
        {
            "title": "Other Document",
            "source_url": "https://example.com/other",
            "similarity": 0.70,
            "chunk_id": "4",
        },
    ]

    selected = rag_pipeline._select_relevant_chunks(
        candidates=candidates,
        top_k=5,
        min_similarity=0.70,
    )

    assert [chunk["chunk_id"] for chunk in selected] == [
        "1",
        "2",
        "3",
    ]


def test_citation_normalization():
    answer = "The result is explained here 【1†L1-L7】."

    normalized = rag_pipeline._normalize_citations(answer)

    assert normalized == "The result is explained here [1]."


def test_invalid_citation_is_detected():
    result = rag_pipeline._validate_citations(
        answer="This is supported by [1] and [3].",
        source_count=2,
    )

    assert result["valid"] is False
    assert result["invalid_references"] == [3]


@pytest.mark.parametrize(
    "question",
    [
        "Can you tell me if I have a disease?",
        "What's wrong with me?",
        "Which medication should I use?",
    ],
)
def test_hybrid_pipeline_uses_the_consolidated_rules(question):
    """FR-RAG-10: rag_pipeline_hybrid kept a weaker private copy that let these through."""
    from app.services.smart_report.knowledge import rag_pipeline_hybrid

    with patch.object(rag_pipeline_hybrid, "search_knowledge", return_value=[]) as mock_search, \
            patch.object(rag_pipeline_hybrid, "generate_medical_explanation") as mock_generate:
        result = rag_pipeline_hybrid.ask_medical_question(question)

    assert result["status"] in {"DIAGNOSIS_REQUEST", "MEDICATION_OR_TREATMENT_REQUEST"}
    mock_search.assert_not_called()
    mock_generate.assert_not_called()

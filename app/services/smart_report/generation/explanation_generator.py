from __future__ import annotations

from typing import Any

from app.services.smart_report.generation.llm_client import generate_completion
from app.services.smart_report.generation.prompt_builder import (
    SYSTEM_PROMPT,
    build_user_prompt,
)


def generate_medical_explanation(
    question: str,
    retrieved_chunks: list[dict[str, Any]],
) -> str:
    """
    Generate a medical-test explanation grounded in retrieved knowledge chunks.

    This is the shared LLM explanation entry point used by rag_pipeline.py
    and the draft Smart Report integration. Keep this module independent:
    it must not import itself.
    """
    if not retrieved_chunks:
        return (
            "Insufficient information was retrieved from the medical knowledge "
            "base to generate a supported explanation. This test requires "
            "knowledge review."
        )

    user_prompt = build_user_prompt(
        question=question,
        retrieved_chunks=retrieved_chunks,
    )

    return generate_completion(
        system_prompt=SYSTEM_PROMPT,
        user_prompt=user_prompt,
        temperature=0.1,
        max_tokens=1500,
    )

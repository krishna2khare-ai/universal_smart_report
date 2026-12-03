"""The generate-from-file explanation path: attach_rag_explanations end to end with stubs.

The LLM is always a stub; retrieval runs the real retrieve_for_observation over
the synthetic corpus, so these tests exercise the same relevance gate as production.
"""
from __future__ import annotations

import json

from app.services.smart_report.generation.rag_report_integration import (
    attach_rag_explanations,
    collect_identifiers,
)
from app.services.smart_report.knowledge.panel_retrieval import PanelContext, retrieve_for_panel
from app.services.smart_report.knowledge.retriever_hybrid import retrieve_for_observation
from tests.retrieval.conftest import fake_embed, make_corpus

PATIENT = {
    "patient_name": "SYNTHETIC PATIENT 07",
    "age": "34 Years",
    "sex": "Female",
    "patient_id": "SYN-PID-000777",
    "source_pid_no": "LAB-REF-998877",
    "referred_by": "DR. FICTIONAL REFERRER",
}


def result(identity, name, normalized, specimen, value, unit, reference_range, comparison="NORMAL", panel=None):
    return {
        "integration_identity": identity,
        "semantic_values": {
            "test_name": name, "result_value": value, "unit": unit, "reference_range": reference_range,
        },
        "source_values": {"original_test_name": name},
        # Amendment C keys as the report lane will carry them.
        "observation": {
            "original_test_name": name, "normalized_test_name": normalized, "specimen": specimen,
            "panel": panel, "range_comparison": comparison,
        },
    }


def payload(*results):
    return {
        "report_status": "DRAFT_PENDING_REVIEW",
        "patient_metadata": dict(PATIENT),
        "source_document": {"document_id": "synthetic-doc-1", "original_filename": "SYNTHETIC_PATIENT_07.pdf"},
        "hierarchy": {"standalone_tests": [{"name": "Extracted", "results": list(results)}]},
        "release_approved": False,
    }


HEMOGLOBIN = result("obs-hb", "Haemoglobin (Hb)(Photometric measurement)", "Hemoglobin", "BLOOD",
                    "13.2", "g/dL", "13.0-17.0", panel="Complete Blood Count")
PLATELETCRIT = result("obs-pct", "PCT", "Plateletcrit", "BLOOD", "0.31", "%", "0.19-0.39",
                      panel="Platelet Indices")


def answer(**fields) -> str:
    """A JSON explanation answer; unspecified sections stay empty."""
    base = {
        "one_liner": "", "what_it_is": "", "why_it_matters": "", "your_result": "",
        "why_reassuring": "", "how_it_may_affect_you": "",
        "may_indicate": [], "if_abnormal": [], "talk_to_doctor": "",
    }
    return json.dumps({**base, **fields})


GOOD = answer(one_liner="Hemoglobin carries oxygen in your blood [1].",
              what_it_is="Hemoglobin carries oxygen [1].",
              talk_to_doctor="One result alone is not a diagnosis [1].")


class StubLLM:
    """Explanation prompts get ``answer``; panel-intro prompts get ``intro``."""

    def __init__(self, answer=GOOD, intro='{"intro": "A CBC measures red cells, white cells and platelets [1]."}'):
        self.answer = answer
        self.intro = intro
        self.prompts: list[str] = []
        self.panel_prompts: list[str] = []

    def __call__(self, system_prompt, user_prompt):
        if "GROUP OF TESTS" in user_prompt:
            self.panel_prompts.append(user_prompt)
            return self.intro
        self.prompts.append(system_prompt + "\n" + user_prompt)
        if isinstance(self.answer, Exception):
            raise self.answer
        if isinstance(self.answer, list):
            return self.answer.pop(0)
        return self.answer


def retriever(similarities=None):
    corpus = make_corpus(similarities or {"pct-1": 0.97, "hb-1": 0.9, "hb-2": 0.85})
    return lambda context: retrieve_for_observation(context, corpus=corpus, embed=fake_embed)


def explanations_by_identity(report):
    return {item["integration_identity"]: item for item in report["test_explanations"]}


def test_no_relevant_knowledge_means_no_llm_call_and_explicit_unavailable_status():
    llm = StubLLM()

    report = attach_rag_explanations(payload(PLATELETCRIT), retrieve=retriever(), llm=llm)

    record = explanations_by_identity(report)["obs-pct"]
    assert llm.prompts == []
    assert record["explanation_status"] == "EXPLANATION_UNAVAILABLE"
    assert record["unavailable_reason"] == "NO_RELEVANT_KNOWLEDGE"
    assert record["clinician_review_required"] is True
    assert record["sources"] == []
    assert record["llm_called"] is False


def test_explained_record_cites_supplied_chunks_with_amendment_c_source_keys():
    llm = StubLLM()

    report = attach_rag_explanations(payload(HEMOGLOBIN), retrieve=retriever(), llm=llm)

    record = explanations_by_identity(report)["obs-hb"]
    assert len(llm.prompts) == 1
    assert record["explanation_status"] == "EXPLAINED"
    assert record["sources"], "an explained record must carry its sources"
    first = record["sources"][0]
    assert first["chunk_id"] == "hb-1"
    assert first["title"] == "Hemoglobin Test"
    assert first["url"] == "https://medlineplus.gov/lab-tests/hemoglobin-test/"
    assert first["cited"] is True
    assert record["contains_pending_knowledge"] is False


def test_no_patient_identifier_reaches_the_llm_prompt():
    llm = StubLLM()

    attach_rag_explanations(payload(HEMOGLOBIN), retrieve=retriever(), llm=llm)

    prompt = llm.prompts[0]
    for identifier in ("SYNTHETIC PATIENT 07", "SYN-PID-000777", "LAB-REF-998877",
                       "FICTIONAL REFERRER", "synthetic-doc-1", "34 Years"):
        assert identifier.lower() not in prompt.lower()
    # The printed result itself is report data, not an identifier, and is kept.
    assert "13.2" in prompt and "13.0-17.0" in prompt


def test_identifier_leaking_through_a_test_name_is_redacted_and_warned():
    leaky = result("obs-leak", "Hemoglobin SYNTHETIC PATIENT 07", "Hemoglobin", "BLOOD", "13.2", "g/dL", "13-17")
    llm = StubLLM()

    report = attach_rag_explanations(payload(leaky), retrieve=retriever(), llm=llm)

    assert "synthetic patient 07" not in llm.prompts[0].lower()
    assert any("identifier" in warning["message"] for warning in report["processing_warnings"])
    assert all("SYNTHETIC PATIENT" not in warning["message"] for warning in report["processing_warnings"])


def test_short_numeric_ids_do_not_redact_result_values():
    """A 3-digit patient id equal to a sodium value must not erase the value."""
    identifiers = collect_identifiers({"patient_metadata": {"patient_id": "135"}})

    assert "135" not in identifiers


def test_uncited_output_is_discarded():
    llm = StubLLM(answer(what_it_is="Hemoglobin carries oxygen around the body."))

    record = explanations_by_identity(
        attach_rag_explanations(payload(HEMOGLOBIN), retrieve=retriever(), llm=llm)
    )["obs-hb"]

    assert record["explanation_status"] == "EXPLANATION_UNAVAILABLE"
    assert record["unavailable_reason"] == "NO_CITATIONS"
    assert "carries oxygen" not in record["explanation"]
    assert record["sources"] == []


def test_citation_to_a_source_that_was_not_supplied_is_discarded():
    llm = StubLLM(answer(what_it_is="Hemoglobin carries oxygen [1]. It is linked to kidney disease [7]."))

    record = explanations_by_identity(
        attach_rag_explanations(payload(HEMOGLOBIN), retrieve=retriever(), llm=llm)
    )["obs-hb"]

    assert record["unavailable_reason"] == "CITATION_NOT_IN_SUPPLIED_SOURCES"
    assert record["citation_validation"]["invalid_references"] == [7]


def test_treatment_advice_in_output_is_withheld():
    llm = StubLLM(answer(what_it_is="Low hemoglobin may mean anemia [1].",
                         talk_to_doctor="You should take iron supplements daily [1]."))

    report = attach_rag_explanations(payload(HEMOGLOBIN), retrieve=retriever(), llm=llm)

    record = explanations_by_identity(report)["obs-hb"]
    assert record["explanation_status"] == "SAFETY_BLOCKED"
    assert "iron" not in record["explanation"]
    assert [v["rule"] for v in record["safety_violations"]] == ["TREATMENT_ADVICE"]
    assert report["explanation_generation"]["safety_blocked"] == 1


def test_invented_reference_range_is_withheld_but_the_lab_range_is_allowed():
    invented = StubLLM(answer(why_it_matters="The normal range for hemoglobin is 12 to 16 g/dL [1]."))
    lab_range = StubLLM(answer(why_it_matters="Your laboratory reference range is 13.0-17.0 g/dL [1]."))

    blocked = explanations_by_identity(
        attach_rag_explanations(payload(HEMOGLOBIN), retrieve=retriever(), llm=invented))["obs-hb"]
    allowed = explanations_by_identity(
        attach_rag_explanations(payload(HEMOGLOBIN), retrieve=retriever(), llm=lab_range))["obs-hb"]

    assert blocked["explanation_status"] == "SAFETY_BLOCKED"
    assert blocked["safety_violations"][0]["rule"] == "INVENTED_REFERENCE_RANGE"
    assert allowed["explanation_status"] == "EXPLAINED"


def test_llm_failure_keeps_the_report_and_records_a_warning():
    llm = StubLLM(RuntimeError("network down"))

    report = attach_rag_explanations(payload(HEMOGLOBIN, PLATELETCRIT), retrieve=retriever(), llm=llm)

    records = explanations_by_identity(report)
    assert records["obs-hb"]["unavailable_reason"] == "LLM_ERROR"
    assert any(w["stage"] == "explanation" for w in report["processing_warnings"])
    assert len(report["test_explanations"]) == 2


def test_retrieval_failure_keeps_every_observation():
    def broken(_context):
        raise FileNotFoundError("ChromaDB store not found")

    report = attach_rag_explanations(payload(HEMOGLOBIN, PLATELETCRIT), retrieve=broken, llm=StubLLM())

    assert [r["unavailable_reason"] for r in report["test_explanations"]] == ["RETRIEVAL_ERROR"] * 2
    assert report["explanation_generation"]["llm_calls"] == 0


def test_report_stays_a_draft_and_source_payload_is_not_mutated():
    original = payload(HEMOGLOBIN)

    report = attach_rag_explanations(original, retrieve=retriever(), llm=StubLLM())

    assert report["report_status"] == "DRAFT_PENDING_REVIEW"
    assert report["release_approved"] is False
    assert report["explanation_generation"]["clinical_release_eligible"] is False
    assert "test_explanations" not in original


def test_default_path_goes_through_the_search_knowledge_seam(monkeypatch):
    """tests/e2e replaces rag_report_integration.search_knowledge; the default path must use it."""
    import app.services.smart_report.generation.rag_report_integration as integration

    corpus = make_corpus({"pct-1": 0.97, "hb-1": 0.9})
    calls = []

    panel_calls = []

    def seam(query, top_k=3, *, context):
        if isinstance(context, PanelContext):
            panel_calls.append(context.panel)
            return retrieve_for_panel(context, corpus=corpus)
        calls.append(query)
        return retrieve_for_observation(context, corpus=corpus, embed=fake_embed, query=query)

    monkeypatch.setattr(integration, "search_knowledge", seam)

    report = attach_rag_explanations(payload(HEMOGLOBIN, PLATELETCRIT), llm=StubLLM())

    records = explanations_by_identity(report)
    assert len(calls) == 2 and "Hemoglobin" in calls[0]
    # Panel intros use the same seam, so the e2e stub covers them too.
    assert panel_calls == ["Complete Blood Count", "Platelet Indices"]
    assert records["obs-hb"]["explanation_status"] == "EXPLAINED"
    assert records["obs-pct"]["unavailable_reason"] == "NO_RELEVANT_KNOWLEDGE"


def test_seam_may_return_plain_chunk_dicts(monkeypatch):
    import app.services.smart_report.generation.rag_report_integration as integration

    chunk = {"chunk_id": "c1", "title": "Doc", "url": "https://medlineplus.gov/lab-tests/doc/", "content": "Text."}
    monkeypatch.setattr(integration, "search_knowledge", lambda query, *a, **k: [chunk])

    record = attach_rag_explanations(payload(HEMOGLOBIN), llm=StubLLM())["test_explanations"][0]

    assert record["explanation_status"] == "EXPLAINED"
    assert record["sources"][0]["url"] == "https://medlineplus.gov/lab-tests/doc/"


def test_seam_returning_nothing_makes_no_llm_call(monkeypatch):
    import app.services.smart_report.generation.rag_report_integration as integration

    monkeypatch.setattr(integration, "search_knowledge", lambda query, *a, **k: [])
    llm = StubLLM()

    record = attach_rag_explanations(payload(HEMOGLOBIN), llm=llm)["test_explanations"][0]

    assert llm.prompts == [] and record["unavailable_reason"] == "NO_RELEVANT_KNOWLEDGE"


def test_retrieval_runs_once_per_test_and_specimen_in_a_report():
    calls = []
    inner = retriever()

    def counting(context):
        if isinstance(context, PanelContext):
            return []
        calls.append(context.normalized_test_name)
        return inner(context)

    twin = result("obs-hb-2", "Hb", "Hemoglobin", "BLOOD", "12.9", "g/dL", "13.0-17.0")
    report = attach_rag_explanations(payload(HEMOGLOBIN, twin, PLATELETCRIT), retrieve=counting, llm=StubLLM())

    assert calls == ["Hemoglobin", "Plateletcrit"]
    assert len(report["test_explanations"]) == 3


class _RateLimited(Exception):
    status_code = 429


def test_groq_rate_limit_is_retried_then_succeeds(monkeypatch):
    from app.services.smart_report.generation import llm_client, rag_report_integration

    attempts = []

    def flaky(system_prompt, user_prompt, **kwargs):
        attempts.append(1)
        if len(attempts) < 3:
            raise _RateLimited("429")
        return GOOD

    monkeypatch.setattr(llm_client, "generate_completion", flaky)
    monkeypatch.setattr(rag_report_integration.time, "sleep", lambda seconds: None)

    record = attach_rag_explanations(payload(HEMOGLOBIN), retrieve=retriever())["test_explanations"][0]

    assert len(attempts) == 3 and record["explanation_status"] == "EXPLAINED"


def test_groq_failure_after_max_attempts_falls_back_to_unavailable(monkeypatch):
    from app.services.smart_report.generation import llm_client, rag_report_integration

    attempts = []

    def down(system_prompt, user_prompt, **kwargs):
        attempts.append(1)
        raise _RateLimited("429")

    monkeypatch.setattr(llm_client, "generate_completion", down)
    monkeypatch.setattr(rag_report_integration.time, "sleep", lambda seconds: None)

    record = attach_rag_explanations(payload(HEMOGLOBIN), retrieve=retriever())["test_explanations"][0]

    assert len(attempts) == rag_report_integration.LLM_MAX_ATTEMPTS == 6
    assert record["unavailable_reason"] == "LLM_ERROR"


def test_groq_daily_quota_is_not_retried(monkeypatch):
    from app.services.smart_report.generation import llm_client, rag_report_integration

    attempts = []

    def exhausted(system_prompt, user_prompt, **kwargs):
        attempts.append(1)
        raise _RateLimited("Rate limit reached on tokens per day (TPD)")

    monkeypatch.setattr(llm_client, "generate_completion", exhausted)
    monkeypatch.setattr(rag_report_integration.time, "sleep", lambda seconds: None)

    record = attach_rag_explanations(payload(HEMOGLOBIN), retrieve=retriever())["test_explanations"][0]

    assert len(attempts) == 1 and record["unavailable_reason"] == "LLM_ERROR"


# ---------------------------------------------------------------------------
# FR-EXP-01: structured plain-language sections
# ---------------------------------------------------------------------------

LOW_HB = result("obs-low", "Haemoglobin (Hb)", "Hemoglobin", "BLOOD", "11.2", "g/dL", "13.0-17.0", comparison="LOW")


def test_explained_record_has_one_liner_sections_and_joined_legacy_text():
    llm = StubLLM(answer(
        one_liner="Hemoglobin carries oxygen in your blood [1].",
        what_it_is="Hemoglobin is a protein in red blood cells [1].",
        why_it_matters="It shows if your blood carries enough oxygen [1].",
        your_result="A low level may mean anemia (too few healthy red cells) [2].",
        how_it_may_affect_you="A marked reduction can lower oxygen delivery to tissues [2].",
        may_indicate=["Anemia (too few healthy red cells) [2]"],
        talk_to_doctor="Ask your doctor if more tests are needed [2].",
    ))

    record = explanations_by_identity(attach_rag_explanations(payload(LOW_HB), retrieve=retriever(), llm=llm))["obs-low"]

    assert record["explanation_status"] == "EXPLAINED"
    assert record["one_liner"] == "Hemoglobin carries oxygen in your blood [1]."
    sections = record["sections"]
    assert list(sections) == [
        "what_it_is", "your_result", "why_it_matters", "why_reassuring",
        "how_it_may_affect_you", "may_indicate", "if_abnormal", "talk_to_doctor",
    ]
    # The result restatement comes from the lab report, then the cited LLM sentence.
    assert sections["your_result"].startswith(
        "Your result is 11.2 g/dL. The lab's normal range is 13.0-17.0 g/dL. Your result is below this range.")
    assert sections["your_result"].endswith("[2].")
    assert sections["may_indicate"] == ["Anemia (too few healthy red cells) [2]"]
    assert sections["how_it_may_affect_you"] == "A marked reduction can lower oxygen delivery to tissues [2]."
    assert sections["if_abnormal"] == []
    assert record["explanation"].splitlines()[0] == record["one_liner"]
    assert "What it measures: Hemoglobin is a protein in red blood cells [1]." in record["explanation"]
    assert "- Anemia (too few healthy red cells) [2]" in record["explanation"]
    assert len(llm.prompts) == 1


def test_uncited_statements_are_dropped_section_by_section():
    llm = StubLLM(answer(
        what_it_is="Hemoglobin is a protein [1]. It is also a famous red dye.",
        why_it_matters="Doctors like it.",
        may_indicate=["Anemia [2]", "Something invented"],
    ))

    record = explanations_by_identity(attach_rag_explanations(payload(LOW_HB), retrieve=retriever(), llm=llm))["obs-low"]

    assert record["sections"]["what_it_is"] == "Hemoglobin is a protein [1]."
    assert record["sections"]["why_it_matters"] == ""
    assert record["sections"]["may_indicate"] == ["Anemia [2]"]
    assert record["citation_validation"]["dropped_statements"] == 3
    # No cited one-liner given: the first cited what_it_is sentence is used.
    assert record["one_liner"] == "Hemoglobin is a protein [1]."


def test_normal_result_explains_reassurance_and_separates_both_abnormal_directions():
    llm = StubLLM(answer(
        what_it_is="Hemoglobin is the oxygen-carrying protein in red blood cells [1].",
        why_reassuring="A value within the laboratory interval is reassuring about this measure [1].",
        how_it_may_affect_you="This low value may affect oxygen delivery [1].",
        may_indicate=["Anemia [1]"],
        if_abnormal=[
            "LOW: Low levels may occur with iron deficiency or blood loss [1].",
            "HIGH: High levels may occur with dehydration or long-term low oxygen [1].",
            "Another possible explanation without a direction label [1].",
        ],
    ))

    record = explanations_by_identity(
        attach_rag_explanations(payload(HEMOGLOBIN), retrieve=retriever(), llm=llm)
    )["obs-hb"]

    assert record["explanation_status"] == "EXPLAINED"
    assert record["sections"]["may_indicate"] == []
    assert record["sections"]["how_it_may_affect_you"] == ""
    assert record["sections"]["why_reassuring"] == (
        "A value within the laboratory interval is reassuring about this measure [1]."
    )
    assert record["sections"]["if_abnormal"] == [
        "LOW: Low levels may occur with iron deficiency or blood loss [1].",
        "HIGH: High levels may occur with dehydration or long-term low oxygen [1].",
    ]
    assert "why_reassuring" in llm.prompts[0]
    assert "LOW" in llm.prompts[0] and "HIGH" in llm.prompts[0]


def test_abnormal_result_keeps_only_the_observed_direction_and_explains_possible_effects():
    llm = StubLLM(answer(
        what_it_is="Hemoglobin carries oxygen in red blood cells [1].",
        why_reassuring="This result is reassuring [1].",
        how_it_may_affect_you="A low level can reduce oxygen delivery to body tissues [1].",
        may_indicate=["Low levels may occur with iron deficiency [1]."],
        if_abnormal=["HIGH: High levels may occur with dehydration [1]."],
    ))

    record = explanations_by_identity(
        attach_rag_explanations(payload(LOW_HB), retrieve=retriever(), llm=llm)
    )["obs-low"]

    assert record["explanation_status"] == "EXPLAINED"
    assert record["sections"]["why_reassuring"] == ""
    assert record["sections"]["how_it_may_affect_you"] == (
        "A low level can reduce oxygen delivery to body tissues [1]."
    )
    assert record["sections"]["may_indicate"] == [
        "Low levels may occur with iron deficiency [1]."
    ]
    assert record["sections"]["if_abnormal"] == []


def test_malformed_json_gets_one_retry_then_unavailable():
    llm = StubLLM(["not json at all", "still not json"])

    record = explanations_by_identity(attach_rag_explanations(payload(HEMOGLOBIN), retrieve=retriever(), llm=llm))["obs-hb"]

    assert len(llm.prompts) == 2
    assert record["explanation_status"] == "EXPLANATION_UNAVAILABLE"
    assert record["unavailable_reason"] == "MALFORMED_OUTPUT"
    assert record["sections"]["what_it_is"] == "" and record["one_liner"] == ""


def test_malformed_json_retry_can_succeed():
    llm = StubLLM(["{broken", GOOD])

    record = explanations_by_identity(attach_rag_explanations(payload(HEMOGLOBIN), retrieve=retriever(), llm=llm))["obs-hb"]

    assert record["explanation_status"] == "EXPLAINED" and record["llm_attempts"] == 2


def test_safety_rules_run_on_every_section_including_list_items():
    llm = StubLLM(answer(what_it_is="Hemoglobin carries oxygen [1].",
                         may_indicate=["This confirms you have anemia [2]"]))

    record = explanations_by_identity(attach_rag_explanations(payload(LOW_HB), retrieve=retriever(), llm=llm))["obs-low"]

    assert record["explanation_status"] == "SAFETY_BLOCKED"
    assert record["safety_violations"][0]["section"] == "may_indicate"
    assert record["sections"]["may_indicate"] == [] and record["one_liner"] == ""


def test_qualitative_result_is_never_classified_in_the_text():
    """BR-SR-04 guard, as in the report view: a qualitative value is not called normal."""
    protein = result("obs-up", "PROTEINS", "Urine protein", "URINE", "ABSENT", None, "Absent", comparison="NORMAL")
    protein["observation"]["value_type"] = "QUALITATIVE"
    llm = StubLLM(answer(what_it_is="This test measures protein in your urine [1].", may_indicate=["Kidney disease [1]"]))
    corpus_retriever = retriever({"up-1": 0.9})

    record = explanations_by_identity(attach_rag_explanations(payload(protein), retrieve=corpus_retriever, llm=llm))["obs-up"]

    assert record["sections"]["your_result"] == "Your result is ABSENT. The lab's expected result is Absent."
    assert record["sections"]["may_indicate"] == []
    assert "Compared with the lab's range: not compared" in llm.prompts[0]


def test_prompt_carries_at_most_two_trimmed_chunks():
    llm = StubLLM()

    attach_rag_explanations(payload(HEMOGLOBIN), retrieve=retriever(), llm=llm)

    prompt = llm.prompts[0]
    assert "[1] Hemoglobin Test" in prompt and "[3]" not in prompt
    assert "Document:" not in prompt


# ---------------------------------------------------------------------------
# FR-EXP-02: panel intros
# ---------------------------------------------------------------------------

def panel_retriever(similarities=None):
    corpus = make_corpus(similarities or {"hb-1": 0.9})

    def retrieve(context):
        if isinstance(context, PanelContext):
            return retrieve_for_panel(context, corpus=corpus)
        return retrieve_for_observation(context, corpus=corpus, embed=fake_embed)
    return retrieve


def test_panel_intro_is_grounded_cited_and_made_once_per_panel():
    twin = result("obs-hb-2", "Hb", "Hemoglobin", "BLOOD", "12.9", "g/dL", "13.0-17.0", panel="Complete Blood Count")
    llm = StubLLM()

    report = attach_rag_explanations(payload(HEMOGLOBIN, twin), retrieve=panel_retriever(), llm=llm)

    intro = report["panel_intros"]["Complete Blood Count"]
    assert intro["text"] == "A CBC measures red cells, white cells and platelets [1]."
    assert intro["sources"][0]["chunk_id"] == "cbc-1"
    assert intro["sources"][0]["url"] == "https://medlineplus.gov/lab-tests/complete-blood-count-cbc/"
    assert len(llm.panel_prompts) == 1
    assert report["explanation_generation"]["panel_intro_llm_calls"] == 1


def test_panel_without_knowledge_gets_no_intro_and_no_llm_call():
    llm = StubLLM()
    kidney = result("obs-cr", "Creatinine", "Creatinine", "SERUM", "0.9", "mg/dL", "0.7-1.3",
                    panel="Kidney Function Test")

    report = attach_rag_explanations(payload(kidney), retrieve=panel_retriever(), llm=llm)

    # "Kidney Function Test" is a curated known gap: no panel page, no intro.
    assert report["panel_intros"] == {}
    assert llm.panel_prompts == []


def test_uncited_or_unsafe_panel_intro_is_discarded_with_a_warning():
    uncited = attach_rag_explanations(payload(HEMOGLOBIN), retrieve=panel_retriever(),
                                      llm=StubLLM(intro='{"intro": "A CBC is a blood test."}'))
    unsafe = attach_rag_explanations(payload(HEMOGLOBIN), retrieve=panel_retriever(),
                                     llm=StubLLM(intro='{"intro": "You should take iron tablets [1]."}'))

    for report in (uncited, unsafe):
        assert report["panel_intros"] == {}
        assert any(w["stage"] == "panel_intro" for w in report["processing_warnings"])

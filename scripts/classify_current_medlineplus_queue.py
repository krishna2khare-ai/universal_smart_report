r"""
Read-only classifier for the CURRENT eligible MedlinePlus chunk-review queue.
Run from the project root:
    python .\scripts\classify_current_medlineplus_queue.py

Uses the exact eligibility filters from review_knowledge.py's chunk_review(),
applies the strict section-level document classifier, and exports one row per
eligible pending chunk. It never changes PostgreSQL, approvals, embeddings,
or ChromaDB. All recommendations require human review.
"""
from __future__ import annotations

import argparse
import csv
import os
import re
from collections import Counter
from pathlib import Path

import psycopg
from dotenv import load_dotenv
from psycopg.rows import dict_row

ROOT = Path(__file__).resolve().parents[1]
load_dotenv(ROOT / ".env")

ALLOWED_POLICIES = {"SHORT_EXCERPT", "FULL_TEXT_ALLOWED", "INTERNAL_LICENSED"}

DIRECT_TITLE = re.compile(
    r"\b(blood test|urine test|urinalysis|stool test|serum test|antibody test|"
    r"antigen test|antibiotic sensitivity|antibiotic susceptibility|complete blood count|"
    r"cbc|hemoglobin|haemoglobin|hematocrit|haematocrit|creatinine|bilirubin|glucose|"
    r"cholesterol|cortisol|ferritin|c.?reactive protein|crp|cd4|pcr|amniocentesis|"
    r"salicylate(s)?( level)?|tricyclic antidepressant( screen| level)?|"
    r"gamma.?glutamyl( transferase)?|ggt|thyroid function test|tsh|electrolyte(s)?|"
    r"lipase|amylase|prothrombin time|d.?dimer|vitamin [bcd]|calprotectin|c.?peptide|"
    r"calcitonin|autoantibody test|bacterial vaginosis test|c.? diff test|"
    r"cerebrospinal fluid (analysis|test)|csf (analysis|test)|blood culture|urine culture|"
    r"stool culture|iron test|iron studies|liver function test|kidney function test|"
    r"kidney panel|hepatic function panel|lipid panel|blood alcohol( level)?|bun|"
    r"blood urea nitrogen|calcium (blood|urine)|sodium (blood|urine)|"
    r"potassium (blood|urine)|platelet count|reticulocyte count|white blood cell count|"
    r"red blood cell count)\b", re.I
)
SUPPORTING_TITLE = re.compile(
    r"\b(anoscopy|autonomic testing|balance tests?|barium swallow|bone density scan|"
    r"dexa scan|bronchoscopy|colposcopy|cognitive testing|doppler ultrasound|"
    r"hearing tests?|lung function tests?|pulmonary function tests?|measuring blood pressure|"
    r"myelography|intravenous pyelogram|pet scan|mri|ct scan|computed tomography|x.?ray|"
    r"ultrasound|electrocardiogram|ecg|eeg|sleep study|pulse oximetry|electromyography|"
    r"nerve conduction|how to prepare|how to cope|how to understand|medical test anxiety|"
    r"depression screening|concussion tests?|appendicitis tests?|fall risk assessment|"
    r"diabetic foot exam|rash evaluation|glaucoma tests?)\b", re.I
)
SPECIMEN = {
    "blood_or_serum": r"\b(blood|serum|plasma|whole blood|cord blood)\b",
    "urine": r"\b(urine|urinary)\b",
    "stool": r"\b(stool|feces|faeces|fecal|faecal)\b",
    "swab_or_sputum": r"\b(swab|sputum|saliva|throat specimen|nasal specimen)\b",
    "body_fluid": r"\b(cerebrospinal fluid|csf|amniotic fluid|pleural fluid|synovial fluid|peritoneal fluid)\b",
    "tissue_or_cells": r"\b(tissue sample|bone marrow|cell count|cells from)\b",
}
ANALYTE = {
    "blood_count": r"\b(complete blood count|cbc|hemoglobin|haemoglobin|hematocrit|haematocrit|white blood cell|red blood cell|platelet count|reticulocyte)\b",
    "chemistry": r"\b(glucose|creatinine|bilirubin|albumin|sodium|potassium|calcium|chloride|bicarbonate|blood urea nitrogen|bun|liver enzymes|electrolytes)\b",
    "lipid_cardiac": r"\b(cholesterol|triglycerides|lipoprotein|troponin|bnp|pro.?bnp)\b",
    "hormone": r"\b(tsh|thyroid|cortisol|testosterone|progesterone|estrogen|prolactin|insulin|parathyroid hormone|calcitonin|c.?peptide)\b",
    "immune_infection": r"\b(antibody|antibodies|antigen|cd4|viral load|autoantibody|c.?reactive protein|crp|procalcitonin|immunoglobulin)\b",
    "coagulation": r"\b(inr|prothrombin time|aptt|partial thromboplastin|d.?dimer|fibrinogen)\b",
    "other_marker": r"\b(ferritin|iron|vitamin [bcd]|folate|ammonia|lactate|lipase|amylase|uric acid|ketone|calprotectin|cea|ca.?125|ca 19.?9|salicylate|tricyclic antidepressant|gamma.?glutamyl|ggt)\b",
    "microbiology": r"\b(bacteria|bacterial|fungal|virus|viral|parasite|ova and parasites|antibiotic susceptibility|drug susceptibility)\b",
}
METHOD = {
    "culture": r"\b(culture|cultured|microbiology)\b",
    "molecular": r"\b(pcr|polymerase chain reaction|nucleic acid|rna test|dna test|molecular test)\b",
    "immunoassay": r"\b(elisa|immunoassay|serology|serological|immunoglobulin|antibody test|antigen test)\b",
    "microscopy": r"\b(microscopy|microscopic examination|microscopic analysis)\b",
    "lab_measurement": r"\b(laboratory analysis|lab analysis|measures the amount|measures the level|measured in a blood|measured in urine|measured in a stool)\b",
    "susceptibility": r"\b(antibiotic susceptibility|drug susceptibility|sensitivity testing|susceptibility testing)\b",
    "chromatography": r"\b(chromatography|mass spectrometry|electrophoresis)\b",
}
LAB_CONTEXT = {
    "sample_collection": r"\b(sample|specimen) (is|are) (collected|taken|sent)|collect(ed|ing) (a |the )?(blood|urine|stool|swab|sample|specimen)\b",
    "lab_result": r"\b(laboratory results|lab results|test results|results of the test|positive result|negative result)\b",
    "reference_interval": r"\b(reference range|normal range|higher than normal|lower than normal)\b",
    "test_process": r"\b(the test measures|the test detects|the test checks|tested in a laboratory|analyzed in a laboratory)\b",
}
REFERENCE_SECTION = re.compile(r"^\s*(references?|bibliography|sources|works cited|selected references)\s*$", re.I)
REFERENCE_LINE = re.compile(
    r"^\s*(?:\[\d+\]|\d+[.)]\s+|[-•]\s+)?"
    r".{0,180}(?:doi:|pubmed|pmid|et al\.|vol\.|issue|pp?\.|https?://).{0,220}$", re.I
)

def find_groups(text, patterns):
    return [name for name, pattern in patterns.items() if re.search(pattern, text, re.I)]

def section_evidence(chunk):
    section = str(chunk.get("section_title") or "")
    content = str(chunk.get("cleaned_content") or chunk.get("content") or "")
    text = re.sub(r"\s+", " ", f"{section}. {content}").strip().lower()
    specimen = find_groups(text, SPECIMEN)
    analyte = find_groups(text, ANALYTE)
    methods = find_groups(text, METHOD)
    context = find_groups(text, LAB_CONTEXT)
    return {
        "section": section or "(untitled section)", "specimen": specimen,
        "analyte": analyte, "method": methods, "context": context,
        "excerpt": re.sub(r"\s+", " ", content).strip()[:260],
    }

def classify_document(title, chunks):
    sections = [section_evidence(c) for c in chunks]
    direct_title = bool(DIRECT_TITLE.search(title))
    supporting_title = bool(SUPPORTING_TITLE.search(title))
    strong = [s for s in sections if s["specimen"] and (s["analyte"] or s["method"]) and s["context"]]
    corroborated = [s for s in sections if s["specimen"] and (s["analyte"] or s["method"])]
    all_specimen = sorted({x for s in sections for x in s["specimen"]})
    all_analyte = sorted({x for s in sections for x in s["analyte"]})
    all_methods = sorted({x for s in sections for x in s["method"]})
    all_context = sorted({x for s in sections for x in s["context"]})

    if supporting_title and not direct_title:
        category, confidence = "B_SUPPORTING", "HIGH"
        reason = "Title identifies an imaging, procedure, functional assessment, or general educational resource"
    elif direct_title and strong:
        category, confidence = "A_DIRECT_LAB", ("HIGH" if len(strong) >= 2 else "MEDIUM")
        reason = f"Specific laboratory-test title with {len(strong)} section(s) containing specimen, analyte/method, and lab-context evidence"
    elif direct_title and corroborated:
        category, confidence = "A_DIRECT_LAB", "MEDIUM"
        reason = "Specific laboratory-test title with same-section specimen and analyte/method corroboration"
    elif direct_title:
        category, confidence = "C_MANUAL", "LOW"
        reason = "Laboratory-like title found, but extracted sections lack strict same-section corroboration"
    elif supporting_title:
        category, confidence = "B_SUPPORTING", "MEDIUM"
        reason = "Title suggests a supporting non-laboratory resource"
    else:
        category, confidence = "C_MANUAL", "LOW"
        reason = "No sufficiently specific laboratory-test title and same-section evidence"

    evidence = strong[:4] or corroborated[:4] or [s for s in sections if s["excerpt"]][:3]
    return {
        "document_category": category, "document_confidence": confidence,
        "document_rationale": reason, "title_direct_signal": direct_title,
        "title_supporting_signal": supporting_title, "strong_section_count": len(strong),
        "corroborated_section_count": len(corroborated),
        "total_document_section_count": len(sections),
        "specimen_evidence": "; ".join(all_specimen),
        "analyte_evidence": "; ".join(all_analyte),
        "method_evidence": "; ".join(all_methods),
        "lab_context_evidence": "; ".join(all_context),
        "document_section_evidence": " || ".join(
            f'{s["section"]}: {s["excerpt"]}' for s in evidence
        ),
    }

def reference_only_candidate(chunk):
    section = str(chunk.get("section_title") or "")
    content = str(chunk.get("cleaned_content") or chunk.get("content") or "")
    if not REFERENCE_SECTION.match(section.strip()):
        return False
    lines = [line.strip() for line in content.splitlines() if line.strip()]
    return bool(lines) and all(REFERENCE_LINE.match(line) for line in lines)

def main():
    parser = argparse.ArgumentParser()
    parser.add_argument(
        "--output",
        default="data/knowledge_crawler/output_medlineplus_bulk/current_queue_classification.csv",
    )
    args = parser.parse_args()

    database_url = os.getenv("KNOWLEDGE_DATABASE_URL", "").strip()
    if not database_url:
        print("ERROR: KNOWLEDGE_DATABASE_URL is missing from .env")
        return 2

    queue_sql = """
        SELECT c.chunk_id::text AS chunk_id, c.document_id::text AS document_id,
               c.chunk_index, c.section_title, c.content, c.cleaned_content,
               c.content_hash, c.review_status AS chunk_review_status,
               c.content_use_allowed AS chunk_content_use_allowed,
               d.external_id, d.title, d.canonical_url,
               d.review_status AS document_review_status,
               d.content_use_allowed AS document_content_use_allowed,
               d.content_use_policy, s.source_key, s.source_name,
               s.content_use_allowed AS source_content_use_allowed,
               s.is_active AS source_is_active, s.permitted_use
        FROM knowledge_chunks c
        JOIN knowledge_documents d ON d.document_id = c.document_id
        JOIN knowledge_sources s ON s.source_id = d.source_id
        WHERE c.review_status = 'PENDING_REVIEW'
          AND d.review_status = 'APPROVED'
          AND d.content_use_allowed = TRUE
          AND c.content_use_allowed = TRUE
          AND s.content_use_allowed = TRUE
          AND s.is_active = TRUE
          AND d.content_use_policy = ANY(%s)
          AND s.permitted_use = ANY(%s)
          AND s.source_key = 'medlineplus_medical_tests'
        ORDER BY d.title, c.chunk_index
    """
    all_chunks_sql = """
        SELECT document_id::text AS document_id, chunk_index,
               section_title, content, cleaned_content
        FROM knowledge_chunks
        WHERE document_id = ANY(%s)
        ORDER BY document_id, chunk_index
    """

    try:
        with psycopg.connect(database_url, row_factory=dict_row) as conn:
            with conn.cursor() as cur:
                cur.execute(queue_sql, (list(ALLOWED_POLICIES), list(ALLOWED_POLICIES)))
                queue = cur.fetchall()
            doc_ids = sorted({r["document_id"] for r in queue})
            grouped = {}
            if doc_ids:
                with conn.cursor() as cur:
                    cur.execute(all_chunks_sql, (doc_ids,))
                    for chunk in cur.fetchall():
                        grouped.setdefault(chunk["document_id"], []).append(chunk)
    except Exception as exc:
        print(f"Database read failed: {type(exc).__name__}: {exc}")
        return 1

    if not queue:
        print("No eligible pending chunks found in the current chunk-review queue.")
        return 0

    classifications = {
        doc_id: classify_document(next(r["title"] for r in queue if r["document_id"] == doc_id),
                                  grouped.get(doc_id, []))
        for doc_id in doc_ids
    }

    output = Path(args.output)
    if not output.is_absolute():
        output = ROOT / output
    output.parent.mkdir(parents=True, exist_ok=True)

    fields = [
        "title", "external_id", "document_id", "canonical_url", "chunk_id",
        "chunk_index", "section_title", "chunk_review_status",
        "chunk_content_use_allowed", "document_review_status",
        "document_content_use_allowed", "content_use_policy", "source_key",
        "source_name", "source_content_use_allowed", "source_is_active",
        "permitted_use", "document_category", "document_confidence",
        "document_rationale", "title_direct_signal", "title_supporting_signal",
        "strong_section_count", "corroborated_section_count",
        "total_document_section_count", "specimen_evidence", "analyte_evidence",
        "method_evidence", "lab_context_evidence", "document_section_evidence",
        "chunk_recommendation", "recommendation_reason", "human_review_required",
        "safe_for_automatic_approval", "content_excerpt",
    ]
    rec_counts, category_counts = Counter(), Counter()

    with output.open("w", newline="", encoding="utf-8-sig") as f:
        writer = csv.DictWriter(f, fieldnames=fields)
        writer.writeheader()
        for row in queue:
            doc_result = classifications[row["document_id"]]
            category_counts[doc_result["document_category"]] += 1
            if reference_only_candidate(row):
                recommendation = "REJECT_CANDIDATE_REFERENCE_ONLY"
                reason = ("Reference-only section candidate; human must verify that it contains "
                          "no useful explanatory content before rejecting.")
            else:
                recommendation = "MANUAL_REVIEW"
                reason = ("Review the actual chunk before deciding. Document classification "
                          "is a triage aid, not an approval.")
            rec_counts[recommendation] += 1
            excerpt = re.sub(r"\s+", " ", str(row.get("cleaned_content") or row.get("content") or "")).strip()[:500]
            # Keep only declared CSV columns. The SQL row also contains
            # full content/hash fields that are intentionally not CSV columns.
            csv_row = {key: value for key, value in row.items() if key in fields}
            writer.writerow({
                **csv_row, **doc_result,
                "chunk_recommendation": recommendation,
                "recommendation_reason": reason,
                "human_review_required": True,
                "safe_for_automatic_approval": False,
                "content_excerpt": excerpt,
            })

    print("\nCURRENT MEDLINEPLUS QUEUE CLASSIFICATION COMPLETED")
    print(f"Eligible pending chunks : {len(queue)}")
    print(f"Parent documents        : {len(doc_ids)}")
    print("Document categories (counted per chunk):")
    for cat in ("A_DIRECT_LAB", "B_SUPPORTING", "C_MANUAL"):
        print(f"  {cat}: {category_counts[cat]}")
    print("Chunk recommendations:")
    for name, count in rec_counts.items():
        print(f"  {name}: {count}")
    print(f"CSV output              : {output}")
    print("\nREAD ONLY: PostgreSQL, review statuses/events, embeddings and ChromaDB NOT modified.")
    print("Automatic approvals: NONE. Every recommendation requires human review.")
    return 0

if __name__ == "__main__":
    raise SystemExit(main())

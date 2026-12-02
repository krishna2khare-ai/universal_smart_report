#!/usr/bin/env python3
"""Read-only, balanced-policy audit for the Universal Smart Report Generator.

This script ONLY executes SELECT queries. It never changes PostgreSQL, review
statuses, embeddings, ChromaDB, or source files. Recommendations are audit
candidates, not approvals.
"""
from __future__ import annotations

import argparse
import csv
import json
import os
import re
import sys
from collections import Counter, defaultdict
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

import psycopg
from dotenv import load_dotenv
from psycopg.rows import dict_row

ROOT = Path(__file__).resolve().parents[1]
load_dotenv(ROOT / ".env")

ALLOWED_POLICIES = {"SHORT_EXCERPT", "FULL_TEXT_ALLOWED", "INTERNAL_LICENSED"}

# These are deliberately conservative indicators, not medical fact-checkers.
QUESTIONNAIRE_SIGNALS = re.compile(
    r"\b(questionnaire|screening questionnaire|self[- ]assessment|"
    r"alcohol use screening|adhd screening|autism spectrum disorder.*screening|"
    r"cage questionnaire|audit[- ]c)\b", re.I
)
NON_LAB_PROCEDURE_SIGNALS = re.compile(
    r"\b(at[- ]home medical tests?|amniocentesis|barium swallow|"
    r"bone density scan|anoscopy|endoscopy|colonoscopy|"
    r"imaging scan|ultrasound scan|mri scan|ct scan)\b", re.I
)
LAB_EVIDENCE_SIGNALS = re.compile(
    r"\b(blood test|urine test|serum|plasma|blood sample|urine sample|"
    r"laboratory test|lab test|assay|culture test|antibody test|"
    r"antigen test|metabolic panel|electrolyte panel|tumor marker|"
    r"hemoglobin|platelet|white blood cell|red blood cell|"
    r"specimen|biopsy sample|molecular test|genetic test)\b", re.I
)
GENERIC_TEST_TITLE = re.compile(
    r"\b(test|tests|testing|screening)\b", re.I
)


HIGH_RISK_PATTERNS = {
    "REFERENCE_RANGE_OR_CUTOFF": re.compile(
        r"\b(reference range|normal range|cut[- ]?off|threshold|decision limit|" 
        r"upper limit|lower limit|<\s*\d|>\s*\d|\d+(?:\.\d+)?\s*(?:mg/dl|mmol/l|g/dl|iu/l|u/l|ng/ml))\b", re.I
    ),
    "DIAGNOSTIC_OR_INTERPRETIVE_CLAIM": re.compile(
        r"\b(diagnos(?:e|is|tic)|confirms? (?:the )?(?:diagnosis|disease)|" 
        r"rules? out|indicat(?:es|ive of)|suggests? (?:that|the)|" 
        r"consistent with|differential diagnosis)\b", re.I
    ),
    "MEDICATION_OR_DOSAGE": re.compile(
        r"\b(medication|medicine|drug|dose|dosage|prescri(?:be|ption)|" 
        r"stop taking|start taking|mg per day|mcg per day)\b", re.I
    ),
    "TREATMENT_OR_MANAGEMENT": re.compile(
        r"\b(treat(?:ment|ed|ing)?|therapy|management|treatment plan|" 
        r"surgery|administer|therapeutic)\b", re.I
    ),
}

LOW_RISK_SECTIONS = re.compile(
    r"\b(what is|what happens|how is|how do|prepar|risks? to the test|"
    r"other names|also called|specimen|sample collection)\b", re.I
)


def as_bool(value: Any) -> bool:
    return value is True


def text_value(value: Any) -> str:
    return "" if value is None else str(value)


def classify_document(
    title: str,
    description: str,
    document_type: str,
    external_id: str = "",
    content_evidence: str = "",
) -> tuple[str, list[str]]:
    """Classify relevance using identity plus bounded content evidence.

    This is not a clinical-safety approval. Chunk-level risk checks remain
    separate and continue to control which content can be embedded.
    """
    identity = f"{title}\n{description}\n{document_type}\n{external_id}"
    combined = f"{identity}\n{content_evidence}"

    if QUESTIONNAIRE_SIGNALS.search(combined):
        return "SCREENING_QUESTIONNAIRE_OR_ASSESSMENT", ["NOT_A_LAB_TEST_CANDIDATE"]
    if NON_LAB_PROCEDURE_SIGNALS.search(identity):
        return "NON_LAB_PROCEDURE_OR_IMAGING", ["NOT_A_LAB_TEST_CANDIDATE"]

    explicit_lab_concepts = re.compile(
        r"\b(ammonia levels?|amylase|arterial blood gas|ABG|"
        r"blood differential|white blood cell differential|blood glucose|"
        r"glucose test|laboratory test|lab test|serum|plasma|specimen|"
        r"blood sample|urine sample|blood test|urine test)\b",
        re.IGNORECASE,
    )

    if LAB_EVIDENCE_SIGNALS.search(combined) or explicit_lab_concepts.search(combined):
        return "MEDICAL_TEST_CANDIDATE", []

    if GENERIC_TEST_TITLE.search(title):
        return "UNCLEAR_RELEVANCE", ["MANUAL_RELEVANCE_REVIEW"]
    return "UNCLEAR_RELEVANCE", ["MANUAL_RELEVANCE_REVIEW"]


def classify_chunk(section_title: str, content: str) -> tuple[str, str, list[str]]:
    flags = [name for name, pattern in HIGH_RISK_PATTERNS.items() if pattern.search(content)]
    if flags:
        return "HIGH_CLINICAL_REVIEW", "HUMAN_REVIEW_REQUIRED", flags
    if LOW_RISK_SECTIONS.search(section_title):
        return "LOW_RISK_EDUCATIONAL", "AUTO_APPROVAL_CANDIDATE", []
    # Content without explicit risk terms is not automatically considered safe.
    return "GENERAL_EDUCATIONAL_OR_UNCLASSIFIED", "HUMAN_SPOT_CHECK", ["NO_LOW_RISK_SECTION_MATCH"]


def fetch_records(conn) -> list[dict[str, Any]]:
    query = """
        SELECT
            d.document_id,
            d.source_id,
            d.external_id,
            d.title,
            d.canonical_url,
            d.document_type,
            d.language_code,
            d.review_status AS document_review_status,
            d.content_use_policy AS document_content_use_policy,
            d.content_use_allowed AS document_content_use_allowed,
            d.attribution_text,
            d.metadata AS document_metadata,
            s.source_key,
            s.source_name,
            s.content_use_allowed AS source_content_use_allowed,
            s.requires_attribution,
            s.attribution_text AS source_attribution,
            s.permitted_use AS source_permitted_use,
            s.is_active AS source_is_active,
            c.chunk_id,
            c.chunk_index,
            c.section_title,
            c.content,
            c.cleaned_content,
            c.review_status AS chunk_review_status,
            c.content_use_allowed AS chunk_content_use_allowed,
            c.is_embeddable,
            c.embedding_model,
            c.embedding_dimension,
            c.metadata AS chunk_metadata
        FROM public.knowledge_documents d
        JOIN public.knowledge_sources s ON s.source_id = d.source_id
        LEFT JOIN public.knowledge_chunks c ON c.document_id = d.document_id
        ORDER BY d.title, c.chunk_index
    """
    with conn.cursor() as cur:
        cur.execute(query)
        return list(cur.fetchall())


def main() -> int:
    parser = argparse.ArgumentParser(description="Read-only balanced-policy knowledge audit.")
    parser.add_argument("--dry-run", action="store_true", help="Explicitly confirm read-only audit mode (recommended).")
    parser.add_argument("--output-dir", default="data/knowledge_validation/audit", help="Report output directory, relative to project root unless absolute.")
    args = parser.parse_args()

    db_url = os.getenv("KNOWLEDGE_DATABASE_URL")
    if not db_url:
        print("ERROR: KNOWLEDGE_DATABASE_URL is missing. Check your project .env file.")
        return 2
    if not args.dry_run:
        print("Safety check: run with --dry-run. This version is read-only and does not support approval writes.")
        return 2

    output_dir = Path(args.output_dir)
    if not output_dir.is_absolute():
        output_dir = ROOT / output_dir
    output_dir.mkdir(parents=True, exist_ok=True)

    try:
        with psycopg.connect(db_url, row_factory=dict_row, connect_timeout=10, options="-c default_transaction_read_only=on") as conn:
            records = fetch_records(conn)
    except Exception as exc:
        print(f"DATABASE ERROR: {type(exc).__name__}: {exc}")
        print("No database changes were made. Verify .env, PostgreSQL availability, and table/column names.")
        return 1

    # Group LEFT JOIN rows into one document plus its chunks.
    docs: dict[str, dict[str, Any]] = {}
    # Count titles once per document, not once per LEFT JOIN chunk row.
    # The previous version counted each chunk as another copy of its title,
    # which falsely marked nearly every multi-chunk document as a duplicate.
    unique_doc_titles = {
        str(r["document_id"]): text_value(r["title"]).strip().casefold()
        for r in records
    }
    title_counts = Counter(unique_doc_titles.values())
    active_title_counts = Counter(
        text_value(r["title"]).strip().casefold()
        for did, r in {
            str(row["document_id"]): row for row in records
        }.items()
        if text_value(r["document_review_status"]).upper() != "SUPERSEDED"
    )
    chunk_rows: list[dict[str, Any]] = []
    for r in records:
        did = str(r["document_id"])
        if did not in docs:
            meta = r.get("document_metadata") or {}
            description = text_value(meta.get("description", "")) if isinstance(meta, dict) else ""
            # Add a bounded sample of the first available chunk as relevance
            # evidence. This does not override separate chunk-level risk checks.
            content_evidence = text_value(r.get("cleaned_content") or r.get("content"))[:5000]
            relevance, relevance_flags = classify_document(
                text_value(r["title"]),
                description,
                text_value(r["document_type"]),
                text_value(r.get("external_id")),
                content_evidence,
            )
            source_policy = text_value(r["source_permitted_use"]).upper()
            doc_policy = text_value(r["document_content_use_policy"]).upper()
            permission_flags = []
            if not as_bool(r["source_is_active"]): permission_flags.append("SOURCE_INACTIVE")
            if not as_bool(r["source_content_use_allowed"]): permission_flags.append("SOURCE_USE_NOT_ALLOWED")
            if not as_bool(r["document_content_use_allowed"]): permission_flags.append("DOCUMENT_USE_NOT_ALLOWED")
            if source_policy not in ALLOWED_POLICIES: permission_flags.append("SOURCE_POLICY_NOT_ALLOWLISTED")
            if doc_policy not in ALLOWED_POLICIES: permission_flags.append("DOCUMENT_POLICY_NOT_ALLOWLISTED")
            source_attribution = text_value(r.get("source_attribution")).strip()
            document_attribution = text_value(r["attribution_text"]).strip()
            if as_bool(r["requires_attribution"]) and not (document_attribution or source_attribution):
                permission_flags.append("ATTRIBUTION_MISSING")
            normalized_title = text_value(r["title"]).strip().casefold()
            if active_title_counts[normalized_title] > 1:
                relevance_flags.append("ACTIVE_DUPLICATE_TITLE_REQUIRES_CHECK")
            if text_value(r["document_review_status"]).upper() == "PENDING_REVIEW" and not any(
                row["document_id"] == r["document_id"] and row["chunk_id"] is not None
                for row in records
            ):
                relevance_flags.append("NO_CHUNKS_AVAILABLE")
            # Separate parent-policy eligibility from approval workflow status.
            # An already APPROVED document can still be a valid parent for chunks;
            # PENDING_REVIEW documents may be approval candidates, but are not
            # eligible chunk parents until their status becomes APPROVED.
            parent_policy_gate_passed = (
                not permission_flags
                and not relevance_flags
                and relevance == "MEDICAL_TEST_CANDIDATE"
            )
            document_status = text_value(r["document_review_status"]).upper()
            document_approval_candidate = (
                parent_policy_gate_passed and document_status == "PENDING_REVIEW"
            )
            docs[did] = {
                "document_id": did,
                "title": text_value(r["title"]),
                "external_id": text_value(r["external_id"]),
                "canonical_url": text_value(r["canonical_url"]),
                "source_key": text_value(r["source_key"]),
                "source_name": text_value(r["source_name"]),
                "document_review_status": text_value(r["document_review_status"]),
                "relevance_class": relevance,
                "permission_flags": permission_flags,
                "relevance_flags": relevance_flags,
                # Keep document_gate_passed as the policy gate result so that
                # approved parents remain valid for chunk-level evaluation.
                "document_gate_passed": parent_policy_gate_passed,
                "parent_policy_gate_passed": parent_policy_gate_passed,
                "document_decision": (
                    "AUTO_APPROVAL_CANDIDATE" if document_approval_candidate
                    else "HUMAN_REVIEW_OR_EXCLUDE"
                    if document_status == "PENDING_REVIEW"
                    else "NO_ACTION_EXISTING_STATUS"
                ),
                "chunk_count": 0,
            }
        if r["chunk_id"] is not None:
            docs[did]["chunk_count"] += 1
            content = text_value(r["cleaned_content"] or r["content"])
            risk_class, chunk_decision, risk_flags = classify_chunk(text_value(r["section_title"]), content)
            # A chunk can only proceed when its parent policy is valid, the
            # parent document is APPROVED, and the chunk itself is permitted.
            parent_status = docs[did]["document_review_status"].upper()
            parent_policy_ok = docs[did]["parent_policy_gate_passed"]
            chunk_permission_ok = as_bool(r["chunk_content_use_allowed"])
            if not parent_policy_ok:
                chunk_decision = "HUMAN_REVIEW_OR_EXCLUDE"
                risk_flags.append("PARENT_DOCUMENT_GATE_FAILED")
            elif parent_status == "PENDING_REVIEW":
                chunk_decision = "BLOCKED_UNTIL_DOCUMENT_APPROVED"
            elif parent_status != "APPROVED":
                chunk_decision = "HUMAN_REVIEW_OR_EXCLUDE"
                risk_flags.append("PARENT_DOCUMENT_STATUS_NOT_APPROVED")
            elif not chunk_permission_ok:
                chunk_decision = "HUMAN_REVIEW_OR_EXCLUDE"
                risk_flags.append("CHUNK_USE_NOT_ALLOWED")
            chunk_rows.append({
                "document_id": did,
                "document_title": docs[did]["title"],
                "chunk_id": str(r["chunk_id"]),
                "chunk_index": r["chunk_index"],
                "section_title": text_value(r["section_title"]),
                "document_review_status": text_value(r["document_review_status"]),
                "chunk_review_status": text_value(r["chunk_review_status"]),
                "risk_class": risk_class,
                "recommendation": chunk_decision,
                "risk_flags": ";".join(risk_flags),
                "content_preview": re.sub(r"\s+", " ", content)[:350],
            })

    doc_rows = list(docs.values())
    # Only pending records are actionable in this audit; approved/rejected/superseded remain untouched.
    doc_counts = Counter(d["document_review_status"].upper() for d in doc_rows)
    chunk_counts = Counter(c["chunk_review_status"].upper() for c in chunk_rows)
    doc_recommendations = Counter(d["document_decision"] for d in doc_rows if d["document_review_status"].upper() == "PENDING_REVIEW")
    chunk_recommendations = Counter(c["recommendation"] for c in chunk_rows if c["chunk_review_status"].upper() == "PENDING_REVIEW")

    timestamp = datetime.now(timezone.utc).isoformat()
    summary = {
        "generated_at_utc": timestamp,
        "policy": "BALANCED",
        "mode": "READ_ONLY_DRY_RUN",
        "database_mutations": False,
        "chroma_mutations": False,
        "documents_total": len(doc_rows),
        "chunks_total": len(chunk_rows),
        "document_status_counts": dict(doc_counts),
        "chunk_status_counts": dict(chunk_counts),
        "pending_document_recommendations": dict(doc_recommendations),
        "pending_chunk_recommendations": dict(chunk_recommendations),
        "important_note": "Recommendations are not approvals. No review status, audit event, embedding, or vector-store record was changed. Duplicate-title detection counts unique documents rather than joined chunk rows; superseded versions are excluded from active duplicate checks.",
    }

    (output_dir / "validation_summary.json").write_text(json.dumps(summary, indent=2, ensure_ascii=False), encoding="utf-8")
    (output_dir / "document_audit.json").write_text(json.dumps(doc_rows, indent=2, ensure_ascii=False), encoding="utf-8")
    (output_dir / "chunk_audit.json").write_text(json.dumps(chunk_rows, indent=2, ensure_ascii=False), encoding="utf-8")

    if doc_rows:
        with (output_dir / "document_audit.csv").open("w", newline="", encoding="utf-8-sig") as f:
            writer = csv.DictWriter(f, fieldnames=list(doc_rows[0].keys()))
            writer.writeheader(); writer.writerows(doc_rows)
    if chunk_rows:
        with (output_dir / "chunk_audit.csv").open("w", newline="", encoding="utf-8-sig") as f:
            writer = csv.DictWriter(f, fieldnames=list(chunk_rows[0].keys()))
            writer.writeheader(); writer.writerows(chunk_rows)

    print("\nBALANCED KNOWLEDGE VALIDATION — READ-ONLY DRY RUN")
    print("=" * 58)
    print(f"Documents audited : {len(doc_rows)}")
    print(f"Chunks audited    : {len(chunk_rows)}")
    print(f"Document statuses: {dict(doc_counts)}")
    print(f"Chunk statuses   : {dict(chunk_counts)}")
    print("\nPending document recommendations:")
    for key, value in sorted(doc_recommendations.items()): print(f"  {key}: {value}")
    print("\nPending chunk recommendations:")
    for key, value in sorted(chunk_recommendations.items()): print(f"  {key}: {value}")
    print("\nReports saved to:")
    print(f"  {output_dir}")
    print("\nSAFETY: PostgreSQL was opened read-only. No statuses, review events, embeddings, or ChromaDB data were changed.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

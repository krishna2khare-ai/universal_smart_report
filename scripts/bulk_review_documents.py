from __future__ import annotations

import argparse
import csv
import json
import os
import re
import sys
from pathlib import Path
from urllib.parse import urlparse

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from dotenv import load_dotenv
import psycopg
from psycopg.rows import dict_row
from psycopg.types.json import Jsonb

load_dotenv(ROOT / ".env")
DATABASE_URL = os.getenv("KNOWLEDGE_DATABASE_URL", "").strip()

ALLOWED_POLICIES = {"SHORT_EXCERPT", "FULL_TEXT_ALLOWED", "INTERNAL_LICENSED"}
MEDLINEPLUS_SOURCE = "medlineplus_medical_tests"


def connect():
    if not DATABASE_URL:
        raise RuntimeError("KNOWLEDGE_DATABASE_URL is missing from .env")
    return psycopg.connect(DATABASE_URL, row_factory=dict_row)


def valid_medlineplus_url(value: str | None) -> bool:
    if not value:
        return False
    parsed = urlparse(value)
    return parsed.scheme == "https" and parsed.netloc.lower() in {
        "medlineplus.gov", "www.medlineplus.gov"
    } and parsed.path.startswith("/lab-tests/")


def fetch_batch(limit: int, offset: int):
    sql = """
        SELECT
            d.document_id, d.title, d.external_id, d.canonical_url,
            d.document_type, d.review_status, d.content_use_policy,
            d.content_use_allowed, d.attribution_text, d.checksum_sha256,
            d.metadata,
            s.source_id, s.source_key, s.source_name, s.publisher,
            s.content_use_allowed AS source_allowed,
            s.is_active, s.permitted_use,
            s.attribution_text AS source_attribution,
            (
                SELECT COUNT(*)
                FROM knowledge_chunks c
                WHERE c.document_id = d.document_id
            ) AS total_chunks,
            (
                SELECT COUNT(*)
                FROM knowledge_chunks c
                WHERE c.document_id = d.document_id
                  AND LENGTH(BTRIM(COALESCE(c.content, ''))) >= 200
            ) AS substantive_chunks,
            (
                SELECT COUNT(*)
                FROM knowledge_documents other
                WHERE other.source_id = d.source_id
                  AND LOWER(TRIM(other.title)) = LOWER(TRIM(d.title))
                  AND other.document_id <> d.document_id
                  AND other.review_status = 'APPROVED'
            ) AS approved_duplicates,
            (
                SELECT COUNT(*)
                FROM knowledge_document_review_deferrals df
                WHERE df.document_id = d.document_id
                  AND df.is_active = TRUE
            ) AS active_deferrals
        FROM knowledge_documents d
        JOIN knowledge_sources s ON s.source_id = d.source_id
        WHERE d.review_status = 'PENDING_REVIEW'
          AND s.source_key = %s
          AND NOT EXISTS (
              SELECT 1
              FROM knowledge_document_review_deferrals df
              WHERE df.document_id = d.document_id
                AND df.is_active = TRUE
          )
        ORDER BY d.title, d.document_id
        LIMIT %s OFFSET %s
    """
    with connect() as conn:
        with conn.cursor() as cur:
            cur.execute(sql, (MEDLINEPLUS_SOURCE, limit, offset))
            docs = cur.fetchall()

            for doc in docs:
                cur.execute(
                    """
                    SELECT chunk_index, section_title, content
                    FROM knowledge_chunks
                    WHERE document_id = %s
                    ORDER BY chunk_index
                    LIMIT 2
                    """,
                    (doc["document_id"],),
                )
                doc["sample_chunks"] = cur.fetchall()
    return docs



# Conservative, explainable classification for the Smart Report use case.
# This is a triage aid, not a clinical-content approval.
DIRECT_LAB_PATTERNS = [
    r"\b(blood|serum|plasma|urine|urinary|stool|fecal|sputum|saliva|csf)\b",
    r"\b(test|tests|testing|assay|analysis|analyses|panel|profile|count|level|levels)\b",
    r"\b(culture|sensitivity|antibody|antibodies|antigen|hormone|enzyme|electrolyte)\b",
    r"\b(complete blood count|cbc|metabolic panel|lipid panel|thyroid function)\b",
    r"\b(hemoglobin|glucose|creatinine|bilirubin|albumin|sodium|potassium|calcium)\b",
    r"\b(pcr|rna|dna|microscopy|urinalysis|biopsy|pathology)\b",
]
SUPPORTING_PATTERNS = [
    r"\b(scan|imaging|x-ray|xray|mri|ct scan|pet scan|ultrasound|radiograph)\b",
    r"\b(procedure|endoscopy|colposcopy|anoscopy|bronchoscopy|colonoscopy)\b",
    r"\b(biopsy|sampling|density scan|stress test|function test)\b",
    r"\b(screening|evaluation|examination|assessment)\b",
]
GENERAL_PATTERNS = [
    r"\b(what you need to know|how to prepare|how to cope|anxiety|medical tests)\b",
    r"\b(balance|cognitive|autonomic)\b",
]


def classify_document(doc):
    """Return (category, rationale) using title/description and first two chunks."""
    metadata = doc.get("metadata") or {}
    description = metadata.get("description", "") if isinstance(metadata, dict) else ""
    sample_text = " ".join(
        str(chunk.get("section_title") or "") + " " + str(chunk.get("content") or "")
        for chunk in doc.get("sample_chunks", [])
    )
    title = str(doc.get("title") or "")
    text = f"{title} {description} {sample_text}".lower()
    title_lower = title.lower()

    # Direct laboratory evidence in the title or short description takes priority.
    # This avoids incorrectly classifying blood-based screening tests as generic screening.
    title_or_description = f"{title} {description}".lower()
    direct_lab_evidence = any(
        re.search(pattern, title_or_description, re.I) for pattern in DIRECT_LAB_PATTERNS
    )
    if direct_lab_evidence:
        return "A_DIRECT_LAB", "Title/description indicates a laboratory test, specimen, analyte, or assay"

    # Explicit imaging and procedure resources are supporting knowledge.
    if any(re.search(pattern, title_lower, re.I) for pattern in SUPPORTING_PATTERNS):
        return "B_SUPPORTING", "Imaging or procedure-focused resource"

    # Screening/examination resources without a clear laboratory specimen/test signal
    # remain supporting rather than being automatically promoted.
    if re.search(r"\\b(screening|evaluation|examination|assessment)\\b", title_lower, re.I):
        return "B_SUPPORTING", "Screening or examination resource without clear lab-test evidence"

    if any(re.search(pattern, title_lower, re.I) for pattern in GENERAL_PATTERNS):
        return "B_SUPPORTING", "General preparation or medical-test education resource"

    # Content-only matches are deliberately not sufficient for automatic promotion.
    if any(re.search(pattern, sample_text, re.I) for pattern in DIRECT_LAB_PATTERNS):
        return "C_MANUAL", "Laboratory terminology appears only in sample text; manual classification needed"

    return "C_MANUAL", "Insufficient evidence that this is a directly relevant laboratory test"


def write_classification_csv(rows, output_path):
    output_path = Path(output_path)
    output_path.parent.mkdir(parents=True, exist_ok=True)
    fields = [
        "title", "external_id", "canonical_url", "category", "rationale",
        "screening_status", "screening_reasons", "total_chunks", "substantive_chunks",
    ]
    with output_path.open("w", newline="", encoding="utf-8-sig") as handle:
        writer = csv.DictWriter(handle, fieldnames=fields)
        writer.writeheader()
        for doc in rows:
            category, rationale = classify_document(doc)
            reasons = screen_document(doc)
            writer.writerow({
                "title": doc.get("title"),
                "external_id": doc.get("external_id"),
                "canonical_url": doc.get("canonical_url"),
                "category": category,
                "rationale": rationale,
                "screening_status": "BLOCKED" if reasons else "ELIGIBLE",
                "screening_reasons": "; ".join(reasons),
                "total_chunks": doc.get("total_chunks"),
                "substantive_chunks": doc.get("substantive_chunks"),
            })
    print(f"Classification CSV : {output_path}")

def screen_document(doc):
    reasons = []
    if doc["review_status"] != "PENDING_REVIEW":
        reasons.append("document is no longer pending")
    if not doc["content_use_allowed"]:
        reasons.append("document content permission is false")
    if not doc["source_allowed"]:
        reasons.append("source content permission is false")
    if not doc["is_active"]:
        reasons.append("source is inactive")
    if doc["content_use_policy"] not in ALLOWED_POLICIES:
        reasons.append("document content policy is not allowed")
    if doc["permitted_use"] not in ALLOWED_POLICIES:
        reasons.append("source permitted-use policy is not allowed")
    if not doc["attribution_text"] and not doc["source_attribution"]:
        reasons.append("missing attribution text")
    if not valid_medlineplus_url(doc["canonical_url"]):
        reasons.append("URL is not an HTTPS MedlinePlus lab-test page")
    if not doc["title"] or not doc["external_id"]:
        reasons.append("missing title or external ID")
    if not doc["checksum_sha256"]:
        reasons.append("missing document checksum")
    if doc["total_chunks"] < 1:
        reasons.append("document has no chunks")
    if doc["substantive_chunks"] < 1:
        reasons.append("no chunk with at least 200 characters")
    if doc["approved_duplicates"] > 0:
        reasons.append("an approved document with the same title exists")
    if doc["active_deferrals"] > 0:
        reasons.append("document has an active deferral")
    return reasons


def show_batch(docs, batch_number, dry_run):
    print("\n" + "=" * 88)
    print(f"BATCH {batch_number} | {len(docs)} DOCUMENT(S) | "
          f"{'DRY RUN' if dry_run else 'REVIEW MODE'}")
    print("=" * 88)

    eligible = []
    blocked = []
    category_counts = {"A_DIRECT_LAB": 0, "B_SUPPORTING": 0, "C_MANUAL": 0}

    for i, doc in enumerate(docs, 1):
        reasons = screen_document(doc)
        category, rationale = classify_document(doc)
        category_counts[category] += 1
        metadata = doc["metadata"] or {}
        description = metadata.get("description", "") if isinstance(metadata, dict) else ""

        print(f"\n{i}. {doc['title']}")
        print(f"   External ID : {doc['external_id']}")
        print(f"   URL         : {doc['canonical_url']}")
        print(f"   Policy      : document={doc['content_use_policy']} | "
              f"source={doc['permitted_use']}")
        print(f"   Permissions : document={doc['content_use_allowed']} | "
              f"source={doc['source_allowed']} | active={doc['is_active']}")
        print(f"   Chunks      : {doc['total_chunks']} total; "
              f"{doc['substantive_chunks']} >=200 characters")
        print(f"   Description : {(description or '[No description]')[:350]}")
        print(f"   CATEGORY    : {category} — {rationale}")

        for sample in doc["sample_chunks"]:
            sample_text = " ".join((sample["content"] or "").split())
            print(f"   Sample      : [{sample['chunk_index']}] "
                  f"{sample['section_title'] or '[No section]'}")
            print(f"                 {sample_text[:350]}")

        if reasons:
            blocked.append((doc, reasons))
            print("   SCREEN      : BLOCKED")
            for reason in reasons:
                print(f"                 - {reason}")
        else:
            eligible.append(doc)
            print("   SCREEN      : ELIGIBLE FOR BATCH REVIEW")

    print("\n" + "-" * 88)
    print(f"Eligible for review: {len(eligible)}")
    print(f"Blocked by checks  : {len(blocked)}")
    print(f"Category A direct lab : {category_counts['A_DIRECT_LAB']}")
    print(f"Category B supporting: {category_counts['B_SUPPORTING']}")
    print(f"Category C manual    : {category_counts['C_MANUAL']}")
    print("Only Category A is considered for bulk approval. Categories B/C remain pending.")
    print("Classification is heuristic; inspect the CSV before using --apply.")
    return eligible, blocked


def approve_batch(docs, reviewer, comments, dry_run):
    if dry_run or not docs:
        return 0

    approved = 0
    with connect() as conn:
        with conn.cursor() as cur:
            for doc in docs:
                # Re-read and lock each document to avoid approving a record
                # whose status or permissions changed after the batch was displayed.
                cur.execute(
                    """
                    SELECT d.*, s.source_key, s.source_name, s.publisher,
                           s.content_use_allowed AS source_allowed,
                           s.is_active, s.permitted_use,
                           s.attribution_text AS source_attribution,
                           s.source_id
                    FROM knowledge_documents d
                    JOIN knowledge_sources s ON s.source_id = d.source_id
                    WHERE d.document_id = %s
                    FOR UPDATE OF d
                    """,
                    (doc["document_id"],),
                )
                current = cur.fetchone()
                if not current or current["review_status"] != "PENDING_REVIEW":
                    print(f"SKIPPED (status changed): {doc['title']}")
                    continue

                # Recheck every approval gate inside the transaction.
                if (
                    current["source_key"] != MEDLINEPLUS_SOURCE
                    or not current["content_use_allowed"]
                    or not current["source_allowed"]
                    or not current["is_active"]
                    or current["content_use_policy"] not in ALLOWED_POLICIES
                    or current["permitted_use"] not in ALLOWED_POLICIES
                    or not (current["attribution_text"] or current["source_attribution"])
                    or not valid_medlineplus_url(current["canonical_url"])
                    or not current["checksum_sha256"]
                ):
                    print(f"SKIPPED (approval gate changed/failed): {doc['title']}")
                    continue

                cur.execute(
                    """
                    SELECT COUNT(*) AS n
                    FROM knowledge_documents other
                    WHERE other.source_id = %s
                      AND LOWER(TRIM(other.title)) = LOWER(TRIM(%s))
                      AND other.document_id <> %s
                      AND other.review_status = 'APPROVED'
                    """,
                    (current["source_id"], current["title"], current["document_id"]),
                )
                if cur.fetchone()["n"] > 0:
                    print(f"SKIPPED (approved duplicate exists): {doc['title']}")
                    continue

                cur.execute(
                    """
                    SELECT
                        COUNT(*) AS total_chunks,
                        COUNT(*) FILTER (
                            WHERE LENGTH(BTRIM(COALESCE(content, ''))) >= 200
                        ) AS substantive_chunks
                    FROM knowledge_chunks
                    WHERE document_id = %s
                    """,
                    (current["document_id"],),
                )
                chunk_counts = cur.fetchone()
                if not chunk_counts["total_chunks"] or not chunk_counts["substantive_chunks"]:
                    print(f"SKIPPED (no substantive chunks): {doc['title']}")
                    continue

                snapshot = {
                    "title": current["title"],
                    "external_id": current["external_id"],
                    "canonical_url": current["canonical_url"],
                    "document_type": current["document_type"],
                    "content_use_policy": current["content_use_policy"],
                    "content_use_allowed": current["content_use_allowed"],
                    "source_key": current["source_key"],
                    "source_name": current["source_name"],
                    "publisher": current["publisher"],
                    "source_allowed": current["source_allowed"],
                    "source_active": current["is_active"],
                    "permitted_use": current["permitted_use"],
                    "approval_method": "human-confirmed-batch-after-screening",
                    "batch_comments": comments,
                }

                cur.execute(
                    """
                    INSERT INTO knowledge_document_review_events (
                        document_id, decision, reviewer_id, comments,
                        previous_review_status, resulting_review_status,
                        document_checksum_at_review, document_snapshot
                    )
                    VALUES (%s, 'APPROVED', %s, %s, 'PENDING_REVIEW',
                            'APPROVED', %s, %s)
                    """,
                    (
                        current["document_id"], reviewer, comments,
                        current["checksum_sha256"], Jsonb(snapshot),
                    ),
                )

                cur.execute(
                    """
                    UPDATE knowledge_documents
                    SET review_status = 'APPROVED', updated_at = NOW()
                    WHERE document_id = %s
                      AND review_status = 'PENDING_REVIEW'
                    """,
                    (current["document_id"],),
                )
                if cur.rowcount != 1:
                    raise RuntimeError(
                        f"Unexpected update count for {current['title']}; transaction aborted."
                    )

                cur.execute(
                    """
                    UPDATE knowledge_document_review_deferrals
                    SET is_active = FALSE,
                        resolved_at = NOW(),
                        resolved_by = %s,
                        resolution_note = %s
                    WHERE document_id = %s
                      AND is_active = TRUE
                    """,
                    (reviewer, "Resolved through confirmed batch document review.",
                     current["document_id"]),
                )
                approved += 1

    return approved


def main():
    parser = argparse.ArgumentParser(
        description="Human-confirmed batch review for MedlinePlus lab-test documents."
    )
    parser.add_argument("--reviewer", default="",
                        help="Reviewer identifier (required with --apply).")
    parser.add_argument("--limit", type=int, default=20,
                        help="Documents per batch (1-50; default 20).")
    parser.add_argument("--offset", type=int, default=0,
                        help="Starting offset in the pending queue.")
    parser.add_argument("--dry-run", action="store_true",
                        help="Display screened batches without database changes.")
    parser.add_argument("--apply", action="store_true",
                        help="Enable interactive, human-confirmed Category A approval.")
    parser.add_argument("--csv", default="data/knowledge_crawler/output/bulk_review_classification.csv",
                        help="CSV path for document classification and screening results.")
    args = parser.parse_args()

    if args.limit < 1 or args.limit > 50:
        parser.error("--limit must be between 1 and 50.")
    if args.offset < 0:
        parser.error("--offset cannot be negative.")
    if args.apply and not args.reviewer.strip():
        parser.error("--reviewer is required with --apply.")
    if args.apply and args.dry_run:
        parser.error("Choose either --dry-run or --apply, not both.")
    if not args.apply and not args.dry_run:
        args.dry_run = True

    offset = args.offset
    batch_number = 1
    total_seen = 0
    total_approved = 0
    all_screened_docs = []

    while True:
        docs = fetch_batch(args.limit, offset)
        if not docs:
            if batch_number == 1:
                print("No pending MedlinePlus documents found.")
            break

        eligible, blocked = show_batch(docs, batch_number, args.dry_run)
        all_screened_docs.extend(docs)
        total_seen += len(docs)

        batch_approved = 0
        if args.apply and eligible:
            print("\nOnly the ELIGIBLE documents above will be approved.")
            print("Their child chunks will remain PENDING_REVIEW.")
            confirmation = input(
                f"Approve these {len(eligible)} documents as reviewer "
                f"'{args.reviewer.strip()}'? Type APPROVE BATCH to continue: "
            ).strip()
            if confirmation == "APPROVE BATCH":
                comments = input(
                    "Batch review comment (required; describe what you checked): "
                ).strip()
                if not comments:
                    print("No comment supplied. Batch left unchanged.")
                else:
                    category_a = [
                        doc for doc in eligible
                        if classify_document(doc)[0] == "A_DIRECT_LAB"
                    ]
                    if not category_a:
                        print("No Category A direct-laboratory documents in this batch.")
                    else:
                        print(f"Category A documents selected: {len(category_a)}")
                        batch_approved = approve_batch(
                            category_a, args.reviewer.strip(), comments, dry_run=False
                        )
                    total_approved += batch_approved
                    print(f"Approved in this batch: {batch_approved}")
            else:
                print("Batch not approved.")

        elif args.apply:
            print("No documents passed the screening checks.")

        if len(docs) < args.limit:
            break

        if args.apply:
            if batch_approved == 0:
                print("No documents were approved in this batch; stopping to avoid "
                      "re-presenting the same pending records.")
                break
            more = input("\nContinue to the next batch? [y/N]: ").strip().lower()
            if more != "y":
                break
            # Approved documents leave the pending queue, so restart at offset 0.
            offset = 0
        else:
            # Dry-run does not change the queue, so advance through it.
            offset += len(docs)

        batch_number += 1

    if args.dry_run and all_screened_docs:
        write_classification_csv(all_screened_docs, args.csv)

    print("\n" + "=" * 70)
    print("BATCH REVIEW SUMMARY")
    print("=" * 70)
    print(f"Documents displayed : {total_seen}")
    print(f"Documents approved  : {total_approved}")
    print(f"Mode                : {'APPLY' if args.apply else 'DRY RUN'}")
    print("Chunk statuses      : NOT CHANGED")
    print("Existing approved documents/embeddings: NOT MODIFIED")
    if args.dry_run and all_screened_docs:
        print(f"Classification CSV  : {args.csv}")


if __name__ == "__main__":
    main()

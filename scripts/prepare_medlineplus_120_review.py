r"""
Build a read-only review workbook for the 120 already-classified MedlinePlus
documents. Selects only A_DIRECT_LAB and B_SUPPORTING candidates by exact
document_id, then fetches their actual document/chunk records from PostgreSQL.

No approval, rejection, embedding, or database writes are performed.

Run from project root:
  python .\scripts\prepare_medlineplus_120_review.py

Optional:
  python .\scripts\prepare_medlineplus_120_review.py --checkpoint .\data\knowledge_crawler\output_medlineplus_bulk\checkpoint_backup.json
"""

from __future__ import annotations
import argparse
import json
import os
from pathlib import Path
from collections import Counter

from dotenv import load_dotenv
from openpyxl import Workbook
from openpyxl.styles import Font, PatternFill, Alignment
from openpyxl.utils import get_column_letter
from openpyxl.worksheet.table import Table, TableStyleInfo

ROOT = Path(__file__).resolve().parents[1]
DEFAULT_DIR = Path("data/knowledge_crawler/output_medlineplus_bulk")
DEFAULT_CHECKPOINT = DEFAULT_DIR / "checkpoint_backup.json"
DEFAULT_OUTPUT = DEFAULT_DIR / "medlineplus_120_candidate_review.xlsx"

def connect():
    load_dotenv(ROOT / ".env")
    db_url = os.getenv("KNOWLEDGE_DATABASE_URL", "").strip()
    if not db_url:
        raise RuntimeError("KNOWLEDGE_DATABASE_URL is missing from project-root .env")
    import psycopg
    from psycopg.rows import dict_row
    return psycopg.connect(db_url, row_factory=dict_row)

def write_sheet(wb, title, headers, rows, widths=None, table_name=None):
    ws = wb.create_sheet(title)
    ws.append(headers)
    for row in rows:
        ws.append([row.get(h) for h in headers])
    ws.freeze_panes = "A2"
    ws.auto_filter.ref = ws.dimensions
    ws.sheet_view.showGridLines = False
    for cell in ws[1]:
        cell.font = Font(bold=True, color="17365D")
        cell.fill = PatternFill("solid", fgColor="D9EAF7")
        cell.alignment = Alignment(wrap_text=True, vertical="top")
    for row in ws.iter_rows(min_row=2):
        for cell in row:
            cell.alignment = Alignment(wrap_text=True, vertical="top")
    for i, h in enumerate(headers, 1):
        ws.column_dimensions[get_column_letter(i)].width = (widths or {}).get(h, 24)
    if ws.max_row > 1 and table_name:
        ref = f"A1:{get_column_letter(ws.max_column)}{ws.max_row}"
        tab = Table(displayName=table_name, ref=ref)
        tab.tableStyleInfo = TableStyleInfo(name="TableStyleMedium2", showRowStripes=True)
        ws.add_table(tab)
    return ws

def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--checkpoint", default=str(DEFAULT_CHECKPOINT))
    ap.add_argument("--output", default=str(DEFAULT_OUTPUT))
    args = ap.parse_args()

    checkpoint_path = Path(args.checkpoint)
    if not checkpoint_path.is_absolute():
        checkpoint_path = ROOT / checkpoint_path
    output_path = Path(args.output)
    if not output_path.is_absolute():
        output_path = ROOT / output_path

    if not checkpoint_path.exists():
        raise SystemExit(f"Checkpoint not found: {checkpoint_path}")

    checkpoint = json.loads(checkpoint_path.read_text(encoding="utf-8"))
    results = checkpoint.get("results", {})
    if not isinstance(results, dict):
        raise SystemExit("Checkpoint format invalid: expected results object.")

    selected = []
    for did, item in results.items():
        category = str(item.get("category", "")).upper()
        if category in {"A_DIRECT_LAB", "B_SUPPORTING"}:
            selected.append({
                "document_id": str(did),
                "category": category,
                "confidence": item.get("confidence", "LOW"),
                "rationale": item.get("rationale", ""),
                "recommended_action": item.get("recommended_action", "HUMAN_REVIEW"),
            })
    if not selected:
        raise SystemExit("No A_DIRECT_LAB or B_SUPPORTING results found in checkpoint.")

    ids = [x["document_id"] for x in selected]
    class_by_id = {x["document_id"]: x for x in selected}

    with connect() as conn:
        with conn.cursor() as cur:
            cur.execute("""
                SELECT
                    d.document_id::text AS document_id,
                    d.external_id, d.title, d.canonical_url, d.document_type,
                    d.language_code, d.review_status, d.content_use_policy,
                    d.content_use_allowed AS document_content_use_allowed,
                    d.attribution_text AS document_attribution,
                    d.checksum_sha256, d.metadata,
                    s.source_key, s.source_name, s.publisher,
                    s.content_use_allowed AS source_content_use_allowed,
                    s.is_active AS source_is_active, s.permitted_use,
                    s.attribution_text AS source_attribution,
                    (
                      SELECT COUNT(*) FROM knowledge_documents other
                      WHERE other.source_id=d.source_id
                        AND LOWER(TRIM(other.title))=LOWER(TRIM(d.title))
                        AND other.document_id<>d.document_id
                    ) AS matching_documents,
                    (
                      SELECT COUNT(*) FROM knowledge_documents other
                      WHERE other.source_id=d.source_id
                        AND LOWER(TRIM(other.title))=LOWER(TRIM(d.title))
                        AND other.document_id<>d.document_id
                        AND other.review_status='APPROVED'
                    ) AS approved_duplicates
                FROM knowledge_documents d
                JOIN knowledge_sources s ON s.source_id=d.source_id
                WHERE d.document_id = ANY(%s::uuid[])
                ORDER BY d.title
            """, (ids,))
            docs = cur.fetchall()

            cur.execute("""
                SELECT
                    c.chunk_id::text AS chunk_id,
                    c.document_id::text AS document_id,
                    c.chunk_index, c.section_title, c.content,
                    c.cleaned_content, c.content_hash, c.review_status,
                    c.content_use_allowed AS chunk_content_use_allowed,
                    c.is_embeddable,
                    d.title
                FROM knowledge_chunks c
                JOIN knowledge_documents d ON d.document_id=c.document_id
                WHERE c.document_id = ANY(%s::uuid[])
                ORDER BY d.title, c.chunk_index
            """, (ids,))
            chunks = cur.fetchall()

    docs_by_id = {d["document_id"]: d for d in docs}
    missing = [did for did in ids if did not in docs_by_id]
    if missing:
        print(f"WARNING: {len(missing)} checkpoint document IDs were not found in DB.")

    doc_rows = []
    for did in ids:
        d = docs_by_id.get(did)
        if not d:
            continue
        c = class_by_id[did]
        row = dict(d)
        row.update({
            "ai_category": c["category"],
            "ai_confidence": c["confidence"],
            "ai_rationale": c["rationale"],
            "ai_recommended_action": c["recommended_action"],
            "human_document_decision": "",
            "human_review_comments": "",
        })
        # Store JSON metadata as readable text in the workbook.
        if isinstance(row.get("metadata"), (dict, list)):
            row["metadata"] = json.dumps(row["metadata"], ensure_ascii=False)
        doc_rows.append(row)

    chunk_rows = []
    for c in chunks:
        row = dict(c)
        parent = class_by_id.get(c["document_id"], {})
        row["ai_parent_category"] = parent.get("category", "")
        row["human_chunk_decision"] = ""
        row["human_chunk_comments"] = ""
        chunk_rows.append(row)

    wb = Workbook()
    intro = wb.active
    intro.title = "Read Me"
    readme = [
        ["MedlinePlus 120-document candidate review", ""],
        ["Purpose", "Read-only review workbook for already-classified A_DIRECT_LAB and B_SUPPORTING documents."],
        ["Selection", "Exact document_id matches from the Groq checkpoint; no title-based matching."],
        ["Candidates in checkpoint", len(selected)],
        ["Documents found in PostgreSQL", len(docs)],
        ["Documents missing from PostgreSQL", len(missing)],
        ["Chunks retrieved", len(chunk_rows)],
        ["Important", "AI categories are triage suggestions, not clinical validation or approval."],
        ["Document review", "Use scripts/review_knowledge.py documents to approve/reject/needs-changes with audit events."],
        ["Chunk review", "Document approval does NOT approve child chunks. Review chunks separately."],
        ["Vector ingestion", "Only approved, permitted, embeddable chunks should be embedded and retrieved."],
        ["Database writes", "None. This script only SELECTs data and writes an Excel file locally."],
    ]
    for r in readme:
        intro.append(r)
    intro.column_dimensions["A"].width = 28
    intro.column_dimensions["B"].width = 115
    for cell in intro[1]:
        cell.font = Font(bold=True, size=14, color="17365D")
    for row in intro.iter_rows():
        for cell in row:
            cell.alignment = Alignment(wrap_text=True, vertical="top")

    doc_headers = [
        "document_id", "external_id", "title", "canonical_url", "document_type",
        "language_code", "review_status", "ai_category", "ai_confidence",
        "ai_rationale", "ai_recommended_action", "document_content_use_allowed",
        "content_use_policy", "source_key", "source_name", "publisher",
        "source_content_use_allowed", "source_is_active", "permitted_use",
        "document_attribution", "source_attribution", "matching_documents",
        "approved_duplicates", "checksum_sha256", "metadata",
        "human_document_decision", "human_review_comments"
    ]
    write_sheet(wb, "Document Candidates", doc_headers, doc_rows, {
        "document_id": 38, "title": 42, "canonical_url": 58, "ai_rationale": 65,
        "metadata": 55, "document_attribution": 42, "source_attribution": 42,
        "human_review_comments": 42
    }, "DocumentCandidates")

    chunk_headers = [
        "chunk_id", "document_id", "title", "chunk_index", "section_title",
        "content", "cleaned_content", "content_hash", "review_status",
        "chunk_content_use_allowed", "is_embeddable", "ai_parent_category",
        "human_chunk_decision", "human_chunk_comments"
    ]
    write_sheet(wb, "All Candidate Chunks", chunk_headers, chunk_rows, {
        "chunk_id": 38, "document_id": 38, "title": 42, "section_title": 32,
        "content": 90, "cleaned_content": 90, "content_hash": 38,
        "human_chunk_comments": 42
    }, "CandidateChunks")

    summary = wb.create_sheet("Summary")
    summary.append(["Metric", "Count"])
    summary.append(["Checkpoint classifications", len(results)])
    summary.append(["A_DIRECT_LAB candidates", sum(1 for x in selected if x["category"] == "A_DIRECT_LAB")])
    summary.append(["B_SUPPORTING candidates", sum(1 for x in selected if x["category"] == "B_SUPPORTING")])
    summary.append(["Candidate documents found in DB", len(docs)])
    summary.append(["Candidate documents missing in DB", len(missing)])
    summary.append(["Chunks retrieved", len(chunk_rows)])
    summary.append(["Documents currently APPROVED", sum(1 for d in docs if d["review_status"] == "APPROVED")])
    summary.append(["Documents currently PENDING_REVIEW", sum(1 for d in docs if d["review_status"] == "PENDING_REVIEW")])
    summary.append(["Chunks currently APPROVED", sum(1 for c in chunks if c["review_status"] == "APPROVED")])
    summary.append(["Chunks currently PENDING_REVIEW", sum(1 for c in chunks if c["review_status"] == "PENDING_REVIEW")])
    summary.append(["Safety", "No approvals or embeddings were performed."])
    summary.column_dimensions["A"].width = 55
    summary.column_dimensions["B"].width = 90

    output_path.parent.mkdir(parents=True, exist_ok=True)
    wb.save(output_path)
    print("\nREVIEW WORKBOOK CREATED")
    print(f"Checkpoint classifications: {len(results)}")
    print(f"A_DIRECT_LAB + B_SUPPORTING candidates: {len(selected)}")
    print(f"Documents retrieved: {len(docs)}")
    print(f"Chunks retrieved: {len(chunk_rows)}")
    print(f"Missing document IDs: {len(missing)}")
    print(f"Output: {output_path}")
    print("PostgreSQL changes: NONE")

if __name__ == "__main__":
    main()

from __future__ import annotations

import argparse
import csv
import hashlib
import json
import os
import re
import sys
from collections import Counter
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from dotenv import load_dotenv

ROOT = Path(__file__).resolve().parents[1]
load_dotenv(ROOT / ".env")
DATABASE_URL = os.getenv("KNOWLEDGE_DATABASE_URL", "").strip()
ALLOWED_POLICIES = {"SHORT_EXCERPT", "FULL_TEXT_ALLOWED", "INTERNAL_LICENSED"}
TARGET_SOURCE = "medlineplus_medical_tests"
REVIEWER = "automated_knowledge_validation_v1"

# Content-level safety net. This intentionally errs on the side of keeping
# potentially clinical/interpretive content pending for a human.
HIGH_RISK_CONTENT = re.compile(
    r"\b(diagnos(?:e|is|ed|ing)|interpret(?:ation|ing)?|reference range|"
    r"cut[- ]?off|normal range|abnormal result|positive result|negative result|"
    r"treatment|therapy|medication|medicine|drug dose|dosage|prescri(?:be|ption)|"
    r"emergency|urgent care|should take|must take|stop taking|clinical significance)\b",
    re.IGNORECASE,
)


def parse_args():
    p = argparse.ArgumentParser(
        description="Safely approve validator-qualified knowledge documents and low-risk chunks."
    )
    p.add_argument("--document-audit", default="data/knowledge_validation/audit/document_audit.csv")
    p.add_argument("--chunk-audit", default="data/knowledge_validation/audit/chunk_audit.csv")
    p.add_argument("--report-dir", default="data/knowledge_validation/approval")
    p.add_argument("--reviewer", default=REVIEWER)
    p.add_argument("--apply", action="store_true", help="Commit approvals. Without this flag the run is read-only.")
    p.add_argument("--documents-only", action="store_true", help="Approve qualifying documents but do not approve chunks.")
    p.add_argument(
        "--exclude-document-title",
        action="append",
        default=[],
        help="Exact document title to keep pending. Can be supplied more than once.",
    )
    return p.parse_args()


def read_csv(path: Path) -> list[dict[str, str]]:
    if not path.is_file():
        raise FileNotFoundError(f"Audit CSV not found: {path}")
    with path.open("r", encoding="utf-8-sig", newline="") as f:
        return list(csv.DictReader(f))


def blank(value: Any) -> bool:
    return value is None or str(value).strip() == "" or str(value).strip().lower() in {"nan", "none", "null"}


def connect():
    if not DATABASE_URL:
        raise RuntimeError("KNOWLEDGE_DATABASE_URL is missing from project .env")
    import psycopg
    from psycopg.rows import dict_row
    return psycopg.connect(DATABASE_URL, row_factory=dict_row)


def fetch_current(conn, document_ids: list[str]) -> dict[str, dict[str, Any]]:
    if not document_ids:
        return {}
    with conn.cursor() as cur:
        cur.execute(
            """
            SELECT d.document_id, d.title, d.external_id, d.canonical_url,
                   d.document_type, d.review_status, d.content_use_policy,
                   d.content_use_allowed, d.attribution_text, d.checksum_sha256,
                   d.metadata, s.source_key, s.source_name, s.publisher,
                   s.content_use_allowed AS source_allowed, s.is_active,
                   s.permitted_use, s.attribution_text AS source_attribution,
                   s.requires_attribution
            FROM knowledge_documents d
            JOIN knowledge_sources s ON s.source_id = d.source_id
            WHERE d.document_id = ANY(%s)
            """,
            (document_ids,),
        )
        return {str(r["document_id"]): r for r in cur.fetchall()}


def doc_gate(row: dict[str, Any] | None, audit: dict[str, str], approved_titles: set[tuple[str, str]]) -> tuple[bool, str]:
    if row is None:
        return False, "DOCUMENT_NOT_FOUND"
    if row["review_status"] != "PENDING_REVIEW":
        return False, f"STATUS_CHANGED:{row['review_status']}"
    if row["source_key"] != TARGET_SOURCE:
        return False, "SOURCE_NOT_IN_AUTOMATION_ALLOWLIST"
    if not row["source_allowed"] or not row["is_active"] or not row["content_use_allowed"]:
        return False, "SOURCE_OR_DOCUMENT_PERMISSION_BLOCKED"
    if row["content_use_policy"] not in ALLOWED_POLICIES or row["permitted_use"] not in ALLOWED_POLICIES:
        return False, "CONTENT_POLICY_NOT_ALLOWED"
    if row["requires_attribution"] and not (row["attribution_text"] or row["source_attribution"]):
        return False, "REQUIRED_ATTRIBUTION_MISSING"
    if blank(row["checksum_sha256"]):
        return False, "DOCUMENT_CHECKSUM_MISSING"
    # Confirm the exact identity represented by the audit file.
    for key in ("title", "external_id", "canonical_url", "source_key"):
        expected = audit.get(key, "")
        actual = row.get(key)
        if ("" if actual is None else str(actual).strip()) != ("" if blank(expected) else str(expected).strip()):
            return False, f"AUDIT_IDENTITY_MISMATCH:{key}"
    title_key = (str(row["source_key"]).lower(), str(row["title"]).strip().casefold())
    if title_key in approved_titles:
        return False, "APPROVED_DUPLICATE_TITLE_EXISTS"
    return True, "ALL_DOCUMENT_GATES_PASSED"


def fetch_approved_titles(conn) -> set[tuple[str, str]]:
    with conn.cursor() as cur:
        cur.execute(
            """SELECT s.source_key, d.title
               FROM knowledge_documents d JOIN knowledge_sources s ON s.source_id=d.source_id
               WHERE d.review_status='APPROVED'"""
        )
        return {(r["source_key"].lower(), r["title"].strip().casefold()) for r in cur.fetchall()}


def fetch_chunks(conn, chunk_ids: list[str]) -> dict[str, dict[str, Any]]:
    if not chunk_ids:
        return {}
    with conn.cursor() as cur:
        cur.execute(
            """
            SELECT c.chunk_id, c.document_id, c.chunk_index, c.section_title,
                   c.content, c.content_hash, c.review_status, c.content_use_allowed,
                   c.is_embeddable, d.title AS document_title,
                   d.review_status AS document_status,
                   d.content_use_allowed AS document_allowed,
                   d.content_use_policy, s.source_key,
                   s.content_use_allowed AS source_allowed, s.is_active,
                   s.permitted_use
            FROM knowledge_chunks c
            JOIN knowledge_documents d ON d.document_id=c.document_id
            JOIN knowledge_sources s ON s.source_id=d.source_id
            WHERE c.chunk_id = ANY(%s)
            """,
            (chunk_ids,),
        )
        return {str(r["chunk_id"]): r for r in cur.fetchall()}


def chunk_gate(row: dict[str, Any] | None, audit: dict[str, str], approved_doc_ids: set[str]) -> tuple[bool, str]:
    if row is None:
        return False, "CHUNK_NOT_FOUND"
    if row["review_status"] != "PENDING_REVIEW":
        return False, f"CHUNK_STATUS_CHANGED:{row['review_status']}"
    if str(row["document_id"]) not in approved_doc_ids and row["document_status"] != "APPROVED":
        return False, "PARENT_DOCUMENT_NOT_APPROVED"
    if row["source_key"] != TARGET_SOURCE:
        return False, "SOURCE_NOT_IN_ALLOWLIST"
    if not (row["source_allowed"] and row["is_active"] and row["document_allowed"] and row["content_use_allowed"]):
        return False, "CONTENT_PERMISSION_BLOCKED"
    if row["content_use_policy"] not in ALLOWED_POLICIES or row["permitted_use"] not in ALLOWED_POLICIES:
        return False, "CONTENT_POLICY_NOT_ALLOWED"
    if audit.get("risk_class") != "LOW_RISK_EDUCATIONAL":
        return False, "AUDIT_RISK_CLASS_NOT_LOW"
    if not blank(audit.get("risk_flags")):
        return False, "AUDIT_RISK_FLAGS_PRESENT"
    if audit.get("recommendation") != "BLOCKED_UNTIL_DOCUMENT_APPROVED":
        return False, "AUDIT_RECOMMENDATION_NOT_EXPECTED"
    if str(row["document_id"]) != str(audit.get("document_id")):
        return False, "CHUNK_PARENT_MISMATCH"
    if int(row["chunk_index"]) != int(audit.get("chunk_index", -1)):
        return False, "CHUNK_INDEX_MISMATCH"
    if (row["section_title"] or "") != (audit.get("section_title") or ""):
        return False, "CHUNK_SECTION_MISMATCH"
    content = (row["content"] or "").strip()
    if not content:
        return False, "EMPTY_CHUNK_CONTENT"
    calculated_hash = hashlib.sha256(content.encode("utf-8")).hexdigest()
    if calculated_hash != str(row["content_hash"]).strip():
        return False, "CONTENT_HASH_MISMATCH"
    if HIGH_RISK_CONTENT.search(content):
        return False, "LIVE_CONTENT_HIGH_RISK_TERM_DETECTED"
    # Do not re-approve a chunk that already has a vector.
    if row["is_embeddable"]:
        return False, "ALREADY_MARKED_EMBEDDABLE_CHECK_MANUALLY"
    return True, "LOW_RISK_CHUNK_GATES_PASSED"


def write_report(report_dir: Path, rows: list[dict[str, Any]], summary: dict[str, Any]):
    report_dir.mkdir(parents=True, exist_ok=True)
    stamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
    csv_path = report_dir / f"approval_decisions_{stamp}.csv"
    json_path = report_dir / f"approval_summary_{stamp}.json"
    fields = ["record_type", "record_id", "title", "decision", "reason"]
    with csv_path.open("w", encoding="utf-8-sig", newline="") as f:
        writer = csv.DictWriter(f, fieldnames=fields)
        writer.writeheader()
        for r in rows:
            writer.writerow({k: r.get(k, "") for k in fields})
    json_path.write_text(json.dumps(summary, indent=2, default=str), encoding="utf-8")
    return csv_path, json_path


def main() -> int:
    args = parse_args()
    project_root = ROOT
    doc_csv = (project_root / args.document_audit).resolve()
    chunk_csv = (project_root / args.chunk_audit).resolve()
    report_dir = (project_root / args.report_dir).resolve()
    docs = read_csv(doc_csv)
    chunks = read_csv(chunk_csv)

    candidates = [r for r in docs if r.get("document_decision") == "AUTO_APPROVAL_CANDIDATE" and r.get("document_gate_passed", "").strip().lower() == "true"]
    candidate_ids = [r["document_id"] for r in candidates]
    if len(candidate_ids) != len(set(candidate_ids)):
        raise RuntimeError("Duplicate document IDs in audit CSV; refusing to proceed.")
    candidate_set = set(candidate_ids)

    conn = connect()
    decisions: list[dict[str, Any]] = []
    try:
        current_docs = fetch_current(conn, candidate_ids)
        approved_titles = fetch_approved_titles(conn)
        eligible_doc_ids: set[str] = set()
        doc_rows_by_id = {r["document_id"]: r for r in candidates}
        candidate_title_counts = Counter(
            (str(current_docs[doc_id]["source_key"]).lower(), str(current_docs[doc_id]["title"]).strip().casefold())
            for doc_id in candidate_ids if doc_id in current_docs
        )
        excluded_titles = {
            title.strip().casefold()
            for title in args.exclude_document_title
            if title and title.strip()
        }

        candidate_titles = {
            str(row.get("title", "")).strip().casefold()
            for row in candidates
        }
        unknown_exclusions = excluded_titles - candidate_titles
        if unknown_exclusions:
            raise ValueError(
                "Excluded document title(s) not present in the current audit candidates: "
                + ", ".join(sorted(unknown_exclusions))
            )

        for doc_id in candidate_ids:
            audit_row = doc_rows_by_id[doc_id]
            title = str(audit_row.get("title", "")).strip()
            current = current_docs.get(doc_id)

            if title.casefold() in excluded_titles:
                ok, reason = False, "EXCLUDED_BY_OPERATOR_SCOPE"
            else:
                ok, reason = doc_gate(current, audit_row, approved_titles)
            if ok and current and candidate_title_counts[(str(current["source_key"]).lower(), str(current["title"]).strip().casefold())] > 1:
                ok, reason = False, "DUPLICATE_TITLE_WITHIN_APPROVAL_BATCH"
            decisions.append({"record_type": "DOCUMENT", "record_id": doc_id,
                              "title": doc_rows_by_id[doc_id].get("title", ""),
                              "decision": "APPROVE" if ok else "KEEP_PENDING", "reason": reason})
            if ok:
                eligible_doc_ids.add(doc_id)

        eligible_chunks: list[tuple[str, dict[str, str]]] = []
        if not args.documents_only:
            chunk_candidates = [r for r in chunks
                                if r.get("document_id") in candidate_set
                                and r.get("risk_class") == "LOW_RISK_EDUCATIONAL"
                                and blank(r.get("risk_flags"))
                                and r.get("recommendation") == "BLOCKED_UNTIL_DOCUMENT_APPROVED"]
            chunk_ids = [r["chunk_id"] for r in chunk_candidates]
            current_chunks = fetch_chunks(conn, chunk_ids)
            for audit in chunk_candidates:
                cid = audit["chunk_id"]
                ok, reason = chunk_gate(current_chunks.get(cid), audit, eligible_doc_ids)
                decisions.append({"record_type": "CHUNK", "record_id": cid,
                                  "title": f"{audit.get('document_title','')} / {audit.get('section_title','')}",
                                  "decision": "APPROVE" if ok else "KEEP_PENDING", "reason": reason})
                if ok:
                    eligible_chunks.append((cid, audit))

        summary = {
            "generated_at_utc": datetime.now(timezone.utc).isoformat(),
            "mode": "APPLY" if args.apply else "READ_ONLY_DRY_RUN",
            "policy": "BALANCED_CONSERVATIVE",
            "database_mutations": bool(args.apply),
            "chroma_mutations": False,
            "candidate_documents_in_audit": len(candidates),
            "documents_eligible": len(eligible_doc_ids),
            "documents_kept_pending": len(candidates) - len(eligible_doc_ids),
            "low_risk_chunk_candidates_checked": sum(1 for r in decisions if r["record_type"] == "CHUNK"),
            "chunks_eligible": len(eligible_chunks),
            "chunks_kept_pending": sum(1 for r in decisions if r["record_type"] == "CHUNK") - len(eligible_chunks),
            "note": "Chunk approval is limited to audit-flag-free LOW_RISK_EDUCATIONAL rows and is rechecked against live PostgreSQL content. No embeddings or Chroma records are created here.",
        }

        if args.apply:
            # End the read-only preflight transaction before opening the atomic write transaction.
            conn.commit()
            # One atomic transaction: any failure rolls back every status and event write.
            with conn.transaction():
                from psycopg.types.json import Jsonb

                # Recheck approved-title collisions inside the write transaction.
                locked_approved_titles = fetch_approved_titles(conn)

                with conn.cursor() as cur:
                    # Re-fetch and lock the documents before changing anything.
                    for doc_id in sorted(eligible_doc_ids):
                        cur.execute(
                            """SELECT d.*, s.source_key, s.source_name, s.publisher,
                                      s.content_use_allowed AS source_allowed, s.is_active,
                                      s.permitted_use, s.attribution_text AS source_attribution,
                                      s.requires_attribution
                               FROM knowledge_documents d JOIN knowledge_sources s ON s.source_id=d.source_id
                               WHERE d.document_id=%s FOR UPDATE OF d""", (doc_id,))
                        current = cur.fetchone()
                        if not current:
                            raise RuntimeError(f"Document disappeared during apply: {doc_id}")

                        # Repeat the complete document gate under the lock. This catches
                        # permission, policy, attribution, identity, checksum and status
                        # changes that may have occurred after the dry-run preflight.
                        audit_row = doc_rows_by_id[doc_id]
                        ok, reason = doc_gate(current, audit_row, locked_approved_titles)
                        if not ok:
                            raise RuntimeError(
                                f"Document gate changed during apply ({doc_id}): {reason}"
                            )
                        snap = {k: current.get(k) for k in (
                            "title", "external_id", "canonical_url", "document_type",
                            "content_use_policy", "content_use_allowed", "source_key",
                            "source_name", "publisher", "source_allowed", "is_active",
                            "permitted_use", "checksum_sha256")}
                        cur.execute(
                            """INSERT INTO knowledge_document_review_events
                               (document_id, decision, reviewer_id, comments,
                                previous_review_status, resulting_review_status,
                                document_checksum_at_review, document_snapshot)
                               VALUES (%s,'APPROVED',%s,%s,'PENDING_REVIEW','APPROVED',%s,%s)""",
                            (doc_id, args.reviewer, "Automated approval: BALANCED policy; all live source, permission, attribution, identity, checksum and duplicate gates passed.", current["checksum_sha256"], Jsonb(snap)))
                        cur.execute("UPDATE knowledge_documents SET review_status='APPROVED', updated_at=NOW() WHERE document_id=%s AND review_status='PENDING_REVIEW'", (doc_id,))
                        if cur.rowcount != 1:
                            raise RuntimeError(f"Document update race: {doc_id}")

                    for chunk_id, audit in eligible_chunks:
                        cur.execute(
                            """SELECT c.*, d.review_status AS document_status,
                                      d.content_use_allowed AS document_allowed,
                                      d.content_use_policy, s.content_use_allowed AS source_allowed,
                                      s.is_active, s.permitted_use, s.source_key
                               FROM knowledge_chunks c
                               JOIN knowledge_documents d ON d.document_id=c.document_id
                               JOIN knowledge_sources s ON s.source_id=d.source_id
                               WHERE c.chunk_id=%s FOR UPDATE OF c,d""", (chunk_id,))
                        current = cur.fetchone()
                        if not current or current["review_status"] != "PENDING_REVIEW":
                            raise RuntimeError(f"Chunk changed during apply: {chunk_id}")
                        ok, reason = chunk_gate(current, audit, eligible_doc_ids)
                        if not ok:
                            raise RuntimeError(f"Chunk gate changed during apply ({chunk_id}): {reason}")
                        cur.execute(
                            """INSERT INTO knowledge_chunk_review_events
                               (chunk_id, decision, reviewer_id, comments,
                                previous_review_status, resulting_review_status,
                                previous_is_embeddable, resulting_is_embeddable,
                                content_hash_at_review)
                               VALUES (%s,'APPROVED',%s,%s,'PENDING_REVIEW','APPROVED',FALSE,TRUE,%s)""",
                            (chunk_id, args.reviewer, "Automated approval: LOW_RISK_EDUCATIONAL; no audit risk flags; live content hash, permissions and conservative clinical-risk scan passed.", current["content_hash"]))
                        cur.execute("UPDATE knowledge_chunks SET review_status='APPROVED', is_embeddable=TRUE, updated_at=NOW() WHERE chunk_id=%s AND review_status='PENDING_REVIEW'", (chunk_id,))
                        if cur.rowcount != 1:
                            raise RuntimeError(f"Chunk update race: {chunk_id}")
            summary["committed"] = True
        else:
            summary["committed"] = False

        report_rows = decisions
        csv_path, json_path = write_report(report_dir, report_rows, summary)
        print("AUTOMATED KNOWLEDGE APPROVAL — " + summary["mode"])
        print("=" * 62)
        for key in ("candidate_documents_in_audit", "documents_eligible", "documents_kept_pending",
                    "low_risk_chunk_candidates_checked", "chunks_eligible", "chunks_kept_pending"):
            print(f"{key.replace('_',' ').title():38}: {summary[key]}")
        print("PostgreSQL changes                     : " + ("COMMITTED" if args.apply else "NONE (dry run)"))
        print("ChromaDB changes                       : NONE")
        print(f"Decision CSV                           : {csv_path}")
        print(f"Summary JSON                           : {json_path}")
        if not args.apply:
            print("\nTo commit this exact policy after inspecting the report, rerun with --apply.")
        return 0
    finally:
        conn.close()


if __name__ == "__main__":
    try:
        raise SystemExit(main())
    except Exception as exc:
        print(f"ERROR: {type(exc).__name__}: {exc}", file=sys.stderr)
        print("No partial database changes are committed; apply mode is transactional.", file=sys.stderr)
        raise SystemExit(1)

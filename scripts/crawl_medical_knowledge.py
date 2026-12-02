from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from app.services.smart_report.web_crawler.crawler import crawl_medlineplus, crawl_approved_icmr_seeds


def read_json(path: Path):
    return json.loads(path.read_text(encoding="utf-8"))


def main():
    parser = argparse.ArgumentParser(description="Crawl approved MedlinePlus and ICMR knowledge pages.")
    parser.add_argument("--max-medlineplus-pages", type=int, default=20)
    parser.add_argument("--delay", type=float, default=1.5)
    parser.add_argument("--icmr-seeds", help="Optional JSON array of explicitly reviewed ICMR URLs.")
    parser.add_argument("--output-dir", default="data/knowledge_crawler/output")
    args = parser.parse_args()
    if args.max_medlineplus_pages < 1 or args.max_medlineplus_pages > 500:
        parser.error("--max-medlineplus-pages must be between 1 and 500")

    sources, documents, errors = [], [], []
    source, docs, errs = crawl_medlineplus(args.max_medlineplus_pages, args.delay)
    sources.append(source)
    documents.extend(docs)
    errors.extend(errs)

    if args.icmr_seeds:
        seed_rows = read_json(Path(args.icmr_seeds))
        if not isinstance(seed_rows, list):
            raise ValueError("ICMR seeds file must contain a JSON array.")
        source, docs, errs = crawl_approved_icmr_seeds(seed_rows, args.delay)
        sources.append(source)
        documents.extend(docs)
        errors.extend(errs)

    out = Path(args.output_dir)
    out.mkdir(parents=True, exist_ok=True)
    (out / "sources.json").write_text(json.dumps(sources, indent=2, ensure_ascii=False), encoding="utf-8")
    with (out / "documents.jsonl").open("w", encoding="utf-8") as handle:
        for doc in documents:
            handle.write(json.dumps(doc, ensure_ascii=False) + "\n")
    (out / "crawl_errors.json").write_text(json.dumps(errors, indent=2, ensure_ascii=False), encoding="utf-8")
    report = {
        "sources": len(sources),
        "documents": len(documents),
        "documents_with_content": sum(bool(d.get("content")) for d in documents),
        "metadata_only_documents": sum(not bool(d.get("content")) for d in documents),
        "errors": len(errors),
        "output_directory": str(out),
    }
    (out / "crawl_report.json").write_text(json.dumps(report, indent=2), encoding="utf-8")
    print("MEDICAL KNOWLEDGE CRAWL COMPLETED")
    for key, value in report.items():
        print(f"{key:28}: {value}")
    print("\nNext: run scripts/ingest_knowledge_documents.py with the generated sources.json and documents.jsonl")
    if errors:
        print(f"\nSee {out / 'crawl_errors.json'} for blocked/failed URLs. No access restrictions were bypassed.")


if __name__ == "__main__":
    main()

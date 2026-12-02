
from __future__ import annotations

import argparse
import json
import sys
import time
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]

if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from app.services.smart_report.web_crawler.crawler import (
    SafeFetcher,
    extract_medical_test_links,
    extract_medlineplus_page,
    stable_external_id,
)

INDEX_URL = "https://medlineplus.gov/lab-tests/"

SOURCE = {
    "source_key": "medlineplus_medical_tests",
    "source_name": "MedlinePlus Medical Test Information",
    "publisher": "U.S. National Library of Medicine, National Institutes of Health",
    "source_type": "REFERENCE",
    "base_url": INDEX_URL,
    "license_name": "MedlinePlus public-domain Medical Test Information content policy",
    "license_url": "https://medlineplus.gov/about/using/usingcontent/",
    "attribution_text": "Source: MedlinePlus, National Library of Medicine.",
    "permitted_use": "FULL_TEXT_ALLOWED",
    "content_use_allowed": True,
    "requires_attribution": True,
}


def read_jsonl(path: Path) -> list[dict]:
    rows = []

    if not path.exists():
        return rows

    with path.open("r", encoding="utf-8") as handle:
        for line in handle:
            if not line.strip():
                continue

            try:
                rows.append(json.loads(line))
            except json.JSONDecodeError:
                print(f"Warning: ignoring malformed JSONL line in {path}")

    return rows


def append_jsonl(path: Path, record: dict) -> None:
    with path.open("a", encoding="utf-8") as handle:
        handle.write(
            json.dumps(record, ensure_ascii=False) + "\n"
        )
        handle.flush()


def write_json(path: Path, data) -> None:
    temp_path = path.with_suffix(path.suffix + ".tmp")

    temp_path.write_text(
        json.dumps(data, indent=2, ensure_ascii=False),
        encoding="utf-8",
    )

    temp_path.replace(path)


def normalise_url(url: str) -> str:
    from urllib.parse import urlparse

    parsed = urlparse(url)

    return (
        f"{parsed.scheme.lower()}://"
        f"{parsed.netloc.lower()}"
        f"{parsed.path.rstrip('/')}"
    )


def crawl(args):
    output_dir = Path(args.output_dir)
    output_dir.mkdir(parents=True, exist_ok=True)

    documents_path = output_dir / "documents.jsonl"
    processed_path = output_dir / "processed_urls.jsonl"
    errors_path = output_dir / "crawl_errors.jsonl"

    print("=" * 70)
    print("MEDLINEPLUS BULK CRAWLER")
    print("=" * 70)

    # Load existing documents and checkpoint.
    existing_documents = read_jsonl(documents_path)
    processed_records = read_jsonl(processed_path)

    completed_urls = {
        normalise_url(doc.get("canonical_url", ""))
        for doc in existing_documents
        if doc.get("canonical_url")
    }

    completed_urls.update(
        normalise_url(row.get("url", ""))
        for row in processed_records
        if row.get("url")
    )

    print("Existing documents:", len(existing_documents))
    print("Previously completed URLs:", len(completed_urls))

    fetcher = SafeFetcher(
        allowed_hosts={"medlineplus.gov", "www.medlineplus.gov"},
        delay_seconds=args.delay,
        timeout=args.timeout,
    )

    # Discover every matching page on the official index.
    print("\nFetching MedlinePlus index...")

    index_result = fetcher.fetch(INDEX_URL)

    discovered_urls = extract_medical_test_links(
        index_result.body,
        index_result.url,
    )

    # Remove duplicate URLs.
    discovered_urls = sorted({
        normalise_url(url): url
        for url in discovered_urls
    }.values())

    total_discovered = len(discovered_urls)

    print("Total discovered pages:", total_discovered)

    if args.max_pages is not None:
        discovered_urls = discovered_urls[:args.max_pages]
        print("Page limit applied:", args.max_pages)

    pending_urls = [
        url for url in discovered_urls
        if normalise_url(url) not in completed_urls
    ]

    print("Already completed:", len(completed_urls))
    print("Remaining pages:", len(pending_urls))

    newly_crawled = 0
    failed_this_run = 0

    for index, url in enumerate(pending_urls, start=1):
        print(
            f"\n[{index}/{len(pending_urls)}] "
            f"Crawling: {url}"
        )

        success = False
        last_error = None

        for attempt in range(1, args.retries + 1):
            try:
                result = fetcher.fetch(url)

                if "text/html" not in result.content_type.lower():
                    raise ValueError(
                        f"Unexpected content type: {result.content_type}"
                    )

                title, content, description = extract_medlineplus_page(
                    result.body,
                    result.url,
                )

                if len(content) < 250:
                    raise ValueError(
                        f"Extracted content too short: {len(content)} characters"
                    )

                canonical_url = result.url
                canonical_key = normalise_url(canonical_url)

                # Avoid duplicates caused by redirects.
                if canonical_key in completed_urls:
                    print("Duplicate canonical URL; skipping.")
                    success = True
                    break

                retrieved_at = datetime.now(timezone.utc).isoformat()

                document = {
                    "source_key": "medlineplus_medical_tests",
                    "external_id": stable_external_id(canonical_url),
                    "title": title,
                    "canonical_url": canonical_url,
                    "document_type": "TEST_REFERENCE",
                    "language_code": "en",
                    "version_label": (
                        "Crawled "
                        + datetime.now(timezone.utc).date().isoformat()
                    ),
                    "content_use_policy": "FULL_TEXT_ALLOWED",
                    "content_use_allowed": True,
                    "attribution_text": SOURCE["attribution_text"],
                    "metadata": {
                        "source_section": "Medical Test Information",
                        "description": description,
                        "retrieved_at": retrieved_at,
                        "content_origin": (
                            "Direct MedlinePlus Medical Test Information page"
                        ),
                        "extractor_version": "0.3-bulk",
                        "review_status": "PENDING_REVIEW",
                        "clinical_use_note": (
                            "Educational information only; retain the "
                            "patient's reporting-laboratory reference "
                            "intervals and require qualified review."
                        ),
                    },
                    "content": content,
                }

                # Save the document immediately.
                append_jsonl(documents_path, document)

                # Save checkpoint after the document is persisted.
                append_jsonl(
                    processed_path,
                    {
                        "url": canonical_url,
                        "external_id": document["external_id"],
                        "completed_at": retrieved_at,
                    },
                )

                completed_urls.add(canonical_key)
                newly_crawled += 1
                success = True

                print("SUCCESS:", title)
                print("Content characters:", len(content))

                break

            except Exception as exc:
                last_error = str(exc)

                print(
                    f"Attempt {attempt}/{args.retries} failed: "
                    f"{last_error}"
                )

                if attempt < args.retries:
                    wait_seconds = min(2 ** attempt, 30)
                    time.sleep(wait_seconds)

        if not success:
            failed_this_run += 1

            error_record = {
                "url": url,
                "error": last_error or "Unknown error",
                "recorded_at": datetime.now(timezone.utc).isoformat(),
            }

            append_jsonl(errors_path, error_record)

            print("FAILED:", url)

    # Final reports.
    documents = read_jsonl(documents_path)
    errors = read_jsonl(errors_path)

    write_json(
        output_dir / "sources.json",
        [SOURCE],
    )

    write_json(
        output_dir / "crawl_errors.json",
        errors,
    )

    report = {
        "source": SOURCE["source_key"],
        "index_url": INDEX_URL,
        "total_discovered": total_discovered,
        "documents_saved_total": len(documents),
        "documents_crawled_this_run": newly_crawled,
        "completed_urls": len(completed_urls),
        "remaining_urls": max(
            0,
            len(discovered_urls) - len(completed_urls),
        ),
        "failed_this_run": failed_this_run,
        "total_recorded_errors": len(errors),
        "documents_with_content": sum(
            bool(doc.get("content")) for doc in documents
        ),
        "output_directory": str(output_dir),
        "last_run_at": datetime.now(timezone.utc).isoformat(),
    }

    write_json(output_dir / "crawl_report.json", report)

    print("\n" + "=" * 70)
    print("BULK CRAWL COMPLETED")
    print("=" * 70)

    for key, value in report.items():
        print(f"{key:30}: {value}")

    print("\nOutput files:")
    print(documents_path)
    print(processed_path)
    print(output_dir / "crawl_report.json")
    print(output_dir / "crawl_errors.json")

    print(
        "\nTo resume, run this same command again. "
        "Completed URLs will be skipped."
    )


def main():
    parser = argparse.ArgumentParser(
        description="Resumable bulk MedlinePlus medical-test crawler."
    )

    parser.add_argument(
        "--delay",
        type=float,
        default=1.5,
        help="Minimum delay between requests.",
    )

    parser.add_argument(
        "--timeout",
        type=int,
        default=25,
    )

    parser.add_argument(
        "--retries",
        type=int,
        default=3,
    )

    parser.add_argument(
        "--max-pages",
        type=int,
        default=None,
        help="Optional page limit. Default: all discovered pages.",
    )

    parser.add_argument(
        "--output-dir",
        default="data/knowledge_crawler/output_medlineplus_bulk",
    )

    args = parser.parse_args()

    if args.delay < 1:
        parser.error("--delay must be at least 1 second.")

    if args.timeout < 1:
        parser.error("--timeout must be positive.")

    if args.retries < 1:
        parser.error("--retries must be at least 1.")

    if args.max_pages is not None and args.max_pages < 1:
        parser.error("--max-pages must be positive.")

    crawl(args)


if __name__ == "__main__":
    main()

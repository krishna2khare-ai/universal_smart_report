# Web crawler Phase 1 — MedlinePlus + reviewed ICMR seeds

## What this phase does

- Discovers Medical Test Information page links from the official MedlinePlus Medical Tests index.
- Fetches only allow-listed domains and checks `robots.txt` before every page request.
- Uses conservative request pacing (minimum 1 second; default 1.5 seconds).
- Extracts headings, paragraphs and list items into sectioned Markdown-like text.
- Writes source registrations and JSONL documents that match the existing `scripts/ingest_knowledge_documents.py` contract.
- Keeps every document `PENDING_REVIEW`; it does not create embeddings.
- Supports explicitly supplied ICMR URLs. ICMR text is included only if the operator marks both `content_use_allowed=true` and `third_party_content_checked=true` for that specific document. Otherwise only metadata/link is recorded.
- Does not crawl Labcorp or Mayo. Add them only after written permission and a reviewed source-specific policy.

## Rights and scope

MedlinePlus identifies Medical Test Information pages as public-domain content and requests attribution. This crawler is limited to `medlineplus.gov/lab-tests/` pages; it does not ingest A.D.A.M. encyclopedia articles, drug monographs, images or other copyrighted MedlinePlus material.

ICMR's copyright policy permits accurate reproduction with prominent acknowledgement but excludes third-party copyrighted material. Therefore each ICMR document needs an operator review before enabling content extraction. The example ICMR seed is intentionally metadata-only.

Robots rules, domain allowlists, and rate limits are mandatory. A blocked URL is logged; the crawler does not try alternate paths, proxies, browser automation, or other bypasses.

## Install

From the project root:

```powershell
pip install -r requirements-crawler.txt
```

## First test: 5 MedlinePlus pages

```powershell
python scripts/crawl_medical_knowledge.py --max-medlineplus-pages 5
```

Outputs:

```text
data/knowledge_crawler/output/
  sources.json
  documents.jsonl
  crawl_report.json
  crawl_errors.json
```

Inspect `documents.jsonl` and `crawl_report.json`. Confirm that the extracted content is sensible and that each document URL is an official MedlinePlus Medical Test Information page.

## Expand to 50 pages

```powershell
python scripts/crawl_medical_knowledge.py --max-medlineplus-pages 50
```

## Optional ICMR seed input

Create your own JSON array using exact official ICMR document URLs. Set `content_use_allowed` and `third_party_content_checked` to true only after verifying the document itself, its third-party material, and the reproduction terms. Example:

```json
[
  {
    "url": "https://www.icmr.gov.in/EXACT-OFFICIAL-DOCUMENT-URL.pdf",
    "title": "Exact document title",
    "document_type": "LABORATORY_GUIDANCE",
    "content_use_allowed": false,
    "third_party_content_checked": false,
    "version_label": "2025 edition"
  }
]
```

Then:

```powershell
python scripts/crawl_medical_knowledge.py --max-medlineplus-pages 20 --icmr-seeds data/knowledge_crawler/icmr_seeds.json
```

The sample URL in `icmr_seeds.example.json` is a placeholder landing-page seed and should not be used as a knowledge document.

## Import into PostgreSQL

Only after reviewing the crawl output:

```powershell
python scripts/ingest_knowledge_documents.py `
  --sources data/knowledge_crawler/output/sources.json `
  --documents data/knowledge_crawler/output/documents.jsonl `
  --dry-run
```

If the dry run is correct:

```powershell
python scripts/ingest_knowledge_documents.py `
  --sources data/knowledge_crawler/output/sources.json `
  --documents data/knowledge_crawler/output/documents.jsonl
```

All documents and chunks remain `PENDING_REVIEW`. Embeddings are a separate next phase.

## Known limitations

- The initial extractor is designed for MedlinePlus HTML article structure. Some pages may have extraction gaps; inspect sample output.
- The crawler does not infer LOINC mappings. Mapping is a separate exact/verified step.
- No clinical recommendations, diagnoses or patient-specific reference ranges are generated.
- This is a bounded source crawler, not a general web spider.

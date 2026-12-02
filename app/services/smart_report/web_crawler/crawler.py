from __future__ import annotations

import hashlib
import re
import time
import urllib.robotparser
from dataclasses import dataclass
from datetime import datetime, timezone
from html import unescape
from typing import Iterable
from urllib.error import HTTPError, URLError
from urllib.parse import urljoin, urlparse
from urllib.request import Request, urlopen

from bs4 import BeautifulSoup, NavigableString, Tag

USER_AGENT = "UniversalSmartReportKnowledgeCrawler/0.2 (educational research; contact: project administrator)"


class CrawlError(RuntimeError):
    pass


@dataclass
class FetchResult:
    url: str
    status: int
    content_type: str
    body: bytes


class SafeFetcher:
    """Fetch only HTTP(S) URLs on allow-listed hosts and obey robots.txt."""
    def __init__(self, allowed_hosts: set[str], delay_seconds: float = 1.5, timeout: int = 25):
        self.allowed_hosts = {h.lower() for h in allowed_hosts}
        self.delay_seconds = max(1.0, float(delay_seconds))
        self.timeout = timeout
        self._robots: dict[str, urllib.robotparser.RobotFileParser] = {}
        self._last_request = 0.0

    def _validate_url(self, url: str) -> None:
        parsed = urlparse(url)
        if parsed.scheme not in {"http", "https"}:
            raise CrawlError(f"Blocked non-HTTP URL: {url}")
        if (parsed.hostname or "").lower() not in self.allowed_hosts:
            raise CrawlError(f"Host is not allow-listed: {parsed.hostname}")

    def _robot_parser(self, url: str) -> urllib.robotparser.RobotFileParser:
        parsed = urlparse(url)
        origin = f"{parsed.scheme}://{parsed.netloc}"
        if origin in self._robots:
            return self._robots[origin]
        robots_url = origin + "/robots.txt"
        rp = urllib.robotparser.RobotFileParser()
        rp.set_url(robots_url)
        try:
            req = Request(robots_url, headers={"User-Agent": USER_AGENT})
            with urlopen(req, timeout=self.timeout) as response:
                text = response.read().decode("utf-8", errors="replace")
            rp.parse(text.splitlines())
        except HTTPError as exc:
            if exc.code == 404:
                rp.parse(["User-agent: *", "Allow: /"])
            else:
                raise CrawlError(f"Could not verify robots.txt for {origin}: HTTP {exc.code}") from exc
        except Exception as exc:
            raise CrawlError(f"Could not verify robots.txt for {origin}: {exc}") from exc
        self._robots[origin] = rp
        return rp

    def fetch(self, url: str) -> FetchResult:
        self._validate_url(url)
        rp = self._robot_parser(url)
        if not rp.can_fetch(USER_AGENT, url):
            raise CrawlError(f"robots.txt disallows this URL: {url}")
        elapsed = time.monotonic() - self._last_request
        if elapsed < self.delay_seconds:
            time.sleep(self.delay_seconds - elapsed)
        req = Request(url, headers={"User-Agent": USER_AGENT, "Accept": "text/html,application/pdf;q=0.9,*/*;q=0.5"})
        try:
            with urlopen(req, timeout=self.timeout) as response:
                body = response.read()
                result = FetchResult(response.geturl(), response.status, response.headers.get("Content-Type", ""), body)
        except (HTTPError, URLError) as exc:
            raise CrawlError(f"Fetch failed for {url}: {exc}") from exc
        self._last_request = time.monotonic()
        return result


def extract_medical_test_links(index_html: bytes, index_url: str) -> list[str]:
    soup = BeautifulSoup(index_html, "html.parser")
    links: set[str] = set()
    for anchor in soup.select("a[href]"):
        href = urljoin(index_url, anchor.get("href", ""))
        parsed = urlparse(href)
        if parsed.hostname not in {"medlineplus.gov", "www.medlineplus.gov"}:
            continue
        if re.fullmatch(r"/lab-tests/[a-z0-9-]+/?", parsed.path):
            links.add(f"https://medlineplus.gov{parsed.path.rstrip('/')}/")
    return sorted(links)


def _normalise_block_text(value: str) -> str:
    value = unescape(value or "")
    value = re.sub(r"\s+", " ", value).strip()
    return value


def _inline_text(node: Tag) -> str:
    """Extract an element's text while excluding nested block/list containers."""
    pieces: list[str] = []
    for child in node.children:
        if isinstance(child, NavigableString):
            pieces.append(str(child))
        elif isinstance(child, Tag):
            if child.name in {"ul", "ol"}:
                continue
            pieces.append(child.get_text(" ", strip=True))
    return _normalise_block_text(" ".join(pieces))


def _render_list(list_node: Tag, depth: int = 0) -> list[str]:
    """Keep every list item, including short items, and preserve nested-list order."""
    output: list[str] = []
    for item in list_node.find_all("li", recursive=False):
        item_text = _inline_text(item)
        if item_text:
            output.append(("  " * depth) + "- " + item_text)
        for nested in item.find_all(["ul", "ol"], recursive=False):
            output.extend(_render_list(nested, depth + 1))
    return output


def _extract_content_blocks(main: Tag) -> tuple[list[str], dict]:
    """Walk article blocks once to avoid parent/child duplication from find_all()."""
    blocks: list[str] = []
    seen_paragraphs: set[str] = set()
    stats = {
        "headings": 0,
        "paragraphs": 0,
        "list_items": 0,
        "duplicate_paragraphs_skipped": 0,
        "short_list_items_preserved": 0,
    }

    def walk(parent: Tag) -> None:
        for node in parent.children:
            if not isinstance(node, Tag):
                continue
            name = (node.name or "").lower()
            if name in {"script", "style", "noscript", "nav", "header", "footer", "aside", "form"}:
                continue
            if name in {"h2", "h3", "h4"}:
                heading = _normalise_block_text(node.get_text(" ", strip=True))
                if heading:
                    blocks.append(f"## {heading}")
                    stats["headings"] += 1
                continue
            if name == "p":
                paragraph = _normalise_block_text(node.get_text(" ", strip=True))
                if paragraph:
                    key = paragraph.casefold()
                    if key in seen_paragraphs:
                        stats["duplicate_paragraphs_skipped"] += 1
                    else:
                        seen_paragraphs.add(key)
                        blocks.append(paragraph)
                        stats["paragraphs"] += 1
                continue
            if name in {"ul", "ol"}:
                rendered = _render_list(node)
                for line in rendered:
                    if line.strip():
                        if len(line.strip()) <= 42:
                            stats["short_list_items_preserved"] += 1
                        stats["list_items"] += 1
                        blocks.append(line)
                continue
            # Walk wrappers (section/div/article) without collecting their aggregate
            # text, which would duplicate descendant paragraphs and lists.
            walk(node)

    walk(main)
    return blocks, stats


def extract_medlineplus_page(html: bytes, url: str) -> tuple[str, str, str]:
    """Extract article content as ordered headings, paragraphs, and complete lists.

    Unlike v0.1, this does not discard short list items and does not flatten nested
    list items into duplicate parent text. Exact duplicate paragraphs are suppressed
    within a page; source wording is otherwise retained.
    """
    soup = BeautifulSoup(html, "html.parser")
    for node in soup.select("script,style,noscript,nav,header,footer,aside,form,[role=navigation]"):
        node.decompose()

    title_node = soup.find("h1") or soup.find("title")
    title = _normalise_block_text(title_node.get_text(" ", strip=True)) if title_node else "Untitled MedlinePlus page"

    main = soup.find("main") or soup.find("article") or soup.body or soup
    blocks, _stats = _extract_content_blocks(main)
    content = "\n\n".join(blocks).strip()

    description = ""
    meta = soup.find("meta", attrs={"name": "description"})
    if meta:
        description = _normalise_block_text(meta.get("content") or "")
    return title, content, description


def stable_external_id(url: str) -> str:
    path = urlparse(url).path.strip("/").replace("/", "-")
    return path or hashlib.sha256(url.encode()).hexdigest()[:16]


def crawl_medlineplus(max_pages: int = 25, delay_seconds: float = 1.5) -> tuple[dict, list[dict], list[dict]]:
    index_url = "https://medlineplus.gov/lab-tests/"
    fetcher = SafeFetcher({"medlineplus.gov", "www.medlineplus.gov"}, delay_seconds=delay_seconds)
    index = fetcher.fetch(index_url)
    urls = extract_medical_test_links(index.body, index.url)[:max_pages]
    source = {
        "source_key": "medlineplus_medical_tests",
        "source_name": "MedlinePlus Medical Test Information",
        "publisher": "U.S. National Library of Medicine, National Institutes of Health",
        "source_type": "REFERENCE",
        "base_url": index_url,
        "license_name": "MedlinePlus public-domain Medical Test Information content policy",
        "license_url": "https://medlineplus.gov/about/using/usingcontent/",
        "attribution_text": "Source: MedlinePlus, National Library of Medicine.",
        "permitted_use": "FULL_TEXT_ALLOWED",
        "content_use_allowed": True,
        "requires_attribution": True,
    }
    documents: list[dict] = []
    errors: list[dict] = []
    for url in urls:
        try:
            result = fetcher.fetch(url)
            if "text/html" not in result.content_type.lower():
                errors.append({"url": url, "error": f"Unexpected content type: {result.content_type}"})
                continue
            title, content, description = extract_medlineplus_page(result.body, result.url)
            if len(content) < 250:
                errors.append({"url": url, "error": "Extracted content too short; manual review required"})
                continue
            documents.append({
                "source_key": "medlineplus_medical_tests",
                "external_id": stable_external_id(result.url),
                "title": title,
                "canonical_url": result.url,
                "document_type": "TEST_REFERENCE",
                "language_code": "en",
                "version_label": "Crawled " + datetime.now(timezone.utc).date().isoformat(),
                "content_use_policy": "FULL_TEXT_ALLOWED",
                "content_use_allowed": True,
                "attribution_text": source["attribution_text"],
                "metadata": {
                    "source_section": "Medical Test Information",
                    "description": description,
                    "retrieved_at": datetime.now(timezone.utc).isoformat(),
                    "content_origin": "Direct MedlinePlus Medical Test Information page",
                    "extractor_version": "0.2",
                    "review_status": "PENDING_REVIEW",
                    "clinical_use_note": "Educational information only; retain the patient's reporting-laboratory reference intervals and require qualified review.",
                },
                "content": content,
            })
        except Exception as exc:
            errors.append({"url": url, "error": str(exc)})
    return source, documents, errors


def crawl_approved_icmr_seeds(seed_rows: Iterable[dict], delay_seconds: float = 1.5) -> tuple[dict, list[dict], list[dict]]:
    """Crawl only explicitly approved ICMR URLs."""
    source = {
        "source_key": "icmr_official_publications",
        "source_name": "Indian Council of Medical Research official publications",
        "publisher": "Indian Council of Medical Research, Government of India",
        "source_type": "REFERENCE",
        "base_url": "https://www.icmr.gov.in/",
        "license_name": "ICMR Copyright Policy (subject to third-party rights exclusions)",
        "license_url": "https://www.icmr.gov.in/copyright-policy",
        "attribution_text": "Source: Indian Council of Medical Research (ICMR), Government of India.",
        "permitted_use": "FULL_TEXT_ALLOWED",
        "content_use_allowed": True,
        "requires_attribution": True,
    }
    fetcher = SafeFetcher({"icmr.gov.in", "www.icmr.gov.in"}, delay_seconds=delay_seconds)
    documents, errors = [], []
    for seed in seed_rows:
        url = str(seed.get("url", "")).strip()
        if not url:
            continue
        allowed = bool(seed.get("content_use_allowed", False)) and bool(seed.get("third_party_content_checked", False))
        try:
            result = fetcher.fetch(url)
            title = str(seed.get("title") or urlparse(result.url).path.rsplit("/", 1)[-1] or "ICMR publication")
            content = ""
            if allowed:
                if "text/html" in result.content_type.lower():
                    title, content, _ = extract_medlineplus_page(result.body, result.url)
                elif "application/pdf" in result.content_type.lower() or result.url.lower().endswith(".pdf"):
                    import pymupdf
                    pdf = pymupdf.open(stream=result.body, filetype="pdf")
                    content = "\n\n".join(f"## Page {i+1}\n\n" + page.get_text("text") for i, page in enumerate(pdf))
                else:
                    errors.append({"url": url, "error": f"Unsupported ICMR content type: {result.content_type}"})
                    continue
            documents.append({
                "source_key": "icmr_official_publications",
                "external_id": stable_external_id(result.url),
                "title": title,
                "canonical_url": result.url,
                "document_type": str(seed.get("document_type") or "LABORATORY_GUIDANCE"),
                "language_code": str(seed.get("language_code") or "en"),
                "version_label": str(seed.get("version_label") or "Crawled " + datetime.now(timezone.utc).date().isoformat()),
                "content_use_policy": "FULL_TEXT_ALLOWED" if allowed else "METADATA_ONLY",
                "content_use_allowed": allowed,
                "attribution_text": source["attribution_text"],
                "metadata": {
                    "retrieved_at": datetime.now(timezone.utc).isoformat(),
                    "third_party_content_checked": bool(seed.get("third_party_content_checked", False)),
                    "review_status": "PENDING_REVIEW",
                    "content_note": "ICMR policy excludes third-party copyrighted material; only ingest after document-level review." if not allowed else "Document-level reuse and third-party content review marked complete by operator.",
                },
                **({"content": content} if allowed and content.strip() else {}),
            })
        except Exception as exc:
            errors.append({"url": url, "error": str(exc)})
    return source, documents, errors

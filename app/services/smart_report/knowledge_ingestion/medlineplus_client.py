"""MedlinePlus Connect client for LOINC-coded laboratory tests.

Stores only returned metadata/snippets and links. Do not scrape or copy full
MedlinePlus pages; follow MedlinePlus Connect acceptable-use and attribution.
"""
from __future__ import annotations

import json
import time
import re
from html.parser import HTMLParser
from typing import Any
from urllib.parse import urlencode
from urllib.request import Request, urlopen
from urllib.error import HTTPError, URLError

BASE_URL = "https://connect.medlineplus.gov/service"
LOINC_SYSTEM_OID = "2.16.840.1.113883.6.1"


class MedlinePlusError(RuntimeError):
    pass


def _as_list(value: Any) -> list:
    if value is None:
        return []
    return value if isinstance(value, list) else [value]


def _text(value: Any) -> str:
    if value is None:
        return ""
    if isinstance(value, str):
        return value
    if isinstance(value, dict):
        # JSON Atom feeds sometimes wrap text in a content/value object.
        for key in ("_value", "_", "#text", "value", "content"):
            if key in value:
                return _text(value[key])
    return str(value)




class _HTMLTextExtractor(HTMLParser):
    """Convert API-provided HTML to readable text without retaining markup."""
    BLOCK_TAGS = {"p", "div", "br", "li", "h1", "h2", "h3", "h4", "ul", "ol"}

    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.parts = []

    def handle_starttag(self, tag, attrs):
        if tag.lower() in self.BLOCK_TAGS:
            self.parts.append(" ")

    def handle_endtag(self, tag):
        if tag.lower() in self.BLOCK_TAGS:
            self.parts.append(" ")

    def handle_data(self, data):
        self.parts.append(data)


def _clean_summary(value: Any, max_chars: int = 300) -> str:
    """Return a short display excerpt; do not store full MedlinePlus page text.

    The excerpt is metadata/display-only and must not be embedded into the
    application's vector knowledge base. Link users to the original page.
    """
    raw = _text(value)
    if not raw:
        return ""
    parser = _HTMLTextExtractor()
    try:
        parser.feed(raw)
        parser.close()
        clean = " ".join("".join(parser.parts).split())
    except Exception:
        clean = re.sub(r"<[^>]*>", " ", raw)
        clean = " ".join(clean.split())
    # Repair common UTF-8/Windows-1252 mojibake without changing valid text.
    for bad, good in (("Â ", " "), ("Â", ""), ("â€™", "’"), ("â€œ", "“"), ("â€�", "”"), ("â€“", "–"), ("â€”", "—")):
        clean = clean.replace(bad, good)
    clean = clean.replace("\\ufffd", "")
    if len(clean) > max_chars:
        clean = clean[:max_chars].rsplit(" ", 1)[0].rstrip() + "…"
    return clean


def clean_display_excerpt(value: Any, max_chars: int = 300) -> str:
    """Public normaliser for short, display-only MedlinePlus excerpts.

    This is not an embedding source. Keep the canonical source link and
    attribution alongside any excerpt shown to a user.
    """
    return _clean_summary(value, max_chars=max_chars)


def parse_response(payload: Any, loinc_code: str, test_name: str) -> list[dict]:
    """Parse the Atom/JSON response shape without assuming a single entry."""
    if not isinstance(payload, dict):
        return []

    feed = payload.get("feed", payload)
    if not isinstance(feed, dict):
        return []

    entries = _as_list(feed.get("entry"))
    records = []
    for entry in entries:
        if not isinstance(entry, dict):
            continue
        title = _text(entry.get("title"))
        link_value = entry.get("link")
        links = _as_list(link_value)
        url = ""
        for link in links:
            if isinstance(link, dict):
                href = link.get("href") or link.get("@href")
                rel = link.get("rel", "alternate")
                if href and rel in ("alternate", "", None):
                    url = str(href)
                    break
        if not url and isinstance(link_value, dict):
            url = str(link_value.get("href") or "")
        summary = _clean_summary(entry.get("summary"))
        author_value = entry.get("author")
        author = ""
        authors = _as_list(author_value)
        if authors and isinstance(authors[0], dict):
            author = _text(authors[0].get("name"))
        records.append({
            "loinc_code": loinc_code,
            "test_name": test_name,
            "title": title,
            "url": url,
            "snippet": summary,
            "snippet_policy": "SHORT_DISPLAY_EXCERPT_ONLY_NOT_FOR_EMBEDDING",
            "attribution": author or "MedlinePlus.gov",
            "source": "MedlinePlus Connect",
            "language": "en",
            "match_status": "MATCHED" if (title or url or summary) else "INCOMPLETE_MATCH",
            "content_policy": "METADATA_SNIPPET_AND_LINK_ONLY",
        })
    return records


def lookup_lab_test(loinc_code: str, test_name: str = "", timeout: int = 20) -> list[dict]:
    code = str(loinc_code or "").strip()
    if not code:
        raise ValueError("LOINC code is required.")
    params = {
        "mainSearchCriteria.v.cs": LOINC_SYSTEM_OID,
        "mainSearchCriteria.v.c": code,
        "informationRecipient.languageCode.c": "en",
        "knowledgeResponseType": "application/json",
    }
    if test_name:
        params["mainSearchCriteria.v.dn"] = test_name
    url = BASE_URL + "?" + urlencode(params)
    request = Request(url, headers={"User-Agent": "UniversalSmartReportGenerator/0.1 (MedlinePlus Connect client)", "Accept": "application/json"})
    try:
        with urlopen(request, timeout=timeout) as response:
            body = response.read().decode("utf-8")
    except HTTPError as exc:
        raise MedlinePlusError(f"MedlinePlus Connect HTTP {exc.code}") from exc
    except URLError as exc:
        raise MedlinePlusError(f"MedlinePlus Connect network error: {exc.reason}") from exc

    try:
        payload = json.loads(body)
    except json.JSONDecodeError as exc:
        raise MedlinePlusError("MedlinePlus Connect returned non-JSON content.") from exc
    return parse_response(payload, code, test_name)


class RateLimiter:
    """Conservative 1 request/second pacing, below NLM's 100/minute ceiling."""
    def __init__(self, interval_seconds: float = 1.0):
        self.interval = interval_seconds
        self.last_request = 0.0

    def wait(self):
        now = time.monotonic()
        delay = self.interval - (now - self.last_request)
        if delay > 0:
            time.sleep(delay)
        self.last_request = time.monotonic()

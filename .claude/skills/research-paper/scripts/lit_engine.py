#!/usr/bin/env python3
"""Zero-dependency multi-source scholarly search, deduplication, ranking, and import engine.

Ports the 5 official scholarly API adapters (arXiv, OpenAlex, Crossref, PubMed, Semantic Scholar),
metadata normalization, and Union-Find multi-source deduplication/merging from arxivLM into pure
Python 3.10+ stdlib so `rp.py` works out of the box without running PostgreSQL, Docker, or uvicorn.
"""

from __future__ import annotations

import calendar
import hashlib
import html
import json
import math
import os
import re
import threading
import time
import unicodedata
import urllib.error
import urllib.parse
import urllib.request
import xml.etree.ElementTree as ET
from collections import Counter, defaultdict
from collections.abc import Callable, Mapping, Sequence
from concurrent.futures import ThreadPoolExecutor, as_completed
from datetime import date
from pathlib import Path
from typing import Any

UA_BASE = "research-paper-skill/2.0"
ALL_SOURCES = ("arxiv", "openalex", "crossref", "pubmed", "semantic_scholar")
SOURCE_ALIASES = {
    "arxiv": "arxiv",
    "openalex": "openalex",
    "oa": "openalex",
    "crossref": "crossref",
    "cr": "crossref",
    "pubmed": "pubmed",
    "pm": "pubmed",
    "semantic_scholar": "semantic_scholar",
    "s2": "semantic_scholar",
}

VENUE_AUTHORITY: dict[str, int] = {
    "crossref": 5,
    "openalex": 4,
    "semantic_scholar": 3,
    "pubmed": 2,
    "arxiv": 1,
    "import": 1,
}
ABSTRACT_TIEBREAK_PRIORITY: dict[str, int] = {
    "arxiv": 5,
    "pubmed": 4,
    "semantic_scholar": 3,
    "openalex": 2,
    "crossref": 1,
    "import": 1,
}
DATE_TIEBREAK_PRIORITY: dict[str, int] = {
    "arxiv": 5,
    "pubmed": 4,
    "crossref": 3,
    "openalex": 2,
    "semantic_scholar": 1,
    "import": 1,
}

# Minimum interval (seconds) between requests per source to honor official polite limits.
_MIN_INTERVAL: dict[str, float] = {
    "arxiv": 3.05,
    "openalex": 0.15,
    "crossref": 0.15,
    "pubmed": 0.36,
    "semantic_scholar": 1.1,
}

_DOI_PREFIX_RE = re.compile(r"^(?:https?://(?:dx\.)?doi\.org/|urn:doi:|doi:)\s*", re.IGNORECASE)
_ARXIV_PREFIX_RE = re.compile(r"^(?:https?://(?:export\.)?arxiv\.org/(?:abs|pdf)/|arxiv:\s*)", re.IGNORECASE)
_ARXIV_PDF_SUFFIX_RE = re.compile(r"\.pdf$", re.IGNORECASE)
_ARXIV_VERSION_RE = re.compile(r"v\d+$", re.IGNORECASE)
_PMID_PREFIX_RE = re.compile(r"^(?:https?://pubmed\.ncbi\.nlm\.nih\.gov/|pmid:\s*)", re.IGNORECASE)
_OPENALEX_PREFIX_RE = re.compile(r"^https?://openalex\.org/", re.IGNORECASE)
_JATS_ABSTRACT_HEADING_RE = re.compile(
    r"<(?:jats:)?title\b[^>]*>\s*abstract\s*:?\s*</(?:jats:)?title>", re.IGNORECASE
)
_BLOCK_TAG_RE = re.compile(r"</?(?:jats:)?(?:p|sec|title|div|br|li|tr|h[1-6])\b[^>]*>", re.IGNORECASE)
_ANY_TAG_RE = re.compile(r"<[^>]+>")
_AUTHOR_SUFFIXES = frozenset({"jr", "jr.", "sr", "sr.", "ii", "iii", "iv"})
_YEAR_RE = re.compile(r"\b(1[89]\d{2}|20\d{2})\b")
_MONTH_MAP = {
    "jan": 1, "feb": 2, "mar": 3, "apr": 4, "may": 5, "jun": 6,
    "jul": 7, "aug": 8, "sep": 9, "oct": 10, "nov": 11, "dec": 12,
}

_ATOM_NS = "{http://www.w3.org/2005/Atom}"
_ARXIV_NS = "{http://arxiv.org/schemas/atom}"
_OPENSEARCH_NS = "{http://a9.com/-/spec/opensearch/1.1/}"

Fetcher = Callable[[str, dict[str, str], float], bytes]


# ---------------------------------------------------------------- normalization


def fold(text: str) -> str:
    text = unicodedata.normalize("NFD", text.lower().replace("đ", "d"))
    return "".join(c for c in text if not unicodedata.combining(c))


def normalize_doi(raw: str | None) -> str | None:
    if raw is None:
        return None
    cleaned = raw.strip().strip("<>").strip()
    if not cleaned:
        return None
    while True:
        updated = _DOI_PREFIX_RE.sub("", cleaned).strip()
        if updated == cleaned:
            break
        cleaned = updated
    cleaned = cleaned.rstrip(".,;: \t\r\n")
    while cleaned.endswith(")") and cleaned.count(")") > cleaned.count("("):
        cleaned = cleaned[:-1].rstrip(".,;: \t\r\n")
    cleaned = cleaned.strip().lower()
    return cleaned if cleaned else None


def strip_arxiv_version(raw: str | None) -> str | None:
    if raw is None:
        return None
    cleaned = raw.strip()
    if not cleaned:
        return None
    while True:
        updated = _ARXIV_PREFIX_RE.sub("", cleaned).strip()
        if updated == cleaned:
            break
        cleaned = updated
    cleaned = _ARXIV_PDF_SUFFIX_RE.sub("", cleaned).strip("/")
    cleaned = _ARXIV_VERSION_RE.sub("", cleaned).strip()
    return cleaned if cleaned else None


def normalize_pmid(raw: str | None) -> str | None:
    if raw is None:
        return None
    cleaned = _PMID_PREFIX_RE.sub("", raw.strip()).strip("/ ")
    return cleaned if cleaned else None


def normalize_openalex_id(raw: str | None) -> str | None:
    if raw is None:
        return None
    cleaned = _OPENALEX_PREFIX_RE.sub("", raw.strip()).strip("/ ")
    return cleaned if cleaned else None


def normalize_title(title: str) -> str:
    nfkc = unicodedata.normalize("NFKC", title).lower()
    chars = [ch if unicodedata.category(ch)[0] in {"L", "N", "M"} else " " for ch in nfkc]
    return " ".join("".join(chars).split())


def compute_title_hash(title: str) -> str:
    return hashlib.sha256(normalize_title(title).encode("utf-8")).hexdigest()[:32]


def strip_jats_html(raw: str | None) -> str | None:
    if raw is None:
        return None
    text = raw.strip()
    if not text:
        return None
    text = _JATS_ABSTRACT_HEADING_RE.sub(" ", text)
    text = _BLOCK_TAG_RE.sub(" ", text)
    text = _ANY_TAG_RE.sub("", text)
    text = html.unescape(text)
    collapsed = " ".join(text.split())
    return collapsed if collapsed else None


def rebuild_inverted_index_abstract(inverted_index: Mapping[str, Sequence[int]] | None) -> str | None:
    if not inverted_index:
        return None
    pos_to_word: dict[int, str] = {}
    for token, positions in inverted_index.items():
        if not token or not positions:
            continue
        for pos in positions:
            if isinstance(pos, int) and pos >= 0:
                pos_to_word[pos] = token
    if not pos_to_word:
        return None
    rebuilt = " ".join(pos_to_word[idx] for idx in sorted(pos_to_word)).strip()
    return rebuilt if rebuilt else None


def extract_first_author_surname(authors: Sequence[str]) -> str:
    if not authors:
        return ""
    raw_name = unicodedata.normalize("NFKC", str(authors[0])).strip()
    if not raw_name:
        return ""
    if "," in raw_name:
        surname_candidate = raw_name.split(",", 1)[0].strip()
    else:
        tokens = raw_name.split()
        while len(tokens) > 1 and tokens[-1].lower() in _AUTHOR_SUFFIXES:
            tokens.pop()
        surname_candidate = tokens[-1] if tokens else ""
    return "".join(ch for ch in surname_candidate.lower() if unicodedata.category(ch)[0] in {"L", "N", "M"})


def canonical_paper_id(paper: Mapping[str, Any]) -> str:
    if doi := normalize_doi(paper.get("doi")):
        return f"doi:{doi}"
    if arxiv_id := strip_arxiv_version(paper.get("arxiv_id")):
        return f"arxiv:{arxiv_id}"
    if pmid := normalize_pmid(paper.get("pmid")):
        return f"pmid:{pmid}"
    return f"title:{compute_title_hash(str(paper.get('title') or ''))}"


def _parse_iso_date(raw: Any) -> str | None:
    if not isinstance(raw, str) or len(raw.strip()) < 10:
        return None
    try:
        return date.fromisoformat(raw.strip()[:10]).isoformat()
    except ValueError:
        return None


def _parse_date_parts(block: Any) -> str | None:
    if not isinstance(block, dict):
        return None
    outer = block.get("date-parts")
    if not isinstance(outer, list) or not outer:
        return None
    parts = outer[0]
    if not isinstance(parts, list) or not parts or parts[0] is None:
        return None
    try:
        year = int(parts[0])
        if not (1000 <= year <= 9999):
            return None
        month = min(12, max(1, int(parts[1]))) if len(parts) >= 2 and parts[1] is not None else 1
        max_day = calendar.monthrange(year, month)[1]
        day = min(max_day, max(1, int(parts[2]))) if len(parts) >= 3 and parts[2] is not None else 1
        return date(year, month, day).isoformat()
    except (TypeError, ValueError):
        return None


def _year_of(first_published: str | None) -> int | None:
    if not first_published:
        return None
    m = _YEAR_RE.search(str(first_published))
    return int(m.group(1)) if m else None


# ---------------------------------------------------------------- polite HTTP


class RateLimitedFetcher:
    """Thread-safe polite HTTP GET client with per-source throttling and Retry-After backoff."""

    def __init__(self, mailto: str | None = None, max_retries: int = 2) -> None:
        self.mailto = (mailto or os.environ.get("RP_MAILTO") or os.environ.get("ARXIVLM_MAILTO") or "").strip() or None
        self.max_retries = max_retries
        self._locks: dict[str, threading.Lock] = defaultdict(threading.Lock)
        self._last_call: dict[str, float] = {}

    @property
    def user_agent(self) -> str:
        return f"{UA_BASE} (mailto:{self.mailto})" if self.mailto else UA_BASE

    def get(self, source: str, url: str, headers: dict[str, str] | None = None, timeout: float = 30.0) -> bytes:
        hdrs = {"User-Agent": self.user_agent, **(headers or {})}
        interval = _MIN_INTERVAL.get(source, 0.25)
        if source == "pubmed" and (os.environ.get("NCBI_API_KEY") or os.environ.get("ARXIVLM_NCBI_API_KEY")):
            interval = 0.12
        last_err: Exception | None = None
        for attempt in range(self.max_retries + 1):
            with self._locks[source]:
                now = time.monotonic()
                wait = interval - (now - self._last_call.get(source, 0.0))
                if wait > 0:
                    time.sleep(wait)
                self._last_call[source] = time.monotonic()
            try:
                req = urllib.request.Request(url, headers=hdrs)
                with urllib.request.urlopen(req, timeout=timeout) as resp:
                    return bytes(resp.read())
            except urllib.error.HTTPError as exc:
                last_err = exc
                if exc.code in (429, 500, 502, 503, 504) and attempt < self.max_retries:
                    retry_after = exc.headers.get("Retry-After") if exc.headers else None
                    try:
                        delay = min(15.0, float(retry_after)) if retry_after else min(10.0, 1.5 * (2**attempt))
                    except ValueError:
                        delay = min(10.0, 1.5 * (2**attempt))
                    time.sleep(delay)
                    continue
                raise
            except (urllib.error.URLError, OSError) as exc:
                last_err = exc
                if attempt < self.max_retries:
                    time.sleep(min(8.0, 1.2 * (2**attempt)))
                    continue
                raise
        raise RuntimeError(f"{source} failed: {last_err}")


def _with_params(base_url: str, params: Mapping[str, Any]) -> str:
    clean = {k: str(v) for k, v in params.items() if v is not None and str(v) != ""}
    return f"{base_url}?{urllib.parse.urlencode(clean)}" if clean else base_url


# ---------------------------------------------------------------- 5 adapters


def _el_text(el: ET.Element | None) -> str:
    return " ".join("".join(el.itertext()).split()) if el is not None else ""


def parse_arxiv_xml(xml_bytes: bytes) -> list[dict[str, Any]]:
    root = ET.fromstring(xml_bytes)
    out: list[dict[str, Any]] = []
    for entry in root.findall(f"{_ATOM_NS}entry"):
        raw_id = _el_text(entry.find(f"{_ATOM_NS}id"))
        if "api/errors" in raw_id:
            raise RuntimeError(f"arXiv API error: {_el_text(entry.find(f'{_ATOM_NS}summary')) or raw_id}")
        arxiv_id = strip_arxiv_version(raw_id)
        title = _el_text(entry.find(f"{_ATOM_NS}title"))
        if not title and not arxiv_id:
            continue
        authors = [
            name for a_el in entry.findall(f"{_ATOM_NS}author") if (name := _el_text(a_el.find(f"{_ATOM_NS}name")))
        ]
        doi_raw = _el_text(entry.find(f"{_ARXIV_NS}doi")) or next(
            (
                href
                for link_el in entry.findall(f"{_ATOM_NS}link")
                if link_el.attrib.get("title") == "doi" and (href := (link_el.attrib.get("href") or "").strip())
            ),
            None,
        )
        summary = _el_text(entry.find(f"{_ATOM_NS}summary")) or None
        jref = _el_text(entry.find(f"{_ARXIV_NS}journal_ref")) or None
        paper: dict[str, Any] = {
            "title": title,
            "abstract": summary,
            "first_published": _parse_iso_date(_el_text(entry.find(f"{_ATOM_NS}published"))),
            "authors": authors,
            "doi": normalize_doi(doi_raw),
            "arxiv_id": arxiv_id,
            "pmid": None,
            "openalex_id": None,
            "s2_id": None,
            "venue": jref,
            "citation_count": None,
            "source": "arxiv",
        }
        paper["id"] = canonical_paper_id(paper)
        out.append(paper)
    return out


def search_arxiv(
    query: str,
    max_results: int,
    year_from: int | None,
    year_to: int | None,
    fetcher: Fetcher,
) -> list[dict[str, Any]]:
    if re.search(r"\b(?:ti|au|abs|co|jr|cat|rn|id|all):|\b(?:AND|OR|ANDNOT)\b", query):
        base = query.strip()
    else:
        tokens = [tok.strip('",:;()[]') for tok in query.strip().split() if tok.strip('",:;()[]')]
        base = " AND ".join(f"all:{tok}" for tok in tokens) if tokens else "all:science"
    if year_from is not None or year_to is not None:
        from_ts = f"{year_from}01010000" if year_from is not None else "199101010000"
        to_ts = f"{year_to}12312359" if year_to is not None else "299912312359"
        search_query = f"({base}) AND submittedDate:[{from_ts} TO {to_ts}]"
    else:
        search_query = base

    papers: list[dict[str, Any]] = []
    start = 0
    while len(papers) < max_results:
        batch = min(100, max_results - len(papers))
        url = _with_params(
            "https://export.arxiv.org/api/query",
            {"search_query": search_query, "start": start, "max_results": batch, "sortBy": "relevance"},
        )
        raw = fetcher(url, {"Accept": "application/atom+xml"}, 40.0)
        page = parse_arxiv_xml(raw)
        if not page:
            break
        papers.extend(page)
        start += len(page)
        if len(page) < batch:
            break
    return papers[:max_results]


def parse_openalex_json(payload: Mapping[str, Any]) -> tuple[list[dict[str, Any]], str | None]:
    results = payload.get("results") if isinstance(payload.get("results"), list) else []
    meta = payload.get("meta") if isinstance(payload.get("meta"), dict) else {}
    out: list[dict[str, Any]] = []
    for work in results:
        if not isinstance(work, dict):
            continue
        ids = work.get("ids") if isinstance(work.get("ids"), dict) else {}
        title = " ".join(str(work.get("title") or work.get("display_name") or "").split())
        if not title:
            continue
        inv_idx = work.get("abstract_inverted_index")
        abstract = rebuild_inverted_index_abstract(inv_idx) if isinstance(inv_idx, dict) else None
        fp = _parse_iso_date(work.get("publication_date"))
        if fp is None and work.get("publication_year") is not None:
            try:
                y = int(work["publication_year"])
                if 1000 <= y <= 9999:
                    fp = date(y, 1, 1).isoformat()
            except (TypeError, ValueError):
                pass
        venue: str | None = None
        pl = work.get("primary_location")
        if isinstance(pl, dict) and isinstance(pl.get("source"), dict):
            disp = pl["source"].get("display_name")
            if isinstance(disp, str) and disp.strip():
                venue = " ".join(disp.split())
        authors: list[str] = []
        for entry in work.get("authorships") or []:
            if not isinstance(entry, dict):
                continue
            a_obj = entry.get("author") if isinstance(entry.get("author"), dict) else {}
            name = " ".join(str(a_obj.get("display_name") or entry.get("raw_author_name") or "").split())
            if name:
                authors.append(name)
        cites = None
        if work.get("cited_by_count") is not None:
            try:
                cites = int(work["cited_by_count"])
            except (TypeError, ValueError):
                pass
        paper: dict[str, Any] = {
            "title": title,
            "abstract": abstract,
            "first_published": fp,
            "authors": authors,
            "doi": normalize_doi(str(work.get("doi") or ids.get("doi") or "") or None),
            "arxiv_id": strip_arxiv_version(str(ids.get("arxiv") or "") or None),
            "pmid": normalize_pmid(str(ids.get("pmid") or "") or None),
            "openalex_id": normalize_openalex_id(str(work.get("id") or ids.get("openalex") or "") or None),
            "s2_id": None,
            "venue": venue,
            "citation_count": cites,
            "source": "openalex",
        }
        paper["id"] = canonical_paper_id(paper)
        out.append(paper)
    nxt = meta.get("next_cursor")
    return out, str(nxt) if out and isinstance(nxt, str) and nxt else None


def search_openalex(
    query: str,
    max_results: int,
    year_from: int | None,
    year_to: int | None,
    fetcher: Fetcher,
    mailto: str | None = None,
    api_key: str | None = None,
) -> list[dict[str, Any]]:
    filters: list[str] = []
    if year_from is not None:
        filters.append(f"from_publication_date:{year_from}-01-01")
    if year_to is not None:
        filters.append(f"to_publication_date:{year_to}-12-31")
    select = (
        "id,doi,title,display_name,publication_year,publication_date,ids,"
        "primary_location,authorships,cited_by_count,abstract_inverted_index"
    )
    papers: list[dict[str, Any]] = []
    cursor: str | None = "*"
    while cursor and len(papers) < max_results:
        per_page = min(200, max_results - len(papers))
        params: dict[str, Any] = {
            "search": query.strip(),
            "per-page": per_page,
            "cursor": cursor,
            "select": select,
        }
        if filters:
            params["filter"] = ",".join(filters)
        if mailto:
            params["mailto"] = mailto
        if api_key:
            params["api_key"] = api_key
        raw = fetcher(_with_params("https://api.openalex.org/works", params), {"Accept": "application/json"}, 30.0)
        page, cursor = parse_openalex_json(json.loads(raw.decode("utf-8")))
        if not page:
            break
        papers.extend(page)
    return papers[:max_results]


def parse_crossref_json(payload: Mapping[str, Any]) -> tuple[list[dict[str, Any]], str | None]:
    msg = payload.get("message") if isinstance(payload.get("message"), dict) else {}
    raw_items = msg.get("items") if isinstance(msg.get("items"), list) else []
    out: list[dict[str, Any]] = []
    for item in raw_items:
        if not isinstance(item, dict):
            continue
        raw_t = item.get("title")
        title = strip_jats_html(raw_t[0] if isinstance(raw_t, list) and raw_t else str(raw_t or "")) or ""
        if not title:
            continue
        abstract = strip_jats_html(str(item["abstract"]) if isinstance(item.get("abstract"), str) else None)
        raw_v = item.get("container-title") or item.get("short-container-title")
        venue = strip_jats_html(raw_v[0] if isinstance(raw_v, list) and raw_v else str(raw_v or "")) or None
        dates = [
            d
            for f in ("published-print", "published-online", "published", "issued")
            if (d := _parse_date_parts(item.get(f))) is not None
        ]
        fp = min(dates) if dates else None
        authors: list[str] = []
        for a_obj in item.get("author") or []:
            if not isinstance(a_obj, dict):
                continue
            given = str(a_obj.get("given") or "").strip()
            family = str(a_obj.get("family") or "").strip()
            name = " ".join(f"{given} {family}".split()) if (given or family) else str(a_obj.get("name") or "").strip()
            if name:
                authors.append(name)
        cites = None
        if item.get("is-referenced-by-count") is not None:
            try:
                cites = int(item["is-referenced-by-count"])
            except (TypeError, ValueError):
                pass
        paper: dict[str, Any] = {
            "title": title,
            "abstract": abstract,
            "first_published": fp,
            "authors": authors,
            "doi": normalize_doi(str(item.get("DOI") or "") or None),
            "arxiv_id": None,
            "pmid": None,
            "openalex_id": None,
            "s2_id": None,
            "venue": venue,
            "citation_count": cites,
            "source": "crossref",
        }
        paper["id"] = canonical_paper_id(paper)
        out.append(paper)
    nxt = msg.get("next-cursor")
    return out, str(nxt) if out and isinstance(nxt, str) and nxt else None


def search_crossref(
    query: str,
    max_results: int,
    year_from: int | None,
    year_to: int | None,
    fetcher: Fetcher,
    mailto: str | None = None,
) -> list[dict[str, Any]]:
    filters: list[str] = []
    if year_from is not None:
        filters.append(f"from-pub-date:{year_from}-01-01")
    if year_to is not None:
        filters.append(f"until-pub-date:{year_to}-12-31")
    select = (
        "DOI,title,abstract,author,container-title,short-container-title,"
        "published,published-print,published-online,issued,is-referenced-by-count"
    )
    papers: list[dict[str, Any]] = []
    cursor: str | None = "*"
    while cursor and len(papers) < max_results:
        rows = min(100, max_results - len(papers))
        params: dict[str, Any] = {"query": query.strip(), "rows": rows, "cursor": cursor, "select": select}
        if filters:
            params["filter"] = ",".join(filters)
        if mailto:
            params["mailto"] = mailto
        raw = fetcher(_with_params("https://api.crossref.org/works", params), {"Accept": "application/json"}, 30.0)
        page, cursor = parse_crossref_json(json.loads(raw.decode("utf-8")))
        if not page:
            break
        papers.extend(page)
    return papers[:max_results]


def _parse_pubmed_date_el(date_el: ET.Element | None) -> str | None:
    if date_el is None:
        return None
    year_str = _el_text(date_el.find("Year"))
    if year_str.isdigit():
        year = int(year_str)
        m_raw = _el_text(date_el.find("Month")).strip().lower().rstrip(".")
        month = int(m_raw) if m_raw.isdigit() and 1 <= int(m_raw) <= 12 else _MONTH_MAP.get(m_raw[:3], 1)
        d_str = _el_text(date_el.find("Day"))
        max_day = calendar.monthrange(year, month)[1]
        day = min(max_day, max(1, int(d_str))) if d_str.isdigit() else 1
        return date(year, month, day).isoformat()
    medline_date = _el_text(date_el.find("MedlineDate"))
    if match := _YEAR_RE.search(medline_date):
        month = next(
            (_MONTH_MAP[tok[:3]] for tok in re.split(r"[\s\-/,]+", medline_date.lower()) if tok[:3] in _MONTH_MAP), 1
        )
        return date(int(match.group(1)), month, 1).isoformat()
    return None


def parse_pubmed_xml(xml_bytes: bytes) -> list[dict[str, Any]]:
    root = ET.fromstring(xml_bytes)
    out: list[dict[str, Any]] = []
    for article_el in root.findall(".//PubmedArticle"):
        medline = article_el.find("MedlineCitation")
        pubmed_data = article_el.find("PubmedData")
        pmid = normalize_pmid(_el_text(medline.find("PMID")) if medline is not None else "")
        article = medline.find("Article") if medline is not None else None
        title = _el_text(article.find("ArticleTitle")) if article is not None else ""
        if not title:
            continue
        sections: list[str] = []
        for ab_el in article.findall("Abstract/AbstractText") if article is not None else []:
            body = _el_text(ab_el)
            if not body:
                continue
            label = (ab_el.attrib.get("Label") or "").strip()
            prefix = f"{label}: " if label and not body.lower().startswith(label.lower()) else ""
            sections.append(f"{prefix}{body}")
        abstract = "\n".join(sections) or None
        venue = (
            (_el_text(article.find("Journal/Title")) if article is not None else "")
            or (_el_text(medline.find("MedlineJournalInfo/MedlineTA")) if medline is not None else "")
            or None
        )
        doi_raw = next(
            (
                val
                for id_el in (pubmed_data.findall("ArticleIdList/ArticleId") if pubmed_data is not None else [])
                if (id_el.attrib.get("IdType") or "").lower() == "doi" and (val := _el_text(id_el))
            ),
            None,
        )
        if doi_raw is None and article is not None:
            doi_raw = next(
                (
                    val
                    for eloc in article.findall("ELocationID")
                    if (eloc.attrib.get("EIdType") or "").lower() == "doi" and (val := _el_text(eloc))
                ),
                None,
            )
        dates: list[str] = []
        if article is not None:
            date_els = [article.find("Journal/JournalIssue/PubDate"), *article.findall("ArticleDate")]
            dates = [d for el in date_els if (d := _parse_pubmed_date_el(el)) is not None]
        if not dates and pubmed_data is not None:
            dates = [
                d
                for h_el in pubmed_data.findall("History/PubMedPubDate")
                if (h_el.attrib.get("PubStatus") or "").lower() in {"pubmed", "entrez", "medline"}
                and (d := _parse_pubmed_date_el(h_el)) is not None
            ]
        authors: list[str] = []
        for a_el in article.findall("AuthorList/Author") if article is not None else []:
            last = _el_text(a_el.find("LastName"))
            fore = _el_text(a_el.find("ForeName")) or _el_text(a_el.find("Initials"))
            name = f"{fore} {last}".strip() if last else _el_text(a_el.find("CollectiveName"))
            if name:
                authors.append(name)
        paper: dict[str, Any] = {
            "title": title,
            "abstract": abstract,
            "first_published": min(dates) if dates else None,
            "authors": authors,
            "doi": normalize_doi(doi_raw),
            "arxiv_id": None,
            "pmid": pmid,
            "openalex_id": None,
            "s2_id": None,
            "venue": venue,
            "citation_count": None,
            "source": "pubmed",
        }
        paper["id"] = canonical_paper_id(paper)
        out.append(paper)
    return out


def search_pubmed(
    query: str,
    max_results: int,
    year_from: int | None,
    year_to: int | None,
    fetcher: Fetcher,
    api_key: str | None = None,
) -> list[dict[str, Any]]:
    es_params: dict[str, Any] = {
        "db": "pubmed",
        "term": query.strip(),
        "retmode": "json",
        "retstart": 0,
        "retmax": min(max_results, 1000),
    }
    if api_key:
        es_params["api_key"] = api_key
    if year_from is not None or year_to is not None:
        es_params["datetype"] = "pdat"
        es_params["mindate"] = f"{year_from or 1800}/01/01"
        es_params["maxdate"] = f"{year_to or 3000}/12/31"
    es_raw = fetcher(
        _with_params("https://eutils.ncbi.nlm.nih.gov/entrez/eutils/esearch.fcgi", es_params),
        {"Accept": "application/json"},
        30.0,
    )
    es_json = json.loads(es_raw.decode("utf-8"))
    id_list = [str(p).strip() for p in (es_json.get("esearchresult") or {}).get("idlist") or [] if str(p).strip()]
    if not id_list:
        return []
    papers: list[dict[str, Any]] = []
    for i in range(0, len(id_list), 200):
        ef_params: dict[str, Any] = {"db": "pubmed", "id": ",".join(id_list[i : i + 200]), "retmode": "xml"}
        if api_key:
            ef_params["api_key"] = api_key
        ef_raw = fetcher(
            _with_params("https://eutils.ncbi.nlm.nih.gov/entrez/eutils/efetch.fcgi", ef_params),
            {"Accept": "application/xml"},
            40.0,
        )
        papers.extend(parse_pubmed_xml(ef_raw))
    return papers[:max_results]


def parse_s2_json(payload: Mapping[str, Any]) -> tuple[list[dict[str, Any]], str | None]:
    raw_data = payload.get("data") if isinstance(payload.get("data"), list) else []
    out: list[dict[str, Any]] = []
    for item in raw_data:
        if not isinstance(item, dict):
            continue
        title = " ".join(str(item.get("title") or "").split())
        if not title:
            continue
        ext = item.get("externalIds") if isinstance(item.get("externalIds"), dict) else {}
        fp = _parse_iso_date(item.get("publicationDate"))
        if fp is None and item.get("year") is not None:
            try:
                y = int(item["year"])
                if 1000 <= y <= 9999:
                    fp = date(y, 1, 1).isoformat()
            except (TypeError, ValueError):
                pass
        venue = str(item.get("venue") or "").strip()
        if not venue and isinstance(item.get("journal"), dict):
            venue = str(item["journal"].get("name") or "").strip()
        authors = [
            name
            for a_obj in item.get("authors") or []
            if isinstance(a_obj, dict) and (name := " ".join(str(a_obj.get("name") or "").split()))
        ]
        cites = None
        if item.get("citationCount") is not None:
            try:
                cites = int(item["citationCount"])
            except (TypeError, ValueError):
                pass
        abs_raw = item.get("abstract")
        paper: dict[str, Any] = {
            "title": title,
            "abstract": " ".join(abs_raw.split()) if isinstance(abs_raw, str) and abs_raw.strip() else None,
            "first_published": fp,
            "authors": authors,
            "doi": normalize_doi(str(ext.get("DOI") or ext.get("doi") or "") or None),
            "arxiv_id": strip_arxiv_version(str(ext.get("ArXiv") or ext.get("arxiv") or "") or None),
            "pmid": normalize_pmid(str(ext.get("PubMed") or ext.get("pubmed") or ext.get("PMID") or "") or None),
            "openalex_id": None,
            "s2_id": str(item.get("paperId") or "").strip() or None,
            "venue": " ".join(venue.split()) or None,
            "citation_count": cites,
            "source": "semantic_scholar",
        }
        paper["id"] = canonical_paper_id(paper)
        out.append(paper)
    tok = payload.get("token")
    return out, str(tok) if out and isinstance(tok, str) and tok.strip() else None


def search_semantic_scholar(
    query: str,
    max_results: int,
    year_from: int | None,
    year_to: int | None,
    fetcher: Fetcher,
    api_key: str | None = None,
) -> list[dict[str, Any]]:
    fields = "paperId,externalIds,title,abstract,authors,venue,publicationDate,year,citationCount,journal"
    headers = {"Accept": "application/json", **({"x-api-key": api_key} if api_key else {})}
    papers: list[dict[str, Any]] = []
    token: str | None = None
    while len(papers) < max_results:
        params: dict[str, Any] = {"query": query.strip(), "fields": fields}
        if year_from is not None or year_to is not None:
            from_s = f"{year_from}-01-01" if year_from is not None else ""
            to_s = f"{year_to}-12-31" if year_to is not None else ""
            params["publicationDateOrYear"] = f"{from_s}:{to_s}"
        if token:
            params["token"] = token
        raw = fetcher(_with_params("https://api.semanticscholar.org/graph/v1/paper/search/bulk", params), headers, 30.0)
        page, token = parse_s2_json(json.loads(raw.decode("utf-8")))
        if not page:
            break
        papers.extend(page)
        if not token:
            break
    return papers[:max_results]


# ---------------------------------------------------------------- dedup & merge


class _UnionFind:
    def __init__(self, size: int) -> None:
        self._parent = list(range(size))

    def find(self, idx: int) -> int:
        root = idx
        while self._parent[root] != root:
            root = self._parent[root]
        curr = idx
        while curr != root:
            nxt = self._parent[curr]
            self._parent[curr] = root
            curr = nxt
        return root

    def union(self, a: int, b: int) -> None:
        ra, rb = self.find(a), self.find(b)
        if ra != rb:
            if ra < rb:
                self._parent[rb] = ra
            else:
                self._parent[ra] = rb


def _extract_sources(source: Any) -> list[str]:
    if not source or source == "unknown":
        return []
    return [s.strip() for s in str(source).split(",") if s.strip() and s.strip() != "unknown"]


def _primary_source(source: Any) -> str:
    parts = _extract_sources(source)
    return max(parts, key=lambda s: VENUE_AUTHORITY.get(s, 0)) if parts else "unknown"


def _merge_cluster(records: Sequence[dict[str, Any]]) -> dict[str, Any]:
    best_title = max(
        records,
        key=lambda r: (
            1 if str(r.get("title") or "").strip() else 0,
            VENUE_AUTHORITY.get(_primary_source(r.get("source")), 0),
            len(str(r.get("title") or "").strip()),
        ),
    )
    title = str(best_title.get("title") or "").strip()

    dated = [r for r in records if r.get("first_published")]
    first_published = None
    if dated:
        earliest = min(
            dated,
            key=lambda r: (
                str(r["first_published"]),
                -DATE_TIEBREAK_PRIORITY.get(_primary_source(r.get("source")), 0),
            ),
        )
        first_published = str(earliest["first_published"])

    abs_cands = [
        (
            len(cleaned),
            max((ABSTRACT_TIEBREAK_PRIORITY.get(s, 0) for s in _extract_sources(r.get("source"))), default=0),
            cleaned,
        )
        for r in records
        if isinstance(r.get("abstract"), str) and (cleaned := r["abstract"].strip())
    ]
    abstract = max(abs_cands, key=lambda x: (x[0], x[1]))[2] if abs_cands else None

    venue_cands = [
        (VENUE_AUTHORITY.get(_primary_source(r.get("source")), 0), len(cleaned), cleaned)
        for r in records
        if isinstance(r.get("venue"), str) and (cleaned := r["venue"].strip())
    ]
    venue = max(venue_cands, key=lambda x: (x[0], x[1]))[2] if venue_cands else None

    cites = [int(r["citation_count"]) for r in records if r.get("citation_count") is not None]
    citation_count = max(cites) if cites else None

    authors_cands = [r for r in records if r.get("authors")]
    authors: list[str] = []
    if authors_cands:
        best_a = max(
            authors_cands,
            key=lambda r: (len(r["authors"]), VENUE_AUTHORITY.get(_primary_source(r.get("source")), 0)),
        )
        authors = [str(a).strip() for a in best_a["authors"] if str(a).strip()]

    by_auth = sorted(records, key=lambda r: -VENUE_AUTHORITY.get(_primary_source(r.get("source")), 0))
    doi = next((d for r in by_auth if (d := normalize_doi(r.get("doi")))), None)
    arxiv_id = next(
        (a for r in sorted(records, key=lambda x: 0 if _primary_source(x.get("source")) == "arxiv" else 1) if (a := strip_arxiv_version(r.get("arxiv_id")))),
        None,
    )
    pmid = next(
        (p for r in sorted(records, key=lambda x: 0 if _primary_source(x.get("source")) == "pubmed" else 1) if (p := normalize_pmid(r.get("pmid")))),
        None,
    )
    openalex_id = next((o for r in records if (o := normalize_openalex_id(r.get("openalex_id")))), None)
    s2_id = next((str(r["s2_id"]).strip() for r in records if r.get("s2_id") and str(r["s2_id"]).strip()), None)

    sources = sorted({s for r in records for s in _extract_sources(r.get("source"))})
    rank_hints = [int(r["_src_rank"]) for r in records if isinstance(r.get("_src_rank"), int)]
    merged: dict[str, Any] = {
        "title": title,
        "abstract": abstract,
        "first_published": first_published,
        "authors": authors,
        "doi": doi,
        "arxiv_id": arxiv_id,
        "pmid": pmid,
        "openalex_id": openalex_id,
        "s2_id": s2_id,
        "venue": venue,
        "citation_count": citation_count,
        "source": ",".join(sources) if sources else "unknown",
    }
    if rank_hints:
        merged["_src_ranks"] = rank_hints
    hits: dict[str, int] = {}
    for r in records:
        for q, n in (r.get("hits") or {}).items():
            hits[q] = min(n, hits.get(q, n))
    if hits:
        merged["hits"] = hits
    merged["id"] = canonical_paper_id(merged)
    return merged


def dedup_and_merge(papers: Sequence[Mapping[str, Any]]) -> list[dict[str, Any]]:
    """Deduplicate and merge papers across sources by DOI -> arXiv ID -> PMID -> (title_hash, surname, year+-1)."""
    if not papers:
        return []
    recs = [dict(p) for p in papers]
    uf = _UnionFind(len(recs))

    doi_idx: dict[str, int] = {}
    arxiv_idx: dict[str, int] = {}
    pmid_idx: dict[str, int] = {}
    fuzzy_buckets: dict[tuple[str, str], list[tuple[int, int]]] = defaultdict(list)

    for i, r in enumerate(recs):
        if doi := normalize_doi(r.get("doi")):
            if doi in doi_idx:
                uf.union(doi_idx[doi], i)
            else:
                doi_idx[doi] = i
        if aid := strip_arxiv_version(r.get("arxiv_id")):
            if aid in arxiv_idx:
                uf.union(arxiv_idx[aid], i)
            else:
                arxiv_idx[aid] = i
        if pmid := normalize_pmid(r.get("pmid")):
            if pmid in pmid_idx:
                uf.union(pmid_idx[pmid], i)
            else:
                pmid_idx[pmid] = i
        norm_t = normalize_title(str(r.get("title") or ""))
        surname = extract_first_author_surname(r.get("authors") or [])
        year = _year_of(r.get("first_published"))
        if norm_t and surname and year is not None:
            fuzzy_buckets[(compute_title_hash(norm_t), surname)].append((i, year))

    for bucket in fuzzy_buckets.values():
        if len(bucket) < 2:
            continue
        for a in range(len(bucket)):
            ia, ya = bucket[a]
            for b in range(a + 1, len(bucket)):
                ib, yb = bucket[b]
                if abs(ya - yb) <= 1:
                    uf.union(ia, ib)

    clusters: dict[int, list[dict[str, Any]]] = defaultdict(list)
    order: list[int] = []
    for i, r in enumerate(recs):
        root = uf.find(i)
        if root not in clusters:
            order.append(root)
        clusters[root].append(r)

    return [_merge_cluster(clusters[root]) for root in order]


# ---------------------------------------------------------------- BM25 + RRF ranking


def _tokens(text: str) -> list[str]:
    return [t for t in re.findall(r"\w+", fold(text)) if len(t) >= 2]


def rank_papers(papers: list[dict[str, Any]], query: str) -> list[dict[str, Any]]:
    """Rank deduplicated papers by BM25 (title 2.5x + abstract 1.0x) fused with multi-source RRF."""
    if not papers:
        return []
    q_terms = list(dict.fromkeys(_tokens(query)))
    n_docs = len(papers)
    title_toks = [_tokens(str(p.get("title") or "")) for p in papers]
    abs_toks = [_tokens(str(p.get("abstract") or "")) for p in papers]

    def bm25_scores(docs: list[list[str]], k1: float = 1.5, b: float = 0.75) -> list[float]:
        if not q_terms:
            return [0.0] * n_docs
        df: Counter[str] = Counter()
        for toks in docs:
            df.update(set(toks))
        avgdl = sum(len(t) for t in docs) / max(1, n_docs)
        scores: list[float] = []
        for toks in docs:
            dl = len(toks)
            tf = Counter(toks)
            s = 0.0
            for term in q_terms:
                f = tf.get(term, 0)
                if f == 0:
                    continue
                idf = math.log(1.0 + (n_docs - df[term] + 0.5) / (df[term] + 0.5))
                s += idf * (f * (k1 + 1.0)) / (f + k1 * (1.0 - b + b * dl / max(1.0, avgdl)))
            scores.append(s)
        return scores

    t_scores = bm25_scores(title_toks)
    a_scores = bm25_scores(abs_toks)
    lex_scores = [2.5 * t + a for t, a in zip(t_scores, a_scores, strict=True)]
    lex_order = sorted(range(n_docs), key=lambda i: -lex_scores[i])
    lex_rank = {idx: rank + 1 for rank, idx in enumerate(lex_order)}

    fused: list[tuple[float, int]] = []
    for i, p in enumerate(papers):
        rrf = (1.5 / (60.0 + lex_rank[i])) if lex_scores[i] > 0 else 0.0
        for sr in p.pop("_src_ranks", []):
            rrf += 1.0 / (60.0 + sr)
        if p.get("abstract"):
            rrf += 0.002
        fused.append((rrf, i))

    fused.sort(key=lambda x: (-x[0], -(papers[x[1]].get("citation_count") or 0)))
    return [papers[i] for _, i in fused]


# ---------------------------------------------------------------- orchestrator


def parse_sources_arg(sources_csv: str | None) -> list[str]:
    if not sources_csv:
        return list(ALL_SOURCES)
    out: list[str] = []
    for raw in sources_csv.split(","):
        key = SOURCE_ALIASES.get(raw.strip().lower())
        if not key:
            raise ValueError(f"unknown source {raw!r}; choose from {', '.join(ALL_SOURCES)}")
        if key not in out:
            out.append(key)
    return out


def direct_search(
    query: str,
    max_papers: int = 300,
    year_from: int | None = None,
    year_to: int | None = None,
    sources: Sequence[str] = ALL_SOURCES,
    fetcher_obj: RateLimitedFetcher | None = None,
) -> tuple[list[dict[str, Any]], dict[str, int], dict[str, str]]:
    """Query scholarly APIs directly (no arxivLM server), deduplicate/merge, and rank via BM25+RRF."""
    client = fetcher_obj or RateLimitedFetcher()
    per_source = max(25, min(200, int(math.ceil(max_papers * 1.4 / max(1, len(sources))))))

    def run_one(src: str) -> list[dict[str, Any]]:
        fn: Fetcher = lambda url, hdrs, timeout: client.get(src, url, hdrs, timeout)  # noqa: E731
        if src == "arxiv":
            rows = search_arxiv(query, per_source, year_from, year_to, fn)
        elif src == "openalex":
            rows = search_openalex(
                query,
                per_source,
                year_from,
                year_to,
                fn,
                mailto=client.mailto,
                api_key=os.environ.get("OPENALEX_API_KEY") or os.environ.get("ARXIVLM_OPENALEX_API_KEY"),
            )
        elif src == "crossref":
            rows = search_crossref(query, per_source, year_from, year_to, fn, mailto=client.mailto)
        elif src == "pubmed":
            rows = search_pubmed(
                query,
                per_source,
                year_from,
                year_to,
                fn,
                api_key=os.environ.get("NCBI_API_KEY") or os.environ.get("ARXIVLM_NCBI_API_KEY"),
            )
        elif src == "semantic_scholar":
            rows = search_semantic_scholar(
                query,
                per_source,
                year_from,
                year_to,
                fn,
                api_key=os.environ.get("S2_API_KEY") or os.environ.get("ARXIVLM_S2_API_KEY"),
            )
        else:
            raise ValueError(f"unsupported source: {src}")
        for idx, r in enumerate(rows, 1):
            r["_src_rank"] = idx
        return rows

    all_raw: list[dict[str, Any]] = []
    counts: dict[str, int] = {}
    failed: dict[str, str] = {}
    with ThreadPoolExecutor(max_workers=len(sources)) as pool:
        futs = {pool.submit(run_one, s): s for s in sources}
        for fut in as_completed(futs):
            src = futs[fut]
            try:
                rows = fut.result()
                counts[src] = len(rows)
                all_raw.extend(rows)
            except Exception as exc:  # noqa: BLE001
                failed[src] = str(exc)

    merged = dedup_and_merge(all_raw)
    ranked = rank_papers(merged, query)[:max_papers]
    for p in ranked:
        p.pop("_src_rank", None)
        p.pop("_src_ranks", None)
    return ranked, counts, failed


# ---------------------------------------------------------------- BibTeX / RIS import


def _strip_bib_braces(val: str) -> str:
    s = val.strip()
    while len(s) >= 2 and ((s[0] == "{" and s[-1] == "}") or (s[0] == '"' and s[-1] == '"')):
        s = s[1:-1].strip()
    s = re.sub(r"[{}]", "", s)
    return " ".join(s.split())


def parse_bibtex(text: str) -> list[dict[str, Any]]:
    """Parse standard BibTeX entries (.bib) into normalized literature.jsonl records."""
    entries: list[dict[str, Any]] = []
    pos, n = 0, len(text)
    while pos < n:
        at = text.find("@", pos)
        if at == -1:
            break
        brace = text.find("{", at)
        if brace == -1:
            break
        entry_type = text[at + 1 : brace].strip().lower()
        if entry_type in ("comment", "preamble", "string"):
            pos = brace + 1
            continue
        depth, i = 1, brace + 1
        while i < n and depth > 0:
            if text[i] == "{":
                depth += 1
            elif text[i] == "}":
                depth -= 1
            i += 1
        body = text[brace + 1 : i - 1]
        pos = i
        comma = body.find(",")
        if comma == -1:
            continue
        fields_str = body[comma + 1 :]
        fields: dict[str, str] = {}
        fi, fn = 0, len(fields_str)
        while fi < fn:
            while fi < fn and fields_str[fi] in " \t\r\n,":
                fi += 1
            eq = fields_str.find("=", fi)
            if eq == -1:
                break
            key = fields_str[fi:eq].strip().lower()
            vi = eq + 1
            while vi < fn and fields_str[vi] in " \t\r\n":
                vi += 1
            if vi >= fn:
                break
            if fields_str[vi] == "{":
                d, vj = 1, vi + 1
                while vj < fn and d > 0:
                    if fields_str[vj] == "{":
                        d += 1
                    elif fields_str[vj] == "}":
                        d -= 1
                    vj += 1
                val = fields_str[vi:vj]
                fi = vj
            elif fields_str[vi] == '"':
                vj = vi + 1
                while vj < fn and not (fields_str[vj] == '"' and fields_str[vj - 1] != "\\"):
                    vj += 1
                val = fields_str[vi : vj + 1]
                fi = vj + 1
            else:
                vj = vi
                while vj < fn and fields_str[vj] not in ",\r\n":
                    vj += 1
                val = fields_str[vi:vj]
                fi = vj
            fields[key] = _strip_bib_braces(val)

        title = fields.get("title", "").strip()
        if not title:
            continue
        raw_authors = fields.get("author", "")
        authors = []
        for a in re.split(r"\s+and\s+", raw_authors, flags=re.IGNORECASE):
            a = a.strip()
            if not a:
                continue
            if "," in a:
                last, first = [x.strip() for x in a.split(",", 1)]
                a = f"{first} {last}".strip()
            authors.append(a)
        year_m = _YEAR_RE.search(fields.get("year", "") or fields.get("date", ""))
        fp = f"{year_m.group(1)}-01-01" if year_m else None
        arxiv_id = None
        if "arxiv" in fields.get("archiveprefix", "").lower() or "arxiv" in fields.get("eprinttype", "").lower():
            arxiv_id = strip_arxiv_version(fields.get("eprint"))
        elif "arxiv" in fields.get("journal", "").lower():
            arxiv_id = strip_arxiv_version(fields.get("eprint"))
        paper: dict[str, Any] = {
            "title": title,
            "abstract": fields.get("abstract") or None,
            "first_published": fp,
            "authors": authors,
            "doi": normalize_doi(fields.get("doi")),
            "arxiv_id": arxiv_id,
            "pmid": normalize_pmid(fields.get("pmid")),
            "openalex_id": None,
            "s2_id": None,
            "venue": fields.get("journal") or fields.get("booktitle") or fields.get("publisher") or None,
            "citation_count": None,
            "source": "import",
        }
        paper["id"] = canonical_paper_id(paper)
        entries.append(paper)
    return entries


def parse_ris(text: str) -> list[dict[str, Any]]:
    """Parse RIS bibliographic exports (Zotero/EndNote/Scopus/WoS) into literature.jsonl records."""
    entries: list[dict[str, Any]] = []
    cur: dict[str, list[str]] = defaultdict(list)
    last_tag: str | None = None

    def flush() -> None:
        if not cur:
            return
        title = " ".join((cur.get("TI") or cur.get("T1") or [""])[0].split())
        if not title:
            cur.clear()
            return
        authors: list[str] = []
        for raw_a in cur.get("AU", []) + cur.get("A1", []):
            a = raw_a.strip()
            if "," in a:
                last, first = [x.strip() for x in a.split(",", 1)]
                a = f"{first} {last}".strip()
            if a and a not in authors:
                authors.append(a)
        abstract = " ".join(" ".join(cur.get("AB", []) or cur.get("N2", [])).split()) or None
        venue = (cur.get("JF") or cur.get("JO") or cur.get("T2") or [None])[0]
        raw_date = (cur.get("PY") or cur.get("Y1") or cur.get("DA") or [""])[0]
        ym = _YEAR_RE.search(raw_date)
        fp = f"{ym.group(1)}-01-01" if ym else None
        doi = normalize_doi((cur.get("DO") or [None])[0])
        pmid = None
        for an in cur.get("AN", []) + cur.get("PM", []):
            if an.strip().isdigit():
                pmid = an.strip()
                break
        paper: dict[str, Any] = {
            "title": title,
            "abstract": abstract,
            "first_published": fp,
            "authors": authors,
            "doi": doi,
            "arxiv_id": None,
            "pmid": pmid,
            "openalex_id": None,
            "s2_id": None,
            "venue": venue.strip() if isinstance(venue, str) and venue.strip() else None,
            "citation_count": None,
            "source": "import",
        }
        paper["id"] = canonical_paper_id(paper)
        entries.append(paper)
        cur.clear()

    for line in text.splitlines():
        m = re.match(r"^([A-Z0-9]{2})\s{1,2}-\s?(.*)$", line)
        if m:
            tag, val = m.group(1), m.group(2).strip()
            if tag == "ER":
                flush()
                last_tag = None
            else:
                cur[tag].append(val)
                last_tag = tag
        elif last_tag and line.strip():
            cur[last_tag][-1] = f"{cur[last_tag][-1]} {line.strip()}"
    flush()
    return entries


def parse_import_file(path: Path) -> list[dict[str, Any]]:
    text = path.read_text(encoding="utf-8", errors="replace")
    suf = path.suffix.lower()
    if suf == ".bib":
        return parse_bibtex(text)
    if suf == ".ris":
        return parse_ris(text)
    if suf == ".jsonl":
        out = []
        for line in text.splitlines():
            if line.strip():
                obj = json.loads(line)
                if isinstance(obj, dict) and obj.get("title"):
                    obj.setdefault("source", "import")
                    obj["id"] = obj.get("id") or canonical_paper_id(obj)
                    out.append(obj)
        return out
    raise ValueError(f"unsupported import format {suf!r}; use .bib, .ris, or .jsonl")


# ---------------------------------------------------------------- online ref lookup fallbacks


def lookup_openalex_by_title(title: str, fetcher: Fetcher | None = None) -> dict[str, Any] | None:
    """Resolve a paper by title on OpenAlex when Crossref has no DOI match."""
    client = RateLimitedFetcher()
    fn: Fetcher = fetcher or (lambda url, hdrs, timeout: client.get("openalex", url, hdrs, timeout))
    params: dict[str, Any] = {
        "search": title.strip(),
        "per-page": 3,
        "select": "id,doi,title,publication_year,ids,authorships,primary_location",
    }
    if client.mailto:
        params["mailto"] = client.mailto
    raw = fn(_with_params("https://api.openalex.org/works", params), {"Accept": "application/json"}, 20.0)
    papers, _ = parse_openalex_json(json.loads(raw.decode("utf-8")))
    return papers[0] if papers else None


def lookup_s2_by_title(title: str, fetcher: Fetcher | None = None) -> dict[str, Any] | None:
    """Resolve a paper by title on Semantic Scholar when Crossref & OpenAlex miss it."""
    client = RateLimitedFetcher()
    fn: Fetcher = fetcher or (lambda url, hdrs, timeout: client.get("semantic_scholar", url, hdrs, timeout))
    api_key = os.environ.get("S2_API_KEY") or os.environ.get("ARXIVLM_S2_API_KEY")
    headers = {"Accept": "application/json", **({"x-api-key": api_key} if api_key else {})}
    params = {
        "query": title.strip(),
        "limit": 3,
        "fields": "paperId,externalIds,title,authors,venue,publicationDate,year,citationCount,journal",
    }
    raw = fn(_with_params("https://api.semanticscholar.org/graph/v1/paper/search", params), headers, 20.0)
    papers, _ = parse_s2_json(json.loads(raw.decode("utf-8")))
    return papers[0] if papers else None

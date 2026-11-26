"""Free academic API clients with retry, timeout and graceful-degradation support."""

from __future__ import annotations

import asyncio
import logging
import re
import time
from dataclasses import dataclass, field
from typing import Any, Optional

import httpx

from app.paperdiff.config import Settings, get_settings
from app.paperdiff.utils.text import clean_text, normalize_doi, safe_url, strip_markup

logger = logging.getLogger(__name__)

USER_AGENT = "PaperDiffBackend/1.0 (research discovery; contact via PAPERDIFF_CONTACT_EMAIL)"


class AcademicAPIError(RuntimeError):
    def __init__(self, source: str, message: str, status_code: int | None = None) -> None:
        super().__init__(message)
        self.source = source
        self.status_code = status_code


@dataclass
class RawPaper:
    source: str
    title: str
    authors: list[str] = field(default_factory=list)
    abstract: str = ""
    year: Optional[int] = None
    doi: Optional[str] = None
    venue: Optional[str] = None
    url: Optional[str] = None
    pdf_url: Optional[str] = None
    citation_count: Optional[int] = None
    identifiers: dict[str, str] = field(default_factory=dict)


class AcademicClient:
    """Async client for Semantic Scholar, OpenAlex and Crossref."""

    def __init__(self, settings: Settings | None = None) -> None:
        self.settings = settings or get_settings()
        self._cache: dict[tuple[Any, ...], tuple[float, Any]] = {}

    async def search_semantic_scholar(self, query: str, limit: int) -> list[RawPaper]:
        params: dict[str, Any] = {
            "query": query,
            "limit": min(limit, 100),
            "fields": ",".join(
                [
                    "paperId", "title", "abstract", "year", "authors", "externalIds",
                    "venue", "publicationVenue", "url", "openAccessPdf", "citationCount",
                ]
            ),
        }
        headers = {}
        if self.settings.semantic_scholar_key:
            headers["x-api-key"] = self.settings.semantic_scholar_key
        payload = await self._request_json(
            "semantic_scholar", self.settings.semantic_scholar_url, params, headers
        )
        results = []
        for item in payload.get("data") or []:
            if not isinstance(item, dict) or not item.get("title"):
                continue
            external = item.get("externalIds") or {}
            venue = item.get("venue") or (item.get("publicationVenue") or {}).get("name")
            results.append(
                RawPaper(
                    source="semantic_scholar",
                    title=clean_text(item["title"]),
                    authors=[clean_text(a.get("name")) for a in item.get("authors") or [] if a.get("name")],
                    abstract=clean_text(item.get("abstract")),
                    year=_safe_year(item.get("year")),
                    doi=normalize_doi(external.get("DOI")),
                    venue=clean_text(venue) or None,
                    url=safe_url(item.get("url")),
                    pdf_url=safe_url((item.get("openAccessPdf") or {}).get("url")),
                    citation_count=_safe_int(item.get("citationCount")),
                    identifiers=_compact(
                        {
                            "semantic_scholar_id": item.get("paperId"),
                            "doi": normalize_doi(external.get("DOI")),
                            "arxiv_id": external.get("ArXiv"),
                            "pubmed_id": str(external.get("PubMed") or "") or None,
                        }
                    ),
                )
            )
        return results

    async def search_openalex(
        self, query: str, limit: int, year_from: int | None = None
    ) -> list[RawPaper]:
        params: dict[str, Any] = {"search": query, "per-page": min(limit, 100)}
        if self.settings.contact_email:
            params["mailto"] = self.settings.contact_email
        if year_from:
            params["filter"] = f"from_publication_date:{year_from}-01-01"
        payload = await self._request_json("openalex", self.settings.openalex_url, params, {})
        results = []
        for item in payload.get("results") or []:
            if not isinstance(item, dict) or not item.get("title"):
                continue
            location = item.get("primary_location") or {}
            oa = item.get("best_oa_location") or {}
            source = location.get("source") or {}
            results.append(
                RawPaper(
                    source="openalex",
                    title=clean_text(item["title"]),
                    authors=[
                        clean_text((a.get("author") or {}).get("display_name"))
                        for a in item.get("authorships") or []
                        if (a.get("author") or {}).get("display_name")
                    ],
                    abstract=clean_text(_invert_abstract(item.get("abstract_inverted_index"))),
                    year=_safe_year(item.get("publication_year")),
                    doi=normalize_doi(item.get("doi")),
                    venue=clean_text(source.get("display_name")) or None,
                    url=safe_url(item.get("doi") or location.get("landing_page_url") or oa.get("landing_page_url") or item.get("id")),
                    pdf_url=safe_url(oa.get("pdf_url")),
                    citation_count=_safe_int(item.get("cited_by_count")),
                    identifiers=_compact(
                        {
                            "openalex_id": str(item.get("id") or "").rsplit("/", 1)[-1] or None,
                            "doi": normalize_doi(item.get("doi")),
                        }
                    ),
                )
            )
        return results

    async def search_crossref(
        self, query: str, limit: int, year_from: int | None = None
    ) -> list[RawPaper]:
        params: dict[str, Any] = {
            "query.bibliographic": query,
            "rows": min(limit, 100),
            "select": "DOI,title,author,abstract,issued,container-title,URL,is-referenced-by-count,type",
        }
        if self.settings.contact_email:
            params["mailto"] = self.settings.contact_email
        if year_from:
            params["filter"] = f"from-pub-date:{year_from}-01-01"
        payload = await self._request_json("crossref", self.settings.crossref_url, params, {})
        results = []
        for item in (payload.get("message") or {}).get("items") or []:
            if not isinstance(item, dict):
                continue
            titles = item.get("title") or []
            title = clean_text(titles[0] if titles else "")
            if not title:
                continue
            authors = [
                clean_text(" ".join(filter(None, [a.get("given"), a.get("family")])))
                for a in item.get("author") or []
                if a.get("given") or a.get("family")
            ]
            results.append(
                RawPaper(
                    source="crossref",
                    title=title,
                    authors=authors,
                    abstract=clean_text(strip_markup(item.get("abstract"))),
                    year=_safe_year(_crossref_year(item)),
                    doi=normalize_doi(item.get("DOI")),
                    venue=clean_text((item.get("container-title") or [None])[0]) or None,
                    url=safe_url(item.get("URL")) or (
                        f"https://doi.org/{item['DOI']}" if item.get("DOI") else None
                    ),
                    citation_count=_safe_int(item.get("is-referenced-by-count")),
                    identifiers=_compact({"doi": normalize_doi(item.get("DOI"))}),
                )
            )
        return results

    async def _request_json(
        self,
        source: str,
        url: str,
        params: dict[str, Any],
        headers: dict[str, str],
    ) -> dict[str, Any]:
        cache_key = (source, url, tuple(sorted(params.items(), key=lambda kv: str(kv[0]))))
        cached = self._cache.get(cache_key)
        if cached and cached[0] > time.monotonic():
            logger.debug("Cache hit for %s", source)
            return cached[1]

        request_headers = {"User-Agent": USER_AGENT, "Accept": "application/json", **headers}
        last_error = "unknown error"
        for attempt in range(self.settings.http_retries + 1):
            try:
                async with httpx.AsyncClient(timeout=self.settings.http_timeout) as client:
                    response = await client.get(url, params=params, headers=request_headers)
                if response.status_code == 429 or 500 <= response.status_code < 600:
                    last_error = f"HTTP {response.status_code}"
                    if attempt >= self.settings.http_retries:
                        break
                    delay = _retry_delay(response.headers.get("retry-after"), attempt)
                    logger.warning("%s rate limited/unavailable (%s); retrying in %.1fs", source, last_error, delay)
                    await asyncio.sleep(delay)
                    continue
                response.raise_for_status()
                payload = response.json()
                if not isinstance(payload, dict):
                    raise ValueError("unexpected JSON payload")
                self._cache[cache_key] = (time.monotonic() + self.settings.cache_ttl_seconds, payload)
                return payload
            except (httpx.HTTPError, ValueError) as exc:
                last_error = f"{type(exc).__name__}: {exc}"
                if attempt >= self.settings.http_retries:
                    break
                await asyncio.sleep(0.5 * (2**attempt))
        status_code = None
        if last_error.startswith("HTTP "):
            try:
                status_code = int(last_error.split()[1])
            except (IndexError, ValueError):
                status_code = None
        raise AcademicAPIError(source, f"{source} request failed: {last_error}", status_code=status_code)


def _compact(values: dict[str, Any]) -> dict[str, str]:
    return {key: str(value) for key, value in values.items() if value not in (None, "", [])}


def _safe_year(value: Any) -> int | None:
    try:
        year = int(str(value)[:4])
        return year if 1500 <= year <= 2200 else None
    except (TypeError, ValueError):
        return None


def _safe_int(value: Any) -> int | None:
    try:
        return max(0, int(value))
    except (TypeError, ValueError):
        return None


def _crossref_year(item: dict[str, Any]) -> Any:
    issued = item.get("issued") or {}
    parts = (issued.get("date-parts") or [[None]])[0]
    return parts[0] if parts else None


def _invert_abstract(inverted: dict[str, list[int]] | None) -> str:
    if not inverted:
        return ""
    positions: list[tuple[int, str]] = []
    for word, indexes in inverted.items():
        for index in indexes or []:
            try:
                positions.append((int(index), word))
            except (TypeError, ValueError):
                continue
    positions.sort(key=lambda pair: pair[0])
    return " ".join(word for _, word in positions)


def _retry_delay(header_value: str | None, attempt: int) -> float:
    if header_value:
        try:
            return min(30.0, max(0.5, float(header_value)))
        except ValueError:
            pass
    return min(8.0, 1.0 * (2**attempt))


def clean_query(value: str) -> str:
    """Collapse whitespace and strip query-breaking control characters."""
    return re.sub(r"\s+", " ", clean_text(value))[:500]

"""Orchestrates multi-source academic search, deduplication and relevance ranking."""

from __future__ import annotations

import asyncio
import logging
import re
import time
import uuid
from difflib import SequenceMatcher
from typing import Iterable

from app.paperdiff.config import Settings, get_settings
from app.paperdiff.models.discovery import (
    DiscoveredPaper,
    DiscoveryRequest,
    DiscoveryResponse,
    PaperIdentifiers,
    SourceStatus,
)
from app.paperdiff.models.papers import PaperProfile
from app.paperdiff.services.academic.clients import AcademicAPIError, AcademicClient, RawPaper, clean_query
from app.paperdiff.services.extraction import PaperAnalyzer
from app.paperdiff.services.nlp import EmbeddingService
from app.paperdiff.services.storage import StorageService
from app.paperdiff.utils.text import (
    canonical_title,
    clean_text,
    cosine,
    jaccard,
    normalize_doi,
    summary_text,
    title_fingerprint,
    tokenize,
)

logger = logging.getLogger(__name__)

SOURCE_PRIORITY = {"semantic_scholar": 0, "openalex": 1, "crossref": 2}


def _completeness(paper: RawPaper) -> float:
    return (
        len(paper.abstract) / 1000
        + len(paper.authors) * 0.1
        + (0.5 if paper.doi else 0)
        + (0.3 if paper.url else 0)
        + (0.1 if paper.year else 0)
    )


_ARXIV_RE = re.compile(r"(?:arxiv[:\s/]*|abs/|pdf/)?\b(\d{4}\.\d{4,5})(?:v\d+)?\b", re.IGNORECASE)
_DOI_RE = re.compile(r"\b(10\.\d{4,9}/[^\s\"<>]+)", re.IGNORECASE)


def _strip_arxiv_version(value: str) -> str:
    return re.sub(r"v\d+$", "", value.strip().lower())


def _paper_arxiv_ids(paper: RawPaper) -> set[str]:
    values: set[str] = set()
    raw = paper.identifiers.get("arxiv_id")
    if raw:
        values.add(_strip_arxiv_version(str(raw)))
    for candidate in (paper.url, paper.pdf_url, paper.doi):
        if not candidate:
            continue
        if "arxiv.org" in candidate.lower() or "10.48550/arxiv" in candidate.lower():
            values.update(_strip_arxiv_version(match) for match in _ARXIV_RE.findall(candidate))
    return {value for value in values if value}


def _is_preprint(paper: RawPaper) -> bool:
    title = clean_text(paper.title).lower()
    venue = clean_text(paper.venue).lower()
    doi = (paper.doi or "").lower()
    url = f"{paper.url or ''} {paper.pdf_url or ''}".lower()
    return (
        "(preprint)" in title
        or title.endswith("preprint")
        or "preprint" in venue
        or doi.startswith("10.2196/preprints")
        or doi.startswith("10.48550/arxiv")
        or "arxiv.org" in url
    )


def _author_key_set(paper: RawPaper) -> set[str]:
    keys: set[str] = set()
    for author in paper.authors:
        cleaned = clean_text(author).lower()
        if cleaned:
            keys.add(cleaned)
            parts = cleaned.split()
            if parts:
                keys.add(parts[-1])
    return keys


def _should_merge_versions(left: RawPaper, right: RawPaper) -> bool:
    """Merge likely preprint/published versions without collapsing distinct papers."""
    left_title = canonical_title(left.title)
    right_title = canonical_title(right.title)
    if not left_title or not right_title:
        return False
    if left_title == right_title:
        return True
    if _paper_arxiv_ids(left) & _paper_arxiv_ids(right):
        return True
    ratio = SequenceMatcher(None, left_title, right_title).ratio()
    if ratio < 0.92:
        return False
    year_close = bool(left.year and right.year and abs(left.year - right.year) <= 1)
    authors = _author_key_set(left) & _author_key_set(right)
    author_overlap = jaccard(_author_key_set(left), _author_key_set(right))
    if ratio >= 0.98 and year_close:
        return True
    return bool(year_close and (authors or author_overlap >= 0.5))


def _merge_cluster(cluster: list[RawPaper]) -> RawPaper:
    def canonical_score(paper: RawPaper) -> tuple:
        return (
            0 if _is_preprint(paper) else 1,
            _completeness(paper),
            bool(paper.doi),
            len(paper.abstract),
        )

    canonical = max(cluster, key=canonical_score)
    sources: list[str] = []
    for paper in cluster:
        for source in paper.identifiers.get("sources", paper.source).split(",") + [paper.source]:
            if source and source not in sources:
                sources.append(source)
    canonical.identifiers["sources"] = ",".join(sources)

    for other in cluster:
        if other is canonical:
            continue
        for key, value in other.identifiers.items():
            if key != "sources" and value:
                canonical.identifiers.setdefault(key, value)
        for field_name in ("abstract", "doi", "year", "venue", "url", "pdf_url", "citation_count", "authors"):
            if not getattr(canonical, field_name):
                setattr(canonical, field_name, getattr(other, field_name))
    return canonical


def _uploaded_identity(profile: PaperProfile, request: DiscoveryRequest) -> tuple[str, set[str], set[str], int | None]:
    title = canonical_title(profile.title)
    arxiv_ids: set[str] = set()
    dois: set[str] = set()
    year: int | None = None
    texts = [
        request.filename or "",
        profile.source_filename or "",
        # Only inspect the document header/metadata region; full text contains
        # cited identifiers that must not be treated as the uploaded paper's own IDs.
        (request.text or "")[:1500],
        (profile.abstract or "")[:1500],
    ]
    for text in texts:
        arxiv_ids.update(_strip_arxiv_version(match) for match in _ARXIV_RE.findall(text))
        dois.update(normalize_doi(match) for match in _DOI_RE.findall(text))
    dois.discard(None)
    for arxiv_id in arxiv_ids:
        if len(arxiv_id) >= 4 and arxiv_id[:2].isdigit():
            year = 2000 + int(arxiv_id[:2])
            break
    return title, arxiv_ids, {doi for doi in dois if doi}, year


def _matches_uploaded(
    paper: RawPaper,
    uploaded_title: str,
    uploaded_arxiv: set[str],
    uploaded_dois: set[str],
    uploaded_year: int | None,
) -> bool:
    if paper.doi and normalize_doi(paper.doi) in uploaded_dois:
        return True
    if _paper_arxiv_ids(paper) & uploaded_arxiv:
        return True
    paper_title = canonical_title(paper.title)
    if uploaded_title and paper_title == uploaded_title:
        return True
    if uploaded_title and uploaded_year and paper.year:
        ratio = SequenceMatcher(None, uploaded_title, paper_title).ratio()
        if ratio >= 0.99 and abs(paper.year - uploaded_year) <= 1:
            return True
    return False


class PaperDiscoveryService:
    def __init__(
        self,
        settings: Settings | None = None,
        client: AcademicClient | None = None,
        encoder: EmbeddingService | None = None,
        storage: StorageService | None = None,
    ) -> None:
        self.settings = settings or get_settings()
        self.client = client or AcademicClient(self.settings)
        self.encoder = encoder or EmbeddingService(self.settings)
        self.storage = storage or StorageService(self.settings)

    def build_queries(self, profile: PaperProfile) -> list[str]:
        candidates = [
            " ".join(filter(None, [profile.title, profile.research_topic, " ".join(profile.keywords[:6])])),
            " ".join(filter(None, [profile.research_topic, " ".join(profile.keywords[:8])])),
            profile.title,
        ]
        queries: list[str] = []
        for candidate in candidates:
            query = clean_query(candidate)
            if len(query) >= 12 and len(tokenize(query)) >= 3 and query not in queries:
                queries.append(query)
        max_queries = max(1, self.settings.queries_per_source)
        return queries[:max_queries]

    async def discover(
        self, request: DiscoveryRequest, profile: PaperProfile | None = None
    ) -> DiscoveryResponse:
        active_profile = profile or self._profile_from_request(request)
        query_text = summary_text(active_profile, max_chars=1800)
        if len(tokenize(query_text)) < 4:
            raise ValueError("Uploaded paper must contain a title, abstract or keywords to search.")

        queries = self.build_queries(active_profile)
        if not queries:
            raise ValueError("Could not construct a research query from the uploaded paper.")

        limit = min(max(request.max_results * 2, 10), 100)
        sources = list(dict.fromkeys(request.sources)) or list(self.settings.default_sources)
        tasks = [
            self._search_source(source, queries, limit, request.year_from) for source in sources
        ]
        outcomes = await asyncio.gather(*tasks, return_exceptions=True)

        raw_papers: list[RawPaper] = []
        statuses: list[SourceStatus] = []
        for source, outcome in zip(sources, outcomes):
            if isinstance(outcome, BaseException):
                message = str(outcome)
                statuses.append(SourceStatus(source=source, ok=False, message=message))
                logger.warning("Academic source %s failed: %s", source, message)
            else:
                source_papers, status = outcome
                raw_papers.extend(source_papers)
                statuses.append(status)

        merged = self._deduplicate(raw_papers)
        merged, excluded_count = self._exclude_uploaded(merged, active_profile, request)
        ranked = self._rank(active_profile, merged)
        results = ranked[: request.max_results]

        warnings = [f"Embeddings: {warning}" for warning in self.encoder.warnings]
        for status in statuses:
            if not status.ok:
                warnings.append(f"{status.source}: {status.message}")
        if not raw_papers:
            warnings.append("No academic API returned results; check network access or API availability.")
        elif not results:
            warnings.append("Sources returned records, but none met the relevance threshold.")

        run_id = uuid.uuid4().hex
        response = DiscoveryResponse(
            run_id=run_id,
            profile=active_profile,
            results=results,
            source_status=statuses,
            warnings=warnings,
        )
        response.stored = self.storage.save(
            "discovery",
            run_id,
            {
                "run_id": run_id,
                "profile": active_profile.model_dump(mode="json"),
                "results": [item.model_dump(mode="json") for item in results],
                "source_status": [item.model_dump(mode="json") for item in statuses],
                "warnings": warnings,
            },
        )
        logger.info(
            "Discovery %s: %d raw, %d unique, %d self-excluded, %d returned from %d source(s)",
            run_id, len(raw_papers), len(merged) + excluded_count, excluded_count, len(results), len(sources),
        )
        return response

    @staticmethod
    def _profile_from_request(request: DiscoveryRequest) -> PaperProfile:
        if request.profile is not None:
            return request.profile
        if not request.text:
            raise ValueError("Provide either 'profile' or 'text'.")
        profile, warnings = PaperAnalyzer().analyze(request.text, request.filename)
        if warnings:
            logger.debug("Profile warnings: %s", warnings)
        return profile

    async def _search_source(
        self, source: str, queries: list[str], limit: int, year_from: int | None
    ) -> tuple[list[RawPaper], SourceStatus]:
        started = time.monotonic()
        collected: list[RawPaper] = []
        errors: list[str] = []
        for query in queries:
            try:
                if source == "semantic_scholar":
                    records = await self.client.search_semantic_scholar(query, limit)
                elif source == "openalex":
                    records = await self.client.search_openalex(query, limit, year_from)
                elif source == "crossref":
                    records = await self.client.search_crossref(query, limit, year_from)
                else:
                    raise AcademicAPIError(source, "unknown academic source")
                collected.extend(records)
            except Exception as exc:  # keep one source failing harmless
                errors.append(f"{type(exc).__name__}: {exc}")
                logger.warning("Query '%s' failed for %s: %s", query[:80], source, exc)
                if isinstance(exc, AcademicAPIError) and exc.status_code == 429:
                    errors.append("rate limited; remaining queries for this source skipped")
                    break
        duration_ms = int((time.monotonic() - started) * 1000)
        message = "; ".join(dict.fromkeys(errors)) if errors else None
        return collected, SourceStatus(
            source=source,
            ok=bool(collected),
            results=len(collected),
            duration_ms=duration_ms,
            message=message,
        )

    @staticmethod
    def _deduplicate(raw_papers: Iterable[RawPaper]) -> list[RawPaper]:
        papers = [paper for paper in raw_papers if clean_text(paper.title)]
        if not papers:
            return []
        parent = list(range(len(papers)))

        def find(index: int) -> int:
            while parent[index] != index:
                parent[index] = parent[parent[index]]
                index = parent[index]
            return index

        def union(left: int, right: int) -> None:
            left_root, right_root = find(left), find(right)
            if left_root != right_root:
                parent[right_root] = left_root

        def strong_keys(candidate: RawPaper) -> list[str]:
            keys: list[str] = []
            doi = normalize_doi(candidate.doi)
            if doi:
                keys.append(f"doi:{doi}")
            for arxiv_id in _paper_arxiv_ids(candidate):
                keys.append(f"arxiv:{arxiv_id}")
            for id_name in ("semantic_scholar_id", "openalex_id"):
                if candidate.identifiers.get(id_name):
                    keys.append(f"{id_name}:{candidate.identifiers[id_name]}")
            title = canonical_title(candidate.title)
            if title and len(title.split()) >= 3:
                keys.append(f"title:{title}")
            return keys

        key_to_index: dict[str, int] = {}
        for index, paper in enumerate(papers):
            for key in strong_keys(paper):
                if key in key_to_index:
                    union(index, key_to_index[key])
                else:
                    key_to_index[key] = index

        # Version-aware fuzzy merge: requires very high title similarity plus
        # arXiv/author/year evidence, not title similarity alone.
        for left in range(len(papers)):
            for right in range(left + 1, len(papers)):
                if find(left) != find(right) and _should_merge_versions(papers[left], papers[right]):
                    union(left, right)

        clusters: dict[int, list[RawPaper]] = {}
        for index, paper in enumerate(papers):
            clusters.setdefault(find(index), []).append(paper)
        return [_merge_cluster(cluster) for cluster in clusters.values()]

    @staticmethod
    def _exclude_uploaded(
        papers: list[RawPaper], profile: PaperProfile, request: DiscoveryRequest
    ) -> tuple[list[RawPaper], int]:
        uploaded_title, uploaded_arxiv, uploaded_dois, uploaded_year = _uploaded_identity(profile, request)
        if not uploaded_title and not uploaded_arxiv and not uploaded_dois:
            return papers, 0
        kept: list[RawPaper] = []
        excluded = 0
        for paper in papers:
            if _matches_uploaded(paper, uploaded_title, uploaded_arxiv, uploaded_dois, uploaded_year):
                excluded += 1
            else:
                kept.append(paper)
        if excluded:
            logger.info("Self-exclusion removed %d record(s) matching the uploaded paper", excluded)
        return kept, excluded

    def _rank(self, profile: PaperProfile, papers: list[RawPaper]) -> list[DiscoveredPaper]:
        if not papers:
            return []
        query_text = summary_text(profile, max_chars=1200)
        documents = [query_text] + [
            " ".join(filter(None, [paper.title, paper.abstract, " ".join(paper.authors[:3])]))
            for paper in papers
        ]
        vectors = self.encoder.encode(documents)
        query_vector = vectors[0] if vectors else {}
        query_terms = set(tokenize(query_text))
        title_terms = set(tokenize(f"{profile.title} {' '.join(profile.keywords)}"))
        current_year = time.localtime().tm_year
        source_order = {name: index for index, name in enumerate(SOURCE_PRIORITY)}
        ranked: list[DiscoveredPaper] = []

        for index, paper in enumerate(papers):
            vector = vectors[index + 1] if len(vectors) > index + 1 else {}
            semantic = cosine(query_vector, vector)
            paper_terms = set(tokenize(f"{paper.title} {paper.abstract}"))
            keyword = jaccard(query_terms, paper_terms)
            title_overlap = jaccard(title_terms, set(tokenize(paper.title)))
            matched = sorted(query_terms & paper_terms)[:12]
            recency = self._recency(paper.year, current_year)
            quality = (0.5 if paper.doi else 0.0) + min(0.5, (paper.citation_count or 0) / 1000)
            breakdown = {
                "semantic": round(semantic, 4),
                "keyword": round(keyword, 4),
                "title": round(title_overlap, 4),
                "recency": round(recency, 4),
                "quality": round(quality, 4),
            }
            score = (
                0.42 * semantic + 0.30 * keyword + 0.18 * title_overlap
                + 0.07 * recency + 0.03 * quality
            )
            if keyword == 0 and semantic < 0.05:
                continue
            identifiers = PaperIdentifiers(
                **{
                    key: value
                    for key, value in paper.identifiers.items()
                    if key in PaperIdentifiers.model_fields and value
                }
            )
            identifiers.doi = identifiers.doi or paper.doi
            sources = [
                item for item in paper.identifiers.get("sources", paper.source).split(",") if item
            ]
            primary = min(sources, key=lambda item: source_order.get(item, 99)) if sources else paper.source
            ranked.append(
                DiscoveredPaper(
                    id=f"paper:{paper.doi or paper.identifiers.get('semantic_scholar_id') or paper.identifiers.get('openalex_id') or title_fingerprint(paper.title)}",
                    title=paper.title,
                    authors=paper.authors[:20],
                    abstract=paper.abstract[:4000],
                    year=paper.year,
                    doi=paper.doi,
                    venue=paper.venue,
                    url=paper.url,
                    pdf_url=paper.pdf_url,
                    source=primary,  # type: ignore[arg-type]
                    sources=sources or [paper.source],
                    identifiers=identifiers,
                    relevance_score=round(min(1.0, score), 4),
                    score_breakdown=breakdown,
                    matched_terms=matched,
                    citation_count=paper.citation_count,
                )
            )
        ranked.sort(
            key=lambda item: (-item.relevance_score, item.year or 0, item.title.lower())
        )
        return ranked

    @staticmethod
    def _recency(year: int | None, current_year: int) -> float:
        if not year or year > current_year + 1:
            return 0.2
        age = current_year - year
        return 1.0 if age <= 3 else max(0.0, 1.0 - age / 30.0)

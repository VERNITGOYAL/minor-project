

from __future__ import annotations

from typing import Literal, Optional

from pydantic import BaseModel, Field

from app.paperdiff.models.papers import PaperProfile

SourceName = Literal["semantic_scholar", "openalex", "crossref"]


class PaperIdentifiers(BaseModel):
    doi: Optional[str] = None
    semantic_scholar_id: Optional[str] = None
    openalex_id: Optional[str] = None
    arxiv_id: Optional[str] = None
    pubmed_id: Optional[str] = None


class DiscoveredPaper(BaseModel):
    id: str
    title: str
    authors: list[str] = Field(default_factory=list)
    abstract: str = ""
    year: Optional[int] = None
    doi: Optional[str] = None
    venue: Optional[str] = None
    url: Optional[str] = None
    pdf_url: Optional[str] = None
    source: SourceName
    sources: list[str] = Field(default_factory=list)
    identifiers: PaperIdentifiers = Field(default_factory=PaperIdentifiers)
    relevance_score: float = 0.0
    score_breakdown: dict[str, float] = Field(default_factory=dict)
    matched_terms: list[str] = Field(default_factory=list)
    citation_count: Optional[int] = None


class SourceStatus(BaseModel):
    source: str
    ok: bool
    results: int = 0
    duration_ms: int = 0
    message: Optional[str] = None


class DiscoveryRequest(BaseModel):
    profile: Optional[PaperProfile] = None
    text: Optional[str] = Field(default=None, description="Raw paper text; parsed when profile is omitted.")
    filename: str = "paper.txt"
    max_results: int = Field(default=10, ge=1, le=100)
    sources: list[SourceName] = Field(
        default_factory=lambda: ["semantic_scholar", "openalex", "crossref"]
    )
    year_from: Optional[int] = Field(default=None, ge=1500, le=2200)
    use_llm: bool = False


class DiscoveryResponse(BaseModel):
    run_id: str
    profile: PaperProfile
    results: list[DiscoveredPaper] = Field(default_factory=list)
    source_status: list[SourceStatus] = Field(default_factory=list)
    warnings: list[str] = Field(default_factory=list)
    stored: bool = False

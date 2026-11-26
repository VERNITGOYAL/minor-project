"""Combined response for the integrated three-feature research pipeline."""

from __future__ import annotations

from pydantic import BaseModel, Field

from app.paperdiff.models.discovery import DiscoveryResponse, SourceName
from app.paperdiff.models.gaps import GapAnalysisResponse
from app.paperdiff.models.graph import KnowledgeGraph
from app.paperdiff.models.papers import PaperProfile


class PipelineTextRequest(BaseModel):
    text: str = Field(min_length=40)
    filename: str = "paper.txt"
    max_results: int = Field(default=10, ge=1, le=100)
    sources: list[SourceName] = Field(
        default_factory=lambda: ["semantic_scholar", "openalex", "crossref"]
    )
    year_from: int | None = None
    use_llm: bool = False
    max_gaps: int = Field(default=12, ge=1, le=50)
    max_nodes: int = Field(default=200, ge=10, le=2000)


class PipelineResponse(BaseModel):
    profile: PaperProfile
    extraction_warnings: list[str] = Field(default_factory=list)
    discovery: DiscoveryResponse
    gaps: GapAnalysisResponse
    graph: KnowledgeGraph

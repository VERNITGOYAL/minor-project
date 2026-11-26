"""Schemas for evidence-first research gap identification."""

from __future__ import annotations

from typing import Literal, Optional

from pydantic import BaseModel, Field

from app.paperdiff.models.discovery import DiscoveredPaper
from app.paperdiff.models.papers import PaperProfile

EvidenceCategory = Literal[
    "limitation", "future_work", "underexplored_area", "missing_approach", "coverage_analysis"
]
GapType = Literal["limitation", "underexplored_area", "missing_approach", "future_direction"]
GapOrigin = Literal["evidence", "ai_suggestion"]


class GapEvidence(BaseModel):
    evidence_id: str
    paper_id: str
    paper_title: str
    source: str
    url: Optional[str] = None
    quote: str
    category: EvidenceCategory
    verified: bool = Field(
        default=True,
        description=(
            "True only when the quote was found verbatim in the supplied text/abstract. "
            "This is substring verification, not original-PDF or page-level verification."
        ),
    )
    source_scope: str = Field(
        default="uploaded_text",
        description="Source material used: uploaded_text or discovered_abstract.",
    )
    verification_method: str = Field(
        default="substring",
        description="Verification performed; currently substring matching against supplied text.",
    )


class ResearchGap(BaseModel):
    id: str
    type: GapType
    title: str
    description: str
    evidence: list[GapEvidence] = Field(default_factory=list)
    confidence: float = Field(default=0.0, ge=0.0, le=1.0)
    origin: GapOrigin = "evidence"
    ai_generated: bool = False


class GapRequest(BaseModel):
    profile: Optional[PaperProfile] = None
    text: Optional[str] = None
    paper_text: Optional[str] = Field(
        default=None, description="Full uploaded-paper text used to verify evidence quotes."
    )
    papers: list[DiscoveredPaper] = Field(default_factory=list)
    max_gaps: int = Field(default=12, ge=1, le=50)
    use_llm: Optional[bool] = Field(
        default=None, description="Override LLM suggestions; defaults to provider configuration."
    )


class LLMExecutionStatus(BaseModel):
    requested: bool = False
    enabled: bool = False
    provider: str = "none"
    model: str = ""
    invoked: bool = False
    success: bool = Field(
        default=False,
        description="True only when the provider was invoked and valid AI suggestions were generated.",
    )
    suggestions_generated: int = 0
    message: Optional[str] = None


class GapAnalysisResponse(BaseModel):
    analysis_id: str
    profile: PaperProfile
    objectives: list[str] = Field(default_factory=list)
    methodologies: list[str] = Field(default_factory=list)
    evidence: list[GapEvidence] = Field(default_factory=list)
    gaps: list[ResearchGap] = Field(default_factory=list)
    suggestions: list[ResearchGap] = Field(default_factory=list)
    warnings: list[str] = Field(default_factory=list)
    stored: bool = False
    literature_comparison_performed: bool = False
    llm_status: LLMExecutionStatus = Field(default_factory=LLMExecutionStatus)

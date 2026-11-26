"""Schemas for a visualization-ready research knowledge graph."""

from __future__ import annotations

import uuid
from typing import Any, Literal, Optional

from pydantic import BaseModel, Field

from app.paperdiff.models.discovery import DiscoveredPaper
from app.paperdiff.models.gaps import ResearchGap
from app.paperdiff.models.papers import PaperProfile

NodeType = Literal["paper", "author", "concept", "method", "dataset", "algorithm", "gap"]


class GraphNode(BaseModel):
    id: str
    type: NodeType
    label: str
    properties: dict[str, Any] = Field(default_factory=dict)
    grounded: bool = Field(default=True, description="False for inferred/AI-derived nodes.")


class GraphEdge(BaseModel):
    id: str
    source: str
    target: str
    type: str
    weight: float = 1.0
    properties: dict[str, Any] = Field(default_factory=dict)
    inferred: bool = False


class KnowledgeGraph(BaseModel):
    graph_id: str = Field(default_factory=lambda: uuid.uuid4().hex)
    nodes: list[GraphNode] = Field(default_factory=list)
    edges: list[GraphEdge] = Field(default_factory=list)
    stats: dict[str, Any] = Field(default_factory=dict)
    warnings: list[str] = Field(default_factory=list)
    stored: bool = False


class UploadedGraphPaper(BaseModel):
    id: str
    title: str
    text: str


class GraphRequest(BaseModel):
    profile: Optional[PaperProfile] = None
    text: Optional[str] = None
    uploaded_papers: list[UploadedGraphPaper] = Field(default_factory=list)
    papers: list[DiscoveredPaper] = Field(default_factory=list)
    gaps: list[ResearchGap] = Field(default_factory=list)
    max_nodes: int = Field(default=200, ge=10, le=2000)

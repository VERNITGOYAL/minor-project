"""Integration layer: upload -> discovery -> gaps -> knowledge graph.

Paper comparison is intentionally not part of this pipeline.
"""

from __future__ import annotations

import logging
from dataclasses import dataclass

from app.paperdiff.config import Settings, get_settings
from app.paperdiff.models.discovery import DiscoveryRequest, SourceName
from app.paperdiff.models.gaps import GapRequest
from app.paperdiff.models.graph import GraphRequest, UploadedGraphPaper
from app.paperdiff.models.pipeline import PipelineResponse
from app.paperdiff.services.academic.discovery import PaperDiscoveryService
from app.paperdiff.services.extraction import DocumentExtractor, PaperAnalyzer
from app.paperdiff.services.gaps import GapIdentificationService
from app.paperdiff.services.graph import KnowledgeGraphService

logger = logging.getLogger(__name__)


@dataclass
class PipelineOptions:
    max_results: int = 10
    sources: tuple[SourceName, ...] = ("semantic_scholar", "openalex", "crossref")
    year_from: int | None = None
    use_llm: bool = False
    max_gaps: int = 12
    max_nodes: int = 200


class ResearchPipeline:
    def __init__(
        self,
        settings: Settings | None = None,
        discovery: PaperDiscoveryService | None = None,
        gaps: GapIdentificationService | None = None,
        graph: KnowledgeGraphService | None = None,
    ) -> None:
        self.settings = settings or get_settings()
        self.extractor = DocumentExtractor(self.settings)
        self.analyzer = PaperAnalyzer()
        self.discovery = discovery or PaperDiscoveryService(self.settings)
        self.gaps = gaps or GapIdentificationService(self.settings)
        self.graph = graph or KnowledgeGraphService(self.settings)

    async def run_upload(
        self, filename: str, content: bytes, options: PipelineOptions | None = None
    ) -> PipelineResponse:
        parsed = self.extractor.extract(filename, content)
        profile, profile_warnings = self.analyzer.analyze(parsed.text, filename, parsed.source_format)
        warnings = parsed.warnings + profile_warnings
        logger.info("Parsed %s into a %d-character profile", filename, len(parsed.text))
        return await self.run_profile(
            profile, paper_text=parsed.text, extraction_warnings=warnings, options=options
        )

    async def run_text(
        self,
        text: str,
        filename: str = "paper.txt",
        options: PipelineOptions | None = None,
        uploaded_papers: list[UploadedGraphPaper] | None = None,
    ) -> PipelineResponse:
        profile, warnings = self.analyzer.analyze(text, filename)
        return await self.run_profile(
            profile,
            paper_text=text,
            extraction_warnings=warnings,
            options=options,
            uploaded_papers=uploaded_papers,
        )

    async def run_profile(
        self,
        profile,
        *,
        paper_text: str | None = None,
        extraction_warnings: list[str] | None = None,
        options: PipelineOptions | None = None,
        uploaded_papers: list[UploadedGraphPaper] | None = None,
    ) -> PipelineResponse:
        opts = options or PipelineOptions(
            max_results=self.settings.default_max_results,
            use_llm=self.settings.llm_provider != "none",
            max_gaps=self.settings.max_gaps,
            max_nodes=self.settings.max_graph_nodes,
        )
        discovery = await self.discovery.discover(
            DiscoveryRequest(
                profile=profile,
                max_results=opts.max_results,
                sources=list(opts.sources),
                year_from=opts.year_from,
                use_llm=opts.use_llm,
            ),
            profile=profile,
        )
        gaps = await self.gaps.identify(
            GapRequest(
                profile=profile,
                paper_text=paper_text or profile.abstract,
                papers=discovery.results,
                max_gaps=opts.max_gaps,
                use_llm=opts.use_llm,
            )
        )
        graph = self.graph.generate(
            GraphRequest(
                profile=profile,
                uploaded_papers=uploaded_papers or [],
                papers=discovery.results,
                gaps=[*gaps.gaps, *gaps.suggestions],
                max_nodes=opts.max_nodes,
            )
        )
        extraction_warnings = list(extraction_warnings or [])
        discovery.warnings = extraction_warnings + discovery.warnings
        return PipelineResponse(
            profile=profile,
            extraction_warnings=extraction_warnings,
            discovery=discovery,
            gaps=gaps,
            graph=graph,
        )

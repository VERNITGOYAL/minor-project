"""Deterministic knowledge-graph generation from papers, concepts and gaps."""

from __future__ import annotations

import logging
import re
from collections import Counter
from typing import Iterable

from app.paperdiff.config import Settings, get_settings
from app.paperdiff.models.discovery import DiscoveredPaper
from app.paperdiff.models.gaps import ResearchGap
from app.paperdiff.models.graph import (
    GraphEdge,
    GraphNode,
    GraphRequest,
    KnowledgeGraph,
    UploadedGraphPaper,
)
from app.paperdiff.models.papers import PaperProfile
from app.paperdiff.services.extraction import PaperAnalyzer
from app.paperdiff.services.storage import StorageService
from app.paperdiff.utils.text import clean_text, extract_keywords, tokenize

logger = logging.getLogger(__name__)

METHOD_TERMS = (
    "transformer", "convolutional", "deep learning", "machine learning", "federated learning",
    "reinforcement learning", "transfer learning", "bayesian", "random forest", "support vector",
    "clustering", "ablation", "benchmark", "survey", "systematic review", "case study",
    "qualitative", "quantitative", "experiment", "simulation", "cross-validation",
)
ALGORITHM_TERMS = (
    "bert", "resnet", "yolo", "xgboost", "lstm", "cnn", "rnn", "gpt", "transformer",
    "random forest", "svm", "k-means", "tf-idf",
)
DATASET_RE = re.compile(
    r"(?i)\b(?:on|using|with|over)\s+the\s+([A-Z][A-Za-z0-9_\-]{2,30})\s+"
    r"(?:dataset|corpus|benchmark)\b|\b([A-Z][A-Za-z0-9_\-]{2,30})\s+"
    r"(?:dataset|corpus|benchmark)\b"
)


class KnowledgeGraphService:
    def __init__(
        self,
        settings: Settings | None = None,
        storage: StorageService | None = None,
    ) -> None:
        self.settings = settings or get_settings()
        self.storage = storage or StorageService(self.settings)

    def generate(self, request: GraphRequest) -> KnowledgeGraph:
        profile = request.profile or self._profile_from_text(request.text)
        nodes: dict[str, GraphNode] = {}
        edges: dict[str, GraphEdge] = {}
        paper_concepts: dict[str, set[str]] = {}
        paper_authors: dict[str, set[str]] = {}

        selected_paper_ids: dict[str, str] = {}
        uploaded_id = self._paper_node(
            "Selected research collection" if request.uploaded_papers else profile.title or "Uploaded paper",
            nodes,
            grounded=True,
            properties={
                "origin": "selected_collection" if request.uploaded_papers else "uploaded",
                "paper_count": len(request.uploaded_papers) or 1,
                "keywords": profile.keywords[:10],
                "research_topic": profile.research_topic,
            },
        )
        paper_by_title = {profile.title: uploaded_id}
        if request.uploaded_papers:
            for uploaded in request.uploaded_papers:
                paper_id, concepts = self._add_uploaded_paper(uploaded, nodes, edges)
                selected_paper_ids[uploaded.id] = paper_id
                paper_concepts[paper_id] = concepts
                paper_authors[paper_id] = set()
                paper_by_title[uploaded.title] = paper_id
                self._add_edge(
                    edges,
                    uploaded_id,
                    paper_id,
                    "INCLUDES_PAPER",
                    properties={"uploaded_paper_id": uploaded.id},
                )
            paper_concepts[uploaded_id] = set()
        else:
            uploaded_concepts = self._attach_paper_details(
                node_id=uploaded_id,
                text=" ".join([profile.title, profile.abstract, profile.research_topic, " ".join(profile.keywords)]),
                declared_keywords=profile.keywords,
                methods=profile.methodologies,
                nodes=nodes,
                edges=edges,
                grounded=True,
            )
            paper_concepts[uploaded_id] = uploaded_concepts
        paper_authors[uploaded_id] = set()

        for paper in request.papers:
            paper_id = self._paper_node(
                paper.title,
                nodes,
                grounded=True,
                properties={
                    "origin": "discovered",
                    "source": paper.source,
                    "sources": paper.sources,
                    "year": paper.year,
                    "doi": paper.doi,
                    "url": paper.url,
                    "authors": paper.authors[:10],
                    "relevance_score": paper.relevance_score,
                },
            )
            concepts = self._attach_paper_details(
                node_id=paper_id,
                text=" ".join([paper.title, paper.abstract]),
                declared_keywords=extract_keywords(paper.title + " " + paper.abstract, limit=8),
                methods=[paper.title, paper.abstract],
                nodes=nodes,
                edges=edges,
                grounded=True,
            )
            paper_concepts[paper_id] = concepts
            paper_by_title[paper.title] = paper_id
            authors: set[str] = set()
            for author in paper.authors[:20]:
                author_id = _node_id("author", author)
                nodes.setdefault(
                    author_id,
                    GraphNode(id=author_id, type="author", label=clean_text(author), grounded=True),
                )
                authors.add(author_id)
                self._add_edge(
                    edges, author_id, paper_id, "AUTHORED", properties={"source": paper.source}
                )
            paper_authors[paper_id] = authors
            if paper.relevance_score > 0:
                self._add_edge(
                    edges,
                    uploaded_id,
                    paper_id,
                    "SEMANTICALLY_RELATED",
                    weight=round(paper.relevance_score, 3),
                    inferred=True,
                    properties={"basis": "title/abstract relevance score"},
                )

        gap_nodes: dict[str, str] = {}
        for gap in request.gaps:
            gap_id = _node_id("gap", gap.id)
            nodes[gap_id] = GraphNode(
                id=gap_id,
                type="gap",
                label=gap.title[:160],
                properties={
                    "gap_type": gap.type,
                    "origin": gap.origin,
                    "ai_generated": gap.ai_generated,
                    "confidence": gap.confidence,
                },
                grounded=not gap.ai_generated,
            )
            gap_nodes[gap.id] = gap_id
            for item in gap.evidence[:8]:
                if item.paper_id == "uploaded":
                    target = self._uploaded_evidence_target(
                        item.quote, request.uploaded_papers, selected_paper_ids
                    ) or uploaded_id
                else:
                    target = paper_by_title.get(item.paper_title)
                if target:
                    self._add_edge(
                        edges,
                        gap_id,
                        target,
                        "SUPPORTED_BY",
                        inferred=not item.verified,
                        properties={"evidence_id": item.evidence_id, "verified": item.verified},
                    )

        self._add_cross_paper_links(paper_concepts, paper_authors, edges)
        nodes, edges = self._limit_graph(nodes, edges, request.max_nodes)

        warnings: list[str] = []
        if not request.papers and not request.gaps and not request.uploaded_papers:
            warnings.append("No discovered papers or gaps supplied; graph reflects the uploaded paper only.")
        graph = KnowledgeGraph(
            nodes=list(nodes.values()),
            edges=list(edges.values()),
            stats={
                "nodes_total": len(nodes),
                "edges_total": len(edges),
                "by_type": dict(Counter(node.type for node in nodes.values())),
                "edge_types": dict(Counter(edge.type for edge in edges.values())),
                "cross_paper_links": sum(
                    1 for edge in edges.values() if edge.type in {"SHARES_CONCEPT", "SHARES_AUTHOR"}
                ),
            },
            warnings=warnings,
        )
        graph.stored = self.storage.save(
            "graph",
            graph.graph_id,
            {
                "graph_id": graph.graph_id,
                "nodes": [node.model_dump(mode="json") for node in graph.nodes],
                "edges": [edge.model_dump(mode="json") for edge in graph.edges],
                "stats": graph.stats,
                "profile": profile.model_dump(mode="json"),
                "warnings": warnings,
            },
        )
        logger.info(
            "Graph %s generated with %d nodes and %d edges",
            graph.graph_id, graph.stats["nodes_total"], graph.stats["edges_total"],
        )
        return graph

    @staticmethod
    def _profile_from_text(text: str | None) -> PaperProfile:
        if not text:
            raise ValueError("Provide 'profile' or 'text' for graph generation.")
        profile, _ = PaperAnalyzer().analyze(text, "paper.txt")
        return profile

    @staticmethod
    def _paper_node(
        title: str,
        nodes: dict[str, GraphNode],
        *,
        grounded: bool,
        properties: dict[str, object],
        id_value: str | None = None,
    ) -> str:
        node_id = _node_id("paper", id_value or title)
        nodes[node_id] = GraphNode(
            id=node_id,
            type="paper",
            label=clean_text(title)[:200],
            properties=properties,
            grounded=grounded,
        )
        return node_id

    def _add_uploaded_paper(
        self,
        uploaded: UploadedGraphPaper,
        nodes: dict[str, GraphNode],
        edges: dict[str, GraphEdge],
    ) -> tuple[str, set[str]]:
        profile, _ = PaperAnalyzer().analyze(uploaded.text, f"{uploaded.title}.pdf")
        node_id = self._paper_node(
            uploaded.title,
            nodes,
            grounded=True,
            properties={
                "origin": "uploaded",
                "uploaded_paper_id": uploaded.id,
                "keywords": profile.keywords[:10],
                "research_topic": profile.research_topic,
            },
            id_value=f"uploaded:{uploaded.id}",
        )
        concepts = self._attach_paper_details(
            node_id=node_id,
            text=uploaded.text,
            declared_keywords=profile.keywords,
            methods=profile.methodologies,
            nodes=nodes,
            edges=edges,
            grounded=True,
        )
        return node_id, concepts

    @staticmethod
    def _uploaded_evidence_target(
        quote: str,
        uploaded_papers: list[UploadedGraphPaper],
        paper_ids: dict[str, str],
    ) -> str | None:
        normalized_quote = clean_text(quote).lower()
        if not normalized_quote:
            return None
        for paper in uploaded_papers:
            if normalized_quote in clean_text(paper.text).lower():
                return paper_ids.get(paper.id)
        return None

    def _attach_paper_details(
        self,
        *,
        node_id: str,
        text: str,
        declared_keywords: list[str],
        methods: Iterable[str],
        nodes: dict[str, GraphNode],
        edges: dict[str, GraphEdge],
        grounded: bool,
    ) -> set[str]:
        lowered = clean_text(text).lower()
        concept_ids: set[str] = set()
        for keyword in list(declared_keywords)[:10]:
            term = clean_text(keyword).lower()
            if len(term) < 3:
                continue
            cid = _node_id("concept", term)
            nodes.setdefault(
                cid,
                GraphNode(
                    id=cid,
                    type="concept",
                    label=term[:80],
                    properties={"mentions": 1},
                    grounded=grounded,
                ),
            )
            nodes[cid].properties["mentions"] = int(nodes[cid].properties.get("mentions", 0)) + 1
            concept_ids.add(cid)
            self._add_edge(edges, node_id, cid, "ABOUT_CONCEPT", properties={"term": term})

        method_text = lowered + " " + " ".join(methods).lower()
        for term in METHOD_TERMS:
            if term in method_text:
                mid = _node_id("method", term)
                nodes.setdefault(
                    mid, GraphNode(id=mid, type="method", label=term, grounded=grounded)
                )
                self._add_edge(edges, node_id, mid, "USES_METHOD", properties={"term": term})

        for term in ALGORITHM_TERMS:
            if re.search(rf"(?<!\w){re.escape(term)}(?!\w)", lowered):
                aid = _node_id("algorithm", term)
                nodes.setdefault(
                    aid, GraphNode(id=aid, type="algorithm", label=term, grounded=grounded)
                )
                self._add_edge(edges, node_id, aid, "USES_ALGORITHM", properties={"term": term})

        for match in DATASET_RE.finditer(clean_text(text)):
            name = clean_text(match.group(1) or match.group(2) or "")
            if not name:
                continue
            did = _node_id("dataset", name)
            nodes.setdefault(
                did, GraphNode(id=did, type="dataset", label=name, grounded=grounded)
            )
            self._add_edge(edges, node_id, did, "USES_DATASET", properties={"name": name})
        return concept_ids

    @staticmethod
    def _add_cross_paper_links(
        paper_concepts: dict[str, set[str]],
        paper_authors: dict[str, set[str]],
        edges: dict[str, GraphEdge],
    ) -> None:
        paper_ids = list(paper_concepts)
        for index, first in enumerate(paper_ids):
            for second in paper_ids[index + 1 :]:
                shared_concepts = paper_concepts[first] & paper_concepts[second]
                if len(shared_concepts) >= 2:
                    KnowledgeGraphService._add_edge(
                        edges,
                        first,
                        second,
                        "SHARES_CONCEPT",
                        weight=float(len(shared_concepts)),
                        inferred=True,
                        properties={"concepts": sorted(shared_concepts)[:10]},
                    )
                shared_authors = paper_authors.get(first, set()) & paper_authors.get(second, set())
                if shared_authors:
                    KnowledgeGraphService._add_edge(
                        edges,
                        first,
                        second,
                        "SHARES_AUTHOR",
                        weight=float(len(shared_authors)),
                        properties={"authors": sorted(shared_authors)[:10]},
                    )

    @staticmethod
    def _add_edge(
        edges: dict[str, GraphEdge],
        source: str,
        target: str,
        edge_type: str,
        *,
        weight: float = 1.0,
        inferred: bool = False,
        properties: dict[str, object] | None = None,
    ) -> None:
        if source == target:
            return
        edge_id = f"{edge_type}:{source}->{target}"
        existing = edges.get(edge_id)
        if existing:
            existing.weight = max(existing.weight, weight)
            if properties:
                existing.properties.update(properties)
            return
        edges[edge_id] = GraphEdge(
            id=edge_id,
            source=source,
            target=target,
            type=edge_type,
            weight=round(weight, 4),
            properties=properties or {},
            inferred=inferred,
        )

    @staticmethod
    def _limit_graph(
        nodes: dict[str, GraphNode],
        edges: dict[str, GraphEdge],
        max_nodes: int,
    ) -> tuple[dict[str, GraphNode], dict[str, GraphEdge]]:
        if len(nodes) <= max_nodes:
            return nodes, edges
        priority = {"paper": 0, "gap": 1, "author": 2, "dataset": 3, "method": 4, "algorithm": 5, "concept": 6}
        degree = Counter()
        for edge in edges.values():
            degree[edge.source] += edge.weight
            degree[edge.target] += edge.weight
        ordered = sorted(
            nodes.values(),
            key=lambda node: (priority.get(node.type, 9), -degree[node.id], node.label),
        )
        kept_nodes = {node.id: node for node in ordered[:max_nodes]}
        kept_edges = {
            edge_id: edge
            for edge_id, edge in edges.items()
            if edge.source in kept_nodes and edge.target in kept_nodes
        }
        return kept_nodes, kept_edges


def _node_id(node_type: str, value: str) -> str:
    slug = re.sub(r"[^a-z0-9]+", "_", clean_text(value).lower()).strip("_")[:80] or "unknown"
    return f"{node_type}:{slug}"

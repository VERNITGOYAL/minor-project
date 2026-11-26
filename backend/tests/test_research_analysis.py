import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace
from unittest.mock import AsyncMock, patch

import pymupdf
from fastapi import HTTPException

from app.api.routes.research import ResearchAnalysisRequest, analyze_research
from app.database.models import Paper
from app.paperdiff.config import Settings
from app.paperdiff.models.graph import GraphRequest, UploadedGraphPaper
from app.paperdiff.models.papers import PaperProfile
from app.paperdiff.services.graph import KnowledgeGraphService


class FakeQuery:
    def __init__(self, papers):
        self.papers = papers

    def filter(self, *_conditions):
        return self

    def all(self):
        return self.papers


class FakeDatabase:
    def __init__(self, papers):
        self.papers = papers

    def query(self, _model):
        return FakeQuery(self.papers)


def make_pdf():
    document = pymupdf.open()
    page = document.new_page()
    page.insert_text((72, 72), "A paper about robust research methods.")
    content = document.tobytes()
    document.close()
    return content


class MemoryStorage:
    def save(self, *_args, **_kwargs):
        return True


class ResearchAnalysisTests(unittest.IsolatedAsyncioTestCase):
    async def test_analyzes_only_the_requested_users_papers(self):
        paper = Paper(
            id=5,
            user_id=12,
            title="Robust methods",
            original_filename="methods.pdf",
        )
        pipeline = SimpleNamespace(run_text=AsyncMock(return_value={"ok": True}))
        with (
            patch("app.api.routes.research._read_pdf", return_value=make_pdf()),
            patch("app.api.routes.research.ResearchPipeline", return_value=pipeline),
        ):
            result = await analyze_research(
                ResearchAnalysisRequest(paper_ids=[5]),
                SimpleNamespace(id=12),
                FakeDatabase([paper]),
            )

        self.assertEqual(result, {"ok": True})
        pipeline.run_text.assert_awaited_once()
        text = pipeline.run_text.await_args.args[0]
        filename = pipeline.run_text.await_args.kwargs["filename"]
        self.assertIn("Title: Robust methods", text)
        self.assertIn("robust research methods", text)
        self.assertEqual(filename, "1 uploaded research papers")
        uploaded = pipeline.run_text.await_args.kwargs["uploaded_papers"]
        self.assertEqual(uploaded[0].id, "5")
        self.assertEqual(uploaded[0].title, "Robust methods")
        self.assertIn("robust research methods", uploaded[0].text)

    async def test_rejects_papers_not_owned_by_the_user(self):
        with self.assertRaises(HTTPException) as error:
            await analyze_research(
                ResearchAnalysisRequest(paper_ids=[5]),
                SimpleNamespace(id=12),
                FakeDatabase([]),
            )

        self.assertEqual(error.exception.status_code, 404)

    def test_graph_contains_individual_selected_papers(self):
        uploaded_papers = [
            UploadedGraphPaper(
                id="1",
                title="Adaptive solar forecasting",
                text=(
                    "Adaptive solar forecasting\nAbstract\n"
                    "This study predicts solar irradiance during changing cloud cover.\n"
                    "Keywords: photovoltaic forecasting, irradiance, cloud cover\n"
                    "Methods\nWe evaluate random forest models using the SolarGrid dataset."
                ),
            ),
            UploadedGraphPaper(
                id="2",
                title="Federated clinical diagnosis",
                text=(
                    "Federated clinical diagnosis\nAbstract\n"
                    "This study trains private models for distributed clinical diagnosis.\n"
                    "Keywords: federated learning, clinical diagnosis, privacy\n"
                    "Methods\nWe evaluate neural networks across separate hospitals."
                ),
            ),
        ]
        with TemporaryDirectory() as data_dir:
            service = KnowledgeGraphService(
                settings=Settings(data_dir=Path(data_dir)),
                storage=MemoryStorage(),
            )
            graph = service.generate(
                GraphRequest(
                    profile=PaperProfile(title="Selected research collection"),
                    uploaded_papers=uploaded_papers,
                )
            )

        paper_nodes = [node for node in graph.nodes if node.type == "paper"]
        uploaded_nodes = [node for node in paper_nodes if node.properties.get("origin") == "uploaded"]
        self.assertEqual(
            {node.label for node in uploaded_nodes},
            {"Adaptive solar forecasting", "Federated clinical diagnosis"},
        )
        self.assertEqual(
            sum(edge.type == "INCLUDES_PAPER" for edge in graph.edges),
            2,
        )

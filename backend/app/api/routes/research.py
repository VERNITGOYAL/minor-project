import logging

import pymupdf as fitz
from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from app.core.security import get_current_user
from app.database.connection import get_db
from app.database.models import Paper, User
from app.paperdiff.config import get_settings
from app.paperdiff.models.graph import UploadedGraphPaper
from app.paperdiff.services.pipeline import ResearchPipeline
from app.services.rag_service import _read_pdf

logger = logging.getLogger(__name__)
router = APIRouter(prefix="/api/research", tags=["Research analysis"])


class ResearchAnalysisRequest(BaseModel):
    paper_ids: list[int] = Field(min_length=1, max_length=20)


@router.post("/analyze")
async def analyze_research(
    request: ResearchAnalysisRequest,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    paper_ids = list(dict.fromkeys(request.paper_ids))
    papers = (
        db.query(Paper)
        .filter(Paper.user_id == current_user.id, Paper.id.in_(paper_ids))
        .all()
    )
    if len(papers) != len(paper_ids):
        raise HTTPException(status_code=404, detail="One or more papers were not found.")

    max_chars = get_settings().max_extracted_chars
    sections = []
    uploaded_papers = []
    total_chars = 0
    for paper in papers:
        try:
            content = _read_pdf(paper)
        except FileNotFoundError as error:
            raise HTTPException(status_code=404, detail=str(error)) from error
        except RuntimeError as error:
            logger.exception("Unable to retrieve uploaded paper %s", paper.id)
            raise HTTPException(
                status_code=502,
                detail="Unable to retrieve an uploaded paper from storage.",
            ) from error

        try:
            with fitz.open(stream=content, filetype="pdf") as document:
                text = "\n".join(page.get_text("text") for page in document).strip()
        except (fitz.FileDataError, RuntimeError, ValueError) as error:
            logger.exception("Unable to extract uploaded paper %s", paper.id)
            raise HTTPException(
                status_code=422,
                detail=f"Unable to extract readable text from {paper.original_filename}.",
            ) from error

        if not text:
            raise HTTPException(
                status_code=422,
                detail=f"No readable text was found in {paper.original_filename}.",
            )
        section = f"Title: {paper.title}\n{text}"
        total_chars += len(section)
        if total_chars > max_chars:
            raise HTTPException(
                status_code=413,
                detail=f"Selected papers exceed the {max_chars:,}-character analysis limit.",
            )
        sections.append(section)
        uploaded_papers.append(
            UploadedGraphPaper(id=str(paper.id), title=paper.title, text=text)
        )

    combined_text = "\n\n".join(sections)
    if len(combined_text.strip()) < 40:
        raise HTTPException(
            status_code=422,
            detail="Selected papers do not contain enough readable text to analyze.",
        )

    try:
        pipeline = ResearchPipeline()
        return await pipeline.run_text(
            combined_text,
            filename=f"{len(papers)} uploaded research papers",
            uploaded_papers=uploaded_papers,
        )
    except ValueError as error:
        raise HTTPException(status_code=422, detail=str(error)) from error
    except Exception as error:
        logger.exception("Research analysis failed for user %s", current_user.id)
        raise HTTPException(
            status_code=502,
            detail="Research analysis failed. Please try again.",
        ) from error

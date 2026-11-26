"""Schemas for uploaded-paper parsing and analysis."""

from __future__ import annotations

from typing import Optional

from pydantic import BaseModel, Field


class PaperProfile(BaseModel):
    title: str = ""
    abstract: str = ""
    keywords: list[str] = Field(default_factory=list)
    topics: list[str] = Field(default_factory=list)
    research_topic: str = ""
    objectives: list[str] = Field(default_factory=list)
    methodologies: list[str] = Field(default_factory=list)
    limitations: list[str] = Field(default_factory=list)
    source_filename: Optional[str] = None
    source_format: Optional[str] = None
    text_chars: int = 0


class ParsedPaperResponse(PaperProfile):
    warnings: list[str] = Field(default_factory=list)


class PaperTextRequest(BaseModel):
    text: str = Field(min_length=40, description="Raw paper text (plain text, Markdown or LaTeX).")
    filename: str = "paper.txt"

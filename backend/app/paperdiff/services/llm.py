"""Optional, configurable LLM provider for clearly-labelled gap suggestions."""

from __future__ import annotations

import json
import logging
from typing import Any

import httpx

from app.paperdiff.config import Settings, get_settings
from app.paperdiff.models.discovery import DiscoveredPaper
from app.paperdiff.models.gaps import GapEvidence
from app.paperdiff.models.papers import PaperProfile

logger = logging.getLogger(__name__)

ALLOWED_TYPES = {"limitation", "underexplored_area", "missing_approach", "future_direction"}


class LLMService:
    """Providers: none (default), openai / openai-compatible, anthropic, gemini.

    The LLM is never used to create citations or evidence. It only proposes
    future directions, which are returned with ``origin='ai_suggestion'``.
    The Gemini provider uses the official, optional ``google-genai`` SDK and
    does not require an OpenAI-compatible endpoint.
    """

    def __init__(self, settings: Settings | None = None) -> None:
        self.settings = settings or get_settings()

    @property
    def enabled(self) -> bool:
        return self.settings.llm_provider not in {"none", "", "off"} and bool(self.settings.llm_api_key)

    async def suggest_gaps(
        self,
        profile: PaperProfile,
        papers: list[DiscoveredPaper],
        evidence: list[GapEvidence],
        limit: int = 5,
    ) -> tuple[list[dict[str, Any]], list[str]]:
        if not self.enabled:
            if self.settings.llm_provider not in {"none", "", "off"} and not self.settings.llm_api_key:
                return [], ["LLM provider configured without an API key; AI suggestions disabled."]
            return [], []
        prompt = self._build_prompt(profile, papers, evidence, limit)
        try:
            content = await self._call_provider(prompt)
            data = _parse_json(content)
            raw_suggestions = data.get("suggestions", data) if isinstance(data, dict) else data
            if not isinstance(raw_suggestions, list):
                raise ValueError("LLM response did not contain a suggestion list")
        except Exception as exc:
            logger.warning("LLM suggestion request failed: %s", exc)
            return [], [f"LLM suggestions unavailable ({type(exc).__name__}); deterministic gaps only."]

        valid_ids = {item.evidence_id for item in evidence}
        validated: list[dict[str, Any]] = []
        for item in raw_suggestions[:limit]:
            if not isinstance(item, dict):
                continue
            title = str(item.get("title") or "").strip()
            description = str(item.get("description") or "").strip()
            if len(title) < 5 or len(description) < 15:
                continue
            suggestion_type = str(item.get("type") or "future_direction")
            if suggestion_type not in ALLOWED_TYPES:
                suggestion_type = "future_direction"
            evidence_ids = [str(value) for value in item.get("evidence_ids") or [] if str(value) in valid_ids]
            validated.append(
                {
                    "type": suggestion_type,
                    "title": title[:180],
                    "description": description[:1000],
                    "evidence_ids": evidence_ids,
                    "rationale": str(item.get("rationale") or "")[:600],
                }
            )
        return validated, []

    def _build_prompt(
        self,
        profile: PaperProfile,
        papers: list[DiscoveredPaper],
        evidence: list[GapEvidence],
        limit: int,
    ) -> str:
        evidence_lines = "\n".join(
            f"- {item.evidence_id} [{item.paper_title}]: {item.quote[:300]}"
            for item in evidence[:20]
        ) or "- No verified evidence supplied"
        paper_lines = "\n".join(
            f"- {paper.title} ({paper.year or 'n.d.'}): {paper.abstract[:350]}"
            for paper in papers[:10]
        ) or "- No discovered papers supplied"
        return (
            "You help a researcher identify FUTURE RESEARCH DIRECTIONS.\n"
            "STRICT RULES: never invent paper titles, authors, DOIs, URLs, or quotations. "
            "Only cite evidence IDs from the VERIFIED EVIDENCE list. If evidence is insufficient, "
            "return an empty evidence_ids list. Do not claim a suggestion is proven.\n"
            f"UPLOADED PAPER: {profile.title}\nAbstract: {profile.abstract[:1200]}\n"
            f"Objectives: {profile.objectives[:4]}\nMethods: {profile.methodologies[:4]}\n\n"
            f"DISCOVERED PAPERS:\n{paper_lines}\n\nVERIFIED EVIDENCE:\n{evidence_lines}\n\n"
            f"Return at most {limit} JSON suggestions using this exact shape: "
            '{"suggestions":[{"type":"future_direction","title":"...","description":"...",'
            '"rationale":"...","evidence_ids":["EV..."]}]}. Output JSON only.'
        )

    async def _call_provider(self, prompt: str) -> str:
        provider = self.settings.llm_provider
        if provider in {"openai", "openai-compatible"}:
            url = f"{self.settings.llm_base_url.rstrip('/')}/chat/completions"
            headers = {
                "Authorization": f"Bearer {self.settings.llm_api_key}",
                "Content-Type": "application/json",
            }
            payload: dict[str, Any] = {
                "model": self.settings.llm_model,
                "messages": [
                    {"role": "system", "content": "You are a precise research assistant. Return JSON only."},
                    {"role": "user", "content": prompt},
                ],
                "temperature": 0.2,
                "max_tokens": self.settings.llm_max_tokens,
                "response_format": {"type": "json_object"},
            }
            async with httpx.AsyncClient(timeout=self.settings.llm_timeout) as client:
                response = await client.post(url, json=payload, headers=headers)
            response.raise_for_status()
            data = response.json()
            return data["choices"][0]["message"]["content"] or ""

        if provider == "anthropic":
            url = f"{self.settings.llm_base_url.rstrip('/')}/messages"
            if "anthropic.com" in self.settings.llm_base_url:
                url = "https://api.anthropic.com/v1/messages"
            headers = {
                "x-api-key": self.settings.llm_api_key,
                "anthropic-version": "2023-06-01",
                "Content-Type": "application/json",
            }
            payload = {
                "model": self.settings.llm_model,
                "max_tokens": self.settings.llm_max_tokens,
                "temperature": 0.2,
                "messages": [{"role": "user", "content": prompt}],
            }
            async with httpx.AsyncClient(timeout=self.settings.llm_timeout) as client:
                response = await client.post(url, json=payload, headers=headers)
            response.raise_for_status()
            data = response.json()
            return "".join(
                block.get("text", "") for block in data.get("content", []) if block.get("type") == "text"
            )

        if provider == "gemini":
            try:
                from google import genai
            except ImportError as exc:
                raise RuntimeError(
                    "Gemini provider requires the official google-genai SDK; "
                    'install it with `pip install "google-genai>=3,<4"`.'
                ) from exc

            async with genai.Client(api_key=self.settings.llm_api_key).aio as client:
                response = await client.interactions.create(
                    model=self.settings.llm_model,
                    input=prompt,
                    system_instruction="You are a precise research assistant. Return JSON only.",
                    generation_config={
                        "temperature": 0.2,
                        "max_output_tokens": self.settings.llm_max_tokens,
                    },
                    store=False,
                    timeout=self.settings.llm_timeout,
                )
            return response.output_text or ""

        raise ValueError(f"Unsupported LLM provider: {provider}")


def _parse_json(content: str) -> Any:
    text = content.strip()
    if text.startswith("```"):
        text = text.strip("`")
        if text.lower().startswith("json"):
            text = text[4:]
    return json.loads(text.strip())

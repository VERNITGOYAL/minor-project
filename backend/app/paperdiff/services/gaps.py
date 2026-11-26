"""Evidence-first research gap identification across uploaded and discovered papers."""

from __future__ import annotations

import logging
import re
import uuid
from difflib import SequenceMatcher
from app.paperdiff.config import Settings, get_settings
from app.paperdiff.models.discovery import DiscoveredPaper
from app.paperdiff.models.gaps import GapAnalysisResponse, GapEvidence, GapRequest, LLMExecutionStatus, ResearchGap
from app.paperdiff.models.papers import PaperProfile
from app.paperdiff.services.extraction import PaperAnalyzer
from app.paperdiff.services.llm import LLMService
from app.paperdiff.services.storage import StorageService
from app.paperdiff.utils.text import STOPWORDS, clean_text, fingerprint, jaccard, tokenize

logger = logging.getLogger(__name__)

LIMITATION_CUES = (
    "limitation", "limited", "however", "remains", "lack", "unresolved", "not addressed",
    "challenge", "insufficient", "difficulty", "does not", "did not", "unclear", "overlook",
)
UNEXPLORED_CUES = (
    "unexplored", "understudied", "few studies", "scarce", "gap", "open question", "yet to",
    "need to", "little is known", "rarely",
)
FUTURE_CUES = ("future work", "future research", "future studies", "next step", "promising direction")


class GapIdentificationService:
    def __init__(
        self,
        settings: Settings | None = None,
        llm: LLMService | None = None,
        storage: StorageService | None = None,
    ) -> None:
        self.settings = settings or get_settings()
        self.llm = llm or LLMService(self.settings)
        self.storage = storage or StorageService(self.settings)

    async def identify(self, request: GapRequest) -> GapAnalysisResponse:
        profile = request.profile or self._profile_from_text(request)
        source_text = request.paper_text or request.text or profile.abstract
        uploaded_text = clean_text(source_text)
        if len(tokenize(uploaded_text)) < 10 and len(tokenize(profile.abstract)) < 10:
            raise ValueError("Paper text or profile abstract is required for gap identification.")

        warnings: list[str] = []
        literature_comparison_performed = bool(request.papers)
        if not request.papers:
            warnings.append(
                "No discovered papers supplied; literature comparison was not performed. "
                "Comparative coverage and missing-approach gaps were skipped."
            )

        evidence = self._collect_evidence(profile, source_text, request.papers)
        gaps = self._build_evidence_gaps(profile, source_text, request.papers, evidence)

        use_llm = self.llm.enabled if request.use_llm is None else request.use_llm
        llm_status = LLMExecutionStatus(
            requested=use_llm,
            enabled=self.llm.enabled,
            provider=self.settings.llm_provider,
            model=self.settings.llm_model,
        )
        suggestions: list[ResearchGap] = []
        if use_llm:
            if not self.llm.enabled:
                message = (
                    "AI suggestions were requested, but the LLM provider is disabled or unavailable; "
                    "no AI suggestions were generated."
                )
                warnings.append(message)
                llm_status.message = message
            else:
                llm_status.invoked = True
                raw_suggestions, llm_warnings = await self.llm.suggest_gaps(
                    profile, request.papers, evidence, limit=min(5, request.max_gaps)
                )
                warnings.extend(llm_warnings)
                llm_status.suggestions_generated = len(raw_suggestions)
                if llm_warnings:
                    llm_status.success = False
                    llm_status.message = "; ".join(llm_warnings)
                elif raw_suggestions:
                    llm_status.success = True
                    llm_status.message = "AI suggestions were generated."
                else:
                    llm_status.success = False
                    llm_status.message = "The LLM provider returned no valid suggestions."

                by_id = {item.evidence_id: item for item in evidence}
                for index, item in enumerate(raw_suggestions, start=1):
                    linked = [by_id[eid] for eid in item.get("evidence_ids", []) if eid in by_id]
                    suggestions.append(
                        ResearchGap(
                            id=f"SUGG-{index}-{fingerprint(item['title'])[:8]}",
                            type=item["type"],
                            title=item["title"],
                            description=item["description"],
                            evidence=linked,
                            confidence=0.30,
                            origin="ai_suggestion",
                            ai_generated=True,
                        )
                    )

        gaps = _select_gaps(gaps, request.max_gaps)
        analysis_id = uuid.uuid4().hex
        response = GapAnalysisResponse(
            analysis_id=analysis_id,
            profile=profile,
            objectives=profile.objectives[:8],
            methodologies=profile.methodologies[:8],
            evidence=evidence,
            gaps=gaps,
            suggestions=suggestions,
            warnings=warnings,
            literature_comparison_performed=literature_comparison_performed,
            llm_status=llm_status,
        )
        response.stored = self.storage.save(
            "gaps",
            analysis_id,
            {
                "analysis_id": analysis_id,
                "profile": profile.model_dump(mode="json"),
                "objectives": response.objectives,
                "methodologies": response.methodologies,
                "evidence": [item.model_dump(mode="json") for item in evidence],
                "gaps": [item.model_dump(mode="json") for item in gaps],
                "suggestions": [item.model_dump(mode="json") for item in suggestions],
                "warnings": warnings,
                "literature_comparison_performed": literature_comparison_performed,
                "llm_status": llm_status.model_dump(mode="json"),
            },
        )
        logger.info(
            "Gap analysis %s: %d evidence items, %d evidence-backed gaps, %d suggestions",
            analysis_id, len(evidence), len(gaps), len(suggestions),
        )
        return response

    @staticmethod
    def _profile_from_text(request: GapRequest) -> PaperProfile:
        if not request.text:
            raise ValueError("Provide 'profile' or 'text' for gap identification.")
        profile, _ = PaperAnalyzer().analyze(request.text, "paper.txt")
        return profile

    def _collect_evidence(
        self,
        profile: PaperProfile,
        source_text: str,
        papers: list[DiscoveredPaper],
    ) -> list[GapEvidence]:
        evidence: list[GapEvidence] = []
        sources: list[tuple[str, str, str, str | None, str]] = [
            ("uploaded", profile.title or "Uploaded paper", source_text, None, "uploaded_text")
        ]
        sources.extend(
            (paper.id, paper.title, paper.abstract, paper.url, "discovered_abstract")
            for paper in papers
            if paper.abstract
        )
        category_caps = {"limitation": 12, "future_work": 8, "underexplored_area": 8}
        for paper_id, paper_title, text, url, source_scope in sources:
            category_counts = {"limitation": 0, "future_work": 0, "underexplored_area": 0}
            # Scan beyond the opening sentences so later Limitations/Future Work
            # sections are not omitted, while capping repetitive category evidence.
            for quote in _verbatim_sentences(text, limit=1000):
                lowered = quote.lower()
                category = None
                if any(cue in lowered for cue in FUTURE_CUES):
                    category = "future_work"
                elif any(cue in lowered for cue in UNEXPLORED_CUES):
                    category = "underexplored_area"
                elif any(cue in lowered for cue in LIMITATION_CUES):
                    category = "limitation"
                if not category or category_counts[category] >= category_caps[category]:
                    continue
                category_counts[category] += 1
                evidence.append(
                    GapEvidence(
                        evidence_id=f"EV-{fingerprint(paper_id + quote)[:10]}",
                        paper_id=paper_id,
                        paper_title=paper_title,
                        source="uploaded" if paper_id == "uploaded" else "discovered",
                        url=url,
                        quote=quote[:700],
                        category=category,
                        verified=quote in text,
                        source_scope=source_scope,
                        verification_method="substring",
                    )
                )
        return _dedupe_evidence(evidence)

    def _build_evidence_gaps(
        self,
        profile: PaperProfile,
        source_text: str,
        papers: list[DiscoveredPaper],
        evidence: list[GapEvidence],
    ) -> list[ResearchGap]:
        gaps: list[ResearchGap] = []
        limitation_items = [
            item
            for item in evidence
            if item.category in {"limitation", "future_work"} and _is_complete_quote(item.quote)
        ]

        for item in limitation_items:
            gap_type = "future_direction" if item.category == "future_work" else "limitation"
            actor = "The uploaded paper" if item.source == "uploaded" else "A discovered paper abstract"
            if gap_type == "future_direction":
                description = (
                    f"{actor} suggests future work: “{item.quote}” "
                    "This is a paper-reported future direction, not an independently verified comparative research gap."
                )
            else:
                description = (
                    f"{actor} reports a limitation: “{item.quote}” "
                    "This is a paper-reported limitation, not by itself a comparative research gap."
                )
            gaps.append(
                _make_gap(
                    gap_type=gap_type,
                    title=_short_title(item.quote, gap_type=gap_type),
                    description=description,
                    evidence=[item],
                )
            )

        discovered_corpus = " ".join(paper.abstract for paper in papers)
        # Comparative gaps require an actual discovered-paper corpus. An empty corpus
        # must not be treated as evidence that a topic/method is absent from the literature.
        if discovered_corpus.strip():
            for term in [word for word in profile.keywords[:10] if len(word) >= 4]:
                if term.lower() in discovered_corpus.lower():
                    continue
                quote = _sentence_containing(source_text, term) or _sentence_containing(profile.abstract, term)
                if not quote:
                    continue
                support = GapEvidence(
                    evidence_id=f"EV-{fingerprint('coverage' + term + quote)[:10]}",
                    paper_id="uploaded",
                    paper_title=profile.title or "Uploaded paper",
                    source="uploaded",
                    quote=quote[:700],
                    category="coverage_analysis",
                    verified=quote in source_text or quote in profile.abstract,
                    source_scope="uploaded_text",
                    verification_method="substring",
                )
                gaps.append(
                    _make_gap(
                        gap_type="underexplored_area",
                        title=f"Underexplored area: {term}",
                        description=(
                            f"The uploaded paper addresses '{term}', while none of the discovered paper "
                            "abstracts mention it. This is a coverage signal, not proof of absence."
                        ),
                        evidence=[support],
                    )
                )

            for method_sentence in profile.methodologies[:6]:
                method_terms = [term for term in tokenize(method_sentence) if len(term) >= 4][:8]
                if not method_terms:
                    continue
                hits = sum(term in discovered_corpus.lower() for term in method_terms)
                if hits / len(method_terms) > 0.35:
                    continue
                support = GapEvidence(
                    evidence_id=f"EV-{fingerprint('method' + method_sentence)[:10]}",
                    paper_id="uploaded",
                    paper_title=profile.title or "Uploaded paper",
                    source="uploaded",
                    quote=method_sentence[:700],
                    category="missing_approach",
                    verified=method_sentence in source_text,
                    source_scope="uploaded_text",
                    verification_method="substring",
                )
                gaps.append(
                    _make_gap(
                        gap_type="missing_approach",
                        title=f"Approach not observed in discovered work: {_short_title(method_sentence, words=7)}",
                        description=(
                            "The uploaded paper describes this approach, but matching terminology was not "
                            "found in the discovered paper abstracts. Treat as a transfer opportunity."
                        ),
                        evidence=[support],
                    )
                )

            for objective_sentence in profile.objectives[:3]:
                objective_terms = [term for term in tokenize(objective_sentence) if len(term) >= 5][:6]
                if not objective_terms:
                    continue
                hits = sum(term in discovered_corpus.lower() for term in objective_terms)
                if hits / len(objective_terms) > 0.35:
                    continue
                support = GapEvidence(
                    evidence_id=f"EV-{fingerprint('objective' + objective_sentence)[:10]}",
                    paper_id="uploaded",
                    paper_title=profile.title or "Uploaded paper",
                    source="uploaded",
                    quote=objective_sentence[:700],
                    category="coverage_analysis",
                    verified=objective_sentence in source_text,
                    source_scope="uploaded_text",
                    verification_method="substring",
                )
                gaps.append(
                    _make_gap(
                        gap_type="underexplored_area",
                        title=f"Objective with little coverage in discovered work: {_short_title(objective_sentence, words=6)}",
                        description=(
                            "This stated objective has little terminology overlap with the discovered "
                            "paper abstracts. It is a coverage signal requiring manual confirmation."
                        ),
                        evidence=[support],
                    )
                )

        # Group similar evidence-backed gaps so the response stays readable.
        return _merge_similar_gaps(gaps)


def _confidence_for_evidence(evidence: list[GapEvidence], gap_type: str) -> float:
    """Rule-based evidence strength score; not a statistically calibrated probability.

    The score considers verification, source scope, independent source papers,
    quote completeness, gap type, and comparative support. Repeated quotes from
    the same paper do not increase independent support.
    """
    if not evidence:
        return 0.15
    independent_sources = {item.paper_id for item in evidence}
    base = {
        "limitation": 0.45,
        "future_direction": 0.40,
        "underexplored_area": 0.35,
        "missing_approach": 0.35,
    }.get(gap_type, 0.40)
    score = base + 0.08 * min(3, max(0, len(independent_sources) - 1))

    verified_ratio = sum(item.verified for item in evidence) / len(evidence)
    score += 0.05 * verified_ratio
    score -= 0.10 * (1.0 - verified_ratio)

    complete_ratio = sum(_is_complete_quote(item.quote) for item in evidence) / len(evidence)
    score += 0.04 * complete_ratio
    if complete_ratio < 0.5:
        score -= 0.10

    scopes = {item.source_scope for item in evidence}
    comparative = gap_type in {"underexplored_area", "missing_approach"}
    if scopes == {"discovered_abstract"}:
        # Abstract-only evidence is weaker than full uploaded-paper text. For
        # comparative gaps, discovered abstracts are the comparison corpus, so
        # the penalty is smaller than for paper-reported limitation claims.
        score -= 0.04 if comparative else 0.12
    if comparative and "discovered_abstract" not in scopes:
        # Comparative claims should not look strong without discovered-paper evidence.
        score -= 0.10

    return round(min(0.85, max(0.10, score)), 2)


def _make_gap(gap_type: str, title: str, description: str, evidence: list[GapEvidence]) -> ResearchGap:
    return ResearchGap(
        id=f"GAP-{fingerprint(gap_type + title)[:10]}",
        type=gap_type,  # type: ignore[arg-type]
        title=title[:180],
        description=description[:1200],
        evidence=evidence,
        confidence=_confidence_for_evidence(evidence, gap_type),
        origin="evidence",
        ai_generated=False,
    )


_DISCOURSE_PREFIX_RE = re.compile(
    r"(?i)^(?:however|moreover|additionally|lastly|finally|furthermore|in addition|"
    r"we emphasize|we highlight|we note|we observe|we review|we assess|we examine|"
    r"it surveys|it identifies|this paper|this survey|this study provides|this study|investigates)\b[:,]?\s*"
)
_FUTURE_PREFIX_RE = re.compile(
    r"(?i)^future (?:work|research|studies)\s*(?:should|will|could|may|might)?\s*"
)


def _normalized_quote(text: str) -> str:
    return re.sub(r"\s+", " ", re.sub(r"[^a-z0-9\s]", " ", clean_text(text).lower())).strip()


def _is_complete_quote(text: str) -> bool:
    cleaned = clean_text(text)
    if len(cleaned) < 30 or len(cleaned.split()) < 6:
        return False
    if cleaned[:1].islower():
        return False
    if cleaned.endswith((",", ";", ":")):
        return False
    letters = [char for char in cleaned if char.isalpha()]
    if letters and sum(char.isupper() for char in letters) / len(letters) > 0.8:
        return False
    return True


def _issue_phrase(text: str) -> str:
    phrase = clean_text(text)
    previous = None
    while phrase != previous:
        previous = phrase
        phrase = _DISCOURSE_PREFIX_RE.sub("", phrase)
        phrase = _FUTURE_PREFIX_RE.sub("", phrase)
    parts = re.split(r"[,;]", phrase)
    candidate = parts[0].strip()
    if len(candidate.split()) < 4 and len(parts) > 1:
        candidate = phrase.strip()
    words = candidate.split()
    if len(words) > 8:
        words = words[:8]
    trailing_fragments = STOPWORDS | {"sometimes", "also", "especially", "particularly", "including", "such", "more", "less"}
    while words and words[-1].lower().strip(".,;:") in trailing_fragments:
        words.pop()
    phrase = " ".join(words).strip(" .:,;")
    if len(phrase.split()) < 3:
        return ""
    return phrase


def _short_title(text: str, words: int = 12, gap_type: str | None = None) -> str:
    phrase = _issue_phrase(text)
    if not phrase:
        salient = [
            word.strip(".,;:")
            for word in clean_text(text).split()
            if word.lower().strip(".,;:") not in STOPWORDS and len(word.strip(".,;:")) >= 4
        ]
        phrase = " ".join(salient[:4])
    if not phrase:
        phrase = "issue reported in source paper"
    phrase = phrase[:1].upper() + phrase[1:]
    if gap_type == "future_direction":
        return f"Future direction: {phrase}"[:180]
    if gap_type == "limitation":
        return f"Reported limitation: {phrase}"[:180]
    return phrase[:180]


def _verbatim_sentences(text: str, limit: int = 60) -> list[str]:
    """Return sentence-like substrings without rewriting the source text.

    Unlike the general NLP sentence splitter, this does not replace newlines with
    punctuation, so returned quotes remain verbatim substrings of the supplied text.
    """
    if not text:
        return []
    parts = re.split(r"(?<=[.!?])\s+|\n+", text)
    return [part.strip() for part in parts if len(part.strip()) > 25][:limit]


def _sentence_containing(text: str, term: str) -> str | None:
    for sentence in _verbatim_sentences(text):
        if term.lower() in sentence.lower():
            return sentence[:700]
    return None


def _dedupe_evidence(items: list[GapEvidence]) -> list[GapEvidence]:
    seen: set[tuple[str, str]] = set()
    result: list[GapEvidence] = []
    for item in items:
        key = (item.paper_id, _normalized_quote(item.quote))
        if key not in seen:
            seen.add(key)
            result.append(item)
    return result


def _dedupe_gaps(gaps: list[ResearchGap]) -> list[ResearchGap]:
    seen: set[str] = set()
    result: list[ResearchGap] = []
    for gap in gaps:
        key = gap.id or fingerprint(gap.title)
        if key not in seen:
            seen.add(key)
            result.append(gap)
    return result


def _select_gaps(gaps: list[ResearchGap], max_gaps: int) -> list[ResearchGap]:
    """Limit gaps while preserving type diversity when slots allow.

    This prevents many limitation items from crowding out distinct future
    directions or comparative gaps. It does not lower quality filters.
    """
    deduped = _dedupe_gaps(gaps)
    if len(deduped) <= max_gaps:
        return deduped
    by_type: dict[str, list[ResearchGap]] = {}
    for gap in deduped:
        by_type.setdefault(gap.type, []).append(gap)
    for items in by_type.values():
        items.sort(key=lambda item: -item.confidence)
    type_order = sorted(by_type, key=lambda gap_type: -by_type[gap_type][0].confidence)

    selected: list[ResearchGap] = []
    selected_ids: set[str] = set()
    for gap_type in type_order:
        if len(selected) >= max_gaps:
            break
        best = by_type[gap_type][0]
        selected.append(best)
        selected_ids.add(best.id)
    remaining = sorted(
        (gap for gap in deduped if gap.id not in selected_ids),
        key=lambda item: -item.confidence,
    )
    selected.extend(remaining[: max_gaps - len(selected)])
    return sorted(selected, key=lambda item: -item.confidence)


def _quote_similarity(left: str, right: str) -> float:
    left_norm = _normalized_quote(left)
    right_norm = _normalized_quote(right)
    if not left_norm or not right_norm:
        return 0.0
    if left_norm == right_norm:
        return 1.0
    token_sim = jaccard(set(left_norm.split()), set(right_norm.split()))
    sequence_sim = SequenceMatcher(None, left_norm, right_norm).ratio()
    return max(token_sim, sequence_sim)


def _gaps_near_duplicate(left: ResearchGap, right: ResearchGap) -> bool:
    if left.type != right.type:
        return False
    title_sim = jaccard(tokenize(left.title), tokenize(right.title))
    quote_sim = max(
        (_quote_similarity(a.quote, b.quote) for a in left.evidence for b in right.evidence),
        default=0.0,
    )
    if left.type in {"limitation", "future_direction"}:
        return quote_sim >= 0.65 or (title_sim >= 0.60 and quote_sim >= 0.40)
    # Comparative gaps must share both topic/title and evidence wording; this
    # avoids collapsing genuinely different underexplored areas or approaches.
    return title_sim >= 0.60 and quote_sim >= 0.50


def _merge_similar_gaps(gaps: list[ResearchGap]) -> list[ResearchGap]:
    merged: list[ResearchGap] = []
    for gap in gaps:
        target = next((candidate for candidate in merged if _gaps_near_duplicate(candidate, gap)), None)
        if target is None:
            merged.append(gap)
            continue
        existing = {(item.paper_id, _normalized_quote(item.quote)) for item in target.evidence}
        for item in gap.evidence:
            key = (item.paper_id, _normalized_quote(item.quote))
            if key not in existing:
                target.evidence.append(item)
                existing.add(key)
        target.confidence = _confidence_for_evidence(target.evidence, target.type)
    return merged

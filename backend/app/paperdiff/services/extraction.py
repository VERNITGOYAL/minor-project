"""Document ingestion and paper metadata/profile extraction (not PDF-only)."""

from __future__ import annotations

import io
import logging
import re
from dataclasses import dataclass, field
from pathlib import Path

from app.paperdiff.config import Settings, get_settings
from app.paperdiff.models.papers import PaperProfile
from app.paperdiff.utils.text import (
    clean_text,
    cue_sentences,
    extract_keywords,
    strip_markup,
    tokenize,
)

logger = logging.getLogger(__name__)

TEXT_EXTENSIONS = {".txt", ".text", ".md", ".markdown", ".tex", ".html", ".htm"}
SUPPORTED_EXTENSIONS = TEXT_EXTENSIONS | {".pdf", ".docx"}


class DocumentParseError(ValueError):
    """Raised for unsupported, empty or unreadable uploads."""


@dataclass
class ParsedDocument:
    text: str
    source_format: str
    warnings: list[str] = field(default_factory=list)


class DocumentExtractor:
    """Extracts plain text from supported research-document formats."""

    def __init__(self, settings: Settings | None = None) -> None:
        self.settings = settings or get_settings()

    def extract(self, filename: str, content: bytes) -> ParsedDocument:
        if not content:
            raise DocumentParseError("Uploaded file is empty.")
        size_limit = self.settings.upload_limit_bytes
        if len(content) > size_limit:
            raise DocumentParseError(
                f"File exceeds the {self.settings.max_upload_mb} MB upload limit."
            )
        extension = Path(filename or "").suffix.lower()
        if extension not in SUPPORTED_EXTENSIONS:
            raise DocumentParseError(
                f"Unsupported file type '{extension or '(none)'}'. "
                f"Supported: {', '.join(sorted(SUPPORTED_EXTENSIONS))}."
            )

        warnings: list[str] = []
        if extension in TEXT_EXTENSIONS:
            text = self._decode_text(content)
        elif extension == ".pdf":
            text = self._extract_pdf(content, warnings)
        else:
            text = self._extract_docx(content, warnings)

        if extension in {".html", ".htm"}:
            text = strip_markup(text)
        text = clean_text(text)
        if len(text) > self.settings.max_extracted_chars:
            text = text[: self.settings.max_extracted_chars]
            warnings.append("Extracted text was truncated to the configured character limit.")
        if len(text.strip()) < 40:
            raise DocumentParseError("Could not extract enough readable text from the document.")
        return ParsedDocument(text=text, source_format=extension.lstrip("."), warnings=warnings)

    @staticmethod
    def _decode_text(content: bytes) -> str:
        for encoding in ("utf-8-sig", "utf-8", "latin-1"):
            try:
                return content.decode(encoding)
            except UnicodeDecodeError:
                continue
        return content.decode("utf-8", errors="replace")

    @staticmethod
    def _extract_pdf(content: bytes, warnings: list[str]) -> str:
        try:
            from pypdf import PdfReader  # type: ignore
        except ImportError as exc:
            raise DocumentParseError("PDF support requires the 'pypdf' package.") from exc
        try:
            reader = PdfReader(io.BytesIO(content))
            pages = [(page.extract_text() or "") for page in reader.pages]
        except Exception as exc:
            logger.warning("PDF extraction failed: %s", exc)
            raise DocumentParseError(f"Could not read PDF: {exc}") from exc
        if not any(pages):
            warnings.append("PDF pages contained no extractable text (possibly scanned images).")
        return _normalize_pdf_text("\n".join(pages))

    @staticmethod
    def _extract_docx(content: bytes, warnings: list[str]) -> str:
        try:
            from docx import Document  # type: ignore
        except ImportError as exc:
            raise DocumentParseError("DOCX support requires the 'python-docx' package.") from exc
        try:
            document = Document(io.BytesIO(content))
        except Exception as exc:
            raise DocumentParseError(f"Could not read DOCX: {exc}") from exc
        parts = [paragraph.text for paragraph in document.paragraphs]
        for table in document.tables:
            for row in table.rows:
                parts.append(" | ".join(cell.text for cell in row.cells))
        if not any(parts):
            warnings.append("DOCX contained no readable paragraphs or tables.")
        return "\n".join(parts)


HEADING_WORDS = {
    "abstract", "summary", "keywords", "key words", "index terms", "introduction",
    "related work", "background", "method", "methodology", "methods", "results",
    "discussion", "conclusion", "conclusions", "references", "acknowledgements",
    "acknowledgments", "contents", "figure", "table",
}

METHOD_SECTION_HEADINGS = {
    "method", "methods", "methodology", "methodologies", "approach", "our approach",
    "experimental setup", "experiments", "experiment", "evaluation", "experimental design",
    "study design", "materials and methods", "proposed method", "proposed approach",
}
OBJECTIVE_SECTION_HEADINGS = {
    "objective", "objectives", "aims", "goals", "contributions", "our contributions",
    "introduction", "overview", "paper overview",
}
LIMITATION_SECTION_HEADINGS = {
    "limitation", "limitations", "future work", "future research", "future directions",
    "discussion", "conclusion", "conclusions", "threats to validity",
}
ABSTRACT_HEADINGS = {"abstract", "summary"}
SKIP_BODY_HEADINGS = ABSTRACT_HEADINGS | {
    "keywords", "key words", "index terms", "references", "acknowledgements", "acknowledgments",
    "front_matter",
}

STRONG_METHOD_CUES = (
    "we use", "we apply", "we employ", "we adopt", "we implement", "we conducted",
    "we evaluate", "we evaluated", "we train", "we trained", "we test", "we tested",
    "we measure", "we measured", "we benchmark", "experimental setup", "study design",
    "ablation", "evaluation protocol", "we collected", "we annotated",
)
STRONG_OBJECTIVE_CUES = (
    "we aim", "our aim", "our goal", "our objective", "our objectives", "we investigate",
    "we examine", "we explore", "we propose", "we present", "this paper presents",
    "this paper proposes", "this paper introduces", "our contributions", "we study",
)
STRONG_LIMITATION_CUES = (
    "limitation", "limitations", "limited", "future work", "future research",
    "future directions", "remains unclear", "remains limited", "lack of", "lacks",
    "insufficient", "trade-off", "trade-offs", "threats to validity", "open challenge",
)

_SECTION_HEADING_RE = re.compile(
    r"(?im)^\s*(?:\d+(?:\.\d+)*[.)]?\s+)?"
    r"(abstract|summary|keywords?|key words|index terms|introduction|related work|background|"
    r"methods?|methodology|methodologies|approach|our approach|experimental setup|experiments?|"
    r"evaluation|experimental design|study design|materials and methods|proposed method|"
    r"proposed approach|objectives?|aims|goals|contributions|our contributions|overview|"
    r"paper overview|results|discussion|conclusions?|limitations?|future work|future research|"
    r"future directions|threats to validity|references|acknowledgements|acknowledgments)"
    r"\s*[:.]?\s*$"
)


def _normalize_pdf_text(text: str) -> str:
    """Conservatively repair PDF line wrapping without inventing content.

    - Blank lines remain paragraph boundaries.
    - Headings and sentence-ending lines stay separate.
    - Lowercase continuation lines are joined to the previous line.
    - End-of-line hyphenation is repaired only for likely split words.
    """
    if not text:
        return ""
    lines = text.replace("\r\n", "\n").replace("\r", "\n").split("\n")
    output: list[str] = []
    pending = ""

    def flush() -> None:
        nonlocal pending
        if pending:
            output.append(pending)
            pending = ""

    for raw_line in lines:
        line = raw_line.strip()
        if not line:
            flush()
            output.append("")
            continue
        if not pending:
            pending = line
            continue

        lower = line.lower().strip(" .:-0123456789")
        pending_lower = pending.lower().strip(" .:-0123456789")
        is_heading = lower in HEADING_WORDS or pending_lower in HEADING_WORDS

        # Repair likely PDF hyphenation: "mitiga-\ntion" -> "mitigation".
        if (
            pending.endswith("-")
            and line[:1].islower()
            and len(pending) >= 4
            and pending[-2].isalpha()
        ):
            pending = pending[:-1] + line
            continue

        if is_heading or pending[-1] in ".!?":
            flush()
            pending = line
            continue

        # Join wrapped lines when the continuation is clearly mid-sentence.
        if line[:1].islower() or (pending[-1] in ",;:" and line[:1].isupper()):
            pending = f"{pending} {line}"
            continue

        flush()
        pending = line

    flush()
    return "\n".join(output)


def _title_case_title(title: str) -> str:
    """Title-case an ALL-CAPS title while preserving punctuation and acronyms."""
    if not title:
        return title
    letters = [char for char in title if char.isalpha()]
    if not letters or sum(char.isupper() for char in letters) / len(letters) < 0.8:
        return title
    small_words = {
        "a", "an", "and", "as", "at", "but", "by", "for", "in", "of", "on", "or",
        "the", "to", "vs", "via", "with", "from", "into", "over", "under",
    }
    known_acronyms = {"AI", "ML", "NLP", "LLM", "LLMS", "API", "DOI", "URL", "PDF", "IEEE", "ACM"}

    def cap_segment(segment: str) -> str:
        words = segment.split()
        result: list[str] = []
        for index, word in enumerate(words):
            core = word.strip(".,;:!?()[]\"'")
            upper_core = core.upper()
            if upper_core in known_acronyms:
                replacement = upper_core
            elif index == 0 or index == len(words) - 1 or core.lower() not in small_words:
                replacement = core.capitalize()
            else:
                replacement = core.lower()
            if word.endswith((".", ",", ";", ":", "!", "?")):
                replacement += word[-1]
            result.append(replacement)
        return " ".join(result)

    segments = re.split(r"(:\s*)", title)
    return "".join(cap_segment(segment) if index % 2 == 0 else segment for index, segment in enumerate(segments))


def _section_heading_key(line: str) -> str | None:
    """Detect likely section headings, including Roman-numeral PDF headings."""
    stripped = line.strip()
    if not stripped or len(stripped) > 140 or len(stripped.split()) > 18:
        return None
    numbered = bool(re.match(r"^(?:[IVXLC]+|\d+(?:\.\d+)*)[.)]?\s+", stripped))
    core = re.sub(r"^(?:[IVXLC]+|\d+(?:\.\d+)*)[.)]?\s+", "", stripped).lower().strip(" .:-")
    letters = [char for char in stripped if char.isalpha()]
    uppercase_ratio = sum(char.isupper() for char in letters) / len(letters) if letters else 0.0
    looks_like_heading = numbered or uppercase_ratio > 0.6 or core in HEADING_WORDS

    if core.startswith(("abstract", "summary")):
        return "abstract"
    if core.startswith(("keywords", "key words", "index terms")):
        return "keywords"
    if core.startswith("references"):
        return "references"
    if core.startswith(("acknowledgement", "acknowledgment")):
        return "acknowledgements"
    if not looks_like_heading:
        return None
    if "introduction" in core:
        return "introduction"
    if "related work" in core or "background" in core:
        return "related work"
    if any(token in core for token in ("method", "approach", "experiment", "evaluation", "study design")):
        return "method"
    if any(token in core for token in ("objective", "contribution", "aims", "goals")):
        return "objective"
    if any(
        token in core
        for token in ("limitation", "future work", "future research", "future directions", "discussion", "conclusion", "threats to validity")
    ):
        return "limitation"
    if "results" in core:
        return "results"
    if numbered or uppercase_ratio > 0.8:
        return "other"
    return None


def _split_sections(text: str) -> list[tuple[str, str]]:
    """Return (heading_key, body) sections; front matter is labelled front_matter."""
    sections: list[tuple[str, str]] = []
    current_key = "front_matter"
    current_lines: list[str] = []
    for line in text.splitlines():
        key = _section_heading_key(line)
        if key:
            if current_lines:
                sections.append((current_key, "\n".join(current_lines)))
            current_key = key
            current_lines = []
        else:
            current_lines.append(line)
    if current_lines:
        sections.append((current_key, "\n".join(current_lines)))
    return sections or [("front_matter", text)]


def _is_complete_sentence(sentence: str) -> bool:
    if len(sentence) < 35:
        return False
    if sentence[:1].islower():
        return False
    if sentence.endswith((",", ";", ":")):
        return False
    if len(sentence.split()) < 8:
        return False
    letters = [char for char in sentence if char.isalpha()]
    if letters and sum(char.isupper() for char in letters) / len(letters) > 0.8:
        return False
    return True


def _filter_candidates(
    candidates: list[str], *, exclude: tuple[str, ...] = (), limit: int = 6
) -> list[str]:
    seen: set[str] = set()
    result: list[str] = []
    for candidate in candidates:
        candidate = clean_text(candidate)
        if not _is_complete_sentence(candidate):
            continue
        if any(candidate in blocked for blocked in exclude if blocked):
            continue
        key = candidate.lower()
        if key in seen:
            continue
        seen.add(key)
        result.append(candidate)
        if len(result) >= limit:
            break
    return result


class PaperAnalyzer:
    """Derives a PaperProfile strictly from text present in the upload."""

    def analyze(
        self,
        text: str,
        filename: str = "paper.txt",
        source_format: str | None = None,
    ) -> tuple[PaperProfile, list[str]]:
        clean = clean_text(text)
        warnings: list[str] = []
        if len(clean) < 40:
            raise DocumentParseError("Paper text is too short to analyze.")

        title = _title_case_title(self._find_title(clean))
        sections = _split_sections(clean)
        abstract = self._find_abstract(clean)
        abstract_bodies = [body for heading, body in sections if heading in ABSTRACT_HEADINGS]
        if abstract_bodies:
            abstract = clean_text(abstract_bodies[0])[:3000]
        keyword_text = self._find_keyword_text(clean)
        keywords = self._parse_keywords(keyword_text)
        keyword_source = "declared keywords"
        if not keywords:
            keywords = extract_keywords(f"{title} {abstract}", limit=12)
            keyword_source = "extracted from title/abstract"
            warnings.append("No explicit keyword section found; keywords were extracted from text.")
        if not abstract:
            abstract = clean[:1200]
            warnings.append("No explicit abstract section found; leading text was used.")

        methods = self._extract_methodologies(sections, title=title, abstract=abstract)
        objectives = self._extract_objectives(sections, title=title, abstract=abstract)
        limitations = self._extract_limitations(sections, title=title, abstract=abstract)
        profile = PaperProfile(
            title=title,
            abstract=abstract,
            keywords=keywords[:15],
            topics=keywords[:5],
            research_topic=", ".join(keywords[:3]) or title[:120],
            objectives=objectives,
            methodologies=methods,
            limitations=limitations,
            source_filename=filename,
            source_format=source_format or Path(filename).suffix.lstrip(".") or "txt",
            text_chars=len(clean),
        )
        if not title:
            warnings.append("Title could not be confidently identified; using first sentence.")
        logger.debug("Profile built from %s (%s); keyword source: %s", filename, keyword_source, len(keywords))
        return profile, warnings

    @staticmethod
    def _extract_methodologies(
        sections: list[tuple[str, str]], *, title: str, abstract: str
    ) -> list[str]:
        candidates: list[str] = []
        method_bodies = [body for heading, body in sections if heading in METHOD_SECTION_HEADINGS]
        for body in method_bodies:
            candidates.extend(cue_sentences(body, STRONG_METHOD_CUES, limit=10))
        if not candidates:
            # Fallback for papers without an explicit Methods section: only strong
            # methodological evidence in body sections, never title/abstract text.
            for heading, body in sections:
                if heading in SKIP_BODY_HEADINGS:
                    continue
                candidates.extend(cue_sentences(body, STRONG_METHOD_CUES, limit=6))
        return _filter_candidates(candidates, exclude=(title, abstract), limit=6)

    @staticmethod
    def _extract_objectives(
        sections: list[tuple[str, str]], *, title: str, abstract: str
    ) -> list[str]:
        candidates: list[str] = []
        objective_bodies = [body for heading, body in sections if heading in OBJECTIVE_SECTION_HEADINGS]
        for body in objective_bodies:
            candidates.extend(cue_sentences(body, STRONG_OBJECTIVE_CUES, limit=10))
        if not candidates:
            # Objectives are often stated explicitly in the abstract; allow only strong cues there.
            for heading, body in sections:
                if heading in ABSTRACT_HEADINGS:
                    candidates.extend(cue_sentences(body, STRONG_OBJECTIVE_CUES, limit=6))
        if not candidates:
            for heading, body in sections:
                if heading in SKIP_BODY_HEADINGS:
                    continue
                candidates.extend(cue_sentences(body, STRONG_OBJECTIVE_CUES, limit=6))
        return _filter_candidates(candidates, exclude=(title,), limit=6)

    @staticmethod
    def _extract_limitations(
        sections: list[tuple[str, str]], *, title: str, abstract: str
    ) -> list[str]:
        candidates: list[str] = []
        limitation_bodies = [body for heading, body in sections if heading in LIMITATION_SECTION_HEADINGS]
        for body in limitation_bodies:
            candidates.extend(cue_sentences(body, STRONG_LIMITATION_CUES, limit=10))
        if not candidates:
            # Prefer discussion/conclusion-like body sections before introduction fallback.
            ordered = [
                (heading, body)
                for heading, body in sections
                if heading not in SKIP_BODY_HEADINGS and heading != "introduction"
            ]
            ordered += [(heading, body) for heading, body in sections if heading == "introduction"]
            for heading, body in ordered:
                candidates.extend(cue_sentences(body, STRONG_LIMITATION_CUES, limit=6))
        candidates = [
            candidate
            for candidate in candidates
            if not re.match(
                r"(?i)^(it surveys|this survey|this paper surveys|this paper provides|this paper presents|we review)\b",
                candidate.strip(),
            )
        ]
        return _filter_candidates(candidates, exclude=(title, abstract), limit=6)

    @staticmethod
    def _find_title(text: str) -> str:
        raw_lines = [clean_text(line) for line in text.splitlines()]
        lines = [line for line in raw_lines if line]

        def is_heading(line: str) -> bool:
            lower = line.lower().strip(" .:-0123456789")
            return lower in HEADING_WORDS or bool(re.match(r"^(chapter|section)\s+\d", lower))

        def looks_like_author_or_affiliation(line: str, next_line: str | None) -> bool:
            lower = line.lower()
            if "@" in line or "orcid" in lower:
                return True
            if any(
                token in lower
                for token in ("department", "university", "institute", "school", "college", "laboratory")
            ):
                return True
            words = line.split()
            if next_line and any(
                token in next_line.lower()
                for token in ("department", "university", "institute", "school", "college")
            ):
                if len(words) <= 5 and line.upper() == line:
                    return True
            return False

        # Prefer a multi-line title block at the start of the document.
        title_lines: list[str] = []
        for index, line in enumerate(lines[:40]):
            if is_heading(line):
                break
            next_line = lines[index + 1] if index + 1 < len(lines) else None
            if title_lines and looks_like_author_or_affiliation(line, next_line):
                break
            if len(line) > 240 or (not title_lines and len(tokenize(line)) < 2):
                break
            if line.endswith(".") and title_lines:
                break
            # Author names are usually short ALL-CAPS lines followed by affiliation.
            if not title_lines and len(line.split()) <= 2 and line.upper() == line:
                break
            title_lines.append(line)
            if next_line and is_heading(next_line):
                break
            if next_line and looks_like_author_or_affiliation(next_line, lines[index + 2] if index + 2 < len(lines) else None):
                break
            # Stop after a complete title line that ends a phrase and is followed by a blank-like boundary.
            if len(title_lines) >= 8:
                break
        if title_lines:
            joined = clean_text(" ".join(title_lines))
            if len(tokenize(joined)) >= 3:
                return joined[:300]

        # Fallback: score individual early lines.
        best = ""
        best_score = -1.0
        for index, line in enumerate(lines[:30]):
            if is_heading(line):
                continue
            if len(line) > 240 or len(tokenize(line)) < 3:
                continue
            score = 0.0
            if index == 0:
                score += 3
            score += max(0, 4 - index * 0.15)
            if len(line) <= 180:
                score += 1
            words = line.split()
            capitalized = sum(word[:1].isupper() for word in words if word[:1].isalpha())
            if words:
                score += 2 * capitalized / len(words)
            if line.endswith("."):
                score -= 1.5
            if re.search(r"\b(20\d{2}|19\d{2})\b", line):
                score -= 1
            if score > best_score:
                best_score, best = score, line
        if best:
            return best[:300]
        first_sentence = re.split(r"(?<=[.!?])\s+", text, maxsplit=1)[0]
        return first_sentence[:300]

    @staticmethod
    def _find_abstract(text: str) -> str:
        match = re.search(
            r"(?im)^\s*(?:abstract|summary)\s*[:.\-–—]?\s*",
            text,
        )
        if not match:
            return ""
        remainder = text[match.end():]
        end = re.search(
            r"(?im)^\s*(?:keywords?\b|key words\b|index terms\b|introduction\b|1\.?\s+introduction\b)",
            remainder,
        )
        section = remainder[: end.start()] if end else remainder
        return clean_text(section)[:3000]

    @staticmethod
    def _find_keyword_text(text: str) -> str:
        match = re.search(
            r"(?is)^\s*(?:keywords?|key words|index terms)\s*[:\-–—]?\s*(.{0,800}?)(?=\n\s*\n|\Z)",
            text,
            re.IGNORECASE | re.MULTILINE,
        )
        return match.group(1) if match else ""

    @staticmethod
    def _parse_keywords(raw: str) -> list[str]:
        if not raw:
            return []
        parts = re.split(r"[;,|\n•]+|(?:\s{2,}-\s+)", raw)
        keywords: list[str] = []
        for part in parts:
            item = clean_text(part).strip(" .:*#")
            item = re.sub(r"^\d+[.)]\s*", "", item)
            if 2 <= len(item) <= 80 and len(tokenize(item)) <= 10 and item.lower() not in keywords:
                keywords.append(item)
        return keywords[:15]

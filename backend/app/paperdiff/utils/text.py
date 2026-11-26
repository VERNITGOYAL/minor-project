"""Small, dependency-free text helpers shared by all three modules."""

from __future__ import annotations

import hashlib
import html
import re
import unicodedata
from collections import Counter
from typing import Iterable
from urllib.parse import urlparse

WORD_RE = re.compile(r"[a-z][a-z0-9][a-z0-9\-]{1,}")
SENTENCE_RE = re.compile(r"(?<=[.!?])\s+(?=[A-Z0-9\"'])")
TAG_RE = re.compile(r"<[^>]+>")

STOPWORDS = frozenset(
    """
    a about above after again against all also am an and any are as at be because been before being
    between both but by can could did do does doing down during each few for from further had has
    have having he her here hers herself him himself his how i if in into is it its itself just may
    me might more most my myself no nor not now of off on once only or other our ours ourselves out
    over own same she should so some such than that the their theirs them themselves then there these
    they this those through to too under until up very was we were what when where which while who
    whom why will with you your yours yourself yourselves
    paper study studies research result results method methods approach approaches using used use
    based propose proposed show shows shown however therefore thus moreover furthermore additionally
    significant significantly respectively et al etc via within across among while whereas
   """.split()
)

LIMITATION_CUES = (
    "however", "limitation", "limited", "remains", "unexplored", "lack", "lacks", "lacking",
    "challenge", "not addressed", "unresolved", "scarce", "few studies", "future work",
    "future research", "need to", "yet to", "insufficient", "difficulty", "gap", "overlook",
    "understudied", "does not", "did not", "cannot", "unclear", "open question",
)
OBJECTIVE_CUES = (
    "aim", "objective", "goal", "investigate", "examine", "explore", "analyze", "analyse",
    "evaluate", "understand", "determine", "purpose", "this paper", "we study", "we propose",
)
METHOD_CUES = (
    "method", "approach", "we use", "we apply", "we employ", "algorithm", "dataset", "benchmark",
    "model", "framework", "pipeline", "experiment", "ablation", "train", "survey", "protocol",
)


def clean_text(value: str | None) -> str:
    if not value:
        return ""
    text = html.unescape(value)
    text = text.replace("\u00ad", "").replace("\r\n", "\n").replace("\r", "\n")
    return re.sub(r"[ \t\f\v]+", " ", text).strip()


def strip_markup(value: str | None) -> str:
    if not value:
        return ""
    return clean_text(TAG_RE.sub(" ", value))


def tokenize(value: str | None, *, keep_stopwords: bool = False) -> list[str]:
    if not value:
        return []
    tokens = []
    for raw in WORD_RE.findall(clean_text(value).lower()):
        if not keep_stopwords and raw in STOPWORDS:
            continue
        tokens.append(_light_stem(raw))
    return tokens


def _light_stem(token: str) -> str:
    if len(token) > 5 and token.endswith("ies"):
        return token[:-3] + "y"
    if len(token) > 5 and token.endswith("ing"):
        return token[:-3]
    if len(token) > 5 and token.endswith("ed"):
        return token[:-2]
    if len(token) > 4 and token.endswith("s") and not token.endswith("ss"):
        return token[:-1]
    return token


def keyword_counts(value: str | None) -> Counter[str]:
    return Counter(tokenize(value))


def extract_keywords(value: str | None, limit: int = 12) -> list[str]:
    """Return frequent, meaningful terms ordered by frequency and specificity."""
    counts = keyword_counts(value)
    if not counts:
        return []
    ordered = sorted(counts.items(), key=lambda item: (-item[1], -len(item[0]), item[0]))
    keywords: list[str] = []
    for term, count in ordered:
        if count == 1 and len(keywords) >= 3:
            break
        if term not in keywords:
            keywords.append(term)
        if len(keywords) >= limit:
            break
    return keywords


def sentences(value: str | None) -> list[str]:
    if not value:
        return []
    text = clean_text(value)
    # Split on sentence-ending punctuation or explicit line/paragraph boundaries.
    # Do not insert punctuation that was not present in the source text.
    parts = re.split(r"(?<=[.!?])\s+(?=[A-Z0-9\"'])|\n{2,}", text)
    return [part.strip() for part in parts if len(part.strip()) > 25]


def cue_sentences(value: str | None, cues: Iterable[str], limit: int = 8) -> list[str]:
    matches = []
    for sentence in sentences(value):
        lowered = sentence.lower()
        if any(cue in lowered for cue in cues):
            matches.append(sentence)
        if len(matches) >= limit:
            break
    return matches


def normalize_doi(value: str | None) -> str | None:
    if not value:
        return None
    doi = clean_text(value).lower()
    doi = re.sub(r"^https?://(?:dx\.)?doi\.org/", "", doi)
    doi = re.sub(r"^doi:\s*", "", doi)
    doi = doi.strip().strip("/")
    return doi if doi.startswith("10.") else None


def normalize_title(value: str | None) -> str:
    return " ".join(tokenize(value, keep_stopwords=True))


def canonical_title(value: str | None) -> str:
    """Normalize a title for version-aware deduplication and self-exclusion.

    This removes formatting/version labels but keeps meaningful title words, so
    genuinely different titles are not collapsed merely because they are similar.
    """
    if not value:
        return ""
    text = unicodedata.normalize("NFKC", clean_text(value)).lower()
    text = text.replace("&", " and ")
    text = re.sub(r"[\u2010-\u2015\u2212]", "-", text)
    text = re.sub(
        r"\(\s*(?:preprint|version\s*\d+|v\d+|draft|submitted|accepted|in press|author manuscript)\s*\)",
        " ",
        text,
    )
    text = re.sub(r"\b(?:preprint|version\s*\d+|v\d+)\s*$", " ", text)
    text = re.sub(r"[^a-z0-9\s]", " ", text)
    return re.sub(r"\s+", " ", text).strip()


def title_fingerprint(value: str | None) -> str:
    tokens = sorted(set(tokenize(value)))
    return "|".join(tokens) if tokens else (clean_text(value).lower()[:120] or "untitled")


def fingerprint(value: str) -> str:
    return hashlib.sha256(clean_text(value).encode("utf-8")).hexdigest()[:20]


def safe_url(value: str | None) -> str | None:
    if not value:
        return None
    url = clean_text(value)
    parsed = urlparse(url)
    return url if parsed.scheme in {"http", "https"} and parsed.netloc else None


def cosine(left: dict[str, float], right: dict[str, float]) -> float:
    if not left or not right:
        return 0.0
    shared = set(left) & set(right)
    if not shared:
        return 0.0
    dot = sum(left[term] * right[term] for term in shared)
    norm_left = sum(v * v for v in left.values()) ** 0.5
    norm_right = sum(v * v for v in right.values()) ** 0.5
    if not norm_left or not norm_right:
        return 0.0
    return max(0.0, min(1.0, dot / (norm_left * norm_right)))


def jaccard(left: Iterable[str], right: Iterable[str]) -> float:
    a, b = set(left), set(right)
    if not a or not b:
        return 0.0
    return len(a & b) / len(a | b)


def summary_text(profile: object, *, max_chars: int = 1800) -> str:
    """Build a compact query/document from a PaperProfile-like object."""
    parts = [
        getattr(profile, "title", "") or "",
        getattr(profile, "research_topic", "") or "",
        " ".join(getattr(profile, "keywords", []) or []),
        getattr(profile, "abstract", "") or "",
    ]
    return clean_text(" ".join(parts))[:max_chars]

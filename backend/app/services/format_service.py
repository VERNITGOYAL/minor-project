import re
import statistics

import pymupdf as fitz


FORMAT_PROFILES = [
    {
        "id": "ieee",
        "name": "IEEE",
        "page_size": "any",
        "columns": "two",
        "font_range": (8.0, 11.0),
        "margins": None,
        "sections": ("abstract", "references"),
        "citation": "numeric",
    },
    {
        "id": "acm",
        "name": "ACM",
        "page_size": "any",
        "columns": "two",
        "font_range": (8.0, 12.0),
        "margins": None,
        "sections": ("abstract", "references"),
        "citation": "numeric",
    },
    {
        "id": "apa7",
        "name": "APA 7th",
        "page_size": "letter",
        "columns": "one",
        "font_range": (10.5, 12.5),
        "margins": (0.8, 1.2),
        "sections": ("abstract", "references"),
        "citation": "author_date",
    },
    {
        "id": "mla9",
        "name": "MLA 9th",
        "page_size": "letter",
        "columns": "one",
        "font_range": (10.5, 12.5),
        "margins": (0.8, 1.2),
        "sections": ("works_cited",),
        "citation": "author_page",
    },
    {
        "id": "chicago17",
        "name": "Chicago 17th",
        "page_size": "letter",
        "columns": "one",
        "font_range": (10.5, 12.5),
        "margins": (0.8, 1.2),
        "sections": ("bibliography",),
        "citation": None,
    },
    {
        "id": "harvard",
        "name": "Harvard",
        "page_size": "letter",
        "columns": "one",
        "font_range": (10.5, 12.5),
        "margins": (0.8, 1.2),
        "sections": ("references",),
        "citation": "author_date",
    },
]

SECTION_PATTERNS = {
    "abstract": r"\babstract\b",
    "references": r"\b(?:references|reference list)\b",
    "works_cited": r"\bworks cited\b",
    "bibliography": r"\bbibliography\b",
}


def _weighted_median(values: list[tuple[float, int]]) -> float | None:
    if not values:
        return None

    ordered = sorted(values)
    halfway = sum(weight for _, weight in ordered) / 2
    cumulative = 0
    for value, weight in ordered:
        cumulative += weight
        if cumulative >= halfway:
            return value
    return ordered[-1][0]


def _document_features(content: bytes) -> dict:
    try:
        document = fitz.open(stream=content, filetype="pdf")
    except (fitz.FileDataError, RuntimeError) as error:
        raise ValueError("This file is not a readable PDF.") from error

    with document:
        if document.needs_pass:
            raise ValueError("Password-protected PDFs cannot be checked.")
        if not document.page_count:
            raise ValueError("This PDF has no pages.")
        if document.page_count > 300:
            raise ValueError("Format checking supports PDFs up to 300 pages.")

        page_texts = []
        font_sizes = []
        page_margins = []
        page_sizes = []
        two_column_pages = 0
        text_pages = 0

        for page in document:
            page_text = page.get_text("text")
            page_texts.append(page_text)
            page_sizes.append((page.rect.width, page.rect.height))

            spans = [
                span
                for block in page.get_text("dict")["blocks"]
                if block.get("type") == 0
                for line in block.get("lines", [])
                for span in line.get("spans", [])
                if span.get("text", "").strip()
            ]
            if spans:
                text_pages += 1
                min_x = min(span["bbox"][0] for span in spans)
                min_y = min(span["bbox"][1] for span in spans)
                max_x = max(span["bbox"][2] for span in spans)
                max_y = max(span["bbox"][3] for span in spans)
                page_margins.append(
                    (
                        min_x / 72,
                        min_y / 72,
                        (page.rect.width - max_x) / 72,
                        (page.rect.height - max_y) / 72,
                    )
                )
                font_sizes.extend(
                    (float(span["size"]), max(1, len(span["text"].strip())))
                    for span in spans
                )

            text_blocks = [
                block
                for block in page.get_text("blocks")
                if len(block) > 4
                and isinstance(block[4], str)
                and len(block[4].strip()) >= 40
                and block[2] - block[0] < page.rect.width * 0.68
            ]
            midpoint = page.rect.width / 2
            left_blocks = [block for block in text_blocks if block[0] < midpoint]
            right_blocks = [block for block in text_blocks if block[0] >= midpoint]
            if len(left_blocks) >= 3 and len(right_blocks) >= 3:
                two_column_pages += 1

        text = "\n".join(page_texts)
        if len(re.sub(r"\s+", "", text)) < 300:
            raise ValueError(
                "This PDF has too little extractable text. Scanned or image-only "
                "PDFs need OCR before they can be checked."
            )

        typical_width = statistics.median(width for width, _ in page_sizes)
        typical_height = statistics.median(height for _, height in page_sizes)
        page_size = "other"
        if abs(typical_width - 612) <= 8 and abs(typical_height - 792) <= 8:
            page_size = "letter"
        elif abs(typical_width - 595.3) <= 8 and abs(typical_height - 841.9) <= 8:
            page_size = "a4"

        median_margins = (
            tuple(
                statistics.median(page[index] for page in page_margins)
                for index in range(4)
            )
            if page_margins
            else None
        )

        return {
            "text": text,
            "sections": {
                name
                for name, pattern in SECTION_PATTERNS.items()
                if re.search(pattern, text, flags=re.IGNORECASE)
            },
            "font_size": _weighted_median(font_sizes),
            "page_size": page_size,
            "two_columns": (
                text_pages > 0 and two_column_pages / text_pages >= 0.4
            ),
            "margins": median_margins,
            "page_count": document.page_count,
        }


def _check_profile(profile: dict, features: dict) -> dict:
    checks = []

    for section in profile["sections"]:
        passed = section in features["sections"]
        section_name = {
            "works_cited": "Works Cited section",
            "bibliography": "Bibliography section",
        }.get(section, f"{section.title()} section")
        checks.append(
            {
                "name": section_name,
                "passed": passed,
                "detail": (
                    "Section heading detected."
                    if passed
                    else f"Could not find a {section_name.lower()} heading."
                ),
            }
        )

    text = features["text"]
    citation_patterns = {
        "numeric": r"\[\s*\d+(?:\s*[-,]\s*\d+)*\s*\]",
        "author_date": r"\([A-Z][A-Za-z'’-]+(?:\s+et al\.)?,?\s+(?:19|20)\d{2}[a-z]?\)",
        "author_page": r"\([A-Z][A-Za-z'’-]+(?:\s+\d{1,4})\)",
    }
    citation_labels = {
        "numeric": "numbered in-text citations",
        "author_date": "author-date in-text citations",
        "author_page": "author-page in-text citations",
        "references": "a references or bibliography section",
    }
    citation_style = profile["citation"]
    if citation_style:
        citation_found = bool(
            re.search(citation_patterns[citation_style], text, flags=re.IGNORECASE)
        )
        checks.append(
            {
                "name": "Citation pattern",
                "passed": citation_found,
                "detail": (
                    f"Detected {citation_labels[citation_style]}."
                    if citation_found
                    else f"Could not detect {citation_labels[citation_style]}."
                ),
            }
        )

    if profile["page_size"] != "any":
        passed = features["page_size"] == profile["page_size"]
        checks.append(
            {
                "name": "Page size",
                "passed": passed,
                "detail": (
                    f"{profile['page_size'].title()} page size detected."
                    if passed
                    else f"Expected US Letter pages; detected {features['page_size'].upper()}."
                ),
            }
        )

    expected_columns = profile["columns"]
    if expected_columns != "any":
        has_expected_columns = (
            features["two_columns"] if expected_columns == "two" else not features["two_columns"]
        )
        checks.append(
            {
                "name": "Column layout",
                "passed": has_expected_columns,
                "detail": (
                    f"{'Two' if expected_columns == 'two' else 'Single'}-column layout detected."
                    if has_expected_columns
                    else f"Expected a {'two' if expected_columns == 'two' else 'single'}-column layout."
                ),
            }
        )

    font_size = features["font_size"]
    minimum_font, maximum_font = profile["font_range"]
    font_passed = font_size is not None and minimum_font <= font_size <= maximum_font
    checks.append(
        {
            "name": "Body font size",
            "passed": font_passed,
            "detail": (
                f"Typical text is about {font_size:.1f} pt."
                if font_passed
                else (
                    f"Typical text is about {font_size:.1f} pt; "
                    if font_size is not None
                    else "Could not estimate the body font size; "
                )
                + f"the common range is {minimum_font:g}–{maximum_font:g} pt."
            ),
        }
    )

    if profile["margins"]:
        margins = features["margins"]
        min_margin, max_margin = profile["margins"]
        margins_passed = margins is not None and all(
            min_margin <= margin <= max_margin for margin in margins
        )
        checks.append(
            {
                "name": "Page margins",
                "passed": margins_passed,
                "detail": (
                    "Estimated margins are close to the usual 1-inch requirement."
                    if margins_passed
                    else "Estimated margins differ from the usual 1-inch requirement; "
                    "page headers and footers can affect this estimate."
                ),
            }
        )

    score = round(100 * sum(check["passed"] for check in checks) / len(checks))
    return {
        "id": profile["id"],
        "name": profile["name"],
        "score": score,
        "checks": checks,
    }


def check_paper_format(content: bytes) -> dict:
    if b"%PDF-" not in content[:1024]:
        raise ValueError("The uploaded file does not appear to be a PDF.")

    features = _document_features(content)
    formats = [_check_profile(profile, features) for profile in FORMAT_PROFILES]
    formats.sort(key=lambda result: result["score"], reverse=True)

    top_score = formats[0]["score"]
    next_score = formats[1]["score"] if len(formats) > 1 else 0
    confidence = (
        "high"
        if top_score >= 80 and top_score - next_score >= 15
        else "medium"
        if top_score >= 65 and top_score > next_score
        else "low"
    )

    return {
        "detected_format": formats[0]["id"],
        "detected_name": formats[0]["name"],
        "confidence": confidence,
        "page_count": features["page_count"],
        "formats": formats,
    }

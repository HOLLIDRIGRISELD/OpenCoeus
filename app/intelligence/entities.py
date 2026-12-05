"""Deterministic entity extraction.

These helpers only return information that is supported by the supplied text or
metadata. When a value cannot be established the field stays ``None``; OpenCoeus
must never invent a date or organisation just to make a filename look complete.
"""

from __future__ import annotations

import re
from datetime import date
from pathlib import Path

_MONTHS = (
    "January|February|March|April|May|June|July|August|September|October|November|December"
)

_DATE_PATTERNS = (
    re.compile(r"\b(20\d{2})-(\d{2})-(\d{2})\b"),
    re.compile(r"\b(\d{1,2})[/.](\d{1,2})[/.](20\d{2})\b"),
    re.compile(
        rf"\b({_MONTHS})\s+(\d{{1,2}})(?:st|nd|rd|th)?,?\s+(20\d{{2}})\b", re.IGNORECASE
    ),
    re.compile(rf"\b({_MONTHS})\s+(20\d{{2}})\b", re.IGNORECASE),
    re.compile(r"\b(20\d{2})\b"),
)

_ORG_PATTERN = re.compile(
    r"\b([A-Z][A-Za-z0-9&.'\- ]{2,60}?"
    r"(?:University|College|Institute|School|Bank|Limited|Ltd\.?|Inc\.?|PLC|GmbH|Corporation|Company|Group))\b"
)

_DOC_TYPE_HINTS: dict[str, tuple[str, ...]] = {
    "Assignment": ("assignment", "coursework", "submission", "marking rubric"),
    "Lecture Notes": ("lecture notes", "seminar", "tutorial", "reading list"),
    "Research Paper": ("abstract", "literature review", "methodology", "doi"),
    "Presentation": ("slide", "presentation", "agenda"),
    "Invoice": ("invoice", "bill to", "subtotal", "amount due"),
    "Receipt": ("receipt", "cashier", "change due", "order total"),
    "Statement": ("statement", "account number", "opening balance", "closing balance", "iban"),
    "Contract": ("contract", "agreement", "terms and conditions", "governing law", "termination"),
    "Report": ("report", "executive summary", "recommendations", "action items"),
    "Manual": ("manual", "installation", "configuration", "troubleshooting"),
    "Spreadsheet": ("worksheet", "spreadsheet", "budget", "forecast"),
}

#: Type hints are looked for in the opening of a document, not in code bodies or
#: test fixtures that merely mention a domain word deep inside the text.
_TYPE_HINT_HEAD_CHARS = 4_000
_TYPE_HINT_TITLE_CHARS = 200
_DATE_SCAN_CHARS = 8_000

#: Suffixes whose contents are program source rather than a business document.
#: Markup/data formats used for web pages are deliberately excluded because they
#: have their own structural classification rules.
_SOURCE_CODE_SUFFIXES = frozenset(
    {
        ".py", ".pyi", ".js", ".jsx", ".mjs", ".cjs", ".ts", ".tsx", ".java",
        ".kt", ".kts", ".c", ".h", ".cpp", ".hpp", ".cc", ".cxx", ".hxx",
        ".hh", ".ipp", ".cs", ".go", ".rs", ".rb", ".php", ".swift", ".scala",
        ".sh", ".bash", ".zsh", ".ps1", ".sql", ".css", ".scss", ".less",
        ".vue", ".svelte", ".lua", ".pl", ".pm", ".r", ".ipynb",
        ".yaml", ".yml", ".toml", ".ini", ".cfg", ".conf", ".env",
        ".properties", ".gradle", ".cmake", ".mk",
    }
)


_NON_DOCUMENT_NAMES = frozenset(
    {
        ".gitignore", ".gitattributes", ".dockerignore", ".editorconfig",
        "cachedir.tag", "makefile", "dockerfile", "pyproject.toml",
        "setup.cfg", "setup.py", "requirements.txt", "package.json",
        "package-lock.json", "poetry.lock", "uv.lock",
    }
)


def is_source_code(filename: str, category_path: str | None = None) -> bool:
    """Return whether a file identifies program source or project metadata.

    Source and metadata files often contain domain words as literals,
    identifiers or test data. They must not inherit a document type from those
    incidental matches. A classifier result for source code is trusted even when
    the filename has no recognisable suffix.
    """

    if category_path == "Technical/Source Code" or (
        category_path and category_path.startswith("Technical/Source Code/")
    ):
        return True
    path = Path(filename)
    name = path.name.lower()
    if name == ".env" or name.startswith(".env."):
        return True
    return name in _NON_DOCUMENT_NAMES or path.suffix.lower() in _SOURCE_CODE_SUFFIXES


_GENERIC_FILENAME_WORDS = {
    "scan", "img", "image", "photo", "document", "doc", "file", "new", "final", "copy",
    "draft", "version", "v", "untitled", "download", "attachment", "screenshot", "tmp",
    "govdocs1", "govdocs", "microsoft", "word", "powerpoint", "excel",
}

_TITLE_MARKUP_START = re.compile(
    r"^(?:<|\[|\{|//|/\*|const\b|let\b|var\b|import\b|from\b|def\b|class\b|"
    r"function\b|return\b|await\b|SELECT\b|CREATE\b|ALTER\b|DROP\b|INSERT\b|UPDATE\b|DELETE\b)",
    re.IGNORECASE,
)
_TITLE_PROPERTY = re.compile(r"^[A-Za-z][A-Za-z0-9 _-]{0,34}\s*:")
_ICS_SUMMARY = re.compile(r"^SUMMARY\s*:\s*(.+)$", re.IGNORECASE)
_EMAIL_SUBJECT = re.compile(r"^[ \t]*subject[ \t]*:[ \t]*(.+)$", re.IGNORECASE | re.MULTILINE)
_EMAIL_FROM = re.compile(r"^[ \t]*from[ \t]*:", re.IGNORECASE | re.MULTILINE)
_GREETING = re.compile(
    r"^(?:dear|hi|hello|good morning|good afternoon|to whom it may concern)\b",
    re.IGNORECASE,
)
_BOILERPLATE = re.compile(
    r"^(?:this file is part of|this source code form is subject to|copyright\b|"
    r"all rights reserved\b|permission is hereby granted|licensed under\b|"
    r"distributed under the terms|license,\s*v\.|if a copy of the mpl|"
    r"file, you can obtain one at|mozilla public license|"
    r"gnu (?:lesser )?general public license|apache license)",
    re.IGNORECASE,
)
_LOG_LINE = re.compile(
    r"^(?:ok\b|error\b|warning\b|info\b|debug\b|traceback\b|updating job status\b|"
    r"\d{4}-\d{2}-\d{2}[ t]|\[[^\]]+\]|pid\s*[:=])",
    re.IGNORECASE,
)
_CORPUS_LABEL = re.compile(r"\b(?:govdocs\d*|sample\d+|dataset\d*)\b", re.IGNORECASE)
_SOURCE_APP_TITLE = re.compile(r"^(?:microsoft\s+(?:word|powerpoint|excel)|adobe\s+acrobat)\b", re.IGNORECASE)
_TITLE_SEPARATOR = re.compile(r"\s+[-–—|·]\s+")
_GENERIC_TITLES = {
    "page not found",
    "404 not found",
    "home",
    "home page",
    "contents",
    "table of contents",
    "abstract",
    "introduction",
    "powerpoint presentation",
    "presentation",
    "slide deck",
    "page 1",
    "untitled",
}
_GENERIC_TITLE_PATTERN = re.compile(
    r"^(?:jpg|jpeg|png|gif|svg|webp|pdf|xml|csv|html|htm|docx?|xlsx?|pptx?|txt|"
    r"zip|gzip(?:\s*\(gz\))?)\s+data\s+sets?$",
    re.IGNORECASE,
)
_GENERIC_TITLE_WORDS = {
    "agreement", "commoncrawl", "content", "contents", "creation", "data", "dataset",
    "datasets", "description", "edinburgh", "information", "license", "licence",
    "napier", "provenance", "raise", "related", "set", "sets", "university",
}
TITLE_SCAN_LINES = 8


def _contains_hint(haystack: str, hint: str) -> bool:
    """Match a hint as a whole word or as a multi-word phrase.

    Plain substring matching makes short hints such as ``vat`` fire inside
    unrelated words (``private``, ``advocate``), which was the main source of
    spurious ``Invoice`` document types.
    """

    if " " in hint or not hint.isalnum():
        return hint in haystack
    return re.search(rf"\b{re.escape(hint)}\b", haystack) is not None


def extract_date(text: str) -> str | None:
    """Find the most plausible date, preferring ISO and day/month/year forms."""

    text = text[:_DATE_SCAN_CHARS]
    for pattern in _DATE_PATTERNS[:3]:
        match = pattern.search(text)
        if not match:
            continue
        try:
            if pattern is _DATE_PATTERNS[0]:
                year, month, day = (int(part) for part in match.groups())
                return date(year, month, day).isoformat()
            if pattern is _DATE_PATTERNS[1]:
                first, second, year = (int(part) for part in match.groups())
                for month, day in ((second, first), (first, second)):
                    try:
                        return date(year, month, day).isoformat()
                    except ValueError:
                        continue
                continue
            if pattern is _DATE_PATTERNS[2]:
                month_name, day, year = match.group(1), int(match.group(2)), int(match.group(3))
                month = _MONTHS.lower().split("|").index(month_name.lower()) + 1
                return date(year, month, day).isoformat()
        except (ValueError, AttributeError):
            continue
    match = _DATE_PATTERNS[3].search(text)
    if match:
        month_name, year = match.group(1), int(match.group(2))
        month = _MONTHS.lower().split("|").index(month_name.lower()) + 1
        return f"{year:04d}-{month:02d}"
    match = _DATE_PATTERNS[4].search(text)
    return match.group(1) if match else None


def extract_organisation(text: str) -> str | None:
    match = _ORG_PATTERN.search(text)
    if not match:
        return None
    candidate = " ".join(match.group(1).split())
    return candidate if 3 <= len(candidate) <= 80 else None


def extract_document_type(text: str, category_path: str | None = None) -> str | None:
    """Infer a document type from distinctive terms near the start of a file.

    Matching is word-boundary aware and restricted to the opening of the text.
    A single ambiguous word buried in a source file or a test fixture must not
    turn it into an invoice; genuine invoices, receipts and statements put their
    identifying fields in the first few lines.
    """

    head = text[:_TYPE_HINT_HEAD_CHARS].lower()
    opening = text[:_TYPE_HINT_TITLE_CHARS].lower()
    best: tuple[int, str] | None = None
    for document_type, hints in _DOC_TYPE_HINTS.items():
        score = sum(1 for hint in hints if _contains_hint(head, hint))
        if not score:
            continue
        if score == 1 and not any(_contains_hint(opening, hint) for hint in hints):
            continue
        if best is None or score > best[0]:
            best = (score, document_type)
    if best:
        return best[1]
    if category_path:
        leaf = category_path.split("/")[-1]
        mapping = {
            "Assignments": "Assignment",
            "Lecture Notes": "Lecture Notes",
            "Research": "Research Paper",
            "Presentations": "Presentation",
            "Invoices": "Invoice",
            "Receipts": "Receipt",
            "Statements": "Statement",
            "Contracts": "Contract",
            "Reports": "Report",
            "Documentation": "Documentation",
        }
        if leaf in mapping:
            return mapping[leaf]
    return None


def normalise_title_candidate(raw: str) -> str:
    """Remove presentation markers while keeping the title's words intact."""

    candidate = raw.replace("\ufffd", " ")
    candidate = " ".join(candidate.split())
    candidate = re.sub(r"^[\s>*\-#`~_]+", "", candidate)
    candidate = candidate.strip(" -|#*_`~\"'")
    return candidate.rstrip(":")


def is_usable_title(candidate: str, *, max_length: int = 100) -> bool:
    """Return whether a candidate reads like a document title.

    Rejects syntax/markup/logs/boilerplate, corpus labels, source-app names,
    all-caps headlines, and sentence fragments. Deterministic: no model/library.
    """

    if not 3 <= len(candidate) <= max_length or not candidate[0].isupper():
        return False
    if candidate.endswith((".", "!", "?")):
        return False
    lowered = candidate.lower()
    if lowered in _GENERIC_TITLES or _GENERIC_TITLE_PATTERN.match(lowered):
        return False
    if any(segment.strip() in _GENERIC_TITLES for segment in _TITLE_SEPARATOR.split(lowered)):
        return False
    if _GREETING.match(candidate) or _BOILERPLATE.match(candidate):
        return False
    if _LOG_LINE.match(candidate) or _CORPUS_LABEL.search(candidate) or _SOURCE_APP_TITLE.match(candidate):
        return False
    if _TITLE_MARKUP_START.match(candidate) or _TITLE_PROPERTY.match(candidate):
        return False
    if any(token in candidate for token in ("=", ";", "{", "}", "<", ">", "\\", "|")):
        return False
    if candidate.count(",") >= 2 or candidate.count(":") >= 2:
        return False
    letters = [c for c in candidate if c.isalpha()]
    if len(letters) >= 8 and sum(c.isupper() for c in letters) / len(letters) > 0.9:
        return False
    words = [word.lower() for word in re.findall(r"\b[^\W\d_]+\b", candidate, re.UNICODE)]
    if len(words) < 2 or not set(words) - _GENERIC_TITLE_WORDS:
        return False
    # sentence fragment / headline heuristic: too many words and looks like prose line
    if len(words) > 12:
        return False
    return sum(character.isalpha() for character in candidate) >= 6


def clean_title_from_filename(filename: str) -> str:
    """Turn a poor filename into a readable fallback title.

    Preserves short numeric IDs; strips long IDs, corpus labels, source-app
    residue, and generic words. Falls back to original stem when nothing useful.
    """

    stem = Path(filename).stem
    # remove source-app boilerplate prefix
    stem = re.sub(r"^(?:microsoft\s+(?:word|powerpoint|excel)\s*[-_ ]*)", "", stem, flags=re.IGNORECASE)
    stem = re.sub(r"[_\-]+", " ", stem)
    stem = re.sub(r"^\d{5,}", "", stem)
    stem = re.sub(r"\b(?:19|20)\d{2}[-_ ]?\d{0,2}[-_ ]?\d{0,2}\b", " ", stem)
    words = []
    for word in stem.split():
        cleaned = word.strip(".,;:()[]{}")
        lowered = cleaned.lower()
        if not cleaned or lowered in _GENERIC_FILENAME_WORDS:
            continue
        if _CORPUS_LABEL.fullmatch(cleaned):
            continue
        words.append(cleaned)
    result = " ".join(words).strip()
    if not result:
        # keep short numeric/original id for traceability
        raw = Path(filename).stem.strip()
        result = raw[:120]
    return result[:120]


def extract_title(text: str, filename: str, metadata_title: str | None = None) -> tuple[str, bool]:
    """Return ``(title, supported_by_document)``.

    ``supported_by_document`` is False when the title is only a cleaned filename,
    which must lower confidence in any recommendation derived from it.
    """

    if metadata_title:
        cleaned = normalise_title_candidate(metadata_title)
        if is_usable_title(cleaned, max_length=140):
            return cleaned, True
    lines = text.splitlines()
    if _EMAIL_FROM.search(text):
        subject = _EMAIL_SUBJECT.search(text)
        if subject:
            candidate = normalise_title_candidate(subject.group(1))
            if is_usable_title(candidate):
                return candidate, True
    for line in lines:
        summary = _ICS_SUMMARY.match(line.strip())
        if summary:
            candidate = normalise_title_candidate(summary.group(1)).rstrip(".")
            if is_usable_title(candidate):
                return candidate, True
    for line in [line for line in lines if line.strip()][:TITLE_SCAN_LINES]:
        candidate = normalise_title_candidate(line)
        if is_usable_title(candidate):
            return candidate, True
    return clean_title_from_filename(filename), False

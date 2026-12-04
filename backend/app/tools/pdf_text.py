"""PDF text extraction, chunking and lightweight keyword retrieval.

The technical guidance document is untrusted data: its text is only ever placed
inside delimited untrusted blocks in prompts.
"""

from __future__ import annotations

import logging
import re
from collections import Counter
from pathlib import Path

logger = logging.getLogger(__name__)
_WORD_RE = re.compile(r"[A-Za-z_][A-Za-z0-9_]{2,}")
_STOPWORDS = frozenset(
    "the and for with that this from are was were will shall should must can not you your use using into "
    "have has had any all its their there then than when what which while also each more most such only "
    "def class import return self none true false".split()
)


class InvalidPdfError(ValueError):
    """Raised when an uploaded file is not a readable PDF."""


def looks_like_pdf(path: Path) -> bool:
    """Cheap magic-byte check (``%PDF-`` within the first 1 KiB)."""
    try:
        with open(path, "rb") as fh:
            return b"%PDF-" in fh.read(1024)
    except OSError:
        return False


def validate_pdf(path: Path) -> int:
    """Open the PDF with pypdf and return its page count.

    Raises:
        InvalidPdfError: if the file is not a readable PDF.
    """
    from pypdf import PdfReader

    if not looks_like_pdf(path):
        raise InvalidPdfError("file is not a PDF (missing %PDF- header)")
    try:
        reader = PdfReader(str(path))
        if reader.is_encrypted:
            try:
                reader.decrypt("")
            except Exception as exc:  # noqa: BLE001
                raise InvalidPdfError("encrypted PDFs are not supported") from exc
        return len(reader.pages)
    except InvalidPdfError:
        raise
    except Exception as exc:  # noqa: BLE001 - pypdf raises many types
        raise InvalidPdfError(f"unreadable PDF: {type(exc).__name__}") from exc


def extract_pdf_text(path: Path, max_pages: int = 500) -> str:
    """Extract plain text from up to ``max_pages`` pages, tolerating bad pages."""
    from pypdf import PdfReader

    reader = PdfReader(str(path))
    if reader.is_encrypted:
        reader.decrypt("")
    parts: list[str] = []
    for index, page in enumerate(reader.pages[:max_pages]):
        try:
            text = page.extract_text() or ""
        except Exception:  # noqa: BLE001
            logger.warning("could not extract text from page %d", index + 1)
            text = ""
        if text.strip():
            parts.append(f"[page {index + 1}]\n{text.strip()}")
    return "\n\n".join(parts)


def chunk_text(text: str, chunk_chars: int = 4000) -> list[str]:
    """Split text into chunks of at most ``chunk_chars``, preferring paragraph boundaries."""
    if not text:
        return []
    chunks: list[str] = []
    current = ""
    for para in re.split(r"\n\s*\n", text):
        para = para.strip()
        if not para:
            continue
        while len(para) > chunk_chars:
            if current:
                chunks.append(current)
                current = ""
            chunks.append(para[:chunk_chars])
            para = para[chunk_chars:]
        if len(current) + len(para) + 2 > chunk_chars and current:
            chunks.append(current)
            current = para
        else:
            current = f"{current}\n\n{para}" if current else para
    if current:
        chunks.append(current)
    return chunks


def _terms(text: str) -> Counter[str]:
    return Counter(w.lower() for w in _WORD_RE.findall(text) if w.lower() not in _STOPWORDS)


def select_relevant_chunks(chunks: list[str], query: str, k: int = 3, max_chars: int = 8000) -> list[str]:
    """Return up to ``k`` chunks with the highest keyword overlap with ``query``."""
    if not chunks:
        return []
    query_terms = _terms(query)
    scored = []
    for index, chunk in enumerate(chunks):
        chunk_terms = _terms(chunk)
        score = sum(min(count, chunk_terms[t]) for t, count in query_terms.items() if t in chunk_terms)
        scored.append((score, -index, chunk))
    scored.sort(reverse=True)
    picked: list[str] = []
    used = 0
    for score, _, chunk in scored[:k]:
        if score <= 0 and picked:
            break
        if used + len(chunk) > max_chars:
            continue
        picked.append(chunk)
        used += len(chunk)
    return picked

"""Conservative normalization for extracted statutory PDF text."""

from __future__ import annotations

import re
import unicodedata
from typing import Any


_MOJIBAKE_MARKERS = (
    "\u00c3", "\u00c2", "\u00e2\u20ac", "\u00e2\u20ac\u2122",
    "\u00e2\u20ac\u0153", "\u00e2\u20ac\u009d", "\u00ef\u00bf\u00bd",
)


def _repair_mojibake(text: str) -> str:
    """Repair recognizable UTF-8 decoded as Windows-1252, at most twice."""
    for _ in range(2):
        if not any(marker in text for marker in _MOJIBAKE_MARKERS):
            break
        try:
            encoded = bytearray()
            for character in text:
                try:
                    encoded.extend(character.encode("cp1252"))
                except UnicodeEncodeError:
                    codepoint = ord(character)
                    if 0x80 <= codepoint <= 0x9F:
                        encoded.append(codepoint)
                    else:
                        raise
            repaired = bytes(encoded).decode("utf-8")
        except (UnicodeEncodeError, UnicodeDecodeError):
            break
        old_markers = sum(text.count(marker) for marker in _MOJIBAKE_MARKERS)
        new_markers = sum(repaired.count(marker) for marker in _MOJIBAKE_MARKERS)
        if new_markers >= old_markers:
            break
        text = repaired
    return text


def clean_extracted_text(text: str) -> str:
    """Normalize extraction artifacts without rewriting legal wording."""
    text = unicodedata.normalize("NFC", _repair_mojibake(str(text)))
    text = text.replace("\r\n", "\n").replace("\r", "\n")
    # These publisher labels and page numbers are removed only as standalone lines.
    text = re.sub(r"(?im)^[ \t]*(?:IndiaCode|India Code)[ \t]*$", "", text)
    text = re.sub(r"(?m)^[ \t]*\d{1,3}[ \t]*$", "", text)
    lines = [line.rstrip() for line in text.split("\n")]
    text = "\n".join(lines)
    text = re.sub(r"[ \t]+", " ", text)
    text = re.sub(r"\n{3,}", "\n\n", text)
    return text.strip()


def clean_extracted_pages(pages: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Attach cleaned page text while retaining raw extraction for provenance."""
    cleaned = []
    for index, page in enumerate(pages, start=1):
        original = str(page.get("original_text", page.get("text", "")) or "")
        cleaned.append({
            "page_number": int(page.get("page_number", index)),
            "original_text": original,
            "cleaned_text": clean_extracted_text(original),
        })

    # Remove only repeated, recognizable Act/Rules running titles. Raw source
    # text remains available in original_text for debugging and provenance.
    title_pattern = re.compile(
        r"^(?:THE\s+)?[A-Z][A-Z0-9 ,()'&.\-]{5,120}\b"
        r"(?:ACT|SANHITA|ADHINIYAM|RULES)\b(?:.*\b(?:19|20)\d{2}\b)?$",
        re.I,
    )
    title_counts: dict[str, int] = {}
    for page in cleaned:
        for line in set(page["cleaned_text"].splitlines()):
            title = re.sub(r"\s+", " ", line.strip()).casefold()
            if title and title_pattern.fullmatch(line.strip()):
                title_counts[title] = title_counts.get(title, 0) + 1
    repeated_titles = {title for title, count in title_counts.items() if count > 1}
    if repeated_titles:
        for page in cleaned:
            page["cleaned_text"] = "\n".join(
                line for line in page["cleaned_text"].splitlines()
                if re.sub(r"\s+", " ", line.strip()).casefold() not in repeated_titles
            ).strip()
    return cleaned

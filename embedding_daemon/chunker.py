from __future__ import annotations

import re
from dataclasses import dataclass
from pathlib import Path
from typing import Any


SECTION_HEADING_RE = re.compile(
    r"^\s*(?P<heading>"
    r"제\s*(?P<article_no>\d+)\s*조(?:\s*\([^)]+\))?.*"
    r"|Article\s+(?P<article_en>\d+).*"
    r"|보상하는\s+손해.*"
    r"|보상하지\s+않는\s+손해.*"
    r"|보험금\s+지급기준.*"
    r")\s*$",
    re.IGNORECASE,
)


@dataclass(frozen=True)
class Chunk:
    content: str
    metadata: dict[str, Any]


def chunk_text(
    text: str,
    *,
    source_file_name: str,
    coverage_type: str,
    chunk_size: int = 1000,
    overlap: int = 150,
    base_metadata: dict[str, Any] | None = None,
) -> list[Chunk]:
    if chunk_size <= 0:
        raise ValueError("chunk_size must be positive")
    if overlap < 0:
        raise ValueError("overlap must be zero or positive")
    if overlap >= chunk_size:
        raise ValueError("overlap must be smaller than chunk_size")

    chunks: list[Chunk] = []
    base_metadata = dict(base_metadata or {})
    chunk_index = 0

    for page_no, page_text in _iter_pages(text):
        current_section = ""
        current_clause_no = ""
        section_lines: list[str] = []

        def flush_section() -> None:
            nonlocal chunk_index
            section_text = "\n".join(section_lines).strip()
            if not section_text:
                return
            context = _context_prefix(
                source_file_name=source_file_name,
                coverage_type=coverage_type,
                page_no=page_no,
                section_title=current_section,
                clause_no=current_clause_no,
            )
            body_size = max(1, chunk_size - len(context) - 2)
            body_overlap = min(overlap, max(0, body_size - 1))
            for piece in _split_recursive(section_text, body_size, body_overlap):
                metadata = {
                    **base_metadata,
                    "coverage_type": coverage_type,
                    "source_file_name": source_file_name,
                    "page_no": page_no,
                    "section_title": current_section,
                    "clause_no": current_clause_no,
                    "chunk_index": chunk_index,
                }
                content = context + "\n\n" + piece.strip()
                chunks.append(Chunk(content=content, metadata=metadata))
                chunk_index += 1

        for raw_line in page_text.splitlines():
            line = raw_line.rstrip()
            match = SECTION_HEADING_RE.match(line)
            if match and section_lines:
                flush_section()
                section_lines = [line]
                current_section = match.group("heading").strip()
                current_clause_no = _clause_no(match)
                continue
            if match:
                current_section = match.group("heading").strip()
                current_clause_no = _clause_no(match)
            section_lines.append(line)

        flush_section()

    return chunks


def chunk_file_text(
    text: str,
    *,
    file_path: str | Path,
    coverage_type: str,
    chunk_size: int = 1000,
    overlap: int = 150,
    base_metadata: dict[str, Any] | None = None,
) -> list[Chunk]:
    return chunk_text(
        text,
        source_file_name=Path(file_path).name,
        coverage_type=coverage_type,
        chunk_size=chunk_size,
        overlap=overlap,
        base_metadata=base_metadata,
    )


def _iter_pages(text: str) -> list[tuple[int, str]]:
    pages = text.replace("\r\n", "\n").replace("\r", "\n").split("\f")
    return [(idx, page.strip()) for idx, page in enumerate(pages, start=1) if page.strip()]


def _clause_no(match: re.Match[str]) -> str:
    article_no = match.groupdict().get("article_no") or match.groupdict().get("article_en")
    return article_no or ""


def _context_prefix(
    *,
    source_file_name: str,
    coverage_type: str,
    page_no: int,
    section_title: str,
    clause_no: str,
) -> str:
    context = [
        f"source_file_name: {source_file_name}",
        f"coverage_type: {coverage_type}",
        f"page_no: {page_no}",
    ]
    if clause_no:
        context.append(f"clause_no: {clause_no}")
    if section_title:
        context.append(f"section_title: {section_title}")
    return "\n".join(context)


def _split_recursive(text: str, chunk_size: int, overlap: int) -> list[str]:
    normalized = re.sub(r"\n{3,}", "\n\n", text.strip())
    if len(normalized) <= chunk_size:
        return [normalized]

    chunks: list[str] = []
    start = 0
    while start < len(normalized):
        end = min(start + chunk_size, len(normalized))
        if end < len(normalized):
            split_at = _best_split(normalized, start, end, chunk_size)
            if split_at > start:
                end = split_at
        piece = normalized[start:end].strip()
        if piece:
            chunks.append(piece)
        if end >= len(normalized):
            break
        start = max(end - overlap, start + 1)
    return chunks


def _best_split(text: str, start: int, end: int, chunk_size: int) -> int:
    min_split = start + max(1, int(chunk_size * 0.45))
    candidates = [
        text.rfind("\n\n", start, end),
        text.rfind("\n", start, end),
        text.rfind("다. ", start, end),
        text.rfind(". ", start, end),
        text.rfind(" ", start, end),
    ]
    valid = [candidate for candidate in candidates if candidate >= min_split]
    if not valid:
        return end
    split_at = max(valid)
    if text.startswith(("다. ", ". "), split_at):
        return split_at + 2
    return split_at

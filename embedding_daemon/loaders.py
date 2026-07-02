from __future__ import annotations

import hashlib
from pathlib import Path


SUPPORTED_EXTENSIONS = {".pdf", ".txt", ".md"}


def sha256_file(path: str | Path) -> str:
    file_path = Path(path)
    digest = hashlib.sha256()
    with file_path.open("rb") as file:
        for block in iter(lambda: file.read(1024 * 1024), b""):
            digest.update(block)
    return digest.hexdigest()


def load_text(path: str | Path) -> tuple[str, dict[str, str]]:
    file_path = Path(path)
    suffix = file_path.suffix.lower()
    if suffix not in SUPPORTED_EXTENSIONS:
        raise ValueError(f"unsupported file extension: {suffix}")

    if suffix == ".pdf":
        text = _load_pdf(file_path)
        mime_type = "application/pdf"
    else:
        text = file_path.read_text(encoding="utf-8")
        mime_type = "text/markdown" if suffix == ".md" else "text/plain"

    if not text.strip():
        raise ValueError(f"no extractable text found in {file_path}")

    return text, {
        "parser_name": "embedding_daemon.loaders",
        "parser_version": "0.1.0",
        "source_mime_type": mime_type,
    }


def _load_pdf(file_path: Path) -> str:
    try:
        from pypdf import PdfReader
    except ImportError as exc:
        raise RuntimeError("PDF loading requires pypdf. Install requirements-embedding.txt.") from exc

    reader = PdfReader(str(file_path))
    pages = []
    for page in reader.pages:
        pages.append(page.extract_text() or "")
    return "\f".join(pages)

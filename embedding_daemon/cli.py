from __future__ import annotations

import argparse
import hashlib
import json
import sys
from pathlib import Path

from sqlalchemy import delete, select, text
from sqlalchemy.orm import Session

from embedding_daemon.chunker import chunk_file_text
from embedding_daemon.config import Settings, get_settings
from embedding_daemon.db import create_session_factory, session_scope
from embedding_daemon.embedder import OllamaEmbedder
from embedding_daemon.loaders import load_text, sha256_file
from embedding_daemon.models import RagChunk, RagDocument, RagDocumentStatus, RagModelSetting


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="embedding_daemon")
    subparsers = parser.add_subparsers(dest="command", required=True)

    ingest_parser = subparsers.add_parser("ingest", help="ingest a terms document")
    ingest_parser.add_argument("--file", required=True, help="path to .pdf, .txt, or .md")
    ingest_parser.add_argument("--coverage", required=True, help="coverage type, e.g. FLIGHT_DELAY")
    ingest_parser.add_argument("--title", help="document title")

    search_parser = subparsers.add_parser("search", help="search embedded terms chunks")
    search_parser.add_argument("--query", required=True)
    search_parser.add_argument("--coverage", help="optional coverage filter")
    search_parser.add_argument("--top-k", type=int)
    search_parser.add_argument("--min-similarity", type=float)

    args = parser.parse_args(argv)
    settings = get_settings()

    if args.command == "ingest":
        return ingest(args, settings)
    if args.command == "search":
        return search(args, settings)
    return 2


def ingest(args: argparse.Namespace, settings: Settings) -> int:
    file_path = Path(args.file)
    file_sha256 = sha256_file(file_path)
    session_factory = create_session_factory(settings)

    with session_scope(session_factory) as session:
        document = session.scalar(select(RagDocument).where(RagDocument.file_sha256 == file_sha256))
        if document and document.status == RagDocumentStatus.COMPLETED.value:
            print(
                json.dumps(
                    {
                        "status": "skipped",
                        "reason": "duplicate_completed_document",
                        "document_id": str(document.document_id),
                    },
                    ensure_ascii=False,
                )
            )
            return 0

        if document is None:
            document = RagDocument(file_sha256=file_sha256)
            session.add(document)
        else:
            session.execute(delete(RagChunk).where(RagChunk.document_id == document.document_id))

        document.coverage_type = args.coverage
        document.title = args.title
        document.source_file_name = file_path.name
        document.status = RagDocumentStatus.PROCESSING.value
        document.chunk_method = settings.chunk_method
        document.chunk_size = settings.chunk_size
        document.chunk_overlap = settings.chunk_overlap
        document.embedding_provider = settings.embedding_provider
        document.embedding_model = settings.embedding_model
        document.embedding_dimension = settings.embedding_dimension
        document.embedding_metric = settings.embedding_metric
        document.chunk_count = 0
        document.error_message = None
        document.metadata_ = {"source_path": str(file_path)}
        session.flush()
        document_id = document.document_id

    try:
        text_content, loader_metadata = load_text(file_path)
        chunks = chunk_file_text(
            text_content,
            file_path=file_path,
            coverage_type=args.coverage,
            chunk_size=settings.chunk_size,
            overlap=settings.chunk_overlap,
            base_metadata={
                **loader_metadata,
                "chunk_method": settings.chunk_method,
                "chunk_size": settings.chunk_size,
                "chunk_overlap": settings.chunk_overlap,
                "document_title": args.title,
            },
        )
        embedder = OllamaEmbedder(
            base_url=settings.ollama_base_url,
            model=settings.embedding_model,
            dimension=settings.embedding_dimension,
            retries=settings.embed_retry_count,
            backoff_seconds=settings.embed_retry_backoff_seconds,
        )
        vectors = embedder.embed_many(chunk.content for chunk in chunks)

        with session_scope(session_factory) as session:
            document = session.get(RagDocument, document_id)
            if document is None:
                raise RuntimeError(f"document row disappeared: {document_id}")
            _ensure_model_setting(session, settings)
            for chunk, vector in zip(chunks, vectors, strict=True):
                metadata = dict(chunk.metadata)
                content_hash = hashlib.sha256(chunk.content.encode("utf-8")).hexdigest()
                metadata["content_hash"] = content_hash
                session.add(
                    RagChunk(
                        document_id=document.document_id,
                        coverage_type=args.coverage,
                        source_file_name=file_path.name,
                        file_sha256=file_sha256,
                        page_no=metadata.get("page_no"),
                        section_title=metadata.get("section_title") or None,
                        clause_no=metadata.get("clause_no") or None,
                        chunk_index=metadata["chunk_index"],
                        content=chunk.content,
                        content_hash=content_hash,
                        embedding_provider=settings.embedding_provider,
                        embedding_model=settings.embedding_model,
                        embedding=vector,
                        metadata_=metadata,
                    )
                )
            document.status = RagDocumentStatus.COMPLETED.value
            document.chunk_count = len(chunks)
            document.error_message = None
            document.metadata_ = {**document.metadata_, **loader_metadata}

        print(
            json.dumps(
                {"status": "completed", "document_id": str(document_id), "chunk_count": len(chunks)},
                ensure_ascii=False,
            )
        )
        return 0
    except Exception as exc:
        with session_scope(session_factory) as session:
            document = session.get(RagDocument, document_id)
            if document is not None:
                document.status = RagDocumentStatus.FAILED.value
                document.error_message = str(exc)
                document.retry_count += 1
        print(json.dumps({"status": "failed", "error": str(exc)}, ensure_ascii=False), file=sys.stderr)
        return 1


def search(args: argparse.Namespace, settings: Settings) -> int:
    top_k = args.top_k or settings.search_top_k
    min_similarity = args.min_similarity if args.min_similarity is not None else settings.min_similarity
    embedder = OllamaEmbedder(
        base_url=settings.ollama_base_url,
        model=settings.embedding_model,
        dimension=settings.embedding_dimension,
        retries=settings.embed_retry_count,
        backoff_seconds=settings.embed_retry_backoff_seconds,
    )
    query_vector = _vector_literal(embedder.embed(args.query))
    session_factory = create_session_factory(settings)

    sql = """
        SELECT
            c.chunk_id,
            c.document_id,
            c.source_file_name,
            c.coverage_type,
            c.page_no,
            c.clause_no,
            c.section_title,
            c.chunk_index,
            c.content,
            1 - (c.embedding <=> CAST(:query_vector AS vector)) AS similarity
        FROM rag_chunk c
        JOIN rag_document d ON d.document_id = c.document_id
        WHERE d.status = 'COMPLETED'
          AND (:coverage IS NULL OR c.coverage_type = :coverage)
          AND 1 - (c.embedding <=> CAST(:query_vector AS vector)) >= :min_similarity
        ORDER BY c.embedding <=> CAST(:query_vector AS vector)
        LIMIT :top_k
    """

    with session_scope(session_factory) as session:
        rows = session.execute(
            text(sql),
            {
                "query_vector": query_vector,
                "coverage": args.coverage,
                "min_similarity": min_similarity,
                "top_k": top_k,
            },
        ).mappings()
        results = [
            {
                "chunk_id": str(row["chunk_id"]),
                "document_id": str(row["document_id"]),
                "source_file_name": row["source_file_name"],
                "coverage_type": row["coverage_type"],
                "page_no": row["page_no"],
                "clause_no": row["clause_no"],
                "section_title": row["section_title"],
                "chunk_index": row["chunk_index"],
                "similarity": float(row["similarity"]),
                "content": row["content"],
            }
            for row in rows
        ]
    print(json.dumps({"query": args.query, "results": results}, ensure_ascii=False, indent=2))
    return 0


def _ensure_model_setting(session: Session, settings: Settings) -> None:
    existing = session.scalar(
        select(RagModelSetting).where(
            RagModelSetting.provider == settings.embedding_provider,
            RagModelSetting.model == settings.embedding_model,
        )
    )
    if existing:
        return
    session.add(
        RagModelSetting(
            provider=settings.embedding_provider,
            model=settings.embedding_model,
            dimension=settings.embedding_dimension,
            metric=settings.embedding_metric,
            top_k=settings.search_top_k,
            min_similarity=settings.min_similarity,
            is_enabled=True,
            metadata_={"managed_by": "embedding_daemon"},
        )
    )


def _vector_literal(vector: list[float]) -> str:
    return "[" + ",".join(str(float(value)) for value in vector) + "]"


if __name__ == "__main__":
    raise SystemExit(main())

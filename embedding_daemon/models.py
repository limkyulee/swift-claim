from __future__ import annotations

import enum
from datetime import datetime
from typing import Any
from uuid import uuid4

from sqlalchemy import (
    Boolean,
    CheckConstraint,
    DateTime,
    Float,
    ForeignKey,
    Index,
    Integer,
    String,
    Text,
    UniqueConstraint,
    func,
)
from sqlalchemy.dialects.postgresql import JSONB, UUID
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column, relationship
from sqlalchemy.types import UserDefinedType


class Vector(UserDefinedType):
    cache_ok = True

    def __init__(self, dimension: int) -> None:
        self.dimension = dimension

    def get_col_spec(self, **_: Any) -> str:
        return f"vector({self.dimension})"

    def bind_processor(self, dialect: Any) -> Any:
        def process(value: list[float] | None) -> str | None:
            if value is None:
                return None
            return "[" + ",".join(str(float(item)) for item in value) + "]"

        return process


class Base(DeclarativeBase):
    pass


class RagDocumentStatus(str, enum.Enum):
    READY = "READY"
    PROCESSING = "PROCESSING"
    COMPLETED = "COMPLETED"
    FAILED = "FAILED"


class RagDocument(Base):
    __tablename__ = "rag_document"
    __table_args__ = (
        CheckConstraint(
            "status IN ('READY', 'PROCESSING', 'COMPLETED', 'FAILED')",
            name="ck_rag_document_status",
        ),
        UniqueConstraint("file_sha256", name="uq_rag_document_file_sha256"),
        Index("idx_rag_document_coverage_type", "coverage_type"),
        Index("idx_rag_document_status", "status"),
    )

    document_id: Mapped[Any] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid4)
    coverage_type: Mapped[str] = mapped_column(String(50), nullable=False)
    title: Mapped[str | None] = mapped_column(String(255))
    source_file_name: Mapped[str] = mapped_column(String(255), nullable=False)
    file_sha256: Mapped[str] = mapped_column(String(64), nullable=False)
    status: Mapped[str] = mapped_column(String(20), nullable=False, default=RagDocumentStatus.READY.value)
    chunk_method: Mapped[str] = mapped_column(String(50), nullable=False, default="recursive")
    chunk_size: Mapped[int] = mapped_column(Integer, nullable=False, default=1000)
    chunk_overlap: Mapped[int] = mapped_column(Integer, nullable=False, default=150)
    embedding_provider: Mapped[str] = mapped_column(String(50), nullable=False, default="ollama")
    embedding_model: Mapped[str] = mapped_column(String(100), nullable=False, default="bge-m3")
    embedding_dimension: Mapped[int] = mapped_column(Integer, nullable=False, default=1024)
    embedding_metric: Mapped[str] = mapped_column(String(20), nullable=False, default="cosine")
    chunk_count: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    retry_count: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    error_message: Mapped[str | None] = mapped_column(Text)
    metadata_: Mapped[dict[str, Any]] = mapped_column("metadata", JSONB, nullable=False, default=dict)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, server_default=func.now())
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        nullable=False,
        server_default=func.now(),
        onupdate=func.now(),
    )

    chunks: Mapped[list["RagChunk"]] = relationship(
        back_populates="document",
        cascade="all, delete-orphan",
    )


class RagChunk(Base):
    __tablename__ = "rag_chunk"
    __table_args__ = (
        UniqueConstraint("document_id", "chunk_index", name="uq_rag_chunk_document_chunk_index"),
        Index("idx_rag_chunk_document_id", "document_id"),
        Index("idx_rag_chunk_coverage_type", "coverage_type"),
        Index("idx_rag_chunk_page_no", "page_no"),
        Index("idx_rag_chunk_clause_no", "clause_no"),
        Index("idx_rag_chunk_metadata", "metadata", postgresql_using="gin"),
    )

    chunk_id: Mapped[Any] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid4)
    document_id: Mapped[Any] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("rag_document.document_id", ondelete="CASCADE"),
        nullable=False,
    )
    coverage_type: Mapped[str] = mapped_column(String(50), nullable=False)
    source_file_name: Mapped[str] = mapped_column(String(255), nullable=False)
    file_sha256: Mapped[str] = mapped_column(String(64), nullable=False)
    page_no: Mapped[int | None] = mapped_column(Integer)
    section_title: Mapped[str | None] = mapped_column(String(255))
    clause_no: Mapped[str | None] = mapped_column(String(80))
    chunk_index: Mapped[int] = mapped_column(Integer, nullable=False)
    content: Mapped[str] = mapped_column(Text, nullable=False)
    content_hash: Mapped[str] = mapped_column(String(64), nullable=False)
    embedding_provider: Mapped[str] = mapped_column(String(50), nullable=False)
    embedding_model: Mapped[str] = mapped_column(String(100), nullable=False)
    embedding: Mapped[list[float]] = mapped_column(Vector(1024), nullable=False)
    metadata_: Mapped[dict[str, Any]] = mapped_column("metadata", JSONB, nullable=False, default=dict)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, server_default=func.now())

    document: Mapped[RagDocument] = relationship(back_populates="chunks")


class RagModelSetting(Base):
    __tablename__ = "rag_model_setting"
    __table_args__ = (
        UniqueConstraint("provider", "model", name="uq_rag_model_setting_provider_model"),
        CheckConstraint("metric IN ('cosine')", name="ck_rag_model_setting_metric"),
    )

    setting_id: Mapped[Any] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid4)
    provider: Mapped[str] = mapped_column(String(50), nullable=False)
    model: Mapped[str] = mapped_column(String(100), nullable=False)
    dimension: Mapped[int] = mapped_column(Integer, nullable=False)
    metric: Mapped[str] = mapped_column(String(20), nullable=False, default="cosine")
    top_k: Mapped[int] = mapped_column(Integer, nullable=False, default=5)
    min_similarity: Mapped[float] = mapped_column(Float, nullable=False, default=0.50)
    is_enabled: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)
    metadata_: Mapped[dict[str, Any]] = mapped_column("metadata", JSONB, nullable=False, default=dict)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, server_default=func.now())
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        nullable=False,
        server_default=func.now(),
        onupdate=func.now(),
    )

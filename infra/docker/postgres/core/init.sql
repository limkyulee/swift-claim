CREATE EXTENSION IF NOT EXISTS vector;
CREATE EXTENSION IF NOT EXISTS pgcrypto;

CREATE TABLE IF NOT EXISTS schema_version (
    version INTEGER PRIMARY KEY,
    description VARCHAR(255) NOT NULL,
    applied_at TIMESTAMPTZ NOT NULL DEFAULT now()
);

INSERT INTO schema_version (version, description)
VALUES (1, 'core database initialized')
ON CONFLICT (version) DO NOTHING;

CREATE TABLE IF NOT EXISTS rag_document (
    document_id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    coverage_type VARCHAR(50) NOT NULL,
    title VARCHAR(255),
    source_file_name VARCHAR(255) NOT NULL,
    file_sha256 CHAR(64) NOT NULL,
    status VARCHAR(20) NOT NULL DEFAULT 'READY',
    chunk_method VARCHAR(50) NOT NULL DEFAULT 'recursive',
    chunk_size INTEGER NOT NULL DEFAULT 1000,
    chunk_overlap INTEGER NOT NULL DEFAULT 150,
    embedding_provider VARCHAR(50) NOT NULL DEFAULT 'ollama',
    embedding_model VARCHAR(100) NOT NULL DEFAULT 'bge-m3',
    embedding_dimension INTEGER NOT NULL DEFAULT 1024,
    embedding_metric VARCHAR(20) NOT NULL DEFAULT 'cosine',
    chunk_count INTEGER NOT NULL DEFAULT 0,
    retry_count INTEGER NOT NULL DEFAULT 0,
    error_message TEXT,
    metadata JSONB NOT NULL DEFAULT '{}'::jsonb,
    created_at TIMESTAMPTZ NOT NULL DEFAULT now(),
    updated_at TIMESTAMPTZ NOT NULL DEFAULT now(),
    CONSTRAINT ck_rag_document_status CHECK (status IN ('READY', 'PROCESSING', 'COMPLETED', 'FAILED')),
    CONSTRAINT ck_rag_document_embedding_metric CHECK (embedding_metric = 'cosine'),
    CONSTRAINT uq_rag_document_file_sha256 UNIQUE (file_sha256)
);

CREATE TABLE IF NOT EXISTS rag_chunk (
    chunk_id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    document_id UUID NOT NULL REFERENCES rag_document(document_id) ON DELETE CASCADE,
    coverage_type VARCHAR(50) NOT NULL,
    source_file_name VARCHAR(255) NOT NULL,
    file_sha256 CHAR(64) NOT NULL,
    page_no INTEGER,
    section_title VARCHAR(255),
    clause_no VARCHAR(80),
    chunk_index INTEGER NOT NULL,
    content TEXT NOT NULL,
    content_hash CHAR(64) NOT NULL,
    embedding_provider VARCHAR(50) NOT NULL,
    embedding_model VARCHAR(100) NOT NULL,
    embedding vector(1024) NOT NULL,
    metadata JSONB NOT NULL DEFAULT '{}'::jsonb,
    created_at TIMESTAMPTZ NOT NULL DEFAULT now(),
    CONSTRAINT uq_rag_chunk_document_chunk_index UNIQUE (document_id, chunk_index)
);

CREATE TABLE IF NOT EXISTS rag_model_setting (
    setting_id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    provider VARCHAR(50) NOT NULL,
    model VARCHAR(100) NOT NULL,
    dimension INTEGER NOT NULL,
    metric VARCHAR(20) NOT NULL DEFAULT 'cosine',
    top_k INTEGER NOT NULL DEFAULT 5,
    min_similarity DOUBLE PRECISION NOT NULL DEFAULT 0.50,
    is_enabled BOOLEAN NOT NULL DEFAULT true,
    metadata JSONB NOT NULL DEFAULT '{}'::jsonb,
    created_at TIMESTAMPTZ NOT NULL DEFAULT now(),
    updated_at TIMESTAMPTZ NOT NULL DEFAULT now(),
    CONSTRAINT ck_rag_model_setting_metric CHECK (metric = 'cosine'),
    CONSTRAINT uq_rag_model_setting_provider_model UNIQUE (provider, model)
);

CREATE INDEX IF NOT EXISTS idx_rag_document_coverage_type ON rag_document (coverage_type);
CREATE INDEX IF NOT EXISTS idx_rag_document_status ON rag_document (status);
CREATE INDEX IF NOT EXISTS idx_rag_chunk_document_id ON rag_chunk (document_id);
CREATE INDEX IF NOT EXISTS idx_rag_chunk_coverage_type ON rag_chunk (coverage_type);
CREATE INDEX IF NOT EXISTS idx_rag_chunk_page_no ON rag_chunk (page_no);
CREATE INDEX IF NOT EXISTS idx_rag_chunk_clause_no ON rag_chunk (clause_no);
CREATE INDEX IF NOT EXISTS idx_rag_chunk_metadata ON rag_chunk USING gin (metadata);
CREATE INDEX IF NOT EXISTS idx_rag_chunk_embedding_hnsw
    ON rag_chunk USING hnsw (embedding vector_cosine_ops);

INSERT INTO rag_model_setting (
    provider,
    model,
    dimension,
    metric,
    top_k,
    min_similarity,
    is_enabled,
    metadata
)
VALUES (
    'ollama',
    'bge-m3',
    1024,
    'cosine',
    5,
    0.50,
    true,
    '{"managed_by": "init.sql"}'::jsonb
)
ON CONFLICT (provider, model) DO NOTHING;

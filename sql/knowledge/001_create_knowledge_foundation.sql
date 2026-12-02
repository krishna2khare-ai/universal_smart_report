-- Universal Smart Report Generator: RAG knowledge foundation
-- PostgreSQL + pgvector. This database stores reusable reference knowledge only.
-- Do NOT store patient identifiers, patient reports, or individual patient results here.

CREATE EXTENSION IF NOT EXISTS vector;

CREATE TABLE IF NOT EXISTS knowledge_sources (
    source_id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    source_key TEXT NOT NULL UNIQUE,
    source_name TEXT NOT NULL,
    publisher TEXT,
    source_type TEXT NOT NULL CHECK (
        source_type IN ('TERMINOLOGY', 'STANDARD', 'GUIDELINE', 'REFERENCE', 'API', 'INTERNAL_REVIEWED')
    ),
    base_url TEXT,
    license_name TEXT,
    license_url TEXT,
    attribution_text TEXT,
    permitted_use TEXT NOT NULL DEFAULT 'LINK_ONLY',
    content_use_allowed BOOLEAN NOT NULL DEFAULT FALSE,
    requires_attribution BOOLEAN NOT NULL DEFAULT TRUE,
    is_active BOOLEAN NOT NULL DEFAULT TRUE,
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    CHECK (permitted_use IN ('LINK_ONLY', 'METADATA_ONLY', 'SHORT_EXCERPT', 'FULL_TEXT_ALLOWED', 'INTERNAL_LICENSED'))
);

CREATE TABLE IF NOT EXISTS knowledge_documents (
    document_id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    source_id UUID NOT NULL REFERENCES knowledge_sources(source_id) ON DELETE RESTRICT,
    external_id TEXT,
    title TEXT NOT NULL,
    canonical_url TEXT,
    document_type TEXT NOT NULL DEFAULT 'TEST_REFERENCE',
    language_code VARCHAR(12) NOT NULL DEFAULT 'en',
    version_label TEXT,
    published_at DATE,
    source_updated_at TIMESTAMPTZ,
    retrieved_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    review_status TEXT NOT NULL DEFAULT 'PENDING_REVIEW'
        CHECK (review_status IN ('PENDING_REVIEW', 'APPROVED', 'REJECTED', 'SUPERSEDED')),
    content_use_policy TEXT NOT NULL DEFAULT 'LINK_ONLY'
        CHECK (content_use_policy IN ('LINK_ONLY', 'METADATA_ONLY', 'SHORT_EXCERPT', 'FULL_TEXT_ALLOWED', 'INTERNAL_LICENSED')),
    content_use_allowed BOOLEAN NOT NULL DEFAULT FALSE,
    attribution_text TEXT,
    checksum_sha256 CHAR(64),
    metadata JSONB NOT NULL DEFAULT '{}'::jsonb,
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    UNIQUE (source_id, external_id),
    CHECK (content_use_allowed = FALSE OR content_use_policy IN ('SHORT_EXCERPT', 'FULL_TEXT_ALLOWED', 'INTERNAL_LICENSED'))
);

CREATE INDEX IF NOT EXISTS ix_knowledge_documents_source ON knowledge_documents(source_id);
CREATE INDEX IF NOT EXISTS ix_knowledge_documents_review ON knowledge_documents(review_status);
CREATE INDEX IF NOT EXISTS ix_knowledge_documents_type ON knowledge_documents(document_type);

CREATE TABLE IF NOT EXISTS laboratory_test_concepts (
    test_concept_id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    canonical_name TEXT NOT NULL,
    description TEXT,
    category TEXT,
    specimen TEXT,
    loinc_code TEXT UNIQUE,
    loinc_display TEXT,
    synonyms JSONB NOT NULL DEFAULT '[]'::jsonb,
    properties JSONB NOT NULL DEFAULT '{}'::jsonb,
    review_status TEXT NOT NULL DEFAULT 'PENDING_REVIEW'
        CHECK (review_status IN ('PENDING_REVIEW', 'APPROVED', 'REJECTED')),
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

CREATE INDEX IF NOT EXISTS ix_test_concepts_name ON laboratory_test_concepts USING GIN (to_tsvector('simple', canonical_name));

CREATE TABLE IF NOT EXISTS laboratory_profile_concepts (
    profile_concept_id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    canonical_name TEXT NOT NULL,
    description TEXT,
    category TEXT,
    synonyms JSONB NOT NULL DEFAULT '[]'::jsonb,
    properties JSONB NOT NULL DEFAULT '{}'::jsonb,
    review_status TEXT NOT NULL DEFAULT 'PENDING_REVIEW'
        CHECK (review_status IN ('PENDING_REVIEW', 'APPROVED', 'REJECTED')),
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

CREATE INDEX IF NOT EXISTS ix_profile_concepts_name ON laboratory_profile_concepts USING GIN (to_tsvector('simple', canonical_name));

CREATE TABLE IF NOT EXISTS profile_test_memberships (
    profile_concept_id UUID NOT NULL REFERENCES laboratory_profile_concepts(profile_concept_id) ON DELETE CASCADE,
    test_concept_id UUID NOT NULL REFERENCES laboratory_test_concepts(test_concept_id) ON DELETE RESTRICT,
    membership_source_id UUID REFERENCES knowledge_sources(source_id) ON DELETE SET NULL,
    membership_confidence NUMERIC(4,3),
    review_status TEXT NOT NULL DEFAULT 'PENDING_REVIEW'
        CHECK (review_status IN ('PENDING_REVIEW', 'APPROVED', 'REJECTED')),
    notes TEXT,
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    PRIMARY KEY (profile_concept_id, test_concept_id),
    CHECK (membership_confidence IS NULL OR (membership_confidence >= 0 AND membership_confidence <= 1))
);

CREATE TABLE IF NOT EXISTS knowledge_chunks (
    chunk_id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    document_id UUID NOT NULL REFERENCES knowledge_documents(document_id) ON DELETE CASCADE,
    chunk_index INTEGER NOT NULL CHECK (chunk_index >= 0),
    section_title TEXT,
    content TEXT NOT NULL,
    content_hash CHAR(64) NOT NULL,
    language_code VARCHAR(12) NOT NULL DEFAULT 'en',
    review_status TEXT NOT NULL DEFAULT 'PENDING_REVIEW'
        CHECK (review_status IN ('PENDING_REVIEW', 'APPROVED', 'REJECTED', 'SUPERSEDED')),
    content_use_allowed BOOLEAN NOT NULL DEFAULT FALSE,
    is_embeddable BOOLEAN NOT NULL DEFAULT FALSE,
    embedding vector(384),
    embedding_model TEXT,
    embedding_dimension INTEGER,
    token_count INTEGER,
    metadata JSONB NOT NULL DEFAULT '{}'::jsonb,
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    UNIQUE (document_id, chunk_index),
    CHECK (
        is_embeddable = FALSE OR
        (review_status = 'APPROVED' AND content_use_allowed = TRUE)
    ),
    CHECK (
        embedding IS NULL OR
        (is_embeddable = TRUE AND embedding_model IS NOT NULL AND embedding_dimension = 384)
    )
);

CREATE INDEX IF NOT EXISTS ix_knowledge_chunks_document ON knowledge_chunks(document_id);
CREATE INDEX IF NOT EXISTS ix_knowledge_chunks_review ON knowledge_chunks(review_status);
CREATE INDEX IF NOT EXISTS ix_knowledge_chunks_language ON knowledge_chunks(language_code);
CREATE INDEX IF NOT EXISTS ix_knowledge_chunks_hash ON knowledge_chunks(content_hash);
CREATE INDEX IF NOT EXISTS ix_knowledge_chunks_embedding_hnsw
    ON knowledge_chunks USING hnsw (embedding vector_cosine_ops)
    WHERE embedding IS NOT NULL AND is_embeddable = TRUE;

CREATE TABLE IF NOT EXISTS knowledge_chunk_test_links (
    chunk_id UUID NOT NULL REFERENCES knowledge_chunks(chunk_id) ON DELETE CASCADE,
    test_concept_id UUID NOT NULL REFERENCES laboratory_test_concepts(test_concept_id) ON DELETE RESTRICT,
    link_type TEXT NOT NULL DEFAULT 'ABOUT'
        CHECK (link_type IN ('ABOUT', 'RELATED', 'PREPARATION', 'INTERPRETATION', 'LIMITATION')),
    confidence NUMERIC(4,3),
    review_status TEXT NOT NULL DEFAULT 'PENDING_REVIEW'
        CHECK (review_status IN ('PENDING_REVIEW', 'APPROVED', 'REJECTED')),
    PRIMARY KEY (chunk_id, test_concept_id, link_type),
    CHECK (confidence IS NULL OR (confidence >= 0 AND confidence <= 1))
);

CREATE TABLE IF NOT EXISTS knowledge_chunk_profile_links (
    chunk_id UUID NOT NULL REFERENCES knowledge_chunks(chunk_id) ON DELETE CASCADE,
    profile_concept_id UUID NOT NULL REFERENCES laboratory_profile_concepts(profile_concept_id) ON DELETE RESTRICT,
    link_type TEXT NOT NULL DEFAULT 'ABOUT'
        CHECK (link_type IN ('ABOUT', 'RELATED', 'COMPONENTS', 'INTERPRETATION')),
    confidence NUMERIC(4,3),
    review_status TEXT NOT NULL DEFAULT 'PENDING_REVIEW'
        CHECK (review_status IN ('PENDING_REVIEW', 'APPROVED', 'REJECTED')),
    PRIMARY KEY (chunk_id, profile_concept_id, link_type),
    CHECK (confidence IS NULL OR (confidence >= 0 AND confidence <= 1))
);

CREATE INDEX IF NOT EXISTS ix_chunk_test_links_test ON knowledge_chunk_test_links(test_concept_id);
CREATE INDEX IF NOT EXISTS ix_chunk_profile_links_profile ON knowledge_chunk_profile_links(profile_concept_id);

CREATE TABLE IF NOT EXISTS knowledge_ingestion_runs (
    ingestion_run_id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    source_id UUID REFERENCES knowledge_sources(source_id) ON DELETE SET NULL,
    run_type TEXT NOT NULL,
    status TEXT NOT NULL DEFAULT 'STARTED'
        CHECK (status IN ('STARTED', 'COMPLETED', 'COMPLETED_WITH_WARNINGS', 'FAILED')),
    started_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    completed_at TIMESTAMPTZ,
    records_seen INTEGER NOT NULL DEFAULT 0,
    records_created INTEGER NOT NULL DEFAULT 0,
    records_updated INTEGER NOT NULL DEFAULT 0,
    records_skipped INTEGER NOT NULL DEFAULT 0,
    errors JSONB NOT NULL DEFAULT '[]'::jsonb,
    metadata JSONB NOT NULL DEFAULT '{}'::jsonb
);

-- Seed MedlinePlus Connect as link/metadata-only. It is not an embedding source.
INSERT INTO knowledge_sources (
    source_key, source_name, publisher, source_type, base_url,
    attribution_text, permitted_use, content_use_allowed, requires_attribution
)
VALUES (
    'medlineplus_connect',
    'MedlinePlus Connect',
    'U.S. National Library of Medicine',
    'API',
    'https://connect.medlineplus.gov/service',
    'MedlinePlus.gov',
    'METADATA_ONLY',
    FALSE,
    TRUE
)
ON CONFLICT (source_key) DO NOTHING;

-- Run once in smart_report_knowledge.
-- Adds an append-only audit trail for individual chunk review decisions.
CREATE TABLE IF NOT EXISTS knowledge_chunk_review_events (
    review_event_id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    chunk_id UUID NOT NULL REFERENCES knowledge_chunks(chunk_id) ON DELETE RESTRICT,
    decision TEXT NOT NULL CHECK (decision IN ('APPROVED', 'REJECTED', 'NEEDS_CHANGES')),
    reviewer_id TEXT NOT NULL CHECK (length(trim(reviewer_id)) > 0),
    comments TEXT NOT NULL CHECK (length(trim(comments)) > 0),
    reviewed_at TIMESTAMPTZ NOT NULL DEFAULT now(),
    previous_review_status TEXT,
    resulting_review_status TEXT NOT NULL,
    previous_is_embeddable BOOLEAN,
    resulting_is_embeddable BOOLEAN NOT NULL,
    content_hash_at_review CHAR(64) NOT NULL
);

CREATE INDEX IF NOT EXISTS ix_chunk_review_events_chunk
    ON knowledge_chunk_review_events(chunk_id, reviewed_at DESC);

-- Helpful view for the new V1.2 corpus only.
CREATE OR REPLACE VIEW v_medlineplus_v12_review_queue AS
SELECT
    d.title,
    d.external_id,
    c.chunk_id,
    c.chunk_index,
    c.section_title,
    c.content,
    c.content_hash,
    c.review_status,
    c.is_embeddable,
    c.content_use_allowed,
    d.content_use_policy,
    d.content_use_allowed AS document_content_use_allowed,
    d.canonical_url,
    d.attribution_text,
    d.metadata AS document_metadata,
    c.metadata AS chunk_metadata
FROM knowledge_chunks c
JOIN knowledge_documents d ON d.document_id = c.document_id
JOIN knowledge_sources s ON s.source_id = d.source_id
WHERE s.source_key = 'medlineplus_medical_tests'
  AND d.external_id LIKE '%:chunker-v1.2';

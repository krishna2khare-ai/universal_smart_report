CREATE TABLE IF NOT EXISTS knowledge_document_review_events (
    review_event_id UUID PRIMARY KEY DEFAULT gen_random_uuid(),

    document_id UUID NOT NULL
        REFERENCES knowledge_documents(document_id)
        ON DELETE RESTRICT,

    decision TEXT NOT NULL
        CHECK (
            decision IN ('APPROVED', 'REJECTED', 'NEEDS_CHANGES')
        ),

    reviewer_id TEXT NOT NULL
        CHECK (length(TRIM(reviewer_id)) > 0),

    comments TEXT NOT NULL
        CHECK (length(TRIM(comments)) > 0),

    reviewed_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),

    previous_review_status TEXT,
    resulting_review_status TEXT NOT NULL
        CHECK (
            resulting_review_status IN (
                'PENDING_REVIEW',
                'APPROVED',
                'REJECTED',
                'SUPERSEDED'
            )
        ),

    document_checksum_at_review TEXT,

    document_snapshot JSONB NOT NULL DEFAULT '{}'::jsonb
);

CREATE INDEX IF NOT EXISTS
    ix_knowledge_document_review_events_document
ON knowledge_document_review_events(document_id, reviewed_at DESC);
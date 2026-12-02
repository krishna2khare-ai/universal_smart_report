CREATE TABLE IF NOT EXISTS public.knowledge_document_review_deferrals (
    deferral_id UUID PRIMARY KEY DEFAULT gen_random_uuid(),

    document_id UUID NOT NULL
        REFERENCES public.knowledge_documents(document_id)
        ON DELETE RESTRICT,

    reviewer_id TEXT NOT NULL
        CHECK (length(TRIM(reviewer_id)) > 0),

    reason TEXT NOT NULL
        CHECK (length(TRIM(reason)) > 0),

    deferred_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),

    is_active BOOLEAN NOT NULL DEFAULT TRUE,

    resolved_at TIMESTAMPTZ,
    resolved_by TEXT,
    resolution_note TEXT
);

CREATE UNIQUE INDEX IF NOT EXISTS
    ux_knowledge_document_active_deferral
ON public.knowledge_document_review_deferrals(document_id)
WHERE is_active = TRUE;

CREATE INDEX IF NOT EXISTS
    ix_knowledge_document_deferrals_document
ON public.knowledge_document_review_deferrals(
    document_id,
    deferred_at DESC
);

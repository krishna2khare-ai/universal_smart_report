-- Phase 3C: represent nested LOINC panel -> panel relationships.
-- Safe to run repeatedly. Existing profile_test_memberships is not modified.

CREATE TABLE IF NOT EXISTS profile_profile_memberships (
    profile_profile_membership_id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    parent_profile_id UUID NOT NULL
        REFERENCES laboratory_profile_concepts(profile_concept_id) ON DELETE RESTRICT,
    child_profile_id UUID NOT NULL
        REFERENCES laboratory_profile_concepts(profile_concept_id) ON DELETE RESTRICT,
    membership_source_id UUID
        REFERENCES knowledge_sources(source_id) ON DELETE SET NULL,
    sequence_number INTEGER,
    membership_confidence NUMERIC(4,3),
    review_status TEXT NOT NULL DEFAULT 'PENDING_REVIEW',
    notes JSONB NOT NULL DEFAULT '{}'::jsonb,
    created_at TIMESTAMPTZ NOT NULL DEFAULT now(),
    CONSTRAINT profile_profile_memberships_not_self
        CHECK (parent_profile_id <> child_profile_id),
    CONSTRAINT profile_profile_memberships_confidence
        CHECK (membership_confidence IS NULL OR
               (membership_confidence >= 0 AND membership_confidence <= 1)),
    CONSTRAINT profile_profile_memberships_review_status
        CHECK (review_status IN ('PENDING_REVIEW', 'APPROVED', 'REJECTED'))
);

CREATE UNIQUE INDEX IF NOT EXISTS uq_profile_profile_memberships_source_edge
ON profile_profile_memberships
    (parent_profile_id, child_profile_id, membership_source_id);

CREATE INDEX IF NOT EXISTS ix_profile_profile_memberships_parent
ON profile_profile_memberships(parent_profile_id);

CREATE INDEX IF NOT EXISTS ix_profile_profile_memberships_child
ON profile_profile_memberships(child_profile_id);

CREATE INDEX IF NOT EXISTS ix_profile_profile_memberships_review_status
ON profile_profile_memberships(review_status);

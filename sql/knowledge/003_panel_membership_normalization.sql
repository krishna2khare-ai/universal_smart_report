-- Phase 4B: normalized, queryable LOINC panel membership details.
-- Additive only: original profile_test_memberships.notes remains unchanged.
CREATE TABLE IF NOT EXISTS profile_test_membership_details (
    profile_concept_id UUID NOT NULL,
    test_concept_id UUID NOT NULL,
    raw_conditionality_code TEXT,
    conditionality_code TEXT,
    conditionality_description TEXT NOT NULL,
    conditionality_status TEXT NOT NULL
        CHECK (conditionality_status IN ('RECOGNIZED', 'UNSPECIFIED', 'UNRECOGNIZED')),
    sequence_number INTEGER,
    entry_type TEXT,
    condition_for_inclusion TEXT,
    allowable_alternative TEXT,
    source_file TEXT,
    source_version TEXT,
    parent_loinc TEXT,
    child_loinc TEXT,
    source_payload JSONB NOT NULL DEFAULT '{}'::jsonb,
    normalization_version TEXT NOT NULL DEFAULT '1.0',
    normalized_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    PRIMARY KEY (profile_concept_id, test_concept_id),
    FOREIGN KEY (profile_concept_id, test_concept_id)
        REFERENCES profile_test_memberships(profile_concept_id, test_concept_id)
        ON DELETE CASCADE
);

CREATE INDEX IF NOT EXISTS ix_profile_test_membership_details_code
    ON profile_test_membership_details(conditionality_code);
CREATE INDEX IF NOT EXISTS ix_profile_test_membership_details_status
    ON profile_test_membership_details(conditionality_status);
CREATE INDEX IF NOT EXISTS ix_profile_test_membership_details_parent_loinc
    ON profile_test_membership_details(parent_loinc);

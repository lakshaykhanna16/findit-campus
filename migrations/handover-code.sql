-- Add one-time handover fields to existing claims without dropping data.
BEGIN;

ALTER TABLE claims
    ADD COLUMN IF NOT EXISTS handover_code_hash VARCHAR(64);

ALTER TABLE claims
    ADD COLUMN IF NOT EXISTS handover_code_encrypted TEXT;

ALTER TABLE claims
    ADD COLUMN IF NOT EXISTS handover_code_expires_at TIMESTAMPTZ;

ALTER TABLE claims
    ADD COLUMN IF NOT EXISTS handover_code_used_at TIMESTAMPTZ;

ALTER TABLE claims
    ADD COLUMN IF NOT EXISTS handover_completed_at TIMESTAMPTZ;

ALTER TABLE claims
    ADD COLUMN IF NOT EXISTS handover_attempt_count INTEGER NOT NULL DEFAULT 0;

CREATE UNIQUE INDEX IF NOT EXISTS uq_claims_handover_code_hash
    ON claims (handover_code_hash)
    WHERE handover_code_hash IS NOT NULL;

COMMIT;

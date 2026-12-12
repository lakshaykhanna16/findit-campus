
-- 1. Add report ownership and moderation fields to existing items

ALTER TABLE items
ADD COLUMN IF NOT EXISTS reporter_id INTEGER
REFERENCES users(user_id);

ALTER TABLE items
ADD COLUMN IF NOT EXISTS report_status VARCHAR(20)
NOT NULL DEFAULT 'approved';

ALTER TABLE items
ADD COLUMN IF NOT EXISTS reviewed_by INTEGER
REFERENCES users(user_id);

ALTER TABLE items
ADD COLUMN IF NOT EXISTS resolution_status VARCHAR(20)
NOT NULL DEFAULT 'active';


-- 2. Create the claims table

CREATE TABLE IF NOT EXISTS claims (
    claim_id SERIAL PRIMARY KEY,

    item_id INTEGER NOT NULL
        REFERENCES items(item_id) ON DELETE CASCADE,

    claimant_id INTEGER NOT NULL
        REFERENCES users(user_id),

    contact_phone VARCHAR(20),

    lost_date DATE,

    lost_location VARCHAR(200),

    item_description TEXT NOT NULL,

    unique_identifiers TEXT NOT NULL,

    additional_info TEXT,

    evidence_image VARCHAR(500),

    status VARCHAR(20) NOT NULL DEFAULT 'pending',

    admin_notes TEXT,

    reviewed_by INTEGER
        REFERENCES users(user_id),

    created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
);


-- 3. Add indexes for frequently queried fields

CREATE INDEX IF NOT EXISTS idx_items_report_status
ON items(report_status);

CREATE INDEX IF NOT EXISTS idx_items_resolution_status
ON items(resolution_status);

CREATE INDEX IF NOT EXISTS idx_claims_item_id
ON claims(item_id);

CREATE INDEX IF NOT EXISTS idx_claims_status
ON claims(status);

CREATE INDEX IF NOT EXISTS idx_claims_claimant_id
ON claims(claimant_id);

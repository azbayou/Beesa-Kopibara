-- ==============================================================================
-- 2026-12-15_add_analytics_session_pin.sql
-- Add persistent `is_pinned` flag on `app.analytics_sessions` so users can pin
-- favorite Bee Assistant chat histories.
-- ==============================================================================

BEGIN;

ALTER TABLE app.analytics_sessions
    ADD COLUMN IF NOT EXISTS is_pinned boolean NOT NULL DEFAULT false;

CREATE INDEX IF NOT EXISTS idx_analytics_sessions_owner_pinned_updated
    ON app.analytics_sessions (owner_key, is_pinned DESC, updated_at DESC);

COMMIT;

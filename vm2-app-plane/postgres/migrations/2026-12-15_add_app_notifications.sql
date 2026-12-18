-- ==============================================================================
-- 2026-12-15_add_app_notifications.sql
-- Add persistent operational notifications (`app.notifications`) and per-user
-- read receipts (`app.notification_reads`) for the Beesa Control Center UI.
-- ==============================================================================

BEGIN;

CREATE TABLE IF NOT EXISTS app.notifications (
    id          bigserial PRIMARY KEY,
    event_type  text NOT NULL,
    category    text NOT NULL CHECK (category IN ('stock', 'approval', 'chat', 'error', 'order')),
    severity    text NOT NULL DEFAULT 'info' CHECK (severity IN ('info', 'warning', 'error')),
    title       text NOT NULL,
    message     text NOT NULL,
    branch_id   text NOT NULL DEFAULT 'ALL',
    target_page text NOT NULL DEFAULT 'dashboard',
    metadata    jsonb NOT NULL DEFAULT '{}'::jsonb,
    created_at  timestamptz NOT NULL DEFAULT now()
);

COMMENT ON TABLE app.notifications IS
    'Notifikasi operasional Beesa (stok menipis, persetujuan penjualan, chat pelanggan, dan error pipeline).';

CREATE INDEX IF NOT EXISTS idx_app_notifications_created_at
    ON app.notifications (created_at DESC);

CREATE INDEX IF NOT EXISTS idx_app_notifications_branch_created
    ON app.notifications (branch_id, created_at DESC);

CREATE INDEX IF NOT EXISTS idx_app_notifications_category_created
    ON app.notifications (category, created_at DESC);

CREATE TABLE IF NOT EXISTS app.notification_reads (
    notification_id bigint NOT NULL REFERENCES app.notifications(id) ON DELETE CASCADE,
    user_key        text NOT NULL,
    read_at         timestamptz NOT NULL DEFAULT now(),
    PRIMARY KEY (notification_id, user_key)
);

COMMENT ON TABLE app.notification_reads IS
    'Status pembacaan notifikasi per pengguna untuk app.notifications.';

REVOKE ALL ON TABLE app.notifications, app.notification_reads FROM PUBLIC, role_airflow, role_readonly_mart;
GRANT SELECT, INSERT, UPDATE, DELETE ON TABLE app.notifications, app.notification_reads TO role_fastapi;
GRANT USAGE, SELECT ON SEQUENCE app.notifications_id_seq TO role_fastapi;

COMMIT;

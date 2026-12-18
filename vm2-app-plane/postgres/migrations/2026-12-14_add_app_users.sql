-- ==============================================================================
-- 2026-12-14_add_app_users.sql
-- Add app.users table for Google OAuth2 allowlist & RBAC role/branch binding.
-- Safe & idempotent for live serving database (`produck`).
-- ==============================================================================

BEGIN;

CREATE TABLE IF NOT EXISTS app.users (
    id            bigserial PRIMARY KEY,
    email         text NOT NULL,
    name          text NOT NULL DEFAULT '',
    avatar_url    text NOT NULL DEFAULT '',
    google_sub    text,
    role          text NOT NULL CHECK (role IN ('executive', 'supervisor', 'operator', 'regional')),
    branch_id     text NOT NULL DEFAULT 'ALL',
    is_active     boolean NOT NULL DEFAULT true,
    created_by    text,
    last_login_at timestamptz,
    created_at    timestamptz NOT NULL DEFAULT now(),
    updated_at    timestamptz NOT NULL DEFAULT now(),
    CONSTRAINT chk_app_users_role_branch CHECK (
        (role = 'executive' AND branch_id = 'ALL')
        OR (
            role <> 'executive'
            AND branch_id IN ('Jakarta', 'Bandung', 'Surabaya', 'Medan', 'Makassar')
        )
    )
);

COMMENT ON TABLE app.users IS
    'Daftar pengguna terdaftar & terotorisasi Google Sign-In beserta peran RBAC dan cabang Beesa Control Center.';

CREATE UNIQUE INDEX IF NOT EXISTS uq_app_users_lower_email
    ON app.users (LOWER(TRIM(email)));

CREATE UNIQUE INDEX IF NOT EXISTS uq_app_users_google_sub
    ON app.users (google_sub)
    WHERE google_sub IS NOT NULL;

REVOKE ALL ON TABLE app.users FROM PUBLIC, role_airflow, role_readonly_mart;

GRANT SELECT, INSERT, UPDATE, DELETE ON TABLE app.users TO role_fastapi;
GRANT USAGE, SELECT ON SEQUENCE app.users_id_seq TO role_fastapi;

COMMIT;

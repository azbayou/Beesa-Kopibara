-- ==============================================================================
-- 2026-12-14_add_analytics_chat_memory.sql
-- Add isolated `chat_memory` schema (for n8n Postgres Chat Memory node) and
-- `app.analytics_sessions` JSONB table (for user-scoped chat sessions UI).
-- ==============================================================================

BEGIN;

CREATE SCHEMA IF NOT EXISTS chat_memory;

REVOKE ALL ON SCHEMA chat_memory FROM PUBLIC, role_airflow, role_readonly_mart;
GRANT USAGE, CREATE ON SCHEMA chat_memory TO role_fastapi;

CREATE TABLE IF NOT EXISTS chat_memory.n8n_chat_histories (
    id         serial PRIMARY KEY,
    session_id varchar(255) NOT NULL,
    message    jsonb NOT NULL
);

CREATE INDEX IF NOT EXISTS idx_n8n_chat_histories_session_id
    ON chat_memory.n8n_chat_histories (session_id, id);

REVOKE ALL ON TABLE chat_memory.n8n_chat_histories FROM PUBLIC, role_airflow, role_readonly_mart;
GRANT SELECT, INSERT, UPDATE, DELETE ON TABLE chat_memory.n8n_chat_histories TO role_fastapi;
GRANT USAGE, SELECT ON SEQUENCE chat_memory.n8n_chat_histories_id_seq TO role_fastapi;

CREATE TABLE IF NOT EXISTS app.analytics_sessions (
    id            text PRIMARY KEY,
    owner_key     text NOT NULL,
    user_id       bigint REFERENCES app.users(id) ON DELETE CASCADE,
    user_email    text NOT NULL DEFAULT '',
    kanal         text NOT NULL DEFAULT 'web',
    title         text NOT NULL DEFAULT 'Percakapan Baru',
    messages      jsonb NOT NULL DEFAULT '[]'::jsonb,
    message_count integer NOT NULL DEFAULT 0,
    created_at    timestamptz NOT NULL DEFAULT now(),
    updated_at    timestamptz NOT NULL DEFAULT now()
);

COMMENT ON TABLE app.analytics_sessions IS
    'Sesi percakapan Asisten Tanya Data & Suara berbasis JSONB per pengguna.';

CREATE INDEX IF NOT EXISTS idx_analytics_sessions_owner_updated
    ON app.analytics_sessions (owner_key, updated_at DESC);

REVOKE ALL ON TABLE app.analytics_sessions FROM PUBLIC, role_airflow, role_readonly_mart;
GRANT SELECT, INSERT, UPDATE, DELETE ON TABLE app.analytics_sessions TO role_fastapi;

COMMIT;

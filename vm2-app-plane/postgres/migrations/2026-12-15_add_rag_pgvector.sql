-- ==============================================================================
-- Migration: 2026-12-15_add_rag_pgvector.sql
-- Purpose  : Enable pgvector extension in `public`, create least-privilege `rag`
--            schema (`rag.documents`, `rag.document_chunks` with vector(1536),
--            HNSW cosine index, and RBAC `allowed_roles` GIN index), and add
--            `user_role` / `used_rag` audit isolation columns to `app.audit_query`.
-- Target DB: produck (PostgreSQL 15.20-alpine on VM 2)
-- Safe     : Fully idempotent (CREATE IF NOT EXISTS / ADD COLUMN IF NOT EXISTS).
-- ==============================================================================

BEGIN;

CREATE EXTENSION IF NOT EXISTS vector SCHEMA public;

CREATE SCHEMA IF NOT EXISTS rag;

REVOKE ALL ON SCHEMA rag FROM PUBLIC;
GRANT USAGE ON SCHEMA rag TO role_fastapi;
REVOKE ALL ON SCHEMA rag FROM role_airflow, role_readonly_mart;

-- Allow role_fastapi to resolve extension type `vector` and operator `<=>` via `public`
-- while keeping CREATE revoked and keeping public locked down from airflow/readonly_mart.
GRANT USAGE ON SCHEMA public TO role_fastapi;
REVOKE CREATE ON SCHEMA public FROM PUBLIC, role_fastapi;
REVOKE ALL ON SCHEMA public FROM role_airflow, role_readonly_mart;

CREATE TABLE IF NOT EXISTS rag.documents (
    id                bigserial PRIMARY KEY,
    drive_file_id     text NOT NULL UNIQUE,
    title             text NOT NULL,
    mime_type         text NOT NULL,
    folder_scope      text NOT NULL CHECK (folder_scope IN ('umum', 'operator', 'supervisor', 'regional', 'executive')),
    allowed_roles     text[] NOT NULL,
    drive_url         text NOT NULL DEFAULT '',
    drive_modified_at timestamptz,
    content_sha256    text NOT NULL DEFAULT '',
    chunk_count       integer NOT NULL DEFAULT 0,
    synced_at         timestamptz NOT NULL DEFAULT now(),
    created_at        timestamptz NOT NULL DEFAULT now()
);

COMMENT ON TABLE rag.documents IS
    'Metadata dokumen Google Drive terindeks untuk RAG Bee Assistant, terpartisi per folder_scope RBAC.';

CREATE TABLE IF NOT EXISTS rag.document_chunks (
    id            bigserial PRIMARY KEY,
    document_id   bigint NOT NULL REFERENCES rag.documents(id) ON DELETE CASCADE,
    drive_file_id text NOT NULL,
    chunk_index   integer NOT NULL,
    content       text NOT NULL,
    doc_title     text NOT NULL,
    folder_scope  text NOT NULL CHECK (folder_scope IN ('umum', 'operator', 'supervisor', 'regional', 'executive')),
    allowed_roles text[] NOT NULL,
    drive_url     text NOT NULL DEFAULT '',
    embedding     vector(1536) NOT NULL,
    metadata      jsonb NOT NULL DEFAULT '{}'::jsonb,
    created_at    timestamptz NOT NULL DEFAULT now(),
    UNIQUE (document_id, chunk_index)
);

COMMENT ON TABLE rag.document_chunks IS
    'Potongan teks + embedding OpenAI text-embedding-3-small (1536-dim) beserta allowed_roles untuk filter RBAC.';

CREATE INDEX IF NOT EXISTS idx_rag_chunks_embedding_hnsw
    ON rag.document_chunks USING hnsw (embedding vector_cosine_ops)
    WITH (m = 16, ef_construction = 64);

CREATE INDEX IF NOT EXISTS idx_rag_chunks_allowed_roles_gin
    ON rag.document_chunks USING GIN (allowed_roles);

CREATE INDEX IF NOT EXISTS idx_rag_chunks_drive_file_id
    ON rag.document_chunks (drive_file_id);

CREATE INDEX IF NOT EXISTS idx_rag_documents_folder_scope
    ON rag.documents (folder_scope);

REVOKE ALL ON TABLE rag.documents, rag.document_chunks FROM PUBLIC, role_airflow, role_readonly_mart;
GRANT SELECT, INSERT, UPDATE, DELETE ON TABLE rag.documents, rag.document_chunks TO role_fastapi;
GRANT USAGE, SELECT ON SEQUENCE rag.documents_id_seq, rag.document_chunks_id_seq TO role_fastapi;

-- Audit log RBAC isolation
ALTER TABLE app.audit_query
    ADD COLUMN IF NOT EXISTS user_role text,
    ADD COLUMN IF NOT EXISTS used_rag boolean NOT NULL DEFAULT false;

CREATE INDEX IF NOT EXISTS idx_app_audit_query_role_waktu
    ON app.audit_query (user_role, waktu DESC);

COMMIT;

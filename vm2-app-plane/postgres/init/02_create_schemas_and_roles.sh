#!/usr/bin/env bash
# ==============================================================================
# 02_create_schemas_and_roles.sh
# Idempotent creation of schemas (`mart`, `app`) and least-privilege DB roles
# for VM 2 Serving PostgreSQL 15 (`produck`).
# Reads role passwords from container environment variables via psql -v.
# ==============================================================================
set -euo pipefail

PG_SUPERUSER="${POSTGRES_USER:-postgres}"
PG_INIT_DB="${POSTGRES_DB:-postgres}"

: "${AIRFLOW_DB_PASSWORD:?AIRFLOW_DB_PASSWORD must be set}"
: "${FASTAPI_DB_PASSWORD:?FASTAPI_DB_PASSWORD must be set}"
: "${READONLY_MART_DB_PASSWORD:?READONLY_MART_DB_PASSWORD must be set}"

psql -v ON_ERROR_STOP=1 \
  --username "$PG_SUPERUSER" \
  --dbname "$PG_INIT_DB" \
  -v "pg_user=${PG_SUPERUSER}" \
  -v "airflow_pass=${AIRFLOW_DB_PASSWORD}" \
  -v "fastapi_pass=${FASTAPI_DB_PASSWORD}" \
  -v "readonly_pass=${READONLY_MART_DB_PASSWORD}" <<'EOSQL'

-- 1. Safely stage role passwords in session settings (psql :'var' escapes literals)
SELECT set_config('init.airflow_pass', :'airflow_pass', false);
SELECT set_config('init.fastapi_pass', :'fastapi_pass', false);
SELECT set_config('init.readonly_pass', :'readonly_pass', false);

-- 2. Idempotent create-or-update of least-privilege application roles
DO $do$
BEGIN
    IF NOT EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'role_airflow') THEN
        EXECUTE format(
            'CREATE ROLE role_airflow WITH LOGIN PASSWORD %L',
            current_setting('init.airflow_pass')
        );
    ELSE
        EXECUTE format(
            'ALTER ROLE role_airflow WITH LOGIN PASSWORD %L',
            current_setting('init.airflow_pass')
        );
    END IF;

    IF NOT EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'role_fastapi') THEN
        EXECUTE format(
            'CREATE ROLE role_fastapi WITH LOGIN PASSWORD %L',
            current_setting('init.fastapi_pass')
        );
    ELSE
        EXECUTE format(
            'ALTER ROLE role_fastapi WITH LOGIN PASSWORD %L',
            current_setting('init.fastapi_pass')
        );
    END IF;

    IF NOT EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'role_readonly_mart') THEN
        EXECUTE format(
            'CREATE ROLE role_readonly_mart WITH LOGIN PASSWORD %L',
            current_setting('init.readonly_pass')
        );
    ELSE
        EXECUTE format(
            'ALTER ROLE role_readonly_mart WITH LOGIN PASSWORD %L',
            current_setting('init.readonly_pass')
        );
    END IF;
END
$do$;

RESET init.airflow_pass;
RESET init.fastapi_pass;
RESET init.readonly_pass;

-- 3. Lock down default PUBLIC database connection access
REVOKE CONNECT ON DATABASE produck FROM PUBLIC;

GRANT CONNECT ON DATABASE produck TO role_airflow;
GRANT CONNECT ON DATABASE produck TO role_fastapi;
GRANT CONNECT ON DATABASE produck TO role_readonly_mart;

-- 4. Create ONLY `mart` (Gold Serving), `app`, `chat_memory`, `logistics`, and `rag` schemas
\connect produck

CREATE SCHEMA IF NOT EXISTS mart;
CREATE SCHEMA IF NOT EXISTS app;
CREATE SCHEMA IF NOT EXISTS chat_memory;
CREATE SCHEMA IF NOT EXISTS logistics;
CREATE SCHEMA IF NOT EXISTS rag;

REVOKE ALL ON SCHEMA public FROM PUBLIC;
REVOKE ALL ON SCHEMA mart, app, chat_memory, logistics, rag FROM PUBLIC;
GRANT USAGE ON SCHEMA public TO role_fastapi;
REVOKE CREATE ON SCHEMA public FROM PUBLIC, role_fastapi;
REVOKE ALL ON SCHEMA public FROM role_airflow, role_readonly_mart;

GRANT USAGE ON SCHEMA mart, app TO role_airflow;
GRANT USAGE ON SCHEMA mart, app, logistics, rag TO role_fastapi;
GRANT USAGE, CREATE ON SCHEMA chat_memory TO role_fastapi;
GRANT USAGE ON SCHEMA mart, app TO role_readonly_mart;

-- Default privileges for tables created later by superuser
ALTER DEFAULT PRIVILEGES FOR ROLE :"pg_user" IN SCHEMA mart
    GRANT SELECT, INSERT, UPDATE, DELETE ON TABLES TO role_airflow;
ALTER DEFAULT PRIVILEGES FOR ROLE :"pg_user" IN SCHEMA mart
    GRANT SELECT ON TABLES TO role_fastapi;
ALTER DEFAULT PRIVILEGES FOR ROLE :"pg_user" IN SCHEMA mart
    GRANT SELECT ON TABLES TO role_readonly_mart;

ALTER DEFAULT PRIVILEGES FOR ROLE :"pg_user" IN SCHEMA app
    GRANT SELECT, INSERT, UPDATE, DELETE ON TABLES TO role_fastapi;
ALTER DEFAULT PRIVILEGES FOR ROLE :"pg_user" IN SCHEMA app
    GRANT USAGE, SELECT ON SEQUENCES TO role_fastapi;

ALTER DEFAULT PRIVILEGES FOR ROLE :"pg_user" IN SCHEMA chat_memory
    GRANT SELECT, INSERT, UPDATE, DELETE ON TABLES TO role_fastapi;
ALTER DEFAULT PRIVILEGES FOR ROLE :"pg_user" IN SCHEMA chat_memory
    GRANT USAGE, SELECT ON SEQUENCES TO role_fastapi;

ALTER DEFAULT PRIVILEGES FOR ROLE :"pg_user" IN SCHEMA logistics
    GRANT SELECT, INSERT, UPDATE, DELETE ON TABLES TO role_fastapi;
ALTER DEFAULT PRIVILEGES FOR ROLE :"pg_user" IN SCHEMA logistics
    GRANT USAGE, SELECT ON SEQUENCES TO role_fastapi;

ALTER DEFAULT PRIVILEGES FOR ROLE :"pg_user" IN SCHEMA rag
    GRANT SELECT, INSERT, UPDATE, DELETE ON TABLES TO role_fastapi;
ALTER DEFAULT PRIVILEGES FOR ROLE :"pg_user" IN SCHEMA rag
    GRANT USAGE, SELECT ON SEQUENCES TO role_fastapi;
EOSQL

#!/usr/bin/env bash
# ==============================================================================
# 02_create_schemas_and_roles.sh
# Idempotent creation/sync of role_airflow and privileges for VM 1 airflow_meta
# Reads role password from container environment variables via psql -v.
# ==============================================================================
set -euo pipefail

PG_SUPERUSER="${POSTGRES_USER:-postgres}"
PG_INIT_DB="${POSTGRES_DB:-postgres}"

: "${AIRFLOW_DB_PASSWORD:?AIRFLOW_DB_PASSWORD must be set}"

psql -v ON_ERROR_STOP=1 \
  --username "$PG_SUPERUSER" \
  --dbname "$PG_INIT_DB" \
  -v "pg_user=${PG_SUPERUSER}" \
  -v "airflow_pass=${AIRFLOW_DB_PASSWORD}" <<'EOSQL'

-- 1. Safely stage role password in session setting (psql :'var' escapes literals)
SELECT set_config('init.airflow_pass', :'airflow_pass', false);

-- 2. Idempotent create-or-update of role_airflow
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
END
$do$;

RESET init.airflow_pass;

-- 3. Lock down default PUBLIC database connection access and grant airflow_meta
REVOKE CONNECT ON DATABASE airflow_meta FROM PUBLIC;
GRANT ALL PRIVILEGES ON DATABASE airflow_meta TO role_airflow;

\connect airflow_meta

GRANT ALL ON SCHEMA public TO role_airflow;
ALTER DEFAULT PRIVILEGES FOR ROLE :"pg_user" IN SCHEMA public
    GRANT ALL ON TABLES TO role_airflow;
ALTER DEFAULT PRIVILEGES FOR ROLE :"pg_user" IN SCHEMA public
    GRANT ALL ON SEQUENCES TO role_airflow;
EOSQL

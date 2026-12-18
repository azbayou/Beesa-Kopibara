-- ==============================================================================
-- 01_create_databases.sql
-- Idempotent creation of Serving & App Data database (`produck`) on VM 2
-- NOTE: Bronze (`raw`) and Silver (`stg`) live exclusively in VM 1 DuckDB.
-- ==============================================================================

SELECT 'CREATE DATABASE produck'
WHERE NOT EXISTS (SELECT FROM pg_database WHERE datname = 'produck')\gexec

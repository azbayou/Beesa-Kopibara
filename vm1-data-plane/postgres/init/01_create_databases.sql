-- ==============================================================================
-- 01_create_databases.sql
-- Idempotent creation of Airflow metadata database on VM 1 PostgreSQL 15
-- (Serving/application data resides on VM 2 database `produck`)
-- ==============================================================================

SELECT 'CREATE DATABASE airflow_meta'
WHERE NOT EXISTS (SELECT FROM pg_database WHERE datname = 'airflow_meta')\gexec

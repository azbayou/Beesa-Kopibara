-- ==============================================================================
-- Migration: 2026-12-14_grant_ro_kafi_catalog.sql
-- Grant least-privilege read-only SELECT on public catalog `app.shop_products`
-- to `role_readonly_mart` for n8n Kafi AI Barista (`Cari Katalog Kopibara` tool).
-- All private tables (`shop_orders`, `shop_chat_*`, `users`, `chat_memory.*`)
-- remain strictly revoked from `role_readonly_mart`.
-- ==============================================================================
BEGIN;

GRANT SELECT ON TABLE app.shop_products TO role_readonly_mart;

COMMIT;

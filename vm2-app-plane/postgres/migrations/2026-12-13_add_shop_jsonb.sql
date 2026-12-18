-- ==============================================================================
-- 2026-12-13_add_shop_jsonb.sql
-- Idempotent migration for existing VM 2 `produck` PostgreSQL volumes:
--   1. Create 7 `app.shop_*` JSONB storefront tables + B-Tree & GIN indexes
--   2. Enforce least-privilege REVOKE/GRANT for `role_fastapi`
--   3. Clean legacy `tokohalu_web` / `tokohalu` intake rows & old `mart.*` snapshots
--
-- Execute as superuser against database `produck`:
--   docker exec -i vm2-postgres-data psql -U postgres -d produck < vm2-app-plane/postgres/migrations/2026-12-13_add_shop_jsonb.sql
-- ==============================================================================

BEGIN;

CREATE TABLE IF NOT EXISTS app.shop_sellers (
    id              text PRIMARY KEY,
    prefix          text NOT NULL,
    name            text NOT NULL,
    tagline         text NOT NULL,
    category        text NOT NULL,
    kota            text NOT NULL,
    whatsapp_phone  text NOT NULL,
    avatar_url      text NOT NULL DEFAULT '',
    rating          numeric(3, 2) NOT NULL DEFAULT 4.9,
    created_at      timestamptz NOT NULL DEFAULT now()
);

CREATE TABLE IF NOT EXISTS app.shop_products (
    id              text PRIMARY KEY,
    seller_id       text NOT NULL REFERENCES app.shop_sellers(id) ON DELETE CASCADE,
    seller_name     text NOT NULL,
    kota            text NOT NULL,
    category        text NOT NULL,
    is_core         boolean NOT NULL DEFAULT false,
    name            text NOT NULL,
    description     text NOT NULL,
    price           integer NOT NULL CHECK (price > 0),
    original_price  integer,
    stock           integer NOT NULL CHECK (stock >= 0),
    image_url       text NOT NULL DEFAULT '',
    tags            jsonb NOT NULL DEFAULT '[]'::jsonb,
    specs           jsonb NOT NULL DEFAULT '{}'::jsonb,
    sold_count      integer NOT NULL DEFAULT 0,
    rating          numeric(3, 2) NOT NULL DEFAULT 4.9,
    is_active       boolean NOT NULL DEFAULT true,
    updated_at      timestamptz NOT NULL DEFAULT now()
);

CREATE INDEX IF NOT EXISTS idx_shop_products_seller_active
    ON app.shop_products (seller_id, is_active);
CREATE INDEX IF NOT EXISTS idx_shop_products_kota_cat_price
    ON app.shop_products (kota, category, price);
CREATE INDEX IF NOT EXISTS idx_shop_products_core
    ON app.shop_products (is_core, is_active);
CREATE INDEX IF NOT EXISTS idx_shop_products_tags_gin
    ON app.shop_products USING GIN (tags);
CREATE INDEX IF NOT EXISTS idx_shop_products_specs_gin
    ON app.shop_products USING GIN (specs jsonb_path_ops);

CREATE TABLE IF NOT EXISTS app.shop_orders (
    id               text PRIMARY KEY,
    seller_id        text NOT NULL REFERENCES app.shop_sellers(id),
    kota             text NOT NULL,
    buyer_session_id text NOT NULL,
    buyer_name       text NOT NULL,
    buyer_phone      text NOT NULL,
    buyer_city       text NOT NULL,
    buyer_address    text NOT NULL,
    payment_method   text NOT NULL,
    payment_status   text NOT NULL DEFAULT 'PAID',
    order_status     text NOT NULL DEFAULT 'PAID',
    items            jsonb NOT NULL,
    total_amount     bigint NOT NULL,
    waha_notified    boolean NOT NULL DEFAULT false,
    waha_detail      text NOT NULL DEFAULT 'pending',
    dwh_synced       boolean NOT NULL DEFAULT false,
    created_at       timestamptz NOT NULL DEFAULT now()
);

CREATE INDEX IF NOT EXISTS idx_shop_orders_created_at
    ON app.shop_orders (created_at DESC);
CREATE INDEX IF NOT EXISTS idx_shop_orders_seller_created
    ON app.shop_orders (seller_id, created_at DESC);
CREATE INDEX IF NOT EXISTS idx_shop_orders_buyer_session
    ON app.shop_orders (buyer_session_id, created_at DESC);
CREATE INDEX IF NOT EXISTS idx_shop_orders_items_gin
    ON app.shop_orders USING GIN (items jsonb_path_ops);

CREATE TABLE IF NOT EXISTS app.shop_chat_threads (
    id                 text PRIMARY KEY,
    buyer_session_id   text NOT NULL,
    buyer_name         text NOT NULL,
    buyer_phone        text NOT NULL DEFAULT '',
    seller_id          text NOT NULL REFERENCES app.shop_sellers(id) ON DELETE CASCADE,
    seller_name        text NOT NULL,
    product_id         text,
    product_name       text,
    last_message       text NOT NULL DEFAULT '',
    unread_for_seller  integer NOT NULL DEFAULT 0,
    unread_for_buyer   integer NOT NULL DEFAULT 0,
    updated_at         timestamptz NOT NULL DEFAULT now(),
    UNIQUE (buyer_session_id, seller_id)
);

CREATE INDEX IF NOT EXISTS idx_shop_chat_threads_seller_upd
    ON app.shop_chat_threads (seller_id, updated_at DESC);

CREATE TABLE IF NOT EXISTS app.shop_chat_messages (
    id          text PRIMARY KEY,
    thread_id   text NOT NULL REFERENCES app.shop_chat_threads(id) ON DELETE CASCADE,
    sender_role text NOT NULL,
    sender_name text NOT NULL,
    text        text NOT NULL,
    created_at  timestamptz NOT NULL DEFAULT now()
);

CREATE INDEX IF NOT EXISTS idx_shop_chat_messages_thread
    ON app.shop_chat_messages (thread_id, created_at ASC);

CREATE TABLE IF NOT EXISTS app.shop_ai_chat_logs (
    id                  text PRIMARY KEY,
    buyer_session_id    text NOT NULL,
    question            text NOT NULL,
    answer              text NOT NULL,
    matched_product_ids jsonb NOT NULL DEFAULT '[]'::jsonb,
    filters_used        jsonb NOT NULL DEFAULT '{}'::jsonb,
    created_at          timestamptz NOT NULL DEFAULT now()
);

CREATE INDEX IF NOT EXISTS idx_shop_ai_logs_session
    ON app.shop_ai_chat_logs (buyer_session_id, created_at DESC);

CREATE TABLE IF NOT EXISTS app.shop_events (
    id               text PRIMARY KEY,
    event_type       text NOT NULL,
    buyer_session_id text NOT NULL,
    product_id       text,
    seller_id        text,
    metadata         jsonb NOT NULL DEFAULT '{}'::jsonb,
    created_at       timestamptz NOT NULL DEFAULT now()
);

CREATE INDEX IF NOT EXISTS idx_shop_events_created_at
    ON app.shop_events (created_at ASC);

REVOKE ALL ON TABLE
    app.shop_sellers, app.shop_products, app.shop_orders,
    app.shop_chat_threads, app.shop_chat_messages,
    app.shop_ai_chat_logs, app.shop_events
FROM PUBLIC, role_airflow, role_readonly_mart;

GRANT SELECT, INSERT, UPDATE, DELETE ON TABLE
    app.shop_sellers, app.shop_products, app.shop_orders,
    app.shop_chat_threads, app.shop_chat_messages,
    app.shop_ai_chat_logs, app.shop_events
TO role_fastapi;

-- Clean legacy Toko Halu fantasy data so DuckDB ELT & Gold marts reflect Beeli Coffee & Pantry cleanly
DELETE FROM app.sales_submissions
WHERE source_system = 'tokohalu_web' OR kanal = 'tokohalu';

DELETE FROM mart.executive_kpi;
DELETE FROM mart.gold_omzet_harian;
DELETE FROM mart.regional_sales;
DELETE FROM mart.product_sales;

COMMIT;

-- ==============================================================================
-- 03_initial_tables.sql
-- Serving Gold tables (`mart.*`), Application Intake/Audit/Freshness (`app.*`),
-- city alias seed, and explicit least-privilege table grants in `produck`.
-- ==============================================================================

\connect produck

-- ------------------------------------------------------------------------------
-- 1. Gold Serving Tables (`mart.*`) — published atomically by VM 1 Airflow
-- ------------------------------------------------------------------------------

CREATE TABLE IF NOT EXISTS mart.executive_kpi (
    id              int PRIMARY KEY,
    total_omzet     numeric(18, 2) NOT NULL DEFAULT 0,
    total_unit      bigint NOT NULL DEFAULT 0,
    total_transaksi bigint NOT NULL DEFAULT 0,
    avg_order_value numeric(18, 2) NOT NULL DEFAULT 0,
    jumlah_kota     int NOT NULL DEFAULT 0,
    jumlah_produk   int NOT NULL DEFAULT 0,
    periode_awal    date,
    periode_akhir   date,
    updated_at      timestamptz NOT NULL DEFAULT now()
);

COMMENT ON TABLE mart.executive_kpi IS
    'Snapshot KPI agregat eksekutif lintas seluruh kota dan produk (Gold Layer).';
COMMENT ON COLUMN mart.executive_kpi.total_omzet IS 'Total omzet seluruh transaksi bersih dalam Rupiah.';
COMMENT ON COLUMN mart.executive_kpi.total_unit IS 'Total kuantitas unit terjual.';
COMMENT ON COLUMN mart.executive_kpi.total_transaksi IS 'Jumlah transaksi lolos seluruh 7 aturan DQ.';
COMMENT ON COLUMN mart.executive_kpi.avg_order_value IS 'Rata-rata nilai omzet per transaksi dalam Rupiah.';
COMMENT ON COLUMN mart.executive_kpi.periode_awal IS 'Tanggal transaksi pertama dalam snapshot Gold.';
COMMENT ON COLUMN mart.executive_kpi.periode_akhir IS 'Tanggal transaksi terakhir dalam snapshot Gold.';

CREATE TABLE IF NOT EXISTS mart.regional_sales (
    kota                  text PRIMARY KEY,
    total_transaksi       bigint NOT NULL DEFAULT 0,
    total_unit            bigint NOT NULL DEFAULT 0,
    total_omzet           numeric(18, 2) NOT NULL DEFAULT 0,
    avg_order_value       numeric(18, 2) NOT NULL DEFAULT 0,
    kontribusi_persen     numeric(18, 2) NOT NULL DEFAULT 0,
    last_transaction_date date,
    updated_at            timestamptz NOT NULL DEFAULT now()
);

COMMENT ON TABLE mart.regional_sales IS
    'Ringkasan performa penjualan per kota kanonik (Gold Layer).';
COMMENT ON COLUMN mart.regional_sales.kota IS 'Nama kota kanonik (Jakarta, Bandung, Surabaya, Medan, Makassar).';
COMMENT ON COLUMN mart.regional_sales.kontribusi_persen IS 'Persentase kontribusi omzet kota terhadap total nasional.';

CREATE TABLE IF NOT EXISTS mart.product_sales (
    produk            text PRIMARY KEY,
    total_transaksi   bigint NOT NULL DEFAULT 0,
    total_unit        bigint NOT NULL DEFAULT 0,
    total_omzet       numeric(18, 2) NOT NULL DEFAULT 0,
    avg_harga_satuan  numeric(18, 2) NOT NULL DEFAULT 0,
    kontribusi_persen numeric(18, 2) NOT NULL DEFAULT 0,
    updated_at        timestamptz NOT NULL DEFAULT now()
);

COMMENT ON TABLE mart.product_sales IS
    'Ringkasan performa penjualan per SKU/produk (Gold Layer).';
COMMENT ON COLUMN mart.product_sales.avg_harga_satuan IS 'Rata-rata harga satuan produk dalam Rupiah.';

CREATE TABLE IF NOT EXISTS mart.gold_omzet_harian (
    tanggal date NOT NULL,
    kota    text NOT NULL,
    produk  text NOT NULL,
    unit    int NOT NULL DEFAULT 0,
    omzet   numeric(18, 2) NOT NULL DEFAULT 0,
    PRIMARY KEY (tanggal, kota, produk)
);

COMMENT ON TABLE mart.gold_omzet_harian IS
    'Agregasi omzet dan unit terjual harian per kota dan produk (Gold Layer utama untuk Dashboard & AI Analytics).';
COMMENT ON COLUMN mart.gold_omzet_harian.tanggal IS 'Tanggal transaksi (YYYY-MM-DD).';
COMMENT ON COLUMN mart.gold_omzet_harian.kota IS 'Nama kota kanonik.';
COMMENT ON COLUMN mart.gold_omzet_harian.produk IS 'Nama produk.';
COMMENT ON COLUMN mart.gold_omzet_harian.unit IS 'Total unit terjual pada hari, kota, dan produk tersebut.';
COMMENT ON COLUMN mart.gold_omzet_harian.omzet IS 'Total omzet (Rupiah) pada hari, kota, dan produk tersebut.';

CREATE TABLE IF NOT EXISTS mart.channel_sales (
    kanal             text PRIMARY KEY,
    total_transaksi   bigint NOT NULL DEFAULT 0,
    total_unit        bigint NOT NULL DEFAULT 0,
    total_omzet       numeric(18, 2) NOT NULL DEFAULT 0,
    avg_order_value   numeric(18, 2) NOT NULL DEFAULT 0,
    kontribusi_persen numeric(18, 2) NOT NULL DEFAULT 0,
    updated_at        timestamptz NOT NULL DEFAULT now()
);

COMMENT ON TABLE mart.channel_sales IS
    'Ringkasan performa penjualan per kanal penjualan (toko, marketplace, web) pada Gold Layer.';
COMMENT ON COLUMN mart.channel_sales.kanal IS
    'Nama kanal penjualan lowercase (toko, marketplace, web, unknown).';
COMMENT ON COLUMN mart.channel_sales.kontribusi_persen IS
    'Persentase kontribusi omzet kanal terhadap total nasional.';

CREATE TABLE IF NOT EXISTS mart.gold_omzet_kanal_harian (
    tanggal         date NOT NULL,
    kota            text NOT NULL,
    produk          text NOT NULL,
    kanal           text NOT NULL,
    total_transaksi bigint NOT NULL DEFAULT 0,
    unit            int NOT NULL DEFAULT 0,
    omzet           numeric(18, 2) NOT NULL DEFAULT 0,
    PRIMARY KEY (tanggal, kota, produk, kanal)
);

COMMENT ON TABLE mart.gold_omzet_kanal_harian IS
    'Agregasi omzet, unit, dan jumlah transaksi harian per kota, produk, dan kanal (Gold Layer).';
COMMENT ON COLUMN mart.gold_omzet_kanal_harian.tanggal IS 'Tanggal transaksi (YYYY-MM-DD).';
COMMENT ON COLUMN mart.gold_omzet_kanal_harian.kota IS 'Nama kota kanonik.';
COMMENT ON COLUMN mart.gold_omzet_kanal_harian.produk IS 'Nama produk.';
COMMENT ON COLUMN mart.gold_omzet_kanal_harian.kanal IS 'Kanal penjualan lowercase (toko, marketplace, web).';
COMMENT ON COLUMN mart.gold_omzet_kanal_harian.total_transaksi IS 'Jumlah transaksi valid pada kombinasi hari, kota, produk, dan kanal.';
COMMENT ON COLUMN mart.gold_omzet_kanal_harian.unit IS 'Total unit terjual pada kombinasi tersebut.';
COMMENT ON COLUMN mart.gold_omzet_kanal_harian.omzet IS 'Total omzet (Rupiah) pada kombinasi tersebut.';

CREATE INDEX IF NOT EXISTS idx_mart_gold_omzet_kanal_tanggal
    ON mart.gold_omzet_kanal_harian (tanggal DESC, kanal);

CREATE INDEX IF NOT EXISTS idx_mart_gold_omzet_kanal_kota
    ON mart.gold_omzet_kanal_harian (kota, tanggal DESC);

-- ------------------------------------------------------------------------------
-- 2. Operational Application Tables (`app.*`)
-- ------------------------------------------------------------------------------

CREATE TABLE IF NOT EXISTS app.sales_submissions (
    id               bigserial PRIMARY KEY,
    batch_id         text,
    baris            int,
    trx_id           text,
    tanggal          text,
    kota             text,
    produk           text,
    qty              text,
    harga_satuan     text,
    kanal            text,
    source_system    text NOT NULL DEFAULT 'manual',
    approval_status  text NOT NULL DEFAULT 'PENDING',
    approved_by      text,
    ingested_at      timestamptz NOT NULL DEFAULT now(),
    synced_to_dwh_at timestamptz,
    content_hash     text NOT NULL
);

COMMENT ON TABLE app.sales_submissions IS
    'Antrean OLTP intake & approval transaksi sebelum ditarik ke Medallion DuckDB di VM 1 (menyimpan audit REJECTED permanen).';

CREATE INDEX IF NOT EXISTS idx_app_sales_sub_approval_status
    ON app.sales_submissions (approval_status);
CREATE INDEX IF NOT EXISTS idx_app_sales_sub_batch_id
    ON app.sales_submissions (batch_id);
CREATE INDEX IF NOT EXISTS idx_app_sales_sub_ingested_at
    ON app.sales_submissions (ingested_at DESC);
CREATE INDEX IF NOT EXISTS idx_app_sales_sub_content_hash
    ON app.sales_submissions (content_hash);
CREATE INDEX IF NOT EXISTS idx_app_sales_sub_trx_id
    ON app.sales_submissions (trx_id);
CREATE INDEX IF NOT EXISTS idx_app_sales_sub_lower_trx_id
    ON app.sales_submissions (LOWER(TRIM(trx_id)))
    WHERE trx_id IS NOT NULL;
CREATE UNIQUE INDEX IF NOT EXISTS uq_app_sales_sub_rejected_hash
    ON app.sales_submissions (content_hash)
    WHERE approval_status = 'REJECTED';

CREATE TABLE IF NOT EXISTS app.ref_kota (
    alias text PRIMARY KEY,
    kota  text NOT NULL
);

COMMENT ON TABLE app.ref_kota IS
    'Kamus normalisasi alias nama kota untuk RBAC cabang dan sinkronisasi referensi ke DuckDB VM 1.';

INSERT INTO app.ref_kota (alias, kota) VALUES
    ('jakarta',  'Jakarta'),
    ('jkt',      'Jakarta'),
    ('bandung',  'Bandung'),
    ('bdg',      'Bandung'),
    ('surabaya', 'Surabaya'),
    ('sby',      'Surabaya'),
    ('medan',    'Medan'),
    ('makassar', 'Makassar'),
    ('mks',      'Makassar')
ON CONFLICT (alias) DO NOTHING;

CREATE TABLE IF NOT EXISTS app.freshness (
    tabel          text PRIMARY KEY,
    last_loaded_at timestamptz NOT NULL,
    last_data_date date,
    max_age_hours  int NOT NULL DEFAULT 24,
    row_count      int NOT NULL DEFAULT 0,
    dq_status      text NOT NULL DEFAULT 'lolos'
);

COMMENT ON TABLE app.freshness IS
    'Status kesegaran SLA (24 jam) dan status Data Quality Gate terbaru dari pipeline Medallion.';

CREATE TABLE IF NOT EXISTS app.audit_query (
    id            bigserial PRIMARY KEY,
    waktu         timestamptz NOT NULL DEFAULT now(),
    kanal         text NOT NULL,
    pertanyaan    text NOT NULL,
    status        text NOT NULL,
    jawaban       text,
    query_dipakai jsonb,
    chart_url     text,
    user_role     text,
    used_rag      boolean NOT NULL DEFAULT false
);

COMMENT ON TABLE app.audit_query IS
    'Log audit pertanyaan AI Chatbot Tanya Data (web, telegram, suara).';

-- ------------------------------------------------------------------------------
-- 2b. Kopibara Storefront JSONB Tables (`app.shop_*`)
-- ------------------------------------------------------------------------------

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
    attachments jsonb NOT NULL DEFAULT '[]'::jsonb,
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

-- ------------------------------------------------------------------------------
-- 2c. Beesa Control Center Users & RBAC Allowlist (`app.users`)
-- ------------------------------------------------------------------------------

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

-- ------------------------------------------------------------------------------
-- 2d. AI Analytics Chat Sessions (`app.analytics_sessions`) & n8n Memory (`chat_memory`)
-- ------------------------------------------------------------------------------

CREATE TABLE IF NOT EXISTS chat_memory.n8n_chat_histories (
    id         serial PRIMARY KEY,
    session_id varchar(255) NOT NULL,
    message    jsonb NOT NULL
);

CREATE INDEX IF NOT EXISTS idx_n8n_chat_histories_session_id
    ON chat_memory.n8n_chat_histories (session_id, id);

CREATE TABLE IF NOT EXISTS app.analytics_sessions (
    id            text PRIMARY KEY,
    owner_key     text NOT NULL,
    user_id       bigint REFERENCES app.users(id) ON DELETE CASCADE,
    user_email    text NOT NULL DEFAULT '',
    kanal         text NOT NULL DEFAULT 'web',
    title         text NOT NULL DEFAULT 'Percakapan Baru',
    messages      jsonb NOT NULL DEFAULT '[]'::jsonb,
    message_count integer NOT NULL DEFAULT 0,
    is_pinned     boolean NOT NULL DEFAULT false,
    created_at    timestamptz NOT NULL DEFAULT now(),
    updated_at    timestamptz NOT NULL DEFAULT now()
);

COMMENT ON TABLE app.analytics_sessions IS
    'Sesi percakapan Asisten Tanya Data & Suara berbasis JSONB per pengguna.';

CREATE INDEX IF NOT EXISTS idx_analytics_sessions_owner_updated
    ON app.analytics_sessions (owner_key, updated_at DESC);

CREATE INDEX IF NOT EXISTS idx_analytics_sessions_owner_pinned_updated
    ON app.analytics_sessions (owner_key, is_pinned DESC, updated_at DESC);

-- ------------------------------------------------------------------------------
-- 2e. External 3PL Logistics Schema (`logistics.shipments` & `logistics.shipment_events`)
-- ------------------------------------------------------------------------------

CREATE TABLE IF NOT EXISTS logistics.shipments (
    id                  text PRIMARY KEY,
    order_id            text NOT NULL UNIQUE REFERENCES app.shop_orders(id) ON DELETE CASCADE,
    tracking_number     text NOT NULL UNIQUE,
    courier_code        text NOT NULL,
    courier_name        text NOT NULL,
    origin_city         text NOT NULL,
    destination_city    text NOT NULL,
    destination_address text NOT NULL DEFAULT '',
    current_status      text NOT NULL CHECK (current_status IN ('PICKUP', 'IN_TRANSIT', 'DELIVERED')),
    dispatched_at       timestamptz NOT NULL DEFAULT now(),
    delivered_at        timestamptz,
    updated_at          timestamptz NOT NULL DEFAULT now()
);

COMMENT ON TABLE logistics.shipments IS
    'Data pengiriman eksternal (3PL) terpisah dari tabel order merchant.';

CREATE INDEX IF NOT EXISTS idx_logistics_shipments_order_id
    ON logistics.shipments (order_id);
CREATE INDEX IF NOT EXISTS idx_logistics_shipments_status_updated
    ON logistics.shipments (current_status, updated_at DESC);

CREATE TABLE IF NOT EXISTS logistics.shipment_events (
    id          bigserial PRIMARY KEY,
    shipment_id text NOT NULL REFERENCES logistics.shipments(id) ON DELETE CASCADE,
    status      text NOT NULL CHECK (status IN ('PICKUP', 'IN_TRANSIT', 'DELIVERED')),
    location    text NOT NULL DEFAULT '',
    note        text NOT NULL DEFAULT '',
    occurred_at timestamptz NOT NULL DEFAULT now(),
    UNIQUE (shipment_id, status)
);

COMMENT ON TABLE logistics.shipment_events IS
    'Riwayat checkpoint pergerakan paket (PICKUP -> IN_TRANSIT -> DELIVERED) dari jasa kirim eksternal.';

CREATE INDEX IF NOT EXISTS idx_logistics_events_shipment_time
    ON logistics.shipment_events (shipment_id, occurred_at ASC, id ASC);

-- ------------------------------------------------------------------------------
-- 3. Explicit Least-Privilege Table & Sequence Grants
-- ------------------------------------------------------------------------------

REVOKE ALL ON ALL TABLES IN SCHEMA mart, app FROM PUBLIC;

-- role_airflow: RW on mart.*, RW on app.sales_submissions + sequence (for Pilihan A ad-hoc),
--               R/Upsert on app.freshness, RO on app.ref_kota, NO access to app.audit_query or app.shop_*
GRANT SELECT, INSERT, UPDATE, DELETE ON ALL TABLES IN SCHEMA mart TO role_airflow;
GRANT SELECT, INSERT, UPDATE, DELETE ON TABLE app.sales_submissions TO role_airflow;
GRANT USAGE, SELECT ON SEQUENCE app.sales_submissions_id_seq TO role_airflow;
GRANT SELECT, INSERT, UPDATE ON TABLE app.freshness TO role_airflow;
GRANT SELECT ON TABLE app.ref_kota TO role_airflow;
REVOKE ALL ON TABLE app.audit_query FROM role_airflow;

-- role_fastapi: RW on app.*, SELECT ONLY on mart.*
GRANT SELECT, INSERT, UPDATE, DELETE ON ALL TABLES IN SCHEMA app TO role_fastapi;
GRANT USAGE, SELECT ON ALL SEQUENCES IN SCHEMA app TO role_fastapi;
GRANT SELECT ON ALL TABLES IN SCHEMA mart TO role_fastapi;

-- role_readonly_mart: SELECT ONLY on mart.* & app.freshness; NO access to other app.* tables
GRANT SELECT ON ALL TABLES IN SCHEMA mart TO role_readonly_mart;
GRANT SELECT ON TABLE app.freshness TO role_readonly_mart;
REVOKE ALL ON TABLE app.audit_query, app.sales_submissions, app.ref_kota FROM role_readonly_mart;

-- Explicit least-privilege isolation for Kopibara storefront JSONB tables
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

-- Read-only public catalog browse for n8n Kafi AI Barista (`Cari Katalog Kopibara`)
GRANT SELECT ON TABLE app.shop_products TO role_readonly_mart;

REVOKE ALL ON TABLE app.users FROM PUBLIC, role_airflow, role_readonly_mart;

GRANT SELECT, INSERT, UPDATE, DELETE ON TABLE app.users TO role_fastapi;
GRANT USAGE, SELECT ON SEQUENCE app.users_id_seq TO role_fastapi;

REVOKE ALL ON TABLE chat_memory.n8n_chat_histories, app.analytics_sessions FROM PUBLIC, role_airflow, role_readonly_mart;
GRANT SELECT, INSERT, UPDATE, DELETE ON TABLE chat_memory.n8n_chat_histories TO role_fastapi;
GRANT USAGE, SELECT ON SEQUENCE chat_memory.n8n_chat_histories_id_seq TO role_fastapi;
GRANT SELECT, INSERT, UPDATE, DELETE ON TABLE app.analytics_sessions TO role_fastapi;

-- ------------------------------------------------------------------------------
-- 2f. Beesa Operational Notification Center (`app.notifications` & `app.notification_reads`)
-- ------------------------------------------------------------------------------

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

REVOKE ALL ON TABLE logistics.shipments, logistics.shipment_events FROM PUBLIC, role_airflow, role_readonly_mart;
GRANT SELECT, INSERT, UPDATE, DELETE ON TABLE logistics.shipments, logistics.shipment_events TO role_fastapi;
GRANT USAGE, SELECT ON SEQUENCE logistics.shipment_events_id_seq TO role_fastapi;

-- ------------------------------------------------------------------------------
-- 2g. Bee Assistant RBAC RAG Knowledge Base (`rag.documents` & `rag.document_chunks`)
-- ------------------------------------------------------------------------------

CREATE EXTENSION IF NOT EXISTS vector SCHEMA public;

GRANT USAGE ON SCHEMA public TO role_fastapi;
REVOKE CREATE ON SCHEMA public FROM PUBLIC, role_fastapi;
REVOKE ALL ON SCHEMA public FROM role_airflow, role_readonly_mart;

CREATE SCHEMA IF NOT EXISTS rag;
REVOKE ALL ON SCHEMA rag FROM PUBLIC, role_airflow, role_readonly_mart;
GRANT USAGE ON SCHEMA rag TO role_fastapi;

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

CREATE INDEX IF NOT EXISTS idx_app_audit_query_role_waktu
    ON app.audit_query (user_role, waktu DESC);

REVOKE ALL ON TABLE rag.documents, rag.document_chunks FROM PUBLIC, role_airflow, role_readonly_mart;
GRANT SELECT, INSERT, UPDATE, DELETE ON TABLE rag.documents, rag.document_chunks TO role_fastapi;
GRANT USAGE, SELECT ON SEQUENCE rag.documents_id_seq, rag.document_chunks_id_seq TO role_fastapi;

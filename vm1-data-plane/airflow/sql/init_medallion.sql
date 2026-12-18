-- ==============================================================================
-- init_medallion.sql
-- Idempotent initialization of DuckDB Medallion schemas & tables on VM 1
-- ==============================================================================

CREATE SCHEMA IF NOT EXISTS raw;
CREATE SCHEMA IF NOT EXISTS stg;
CREATE SCHEMA IF NOT EXISTS mart;

-- Bronze: exact mirror of APPROVED rows synced from VM 2 `app.sales_submissions`
CREATE TABLE IF NOT EXISTS raw.sales_transactions (
    source_submission_id BIGINT NOT NULL,
    batch_id             VARCHAR,
    baris                INTEGER,
    trx_id               VARCHAR,
    tanggal              VARCHAR,
    kota                 VARCHAR,
    produk               VARCHAR,
    qty                  VARCHAR,
    harga_satuan         VARCHAR,
    kanal                VARCHAR,
    source_system        VARCHAR,
    approval_status      VARCHAR,
    approved_by          VARCHAR,
    ingested_at          TIMESTAMPTZ
);

-- City normalization dictionary synced from VM 2 `app.ref_kota`
CREATE TABLE IF NOT EXISTS raw.ref_kota (
    alias VARCHAR PRIMARY KEY,
    kota  VARCHAR NOT NULL
);

-- Quarantine table for rows failing any of the 7 Data Quality rules
CREATE TABLE IF NOT EXISTS raw.karantina_penjualan (
    batch_id   VARCHAR NOT NULL,
    baris      INTEGER,
    trx_id     VARCHAR,
    alasan     VARCHAR NOT NULL,
    payload    JSON,
    created_at TIMESTAMPTZ NOT NULL
);

-- Data Quality check summary per Airflow run_id (7 rules, >2% failure threshold)
CREATE TABLE IF NOT EXISTS raw.dq_hasil (
    batch_id  VARCHAR NOT NULL,
    aturan    VARCHAR NOT NULL,
    deskripsi VARCHAR,
    total     INTEGER NOT NULL,
    gagal     INTEGER NOT NULL,
    status    VARCHAR NOT NULL,
    dicek_at  TIMESTAMPTZ NOT NULL,
    PRIMARY KEY (batch_id, aturan)
);

-- Silver: cleaned, typed, deduplicated transactions passing all 7 DQ rules
CREATE TABLE IF NOT EXISTS stg.sales_transactions (
    trx_id       VARCHAR PRIMARY KEY,
    tanggal      DATE NOT NULL,
    kota         VARCHAR NOT NULL,
    produk       VARCHAR NOT NULL,
    qty          INTEGER NOT NULL,
    harga_satuan DECIMAL(18, 2) NOT NULL,
    omzet        DECIMAL(18, 2) NOT NULL,
    kanal        VARCHAR,
    batch_id     VARCHAR NOT NULL,
    updated_at   TIMESTAMPTZ NOT NULL
);

-- Gold local staging tables (published atomically to VM 2 `produck.mart.*`, where PKs are enforced)
CREATE TABLE IF NOT EXISTS mart.executive_kpi (
    id              INTEGER NOT NULL,
    total_omzet     DECIMAL(18, 2) NOT NULL,
    total_unit      BIGINT NOT NULL,
    total_transaksi BIGINT NOT NULL,
    avg_order_value DECIMAL(18, 2) NOT NULL,
    jumlah_kota     INTEGER NOT NULL,
    jumlah_produk   INTEGER NOT NULL,
    periode_awal    DATE,
    periode_akhir   DATE,
    updated_at      TIMESTAMPTZ NOT NULL
);

CREATE TABLE IF NOT EXISTS mart.regional_sales (
    kota                  VARCHAR NOT NULL,
    total_transaksi       BIGINT NOT NULL,
    total_unit            BIGINT NOT NULL,
    total_omzet           DECIMAL(18, 2) NOT NULL,
    avg_order_value       DECIMAL(18, 2) NOT NULL,
    kontribusi_persen     DECIMAL(18, 2) NOT NULL,
    last_transaction_date DATE,
    updated_at            TIMESTAMPTZ NOT NULL
);

CREATE TABLE IF NOT EXISTS mart.product_sales (
    produk            VARCHAR NOT NULL,
    total_transaksi   BIGINT NOT NULL,
    total_unit        BIGINT NOT NULL,
    total_omzet       DECIMAL(18, 2) NOT NULL,
    avg_harga_satuan  DECIMAL(18, 2) NOT NULL,
    kontribusi_persen DECIMAL(18, 2) NOT NULL,
    updated_at        TIMESTAMPTZ NOT NULL
);

CREATE TABLE IF NOT EXISTS mart.gold_omzet_harian (
    tanggal DATE NOT NULL,
    kota    VARCHAR NOT NULL,
    produk  VARCHAR NOT NULL,
    unit    INTEGER NOT NULL,
    omzet   DECIMAL(18, 2) NOT NULL
);

CREATE TABLE IF NOT EXISTS mart.channel_sales (
    kanal             VARCHAR NOT NULL,
    total_transaksi   BIGINT NOT NULL,
    total_unit        BIGINT NOT NULL,
    total_omzet       DECIMAL(18, 2) NOT NULL,
    avg_order_value   DECIMAL(18, 2) NOT NULL,
    kontribusi_persen DECIMAL(18, 2) NOT NULL,
    updated_at        TIMESTAMPTZ NOT NULL
);

CREATE TABLE IF NOT EXISTS mart.gold_omzet_kanal_harian (
    tanggal         DATE NOT NULL,
    kota            VARCHAR NOT NULL,
    produk          VARCHAR NOT NULL,
    kanal           VARCHAR NOT NULL,
    total_transaksi BIGINT NOT NULL,
    unit            INTEGER NOT NULL,
    omzet           DECIMAL(18, 2) NOT NULL
);

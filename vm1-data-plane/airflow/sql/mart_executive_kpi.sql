-- =============================================================================
-- mart_executive_kpi.sql (DuckDB Dialect)
-- Builds Gold staging tables in DuckDB:
--   1. mart.executive_kpi
--   2. mart.gold_omzet_harian
--   3. mart.gold_omzet_kanal_harian
-- Expects TEMP TABLE _run_ctx(dq_batch_id VARCHAR, jakarta_today DATE, now_utc TIMESTAMPTZ).
-- =============================================================================

BEGIN TRANSACTION;

DELETE FROM mart.executive_kpi;

INSERT INTO mart.executive_kpi (
    id,
    total_omzet,
    total_unit,
    total_transaksi,
    avg_order_value,
    jumlah_kota,
    jumlah_produk,
    periode_awal,
    periode_akhir,
    updated_at
)
SELECT
    1,
    CAST(COALESCE(SUM(s.omzet), 0) AS DECIMAL(18, 2)) AS total_omzet,
    CAST(COALESCE(SUM(s.qty), 0) AS BIGINT) AS total_unit,
    CAST(COUNT(*) AS BIGINT) AS total_transaksi,
    CAST(COALESCE(ROUND(AVG(CAST(s.omzet AS DOUBLE)), 2), 0) AS DECIMAL(18, 2)) AS avg_order_value,
    CAST(COUNT(DISTINCT s.kota) AS INTEGER) AS jumlah_kota,
    CAST(COUNT(DISTINCT s.produk) AS INTEGER) AS jumlah_produk,
    MIN(s.tanggal) AS periode_awal,
    MAX(s.tanggal) AS periode_akhir,
    rc.now_utc
FROM _run_ctx rc
LEFT JOIN stg.sales_transactions s ON TRUE
GROUP BY rc.now_utc;

DELETE FROM mart.gold_omzet_harian;

INSERT INTO mart.gold_omzet_harian (tanggal, kota, produk, unit, omzet)
SELECT
    tanggal,
    kota,
    produk,
    CAST(SUM(qty) AS INTEGER) AS unit,
    CAST(SUM(omzet) AS DECIMAL(18, 2)) AS omzet
FROM stg.sales_transactions
GROUP BY tanggal, kota, produk;

DELETE FROM mart.gold_omzet_kanal_harian;

INSERT INTO mart.gold_omzet_kanal_harian (
    tanggal,
    kota,
    produk,
    kanal,
    total_transaksi,
    unit,
    omzet
)
SELECT
    tanggal,
    kota,
    produk,
    COALESCE(NULLIF(LOWER(TRIM(kanal)), ''), 'unknown') AS kanal,
    CAST(COUNT(*) AS BIGINT) AS total_transaksi,
    CAST(SUM(qty) AS INTEGER) AS unit,
    CAST(SUM(omzet) AS DECIMAL(18, 2)) AS omzet
FROM stg.sales_transactions
GROUP BY tanggal, kota, produk, COALESCE(NULLIF(LOWER(TRIM(kanal)), ''), 'unknown');

COMMIT;

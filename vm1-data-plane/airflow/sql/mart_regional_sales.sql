-- =============================================================================
-- mart_regional_sales.sql (DuckDB Dialect)
-- Builds Gold staging tables in DuckDB:
--   1. mart.regional_sales
--   2. mart.product_sales
--   3. mart.channel_sales
-- Expects TEMP TABLE _run_ctx(dq_batch_id VARCHAR, jakarta_today DATE, now_utc TIMESTAMPTZ).
-- =============================================================================

BEGIN TRANSACTION;

DELETE FROM mart.regional_sales;

WITH total_all AS (
    SELECT NULLIF(CAST(SUM(omzet) AS DOUBLE), 0.0) AS grand_omzet
    FROM stg.sales_transactions
)
INSERT INTO mart.regional_sales (
    kota,
    total_transaksi,
    total_unit,
    total_omzet,
    avg_order_value,
    kontribusi_persen,
    last_transaction_date,
    updated_at
)
SELECT
    s.kota,
    CAST(COUNT(*) AS BIGINT) AS total_transaksi,
    CAST(COALESCE(SUM(s.qty), 0) AS BIGINT) AS total_unit,
    CAST(COALESCE(SUM(s.omzet), 0) AS DECIMAL(18, 2)) AS total_omzet,
    CAST(COALESCE(ROUND(AVG(CAST(s.omzet AS DOUBLE)), 2), 0) AS DECIMAL(18, 2)) AS avg_order_value,
    CAST(COALESCE(ROUND((CAST(SUM(s.omzet) AS DOUBLE) / t.grand_omzet) * 100.0, 2), 0) AS DECIMAL(18, 2)) AS kontribusi_persen,
    MAX(s.tanggal) AS last_transaction_date,
    rc.now_utc
FROM stg.sales_transactions s
CROSS JOIN total_all t
CROSS JOIN _run_ctx rc
GROUP BY s.kota, t.grand_omzet, rc.now_utc;

DELETE FROM mart.product_sales;

WITH total_all AS (
    SELECT NULLIF(CAST(SUM(omzet) AS DOUBLE), 0.0) AS grand_omzet
    FROM stg.sales_transactions
)
INSERT INTO mart.product_sales (
    produk,
    total_transaksi,
    total_unit,
    total_omzet,
    avg_harga_satuan,
    kontribusi_persen,
    updated_at
)
SELECT
    s.produk,
    CAST(COUNT(*) AS BIGINT) AS total_transaksi,
    CAST(COALESCE(SUM(s.qty), 0) AS BIGINT) AS total_unit,
    CAST(COALESCE(SUM(s.omzet), 0) AS DECIMAL(18, 2)) AS total_omzet,
    CAST(COALESCE(ROUND(AVG(CAST(s.harga_satuan AS DOUBLE)), 2), 0) AS DECIMAL(18, 2)) AS avg_harga_satuan,
    CAST(COALESCE(ROUND((CAST(SUM(s.omzet) AS DOUBLE) / t.grand_omzet) * 100.0, 2), 0) AS DECIMAL(18, 2)) AS kontribusi_persen,
    rc.now_utc
FROM stg.sales_transactions s
CROSS JOIN total_all t
CROSS JOIN _run_ctx rc
GROUP BY s.produk, t.grand_omzet, rc.now_utc;

DELETE FROM mart.channel_sales;

WITH total_all AS (
    SELECT NULLIF(CAST(SUM(omzet) AS DOUBLE), 0.0) AS grand_omzet
    FROM stg.sales_transactions
)
INSERT INTO mart.channel_sales (
    kanal,
    total_transaksi,
    total_unit,
    total_omzet,
    avg_order_value,
    kontribusi_persen,
    updated_at
)
SELECT
    COALESCE(NULLIF(LOWER(TRIM(s.kanal)), ''), 'unknown') AS kanal,
    CAST(COUNT(*) AS BIGINT) AS total_transaksi,
    CAST(COALESCE(SUM(s.qty), 0) AS BIGINT) AS total_unit,
    CAST(COALESCE(SUM(s.omzet), 0) AS DECIMAL(18, 2)) AS total_omzet,
    CAST(COALESCE(ROUND(AVG(CAST(s.omzet AS DOUBLE)), 2), 0) AS DECIMAL(18, 2)) AS avg_order_value,
    CAST(COALESCE(ROUND((CAST(SUM(s.omzet) AS DOUBLE) / t.grand_omzet) * 100.0, 2), 0) AS DECIMAL(18, 2)) AS kontribusi_persen,
    rc.now_utc
FROM stg.sales_transactions s
CROSS JOIN total_all t
CROSS JOIN _run_ctx rc
GROUP BY COALESCE(NULLIF(LOWER(TRIM(s.kanal)), ''), 'unknown'), t.grand_omzet, rc.now_utc;

COMMIT;

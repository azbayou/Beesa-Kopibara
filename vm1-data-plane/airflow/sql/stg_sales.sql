-- =============================================================================
-- stg_sales.sql (DuckDB Dialect)
-- Medallion ELT: raw.sales_transactions (APPROVED) -> stg.sales_transactions
-- Expects TEMP TABLE _run_ctx(dq_batch_id VARCHAR, jakarta_today DATE, now_utc TIMESTAMPTZ).
--
-- Handles 7 Data Quality rules:
--   1. trx_id_kosong       : trx_id must be non-empty
--   2. duplikat_trx_id     : duplicate trx_id (first row kept)
--   3. tanggal_tidak_valid : YYYY-MM-DD or DD/MM/YYYY valid date & <= jakarta_today
--   4. kota_tidak_dikenal  : city exists in raw.ref_kota
--   5. qty_tidak_valid     : integer qty > 0
--   6. qty_outlier         : qty <= 1000
--   7. harga_kosong        : harga_satuan numeric > 0
-- =============================================================================

BEGIN TRANSACTION;

DROP TABLE IF EXISTS tmp_stg_evaluated;

CREATE TEMP TABLE tmp_stg_evaluated AS
WITH raw_approved AS (
    SELECT
        rc.dq_batch_id,
        rc.jakarta_today,
        rc.now_utc,
        COALESCE(NULLIF(TRIM(r.batch_id), ''), 'unknown_batch') AS source_batch_id,
        COALESCE(r.baris, 0) AS baris_num,
        NULLIF(TRIM(r.trx_id), '') AS trx_id_clean,
        r.tanggal AS raw_tanggal,
        CASE
            WHEN r.tanggal IS NULL THEN NULL
            WHEN regexp_full_match(TRIM(r.tanggal), '\d{4}-\d{2}-\d{2}')
                THEN CAST(TRY_STRPTIME(TRIM(r.tanggal), '%Y-%m-%d') AS DATE)
            WHEN regexp_full_match(TRIM(r.tanggal), '\d{1,2}/\d{1,2}/\d{4}')
                THEN CAST(TRY_STRPTIME(TRIM(r.tanggal), '%d/%m/%Y') AS DATE)
            ELSE NULL
        END AS parsed_tanggal,
        r.kota AS raw_kota,
        rk.kota AS normalized_kota,
        COALESCE(NULLIF(TRIM(r.produk), ''), 'Unknown') AS produk_clean,
        r.qty AS raw_qty,
        CASE
            WHEN r.qty IS NOT NULL AND regexp_full_match(TRIM(r.qty), '-?\d+')
                THEN TRY_CAST(TRIM(r.qty) AS INTEGER)
            ELSE NULL
        END AS parsed_qty,
        r.harga_satuan AS raw_harga,
        CASE
            WHEN r.harga_satuan IS NOT NULL AND regexp_full_match(TRIM(r.harga_satuan), '-?\d+(\.\d+)?')
                THEN TRY_CAST(TRIM(r.harga_satuan) AS DECIMAL(18, 2))
            ELSE NULL
        END AS parsed_harga,
        COALESCE(NULLIF(LOWER(TRIM(r.kanal)), ''), 'unknown') AS kanal_clean,
        r.source_system,
        ROW_NUMBER() OVER (
            PARTITION BY NULLIF(TRIM(r.trx_id), '')
            ORDER BY COALESCE(r.baris, 0) ASC, r.source_submission_id ASC, r.ingested_at ASC
        ) AS rn_trx
    FROM raw.sales_transactions r
    CROSS JOIN _run_ctx rc
    LEFT JOIN raw.ref_kota rk
        ON LOWER(TRIM(r.kota)) = rk.alias
    WHERE UPPER(TRIM(COALESCE(r.approval_status, ''))) = 'APPROVED'
)
SELECT
    *,
    CASE
        WHEN trx_id_clean IS NULL THEN 'trx_id_kosong'
        WHEN rn_trx > 1 THEN 'duplikat_trx_id'
        WHEN parsed_tanggal IS NULL OR parsed_tanggal > jakarta_today THEN 'tanggal_tidak_valid'
        WHEN normalized_kota IS NULL THEN 'kota_tidak_dikenal'
        WHEN parsed_qty IS NULL OR parsed_qty <= 0 THEN 'qty_tidak_valid'
        WHEN parsed_qty > 1000 THEN 'qty_outlier'
        WHEN parsed_harga IS NULL OR parsed_harga <= 0 THEN 'harga_kosong'
        ELSE NULL
    END AS alasan_gagal
FROM raw_approved;

-- Idempotent per run_id + 30-day retention cleanup
DELETE FROM raw.karantina_penjualan
WHERE batch_id = (SELECT dq_batch_id FROM _run_ctx)
   OR created_at < ((SELECT now_utc FROM _run_ctx) - INTERVAL '30 days');

INSERT INTO raw.karantina_penjualan (batch_id, baris, trx_id, alasan, payload, created_at)
SELECT
    e.dq_batch_id,
    e.baris_num,
    e.trx_id_clean,
    e.alasan_gagal,
    to_json(struct_pack(
        source_batch_id := e.source_batch_id,
        tanggal := e.raw_tanggal,
        kota := e.raw_kota,
        produk := e.produk_clean,
        qty := e.raw_qty,
        harga_satuan := e.raw_harga,
        kanal := e.kanal_clean,
        source_system := e.source_system
    )),
    e.now_utc
FROM tmp_stg_evaluated e
WHERE e.alasan_gagal IS NOT NULL;

-- Sync stg.sales_transactions: remove rows no longer APPROVED/valid
DELETE FROM stg.sales_transactions s
WHERE NOT EXISTS (
    SELECT 1
    FROM tmp_stg_evaluated e
    WHERE e.alasan_gagal IS NULL
      AND e.trx_id_clean = s.trx_id
);

-- Upsert valid rows into stg.sales_transactions
INSERT INTO stg.sales_transactions (
    trx_id,
    tanggal,
    kota,
    produk,
    qty,
    harga_satuan,
    omzet,
    kanal,
    batch_id,
    updated_at
)
SELECT
    e.trx_id_clean,
    e.parsed_tanggal,
    e.normalized_kota,
    e.produk_clean,
    e.parsed_qty,
    e.parsed_harga,
    CAST(e.parsed_qty * e.parsed_harga AS DECIMAL(18, 2)) AS omzet,
    e.kanal_clean,
    e.source_batch_id,
    e.now_utc
FROM tmp_stg_evaluated e
WHERE e.alasan_gagal IS NULL
ON CONFLICT (trx_id) DO UPDATE SET
    tanggal      = EXCLUDED.tanggal,
    kota         = EXCLUDED.kota,
    produk       = EXCLUDED.produk,
    qty          = EXCLUDED.qty,
    harga_satuan = EXCLUDED.harga_satuan,
    omzet        = EXCLUDED.omzet,
    kanal        = EXCLUDED.kanal,
    batch_id     = EXCLUDED.batch_id,
    updated_at   = EXCLUDED.updated_at;

DROP TABLE IF EXISTS tmp_stg_evaluated;

COMMIT;

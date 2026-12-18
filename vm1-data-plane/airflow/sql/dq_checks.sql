-- =============================================================================
-- dq_checks.sql (DuckDB Dialect)
-- Evaluates 7 Data Quality rules for the current run_id into raw.dq_hasil.
-- Expects TEMP TABLE _run_ctx(dq_batch_id VARCHAR, jakarta_today DATE, now_utc TIMESTAMPTZ).
-- Thresholds:
--   - gagal = 0                                         -> 'lolos'
--   - CAST(gagal AS DOUBLE) / NULLIF(total, 0) > 0.02   -> 'gagal'
--   - otherwise (> 0 and <= 2%)                         -> 'peringatan'
-- =============================================================================

BEGIN TRANSACTION;

WITH tot AS (
    SELECT CAST(COUNT(*) AS INTEGER) AS t
    FROM raw.sales_transactions
    WHERE UPPER(TRIM(COALESCE(approval_status, ''))) = 'APPROVED'
),
k AS (
    SELECT
        kp.alasan,
        CAST(COUNT(*) AS INTEGER) AS n
    FROM raw.karantina_penjualan kp
    CROSS JOIN _run_ctx rc
    WHERE kp.batch_id = rc.dq_batch_id
    GROUP BY kp.alasan
),
aturan(kode, deskripsi) AS (
    VALUES
        ('trx_id_kosong',       'trx_id wajib ada'),
        ('duplikat_trx_id',     'trx_id tidak boleh ganda (baris pertama dipakai)'),
        ('tanggal_tidak_valid', 'tanggal terbaca (YYYY-MM-DD atau DD/MM/YYYY) dan tidak di masa depan'),
        ('kota_tidak_dikenal',  'kota ada di kamus ref_kota'),
        ('qty_tidak_valid',     'qty bilangan bulat lebih dari 0'),
        ('qty_outlier',         'qty maksimal 1000 per baris'),
        ('harga_kosong',        'harga_satuan terisi dan lebih dari 0')
)
INSERT INTO raw.dq_hasil (batch_id, aturan, deskripsi, total, gagal, status, dicek_at)
SELECT
    rc.dq_batch_id,
    a.kode,
    a.deskripsi,
    tot.t,
    COALESCE(k.n, 0) AS gagal,
    CASE
        WHEN COALESCE(k.n, 0) = 0 THEN 'lolos'
        WHEN CAST(COALESCE(k.n, 0) AS DOUBLE) / NULLIF(tot.t, 0) > 0.02 THEN 'gagal'
        ELSE 'peringatan'
    END AS status,
    rc.now_utc
FROM aturan a
CROSS JOIN _run_ctx rc
CROSS JOIN tot
LEFT JOIN k ON k.alasan = a.kode
ON CONFLICT (batch_id, aturan) DO UPDATE SET
    deskripsi = EXCLUDED.deskripsi,
    total     = EXCLUDED.total,
    gagal     = EXCLUDED.gagal,
    status    = EXCLUDED.status,
    dicek_at  = EXCLUDED.dicek_at;

COMMIT;

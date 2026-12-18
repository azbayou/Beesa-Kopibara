-- ==============================================================================
-- 2026-12-16_add_mart_channel_tables.sql
-- Adds channel-aware Gold serving tables in `mart.*`:
--   1. mart.channel_sales (summary metrics per sales channel)
--   2. mart.gold_omzet_kanal_harian (daily city x product x channel Gold table)
-- Idempotent migration for existing `produck` databases.
-- ==============================================================================

BEGIN;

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

REVOKE ALL ON TABLE mart.channel_sales, mart.gold_omzet_kanal_harian FROM PUBLIC;
GRANT SELECT, INSERT, UPDATE, DELETE ON TABLE mart.channel_sales, mart.gold_omzet_kanal_harian TO role_airflow;
GRANT SELECT ON TABLE mart.channel_sales, mart.gold_omzet_kanal_harian TO role_fastapi, role_readonly_mart;

COMMIT;

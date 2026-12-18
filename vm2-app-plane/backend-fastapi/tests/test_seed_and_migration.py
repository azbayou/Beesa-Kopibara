from pathlib import Path
import sys
import unittest

def _find_repo_root() -> Path | None:
    """Locate repository root on host; return None inside slim container without repo mount."""
    for parent in Path(__file__).resolve().parents:
        if (parent / "scripts" / "seed_penjualan_raw.py").is_file() and (
            parent / "vm2-app-plane" / "postgres" / "init" / "03_initial_tables.sql"
        ).is_file():
            return parent
    return None


REPO_ROOT = _find_repo_root()


class TestMigrationAndCsvSeeder(unittest.TestCase):
    def _require_repo_root(self) -> Path:
        if REPO_ROOT is None:
            self.skipTest("Repo root artifacts not present in container")
        return REPO_ROOT

    def _import_seed_module(self, repo_root: Path):
        scripts_dir = str(repo_root / "scripts")
        if scripts_dir not in sys.path:
            sys.path.insert(0, scripts_dir)
        import seed_penjualan_raw  # noqa: PLC0415

        return seed_penjualan_raw

    def test_migration_sql_defines_7_shop_tables_gin_grants_and_cleanup(self):
        repo_root = self._require_repo_root()
        sql = (
            repo_root / "vm2-app-plane/postgres/migrations/2026-12-13_add_shop_jsonb.sql"
        ).read_text(encoding="utf-8")
        self.assertIn("BEGIN;", sql)
        self.assertIn("COMMIT;", sql)
        for tbl in (
            "app.shop_sellers",
            "app.shop_products",
            "app.shop_orders",
            "app.shop_chat_threads",
            "app.shop_chat_messages",
            "app.shop_ai_chat_logs",
            "app.shop_events",
        ):
            self.assertIn(f"CREATE TABLE IF NOT EXISTS {tbl}", sql)
        self.assertIn("USING GIN (tags)", sql)
        self.assertIn("USING GIN (specs jsonb_path_ops)", sql)
        self.assertIn("USING GIN (items jsonb_path_ops)", sql)
        self.assertIn("REVOKE ALL ON TABLE", sql)
        self.assertIn("role_airflow, role_readonly_mart", sql)
        self.assertIn("GRANT SELECT, INSERT, UPDATE, DELETE ON TABLE", sql)
        self.assertIn("TO role_fastapi", sql)
        self.assertIn("DELETE FROM app.sales_submissions", sql)
        self.assertIn("tokohalu_web", sql)
        self.assertIn("DELETE FROM mart.executive_kpi", sql)
        self.assertIn("DELETE FROM mart.gold_omzet_harian", sql)
        self.assertIn("DELETE FROM mart.regional_sales", sql)
        self.assertIn("DELETE FROM mart.product_sales", sql)

    def test_initial_tables_sql_defines_7_shop_tables_and_grants(self):
        repo_root = self._require_repo_root()
        sql = (
            repo_root / "vm2-app-plane/postgres/init/03_initial_tables.sql"
        ).read_text(encoding="utf-8")
        for tbl in (
            "app.shop_sellers",
            "app.shop_products",
            "app.shop_orders",
            "app.shop_chat_threads",
            "app.shop_chat_messages",
            "app.shop_ai_chat_logs",
            "app.shop_events",
        ):
            self.assertIn(f"CREATE TABLE IF NOT EXISTS {tbl}", sql)
        self.assertIn("USING GIN (specs jsonb_path_ops)", sql)
        self.assertIn("role_airflow, role_readonly_mart", sql)
        self.assertIn("TO role_fastapi", sql)

    def test_seed_penjualan_raw_preserves_dirty_rows_and_computes_hash(self):
        repo_root = self._require_repo_root()
        seed_penjualan_raw = self._import_seed_module(repo_root)

        rows = seed_penjualan_raw.load_csv_submissions(
            repo_root / ".draft/contoh/penjualan_raw.csv"
        )
        self.assertEqual(len(rows), 2412)
        self.assertTrue(any(r["kota"] == "Kota Rahasia" for r in rows))
        self.assertTrue(any(r["qty"] == "-3" for r in rows))
        self.assertTrue(any(r["tanggal"] == "tanggal-rusak" for r in rows))
        self.assertTrue(all(len(r["content_hash"]) == 64 for r in rows))

    def test_seed_csv_to_postgres_skips_existing_and_rejected_duplicates(self):
        repo_root = self._require_repo_root()
        seed_penjualan_raw = self._import_seed_module(repo_root)

        rows = seed_penjualan_raw.load_csv_submissions(
            repo_root / ".draft/contoh/penjualan_raw.csv"
        )[:4]
        # Case 1: Exact REJECTED duplicate -> skipped
        # Case 3: Duplicate in another batch (APPROVED) -> skipped
        # Case 2: Modified payload with same trx_id as existing REJECTED row -> updated in-place
        # Case 4: Intra-batch duplicate -> inserted
        modified_row = dict(rows[2])
        modified_row["qty"] = "99"
        modified_row["content_hash"] = seed_penjualan_raw.compute_content_hash(
            trx_id=modified_row["trx_id"],
            tanggal=modified_row["tanggal"],
            kota=modified_row["kota"],
            produk=modified_row["produk"],
            qty=modified_row["qty"],
            harga_satuan=modified_row["harga_satuan"],
            kanal=modified_row["kanal"],
        )
        intra_dup_row = dict(rows[3])
        batch_rows = [rows[0], rows[1], modified_row, rows[3], intra_dup_row]

        existing = [
            {
                "id": 1,
                "trx_id": rows[0]["trx_id"],
                "content_hash": rows[0]["content_hash"],
                "approval_status": "REJECTED",
                "batch_id": "old",
            },
            {
                "id": 2,
                "trx_id": rows[1]["trx_id"],
                "content_hash": rows[1]["content_hash"],
                "approval_status": "APPROVED",
                "batch_id": "old",
            },
            {
                "id": 3,
                "trx_id": rows[2]["trx_id"],
                "content_hash": rows[2]["content_hash"],
                "approval_status": "REJECTED",
                "batch_id": "old",
            },
        ]
        plan = seed_penjualan_raw.plan_seed_operations(
            batch_rows,
            existing,
            batch_id="seed_test",
            approval_status="APPROVED",
            approved_by="seed",
        )
        self.assertEqual(plan["skipped"], 2)
        self.assertEqual(len(plan["to_update_rejected"]), 1)
        self.assertEqual(plan["to_update_rejected"][0]["record_id"], 3)
        self.assertEqual(len(plan["to_insert"]), 2)

    def test_mongodb_removed_and_n8n_base_url_configured(self):
        repo_root = self._require_repo_root()
        self.assertFalse(
            (repo_root / "vm2-app-plane/backend-fastapi/app/core/mongo.py").exists()
        )
        reqs = (repo_root / "vm2-app-plane/backend-fastapi/requirements.txt").read_text(
            encoding="utf-8"
        )
        self.assertNotIn("motor", reqs.lower())

        cfg = (repo_root / "vm2-app-plane/backend-fastapi/app/core/config.py").read_text(
            encoding="utf-8"
        )
        self.assertNotIn("MONGO_URI", cfg)
        self.assertNotIn("MONGO_DB", cfg)
        self.assertIn("N8N_BASE_URL", cfg)

        compose = (repo_root / "vm2-app-plane/docker-compose.yml").read_text(
            encoding="utf-8"
        )
        self.assertNotIn("mongodb:", compose)
        self.assertNotIn("mongo_data", compose)
        self.assertNotIn("MONGO_URI", compose)
        self.assertIn("N8N_BASE_URL", compose)

        env_ex = (repo_root / "vm2-app-plane/.env.example").read_text(encoding="utf-8")
        self.assertNotIn("MONGO_URI", env_ex)
        self.assertNotIn("MONGO_DB", env_ex)
        self.assertIn("N8N_BASE_URL", env_ex)

        gen_sec = (repo_root / "scripts/generate-secrets.sh").read_text(encoding="utf-8")
        self.assertNotIn("MONGO_URI", gen_sec)
        self.assertNotIn("MONGO_INITDB_ROOT_PASSWORD", gen_sec)

    def test_rebrand_kopi_bara_migration_covers_all_12_codes_and_is_nondestructive(self):
        repo_root = self._require_repo_root()
        sql = (
            repo_root / "vm2-app-plane/postgres/migrations/2026-12-13_rebrand_kopi_bara.sql"
        ).read_text(encoding="utf-8")
        self.assertIn("BEGIN;", sql)
        self.assertIn("COMMIT;", sql)
        self.assertNotIn("DELETE ", sql.upper())
        self.assertIn("/kopibara/logo.webp", sql)
        self.assertIn("Kopibara Jakarta", sql)
        self.assertIn("Alat Seduh", sql)
        self.assertIn("Tumbler Kopibara Insulated 500ml", sql)
        for suffix in ("ARB", "ROB", "TEH", "COK", "ARN", "OAT", "SRP", "CLD", "V60", "FRP", "FLT", "TMB"):
            self.assertIn(f"%-{suffix}", sql)

    def test_clean_kopibara_ids_migration_is_fk_safe_and_idempotent(self):
        repo_root = self._require_repo_root()
        sql = (
            repo_root / "vm2-app-plane/postgres/migrations/2026-12-13_clean_kopibara_ids.sql"
        ).read_text(encoding="utf-8")
        self.assertIn("BEGIN;", sql)
        self.assertIn("COMMIT;", sql)
        self.assertIn("ON CONFLICT (id) DO NOTHING", sql)
        self.assertIn("SALDO_KOPIBARA", sql)
        self.assertIn("app.shop_chat_messages", sql)
        self.assertLess(sql.index("INSERT INTO app.shop_sellers"), sql.index("UPDATE app.shop_products"))
        self.assertLess(sql.index("UPDATE app.shop_products"), sql.index("UPDATE app.shop_orders"))
        self.assertLess(sql.index("UPDATE app.shop_orders"), sql.index("UPDATE app.shop_chat_threads"))
        self.assertLess(sql.index("UPDATE app.shop_chat_threads"), sql.index("DELETE FROM app.shop_sellers"))

    def test_mart_channel_migration_and_initial_tables_define_grants_and_tables(self):
        repo_root = self._require_repo_root()
        mig_sql = (
            repo_root / "vm2-app-plane/postgres/migrations/2026-12-16_add_mart_channel_tables.sql"
        ).read_text(encoding="utf-8")
        init_sql = (
            repo_root / "vm2-app-plane/postgres/init/03_initial_tables.sql"
        ).read_text(encoding="utf-8")

        for sql in (mig_sql, init_sql):
            self.assertIn("CREATE TABLE IF NOT EXISTS mart.channel_sales", sql)
            self.assertIn("CREATE TABLE IF NOT EXISTS mart.gold_omzet_kanal_harian", sql)
            self.assertIn("PRIMARY KEY (tanggal, kota, produk, kanal)", sql)

        self.assertIn("BEGIN;", mig_sql)
        self.assertIn("COMMIT;", mig_sql)
        self.assertIn("TO role_airflow;", mig_sql)
        self.assertIn("TO role_fastapi, role_readonly_mart;", mig_sql)

    def test_nov_dec_gap_generator_covers_all_dates_branches_channels_and_skus(self):
        repo_root = self._require_repo_root()
        scripts_dir = str(repo_root / "scripts")
        if scripts_dir not in sys.path:
            sys.path.insert(0, scripts_dir)
        import seed_nov_dec_gap  # noqa: PLC0415
        import seed_penjualan_raw  # noqa: PLC0415

        rows = seed_nov_dec_gap.generate_gap_rows()
        self.assertGreater(len(rows), 1000)
        dates = {r["tanggal"] for r in rows}
        self.assertEqual(len(dates), 32)
        self.assertEqual(min(dates), "2026-11-15")
        self.assertEqual(max(dates), "2026-12-16")
        self.assertEqual(
            {r["kota"] for r in rows},
            {"Jakarta", "Bandung", "Surabaya", "Medan", "Makassar"},
        )
        self.assertEqual({r["kanal"] for r in rows}, {"toko", "marketplace", "web"})
        self.assertEqual(
            {r["produk"] for r in rows},
            {p[0] for p in seed_nov_dec_gap.PRODUCTS},
        )
        trx_ids = [r["trx_id"] for r in rows]
        self.assertEqual(len(trx_ids), len(set(trx_ids)))
        self.assertTrue(all(int(r["qty"]) > 0 and int(r["harga_satuan"]) > 0 for r in rows))

        # Ensure original dirty seed CSV stays untouched at 2412 rows
        orig_rows = seed_penjualan_raw.load_csv_submissions(
            repo_root / ".draft/contoh/penjualan_raw.csv"
        )
        self.assertEqual(len(orig_rows), 2412)

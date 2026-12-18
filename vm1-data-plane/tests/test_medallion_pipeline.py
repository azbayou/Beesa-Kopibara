from __future__ import annotations

import datetime as dt
import json
import os
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

TESTS_DIR = Path(__file__).resolve().parent
VM1_ROOT = TESTS_DIR.parent
DAGS_DIR = VM1_ROOT / "airflow" / "dags"
SQL_DIR = VM1_ROOT / "airflow" / "sql"

if not (DAGS_DIR.exists() and SQL_DIR.exists()):
    # Fallback when mounted inside container at /opt/airflow
    DAGS_DIR = Path("/opt/airflow/dags")
    SQL_DIR = Path("/opt/airflow/sql")

if str(DAGS_DIR) not in sys.path:
    sys.path.insert(0, str(DAGS_DIR))


class _RecordedCursor:
    def __init__(self, conn: "_FakePgConnection") -> None:
        self.conn = conn
        self.connection = conn
        self._rows: list[tuple] = []
        self._one: tuple | None = None

    def __enter__(self) -> "_RecordedCursor":
        return self

    def __exit__(self, exc_type, exc, tb) -> None:
        return None

    def execute(self, sql: str | bytes, params=None) -> None:
        if isinstance(sql, bytes):
            sql = sql.decode("utf-8")
        self.conn.executed.append((sql, params))
        if self.conn.raise_on_sql_substring and self.conn.raise_on_sql_substring in sql:
            raise RuntimeError("Simulated Postgres failure")
        upper = " ".join(sql.split()).upper()
        if "FROM APP.REF_KOTA" in upper:
            self._rows = list(self.conn.ref_kota_rows)
        elif "FROM APP.SALES_SUBMISSIONS" in upper:
            if (
                "WHERE CONTENT_HASH = ANY" in upper
                or "LOWER(TRIM(TRX_ID)) = ANY" in upper
                or "TRX_ID = ANY" in upper
            ):
                hashes = set(params[0]) if params and len(params) > 0 else set()
                trx_ids = set(params[1]) if params and len(params) > 1 else set()
                case_insensitive_trx = "LOWER(TRIM(TRX_ID)) = ANY" in upper
                self._rows = [
                    (
                        r["id"],
                        r["trx_id"],
                        r["content_hash"],
                        r["approval_status"],
                        r["batch_id"],
                    )
                    for r in self.conn.submissions
                    if r["content_hash"] in hashes
                    or (
                        r["trx_id"] is not None
                        and (
                            r["trx_id"].strip().lower() in trx_ids
                            if case_insensitive_trx
                            else r["trx_id"] in trx_ids
                        )
                    )
                ]
            else:
                self._rows = list(self.conn.approved_submission_rows)
        elif upper.startswith("DELETE FROM APP.SALES_SUBMISSIONS"):
            target_batch = params[0]
            self.conn.submissions = [
                r
                for r in self.conn.submissions
                if not (r["batch_id"] == target_batch and r["approval_status"] == "PENDING")
            ]
        elif upper.startswith("UPDATE APP.SALES_SUBMISSIONS") and "SET BATCH_ID" in upper:
            # In-place update of existing REJECTED trx_id
            (
                batch_id,
                baris,
                trx_id,
                tanggal,
                kota,
                produk,
                qty,
                harga_satuan,
                kanal,
                source_system,
                approval_status,
                approved_by,
                content_hash,
                row_id,
            ) = params
            for r in self.conn.submissions:
                if r["id"] == row_id:
                    r.update(
                        {
                            "batch_id": batch_id,
                            "baris": baris,
                            "trx_id": trx_id,
                            "tanggal": tanggal,
                            "kota": kota,
                            "produk": produk,
                            "qty": qty,
                            "harga_satuan": harga_satuan,
                            "kanal": kanal,
                            "source_system": source_system,
                            "approval_status": approval_status,
                            "approved_by": approved_by,
                            "synced_to_dwh_at": None,
                            "content_hash": content_hash,
                        }
                    )
        elif upper.startswith("INSERT INTO APP.SALES_SUBMISSIONS"):
            self._insert_submission_tuple(params)

    def executemany(self, sql: str, seq_of_params) -> None:
        self.conn.executed.append((sql, list(seq_of_params)))
        upper = " ".join(sql.split()).upper()
        if upper.startswith("INSERT INTO APP.SALES_SUBMISSIONS"):
            for row_params in seq_of_params:
                self._insert_submission_tuple(row_params)
        elif upper.startswith("UPDATE APP.SALES_SUBMISSIONS"):
            for row_params in seq_of_params:
                self.execute(sql, row_params)

    def _insert_submission_tuple(self, p) -> None:
        (
            batch_id,
            baris,
            trx_id,
            tanggal,
            kota,
            produk,
            qty,
            harga_satuan,
            kanal,
            source_system,
            approval_status,
            approved_by,
            content_hash,
        ) = p
        new_id = max((r["id"] for r in self.conn.submissions), default=0) + 1
        self.conn.submissions.append(
            {
                "id": new_id,
                "batch_id": batch_id,
                "baris": baris,
                "trx_id": trx_id,
                "tanggal": tanggal,
                "kota": kota,
                "produk": produk,
                "qty": qty,
                "harga_satuan": harga_satuan,
                "kanal": kanal,
                "source_system": source_system,
                "approval_status": approval_status,
                "approved_by": approved_by,
                "synced_to_dwh_at": None,
                "content_hash": content_hash,
            }
        )

    def mogrify(self, query: str, vars=None) -> bytes:
        if vars is None:
            return query.encode("utf-8")
        rendered = ", ".join(repr(v) for v in vars)
        return f"({rendered})".encode("utf-8")

    def fetchall(self) -> list[tuple]:
        return list(self._rows)

    def fetchone(self) -> tuple | None:
        return self._rows[0] if self._rows else self._one


class _FakePgConnection:
    def __init__(self) -> None:
        self.encoding = "UTF8"
        self.executed: list[tuple[str, object]] = []
        self.commit_count = 0
        self.rollback_count = 0
        self.raise_on_sql_substring: str | None = None
        self.ref_kota_rows: list[tuple[str, str]] = [
            ("jakarta", "Jakarta"),
            ("jkt", "Jakarta"),
            ("bandung", "Bandung"),
            ("bdg", "Bandung"),
            ("surabaya", "Surabaya"),
            ("sby", "Surabaya"),
            ("medan", "Medan"),
            ("makassar", "Makassar"),
            ("mks", "Makassar"),
        ]
        self.approved_submission_rows: list[tuple] = []
        self.submissions: list[dict] = []

    def cursor(self) -> _RecordedCursor:
        return _RecordedCursor(self)

    def commit(self) -> None:
        self.commit_count += 1

    def rollback(self) -> None:
        self.rollback_count += 1


class MedallionPipelineTests(unittest.TestCase):
    def setUp(self) -> None:
        self.tmpdir = tempfile.TemporaryDirectory()
        self.duckdb_path = os.path.join(self.tmpdir.name, "medallion.duckdb")

    def tearDown(self) -> None:
        self.tmpdir.cleanup()

    def _seed_ref_kota(self, duck_conn) -> None:
        duck_conn.executemany(
            "INSERT OR REPLACE INTO raw.ref_kota (alias, kota) VALUES (?, ?)",
            [
                ("jakarta", "Jakarta"),
                ("jkt", "Jakarta"),
                ("bandung", "Bandung"),
                ("bdg", "Bandung"),
                ("surabaya", "Surabaya"),
                ("sby", "Surabaya"),
                ("medan", "Medan"),
                ("makassar", "Makassar"),
                ("mks", "Makassar"),
            ],
        )

    def test_stg_transform_offline_wib_date_and_7_dq_rules(self) -> None:
        import medallion_utils as mu

        con = mu.open_medallion_duckdb(self.duckdb_path, str(SQL_DIR / "init_medallion.sql"))
        try:
            self._seed_ref_kota(con)
            now_utc = dt.datetime(2026, 12, 12, 1, 0, tzinfo=dt.timezone.utc)
            old_ts = now_utc - dt.timedelta(days=40)

            con.execute(
                "INSERT INTO stg.sales_transactions VALUES "
                "('T_STALE', DATE '2026-12-01', 'Jakarta', 'Kopi', 1, 10000, 10000, 'web', 'OLD', ?)",
                [now_utc],
            )
            con.execute(
                "INSERT INTO raw.karantina_penjualan VALUES "
                "('OLD_RUN', 1, 'T_OLD', 'harga_kosong', '{\"x\":1}', ?), "
                "('test_run_1', 1, 'T_RETRY', 'harga_kosong', '{\"x\":1}', ?)",
                [old_ts, now_utc],
            )

            rows = [
                (1, "B1", 1, "T001", "2026-12-11", "jkt", "Kopi", "2", "50000", "Web", "manual", "APPROVED", "sup", now_utc),
                (2, "B1", 2, "T002", "10/12/2026", "mks", "Teh", "3", "20000", "toko", "manual", "APPROVED", "sup", now_utc),
                (3, "B1", 3, "", "2026-12-11", "Jakarta", "Kopi", "1", "10000", "web", "manual", "APPROVED", "sup", now_utc),
                (4, "B1", 4, "T001", "2026-12-11", "Jakarta", "Kopi", "1", "10000", "web", "manual", "APPROVED", "sup", now_utc),
                (5, "B1", 5, "T003", "2026-12-13", "Jakarta", "Kopi", "1", "10000", "web", "manual", "APPROVED", "sup", now_utc),
                (6, "B1", 6, "T004", "2026-02-31", "Jakarta", "Kopi", "1", "10000", "web", "manual", "APPROVED", "sup", now_utc),
                (7, "B1", 7, "T005", "2026-12-10", "Papua", "Kopi", "1", "10000", "web", "manual", "APPROVED", "sup", now_utc),
                (8, "B1", 8, "T006", "2026-12-10", "Jakarta", "Kopi", "0", "10000", "web", "manual", "APPROVED", "sup", now_utc),
                (9, "B1", 9, "T007", "2026-12-10", "Jakarta", "Kopi", "1001", "10000", "web", "manual", "APPROVED", "sup", now_utc),
                (10, "B1", 10, "T008", "2026-12-10", "Jakarta", "Kopi", "1", "", "web", "manual", "APPROVED", "sup", now_utc),
                (11, "B1", 11, "T009", "2026-12-10", "Jakarta", "Kopi", "1", "10000", "web", "manual", "PENDING", None, now_utc),
            ]
            con.executemany(
                "INSERT INTO raw.sales_transactions VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
                rows,
            )

            mu.run_duckdb_stg_transform(con, str(SQL_DIR / "stg_sales.sql"), "test_run_1", dt.date(2026, 12, 12))

            stg_rows = con.execute(
                "SELECT trx_id, kota, omzet FROM stg.sales_transactions ORDER BY trx_id"
            ).fetchall()
            self.assertEqual(len(stg_rows), 2)
            self.assertEqual(stg_rows[0][0], "T001")
            self.assertEqual(stg_rows[0][1], "Jakarta")
            self.assertEqual(float(stg_rows[0][2]), 100000.0)
            self.assertEqual(stg_rows[1][0], "T002")
            self.assertEqual(stg_rows[1][1], "Makassar")
            self.assertEqual(float(stg_rows[1][2]), 60000.0)

            q_rows = con.execute(
                "SELECT batch_id, trx_id, alasan, payload FROM raw.karantina_penjualan ORDER BY alasan, trx_id"
            ).fetchall()
            reasons = sorted(r[2] for r in q_rows)
            self.assertEqual(
                reasons,
                [
                    "duplikat_trx_id",
                    "harga_kosong",
                    "kota_tidak_dikenal",
                    "qty_outlier",
                    "qty_tidak_valid",
                    "tanggal_tidak_valid",
                    "tanggal_tidak_valid",
                    "trx_id_kosong",
                ],
            )
            self.assertTrue(all(r[0] == "test_run_1" for r in q_rows))
            sample_payload = json.loads(q_rows[0][3])
            self.assertEqual(sample_payload["source_batch_id"], "B1")
        finally:
            con.close()

    def test_dq_gate_fail_marks_vm2_freshness_without_touching_mart(self) -> None:
        import medallion_utils as mu

        con = mu.open_medallion_duckdb(self.duckdb_path, str(SQL_DIR / "init_medallion.sql"))
        pg = _FakePgConnection()
        try:
            self._seed_ref_kota(con)
            now_utc = dt.datetime(2026, 12, 12, 1, 0, tzinfo=dt.timezone.utc)
            rows = [
                (i, "B_FAIL", i, f"TF{i:03d}", "2026-12-10", "Jakarta", "Kopi", "2", "50000" if i < 10 else "", "web", "manual", "APPROVED", "sup", now_utc)
                for i in range(1, 11)
            ]
            con.executemany(
                "INSERT INTO raw.sales_transactions VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
                rows,
            )
            mu.run_duckdb_stg_transform(con, str(SQL_DIR / "stg_sales.sql"), "run_fail", dt.date(2026, 12, 12))
            mu.run_duckdb_dq_checks(con, str(SQL_DIR / "dq_checks.sql"), "run_fail")

            fake_resp = mock.MagicMock()
            fake_resp.status = 200
            fake_resp.__enter__.return_value = fake_resp
            fake_resp.__exit__.return_value = False

            with mock.patch("urllib.request.urlopen", return_value=fake_resp) as m_urlopen:
                with self.assertRaises(mu.DQGateFailedError):
                    mu.evaluate_duckdb_dq_gate(
                        con,
                        pg,
                        "run_fail",
                        "https://n8n.example.com/webhook/pipeline-alert",
                        "supersecret",
                    )

            self.assertEqual(m_urlopen.call_count, 1)
            req = m_urlopen.call_args[0][0]
            self.assertEqual(req.get_header("X-webhook-secret"), "supersecret")
            sql_texts = [s for s, _ in pg.executed]
            self.assertTrue(any("UPDATE app.freshness" in s and "gagal" in s for s in sql_texts))
            self.assertFalse(any("mart." in s for s in sql_texts))
            self.assertEqual(pg.commit_count, 1)
        finally:
            con.close()

    def test_dq_gate_warning_and_atomic_publish_to_vm2(self) -> None:
        import medallion_utils as mu

        con = mu.open_medallion_duckdb(self.duckdb_path, str(SQL_DIR / "init_medallion.sql"))
        pg = _FakePgConnection()
        try:
            self._seed_ref_kota(con)
            now_utc = dt.datetime(2026, 12, 12, 1, 0, tzinfo=dt.timezone.utc)
            rows = [
                (
                    i,
                    "B_WARN",
                    i,
                    f"TW{i:03d}",
                    "2026-12-10",
                    "Jakarta" if i % 2 == 0 else "Bandung",
                    "Kopi" if i % 2 == 0 else "Teh",
                    "2",
                    "50000" if i < 60 else "0",
                    "web",
                    "manual",
                    "APPROVED",
                    "sup",
                    now_utc,
                )
                for i in range(1, 61)
            ]
            con.executemany(
                "INSERT INTO raw.sales_transactions VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
                rows,
            )
            mu.run_duckdb_stg_transform(con, str(SQL_DIR / "stg_sales.sql"), "run_warn", dt.date(2026, 12, 12))
            mu.run_duckdb_dq_checks(con, str(SQL_DIR / "dq_checks.sql"), "run_warn")
            gate = mu.evaluate_duckdb_dq_gate(con, pg, "run_warn", "", "")
            self.assertEqual(gate["dq_status"], "peringatan")

            mu.run_duckdb_mart_transforms(
                con,
                str(SQL_DIR / "mart_executive_kpi.sql"),
                str(SQL_DIR / "mart_regional_sales.sql"),
            )
            ch_rows = con.execute(
                "SELECT kanal, total_transaksi, total_unit, total_omzet FROM mart.channel_sales ORDER BY kanal"
            ).fetchall()
            self.assertEqual(len(ch_rows), 1)
            self.assertEqual(ch_rows[0][0], "web")
            self.assertEqual(int(ch_rows[0][1]), 59)
            self.assertEqual(int(ch_rows[0][2]), 118)
            self.assertEqual(float(ch_rows[0][3]), 5900000.0)

            daily_ch_rows = con.execute(
                "SELECT kota, kanal, total_transaksi, unit, omzet FROM mart.gold_omzet_kanal_harian ORDER BY kota"
            ).fetchall()
            self.assertEqual(len(daily_ch_rows), 2)
            self.assertTrue(all(r[1] == "web" for r in daily_ch_rows))
            self.assertEqual(sum(int(r[2]) for r in daily_ch_rows), 59)

            counts = mu.publish_gold_and_freshness_to_vm2(con, pg, gate["dq_status"])
            self.assertEqual(counts["executive_kpi"], 1)
            self.assertEqual(counts["regional_sales"], 2)
            self.assertEqual(counts["product_sales"], 2)
            self.assertEqual(counts["channel_sales"], 1)
            self.assertEqual(counts["gold_omzet_kanal_harian"], 2)
            self.assertEqual(counts["freshness"], 8)
            self.assertEqual(pg.commit_count, 1)
            self.assertEqual(pg.rollback_count, 0)

            bad_pg = _FakePgConnection()
            bad_pg.raise_on_sql_substring = "DELETE FROM mart.product_sales"
            with self.assertRaises(RuntimeError):
                mu.publish_gold_and_freshness_to_vm2(con, bad_pg, gate["dq_status"])
            self.assertEqual(bad_pg.commit_count, 0)
            self.assertEqual(bad_pg.rollback_count, 1)
        finally:
            con.close()

    def test_sync_bronze_full_snapshot_removes_newly_rejected(self) -> None:
        import medallion_utils as mu

        con = mu.open_medallion_duckdb(self.duckdb_path, str(SQL_DIR / "init_medallion.sql"))
        pg = _FakePgConnection()
        now_utc = dt.datetime(2026, 12, 12, 1, 0, tzinfo=dt.timezone.utc)
        try:
            pg.approved_submission_rows = [
                (101, "B1", 1, "TS1", "2026-12-10", "Jakarta", "Kopi", "2", "10000", "web", "manual", "APPROVED", "sup", now_utc),
                (102, "B1", 2, "TS2", "2026-12-10", "Bandung", "Teh", "2", "10000", "web", "manual", "APPROVED", "sup", now_utc),
            ]
            res1 = mu.sync_bronze_from_vm2(con, pg)
            self.assertEqual(res1["approved_count"], 2)
            mu.run_duckdb_stg_transform(con, str(SQL_DIR / "stg_sales.sql"), "run_s1", dt.date(2026, 12, 12))
            self.assertEqual(con.execute("SELECT COUNT(*) FROM stg.sales_transactions").fetchone()[0], 2)

            # Supervisor changes TS2 to REJECTED on VM2 -> snapshot now returns only TS1
            pg.approved_submission_rows = [pg.approved_submission_rows[0]]
            res2 = mu.sync_bronze_from_vm2(con, pg)
            self.assertEqual(res2["approved_count"], 1)
            mu.run_duckdb_stg_transform(con, str(SQL_DIR / "stg_sales.sql"), "run_s2", dt.date(2026, 12, 12))
            stg_ids = [r[0] for r in con.execute("SELECT trx_id FROM stg.sales_transactions").fetchall()]
            self.assertEqual(stg_ids, ["TS1"])
        finally:
            con.close()

    def test_upsert_submissions_rejected_retention_and_inplace_fix(self) -> None:
        import medallion_utils as mu

        pg = _FakePgConnection()
        h1 = mu.compute_content_hash(" T010 ", "2026-12-10", " Jakarta ", "Kopi", 2, 50000, "WEB")
        h2 = mu.compute_content_hash("t010", "2026-12-10", "jakarta", "kopi", "2", "50000", "web")
        self.assertEqual(h1, h2)

        pg.submissions = [
            {
                "id": 1,
                "batch_id": "OLD_B",
                "baris": 1,
                "trx_id": "T010",
                "tanggal": "2026-12-10",
                "kota": "Jakarta",
                "produk": "Kopi",
                "qty": "2",
                "harga_satuan": "50000",
                "kanal": "web",
                "source_system": "csv_upload",
                "approval_status": "REJECTED",
                "approved_by": "sup_a",
                "synced_to_dwh_at": None,
                "content_hash": h1,
            },
            {
                "id": 2,
                "batch_id": "OLD_B",
                "baris": 2,
                "trx_id": "T011",
                "tanggal": "2026-12-10",
                "kota": "Bandung",
                "produk": "Teh",
                "qty": "1",
                "harga_satuan": "10000",
                "kanal": "toko",
                "source_system": "csv_upload",
                "approval_status": "APPROVED",
                "approved_by": "sup_a",
                "synced_to_dwh_at": None,
                "content_hash": mu.compute_content_hash("T011", "2026-12-10", "Bandung", "Teh", 1, 10000, "toko"),
            },
        ]

        # Re-ingest: exact dup of REJECTED (T010) -> skip; exact dup of APPROVED (T011) -> skip;
        # intra-batch duplicate T012 twice -> both inserted for DQ Rule #2 check.
        res1 = mu.upsert_submissions_to_vm2(
            pg,
            rows=[
                {"baris": 1, "trx_id": "T010", "tanggal": "2026-12-10", "kota": "Jakarta", "produk": "Kopi", "qty": "2", "harga_satuan": "50000", "kanal": "web", "source_system": "ad_hoc_csv"},
                {"baris": 2, "trx_id": "T011", "tanggal": "2026-12-10", "kota": "Bandung", "produk": "Teh", "qty": "1", "harga_satuan": "10000", "kanal": "toko", "source_system": "ad_hoc_csv"},
                {"baris": 3, "trx_id": "T012", "tanggal": "2026-12-10", "kota": "Medan", "produk": "Susu", "qty": "3", "harga_satuan": "20000", "kanal": "web", "source_system": "ad_hoc_csv"},
                {"baris": 4, "trx_id": "T012", "tanggal": "2026-12-10", "kota": "Medan", "produk": "Susu", "qty": "3", "harga_satuan": "20000", "kanal": "web", "source_system": "ad_hoc_csv"},
            ],
            batch_id="NEW_B1",
            approval_status="PENDING",
            approved_by=None,
        )
        self.assertEqual(res1["skipped"], 2)
        self.assertEqual(res1["inserted"], 2)
        self.assertEqual(pg.submissions[0]["approval_status"], "REJECTED")

        # Fix payload on REJECTED T010 -> updated in-place back to PENDING without inserting a duplicate row
        count_before = len(pg.submissions)
        res2 = mu.upsert_submissions_to_vm2(
            pg,
            rows=[
                {"baris": 1, "trx_id": "T010", "tanggal": "2026-12-10", "kota": "Jakarta", "produk": "Kopi", "qty": "2", "harga_satuan": "55000", "kanal": "web", "source_system": "ad_hoc_csv"},
            ],
            batch_id="NEW_B2",
            approval_status="PENDING",
            approved_by=None,
        )
        self.assertEqual(res2["updated_rejected"], 1)
        self.assertEqual(len(pg.submissions), count_before)
        self.assertEqual(pg.submissions[0]["approval_status"], "PENDING")
        self.assertEqual(pg.submissions[0]["harga_satuan"], "55000")
        self.assertIsNone(pg.submissions[0]["approved_by"])

    def test_upsert_submissions_mixed_case_rejected_trx_id_updates_inplace(self) -> None:
        import medallion_utils as mu

        pg = _FakePgConnection()
        pg.submissions = [
            {
                "id": 10,
                "batch_id": "OLD_CASE",
                "baris": 1,
                "trx_id": "T010",
                "tanggal": "2026-12-10",
                "kota": "Jakarta",
                "produk": "Kopi",
                "qty": "2",
                "harga_satuan": "10000",
                "kanal": "web",
                "source_system": "csv_upload",
                "approval_status": "REJECTED",
                "approved_by": "sup_a",
                "synced_to_dwh_at": None,
                "content_hash": mu.compute_content_hash("T010", "2026-12-10", "Jakarta", "Kopi", 2, 10000, "web"),
            }
        ]
        res = mu.upsert_submissions_to_vm2(
            pg,
            rows=[
                {
                    "baris": 1,
                    "trx_id": " t010 ",
                    "tanggal": "2026-12-10",
                    "kota": "Jakarta",
                    "produk": "Kopi",
                    "qty": "2",
                    "harga_satuan": "60000",
                    "kanal": "web",
                    "source_system": "ad_hoc_csv",
                }
            ],
            batch_id="NEW_CASE",
            approval_status="PENDING",
            approved_by=None,
        )
        self.assertEqual(res["updated_rejected"], 1)
        self.assertEqual(res["inserted"], 0)
        self.assertEqual(len(pg.submissions), 1)
        self.assertEqual(pg.submissions[0]["approval_status"], "PENDING")
        self.assertEqual(pg.submissions[0]["harga_satuan"], "60000")

    def test_dag_files_importable_and_single_writer_pool_configured(self) -> None:
        import dag_ad_hoc_csv_ingest
        import dag_elt_sales_pipeline

        elt_dag = dag_elt_sales_pipeline.dag
        adhoc_dag = dag_ad_hoc_csv_ingest.dag
        self.assertEqual(elt_dag.max_active_runs, 1)
        self.assertEqual(adhoc_dag.max_active_runs, 1)

        duck_task_ids = {
            "extract_load_bronze",
            "transform_stg",
            "run_dq_checks",
            "data_quality_gate",
            "transform_mart",
            "publish_gold_and_freshness",
        }
        for tid in duck_task_ids:
            self.assertEqual(elt_dag.get_task(tid).pool, "duckdb_write_pool")
        self.assertEqual(set(elt_dag.task_ids), duck_task_ids)
        self.assertNotIn("trigger_reverse_etl", elt_dag.task_ids)

        adhoc_src = (DAGS_DIR / "dag_ad_hoc_csv_ingest.py").read_text(encoding="utf-8")
        self.assertNotIn("open_medallion_duckdb", adhoc_src)
        self.assertNotIn("duckdb", adhoc_src.lower())

    def test_consecutive_elt_runs_no_duckdb_pk_conflict(self) -> None:
        import medallion_utils as mu

        con = mu.open_medallion_duckdb(self.duckdb_path, str(SQL_DIR / "init_medallion.sql"))
        pg = _FakePgConnection()
        now_utc = dt.datetime(2026, 12, 12, 1, 0, tzinfo=dt.timezone.utc)
        try:
            pg.approved_submission_rows = [
                (1, "B1", 1, "TR1", "2026-12-10", "Jakarta", "Kopi", "2", "50000", "web", "manual", "APPROVED", "sup", now_utc),
                (2, "B1", 2, "TR2", "2026-12-10", "Bandung", "Teh", "1", "20000", "toko", "manual", "APPROVED", "sup", now_utc),
            ]
            for run_id in ("run_1", "run_2"):
                mu.sync_bronze_from_vm2(con, pg)
                mu.run_duckdb_stg_transform(con, str(SQL_DIR / "stg_sales.sql"), run_id, dt.date(2026, 12, 12))
                mu.run_duckdb_dq_checks(con, str(SQL_DIR / "dq_checks.sql"), run_id)
                gate = mu.evaluate_duckdb_dq_gate(con, pg, run_id, "", "")
                mu.run_duckdb_mart_transforms(
                    con,
                    str(SQL_DIR / "mart_executive_kpi.sql"),
                    str(SQL_DIR / "mart_regional_sales.sql"),
                )
                counts = mu.publish_gold_and_freshness_to_vm2(con, pg, gate["dq_status"])
                self.assertEqual(counts["executive_kpi"], 1)
                self.assertEqual(counts["regional_sales"], 2)
                self.assertEqual(counts["channel_sales"], 2)
                self.assertEqual(counts["gold_omzet_kanal_harian"], 2)
                self.assertEqual(counts["freshness"], 8)
        finally:
            con.close()


if __name__ == "__main__":
    unittest.main()

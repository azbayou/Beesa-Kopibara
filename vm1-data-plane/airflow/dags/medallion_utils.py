"""Shared DuckDB Medallion and VM 2 Postgres (`produck`) helper utilities.

Kept free of top-level `airflow` imports so unit tests can run without Airflow metadata DB.
"""

from __future__ import annotations

import datetime as dt
import hashlib
import json
import logging
import os
from pathlib import Path
from typing import Any
from urllib import error as urllib_error
from urllib import request as urllib_request
from zoneinfo import ZoneInfo

import duckdb
from psycopg2.extras import execute_values

logger = logging.getLogger(__name__)

JAKARTA_TZ = ZoneInfo("Asia/Jakarta")
DEFAULT_DUCKDB_PATH = "/opt/airflow/data/medallion.duckdb"
CHUNK_SIZE = 500


class DQGateFailedError(RuntimeError):
    """Raised when one or more Data Quality rules exceed the >2% failure threshold."""


def normalize_submission_fields(
    trx_id: str | None,
    tanggal: Any,
    kota: Any,
    produk: Any,
    qty: Any,
    harga_satuan: Any,
    kanal: str | None,
) -> tuple[str, str, str, str, str, str, str]:
    """Normalize submission payload fields into canonical strings for content hashing."""
    if isinstance(tanggal, dt.datetime):
        tanggal_str = tanggal.date().isoformat()
    elif isinstance(tanggal, dt.date):
        tanggal_str = tanggal.isoformat()
    else:
        tanggal_str = str(tanggal or "").strip()

    return (
        str(trx_id or "").strip().lower(),
        tanggal_str,
        str(kota or "").strip().lower(),
        str(produk or "").strip().lower(),
        str(qty if qty is not None else "").strip(),
        str(harga_satuan if harga_satuan is not None else "").strip(),
        str(kanal or "").strip().lower(),
    )


def compute_content_hash(
    trx_id: str | None,
    tanggal: Any,
    kota: Any,
    produk: Any,
    qty: Any,
    harga_satuan: Any,
    kanal: str | None,
) -> str:
    """Return SHA-256 hex digest of normalized sales submission fields."""
    joined = "|".join(
        normalize_submission_fields(
            trx_id=trx_id,
            tanggal=tanggal,
            kota=kota,
            produk=produk,
            qty=qty,
            harga_satuan=harga_satuan,
            kanal=kanal,
        )
    )
    return hashlib.sha256(joined.encode("utf-8")).hexdigest()


def jakarta_today_date() -> dt.date:
    """Return current calendar date in Asia/Jakarta (WIB)."""
    return dt.datetime.now(JAKARTA_TZ).date()


def open_medallion_duckdb(db_path: str, init_sql_path: str) -> duckdb.DuckDBPyConnection:
    """Open local DuckDB file with 256MB memory cap and idempotently initialize schemas."""
    Path(db_path).parent.mkdir(parents=True, exist_ok=True)
    con = duckdb.connect(db_path)
    con.execute("SET memory_limit='256MB'; SET threads=2;")
    init_sql = Path(init_sql_path).read_text(encoding="utf-8")
    con.execute(init_sql)
    return con


def _set_run_context(
    duck_conn: duckdb.DuckDBPyConnection,
    run_id: str,
    jakarta_today: dt.date | None = None,
    now_utc: dt.datetime | None = None,
) -> None:
    """Bind run context into temp table _run_ctx to avoid multi-statement params or ICU deps."""
    today = jakarta_today or jakarta_today_date()
    ts = now_utc or dt.datetime.now(dt.timezone.utc)
    duck_conn.execute(
        "CREATE OR REPLACE TEMP TABLE _run_ctx AS "
        "SELECT ?::VARCHAR AS dq_batch_id, ?::DATE AS jakarta_today, ?::TIMESTAMPTZ AS now_utc",
        [run_id, today, ts],
    )


def sync_bronze_from_vm2(
    duck_conn: duckdb.DuckDBPyConnection,
    pg_conn: Any,
) -> dict[str, Any]:
    """Replace DuckDB raw.ref_kota and raw.sales_transactions with VM 2 APPROVED snapshot."""
    with pg_conn.cursor() as cur:
        cur.execute("SELECT alias, kota FROM app.ref_kota ORDER BY alias")
        ref_kota_rows = cur.fetchall()

        cur.execute(
            """
            SELECT
                id,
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
                ingested_at
            FROM app.sales_submissions
            WHERE UPPER(TRIM(COALESCE(approval_status, ''))) = 'APPROVED'
            ORDER BY id ASC
            """
        )
        submission_rows = cur.fetchall()

    duck_conn.execute("BEGIN TRANSACTION;")
    try:
        if ref_kota_rows:
            aliases = [str(r[0]) for r in ref_kota_rows]
            placeholders = ", ".join(["?"] * len(aliases))
            duck_conn.execute(
                f"DELETE FROM raw.ref_kota WHERE alias NOT IN ({placeholders});",
                aliases,
            )
            duck_conn.executemany(
                "INSERT OR REPLACE INTO raw.ref_kota (alias, kota) VALUES (?, ?)",
                [(str(r[0]), str(r[1])) for r in ref_kota_rows],
            )
        else:
            duck_conn.execute("DELETE FROM raw.ref_kota;")

        duck_conn.execute("DELETE FROM raw.sales_transactions;")
        if submission_rows:
            duck_conn.executemany(
                """
                INSERT INTO raw.sales_transactions (
                    source_submission_id,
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
                    ingested_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                submission_rows,
            )
        duck_conn.execute("COMMIT;")
    except Exception:
        duck_conn.execute("ROLLBACK;")
        raise

    synced_ids = [int(r[0]) for r in submission_rows]
    if synced_ids:
        with pg_conn.cursor() as cur:
            cur.execute(
                """
                UPDATE app.sales_submissions
                SET synced_to_dwh_at = now()
                WHERE id = ANY(%s) AND synced_to_dwh_at IS NULL
                """,
                (synced_ids,),
            )
        pg_conn.commit()

    return {"approved_count": len(submission_rows), "synced_ids": synced_ids}


def run_duckdb_stg_transform(
    duck_conn: duckdb.DuckDBPyConnection,
    sql_path: str,
    run_id: str,
    jakarta_today: dt.date | None = None,
    now_utc: dt.datetime | None = None,
) -> None:
    """Execute stg_sales.sql in DuckDB with deterministic WIB date & run context."""
    _set_run_context(duck_conn, run_id, jakarta_today=jakarta_today, now_utc=now_utc)
    sql_text = Path(sql_path).read_text(encoding="utf-8")
    duck_conn.execute(sql_text)


def run_duckdb_dq_checks(
    duck_conn: duckdb.DuckDBPyConnection,
    sql_path: str,
    run_id: str,
    now_utc: dt.datetime | None = None,
) -> None:
    """Execute dq_checks.sql in DuckDB to populate raw.dq_hasil."""
    _set_run_context(duck_conn, run_id, now_utc=now_utc)
    sql_text = Path(sql_path).read_text(encoding="utf-8")
    duck_conn.execute(sql_text)


def _send_dq_alert(
    alert_url: str,
    webhook_secret: str,
    failed_rules: list[dict[str, Any]],
    summary_rules: list[dict[str, Any]],
    run_id: str,
) -> None:
    """Send DQ gate failure alert to n8n webhook without masking DQGateFailedError."""
    if not alert_url:
        logger.warning("N8N_DQ_ALERT_URL / N8N_ALERT_WEBHOOK_URL belum diset; alert DQ dilewati.")
        return

    headers = {"Content-Type": "application/json"}
    if webhook_secret:
        headers["X-Webhook-Secret"] = webhook_secret

    payload = json.dumps(
        {
            "event": "dq_gate_failed",
            "dag_id": "dag_elt_sales_pipeline",
            "run_id": run_id,
            "failed_count": len(failed_rules),
            "failed_rules": failed_rules,
            "all_rules": summary_rules,
        }
    ).encode("utf-8")

    req = urllib_request.Request(alert_url, data=payload, headers=headers, method="POST")
    try:
        with urllib_request.urlopen(req, timeout=10) as resp:
            logger.info("DQ alert terkirim ke n8n (%s), status=%s", alert_url, resp.status)
    except urllib_error.HTTPError as exc:
        body = exc.read().decode("utf-8", errors="replace")[:500]
        logger.error("Gagal mengirim DQ alert ke n8n (%s): HTTP %s - %s", alert_url, exc.code, body)
    except urllib_error.URLError as exc:
        logger.error("Gagal mengirim DQ alert ke n8n (%s): %s", alert_url, exc)


def evaluate_duckdb_dq_gate(
    duck_conn: duckdb.DuckDBPyConnection,
    pg_conn: Any,
    run_id: str,
    alert_url: str,
    webhook_secret: str,
) -> dict[str, Any]:
    """Check raw.dq_hasil; on >2% failure mark VM 2 app.freshness='gagal' and raise."""
    rows = duck_conn.execute(
        """
        SELECT aturan, deskripsi, total, gagal, status
        FROM raw.dq_hasil
        WHERE batch_id = ?
        ORDER BY aturan
        """,
        [run_id],
    ).fetchall()

    if not rows:
        raise RuntimeError(
            f"Tidak ditemukan catatan hasil DQ di raw.dq_hasil untuk batch_id={run_id}"
        )

    all_rules = [
        {
            "aturan": r[0],
            "deskripsi": r[1],
            "total": int(r[2]),
            "gagal": int(r[3]),
            "status": r[4],
        }
        for r in rows
    ]
    failed_rules = [r for r in all_rules if r["status"] == "gagal"]
    warning_rules = [r for r in all_rules if r["status"] == "peringatan"]

    if failed_rules:
        try:
            with pg_conn.cursor() as cur:
                cur.execute("UPDATE app.freshness SET dq_status = 'gagal'")
            pg_conn.commit()
        except Exception:
            pg_conn.rollback()
            raise
        _send_dq_alert(alert_url, webhook_secret, failed_rules, all_rules, run_id)
        raise DQGateFailedError(
            f"Data Quality Gate GAGAL ({len(failed_rules)} aturan melebihi ambang >2%): {failed_rules}"
        )

    dq_status = "peringatan" if warning_rules else "lolos"
    return {
        "run_id": run_id,
        "status": dq_status,
        "dq_status": dq_status,
        "aturan_dicek": len(all_rules),
        "peringatan": len(warning_rules),
    }


def run_duckdb_mart_transforms(
    duck_conn: duckdb.DuckDBPyConnection,
    kpi_sql_path: str,
    regional_sql_path: str,
    now_utc: dt.datetime | None = None,
) -> None:
    """Build all 6 Gold tables inside DuckDB mart.*."""
    _set_run_context(duck_conn, "mart_build", now_utc=now_utc)
    duck_conn.execute(Path(kpi_sql_path).read_text(encoding="utf-8"))
    duck_conn.execute(Path(regional_sql_path).read_text(encoding="utf-8"))


def publish_gold_and_freshness_to_vm2(
    duck_conn: duckdb.DuckDBPyConnection,
    pg_conn: Any,
    dq_status: str,
) -> dict[str, int]:
    """Atomically publish all 6 Gold tables + 8 freshness rows into VM 2 `produck`."""
    exec_kpi_rows = duck_conn.execute(
        """
        SELECT id, total_omzet, total_unit, total_transaksi, avg_order_value,
               jumlah_kota, jumlah_produk, periode_awal, periode_akhir, updated_at
        FROM mart.executive_kpi
        """
    ).fetchall()
    omzet_rows = duck_conn.execute(
        "SELECT tanggal, kota, produk, unit, omzet FROM mart.gold_omzet_harian"
    ).fetchall()
    regional_rows = duck_conn.execute(
        """
        SELECT kota, total_transaksi, total_unit, total_omzet, avg_order_value,
               kontribusi_persen, last_transaction_date, updated_at
        FROM mart.regional_sales
        """
    ).fetchall()
    product_rows = duck_conn.execute(
        """
        SELECT produk, total_transaksi, total_unit, total_omzet, avg_harga_satuan,
               kontribusi_persen, updated_at
        FROM mart.product_sales
        """
    ).fetchall()
    channel_rows = duck_conn.execute(
        """
        SELECT kanal, total_transaksi, total_unit, total_omzet, avg_order_value,
               kontribusi_persen, updated_at
        FROM mart.channel_sales
        """
    ).fetchall()
    omzet_kanal_rows = duck_conn.execute(
        """
        SELECT tanggal, kota, produk, kanal, total_transaksi, unit, omzet
        FROM mart.gold_omzet_kanal_harian
        """
    ).fetchall()

    freshness_rows = duck_conn.execute(
        """
        SELECT 'raw_sales_transactions',
               CAST(COUNT(*) AS INTEGER),
               CAST(NULL AS DATE),
               ?::VARCHAR
        FROM raw.sales_transactions
        WHERE UPPER(TRIM(COALESCE(approval_status, ''))) = 'APPROVED'
        UNION ALL
        SELECT 'stg_sales_transactions', CAST(COUNT(*) AS INTEGER), MAX(tanggal), ?::VARCHAR
        FROM stg.sales_transactions
        UNION ALL
        SELECT 'gold_omzet_harian', CAST(COUNT(*) AS INTEGER), MAX(tanggal), ?::VARCHAR
        FROM mart.gold_omzet_harian
        UNION ALL
        SELECT 'gold_omzet_kanal_harian', CAST(COUNT(*) AS INTEGER), MAX(tanggal), ?::VARCHAR
        FROM mart.gold_omzet_kanal_harian
        UNION ALL
        SELECT 'mart_executive_kpi', CAST(COUNT(*) AS INTEGER), MAX(periode_akhir), ?::VARCHAR
        FROM mart.executive_kpi
        UNION ALL
        SELECT 'mart_regional_sales', CAST(COUNT(*) AS INTEGER), MAX(last_transaction_date), ?::VARCHAR
        FROM mart.regional_sales
        UNION ALL
        SELECT 'mart_product_sales',
               (SELECT CAST(COUNT(*) AS INTEGER) FROM mart.product_sales),
               (SELECT MAX(tanggal) FROM stg.sales_transactions),
               ?::VARCHAR
        UNION ALL
        SELECT 'mart_channel_sales',
               (SELECT CAST(COUNT(*) AS INTEGER) FROM mart.channel_sales),
               (SELECT MAX(tanggal) FROM stg.sales_transactions),
               ?::VARCHAR
        """,
        [dq_status] * 8,
    ).fetchall()

    try:
        with pg_conn.cursor() as cur:
            cur.execute("DELETE FROM mart.executive_kpi")
            if exec_kpi_rows:
                execute_values(
                    cur,
                    """
                    INSERT INTO mart.executive_kpi (
                        id, total_omzet, total_unit, total_transaksi, avg_order_value,
                        jumlah_kota, jumlah_produk, periode_awal, periode_akhir, updated_at
                    ) VALUES %s
                    """,
                    exec_kpi_rows,
                )

            cur.execute("DELETE FROM mart.gold_omzet_harian")
            if omzet_rows:
                execute_values(
                    cur,
                    "INSERT INTO mart.gold_omzet_harian (tanggal, kota, produk, unit, omzet) VALUES %s",
                    omzet_rows,
                )

            cur.execute("DELETE FROM mart.gold_omzet_kanal_harian")
            if omzet_kanal_rows:
                execute_values(
                    cur,
                    """
                    INSERT INTO mart.gold_omzet_kanal_harian (
                        tanggal, kota, produk, kanal, total_transaksi, unit, omzet
                    ) VALUES %s
                    """,
                    omzet_kanal_rows,
                )

            cur.execute("DELETE FROM mart.regional_sales")
            if regional_rows:
                execute_values(
                    cur,
                    """
                    INSERT INTO mart.regional_sales (
                        kota, total_transaksi, total_unit, total_omzet, avg_order_value,
                        kontribusi_persen, last_transaction_date, updated_at
                    ) VALUES %s
                    """,
                    regional_rows,
                )

            cur.execute("DELETE FROM mart.product_sales")
            if product_rows:
                execute_values(
                    cur,
                    """
                    INSERT INTO mart.product_sales (
                        produk, total_transaksi, total_unit, total_omzet,
                        avg_harga_satuan, kontribusi_persen, updated_at
                    ) VALUES %s
                    """,
                    product_rows,
                )

            cur.execute("DELETE FROM mart.channel_sales")
            if channel_rows:
                execute_values(
                    cur,
                    """
                    INSERT INTO mart.channel_sales (
                        kanal, total_transaksi, total_unit, total_omzet,
                        avg_order_value, kontribusi_persen, updated_at
                    ) VALUES %s
                    """,
                    channel_rows,
                )

            execute_values(
                cur,
                """
                INSERT INTO app.freshness (
                    tabel, last_loaded_at, last_data_date, max_age_hours, row_count, dq_status
                ) VALUES %s
                ON CONFLICT (tabel) DO UPDATE SET
                    last_loaded_at = now(),
                    last_data_date = EXCLUDED.last_data_date,
                    max_age_hours  = EXCLUDED.max_age_hours,
                    row_count      = EXCLUDED.row_count,
                    dq_status      = EXCLUDED.dq_status
                """,
                [(r[0], r[2], int(r[1]), r[3]) for r in freshness_rows],
                template="(%s, now(), %s, 24, %s, %s)",
            )
        pg_conn.commit()
    except Exception:
        pg_conn.rollback()
        raise

    return {
        "executive_kpi": len(exec_kpi_rows),
        "gold_omzet_harian": len(omzet_rows),
        "gold_omzet_kanal_harian": len(omzet_kanal_rows),
        "regional_sales": len(regional_rows),
        "product_sales": len(product_rows),
        "channel_sales": len(channel_rows),
        "freshness": len(freshness_rows),
    }


def upsert_submissions_to_vm2(
    pg_conn: Any,
    rows: list[dict[str, Any]],
    batch_id: str,
    approval_status: str,
    approved_by: str | None,
    replace_pending_batch: bool = False,
) -> dict[str, int]:
    """Insert or in-place update sales submissions into VM 2 `app.sales_submissions`.

    Enforces REJECTED retention & anti-duplication rules:
      1. Exact duplicate of existing REJECTED row -> SKIP
      2. Modified payload matching existing non-empty REJECTED trx_id -> UPDATE in-place -> PENDING
      3. Exact duplicate of existing PENDING/APPROVED row from another batch -> SKIP
      4. Intra-batch duplicates in a new batch -> INSERT (allows DQ rules #1/#2 checks)
    """
    if not rows:
        return {"inserted": 0, "updated_rejected": 0, "skipped": 0, "approved_rows": 0}

    prepared: list[dict[str, Any]] = []
    hashes: list[str] = []
    norm_trx_ids: list[str] = []

    for idx, item in enumerate(rows, start=1):
        trx_val = str(item.get("trx_id") or "").strip() or None
        tanggal_val = str(item.get("tanggal") or "").strip()
        kota_val = str(item.get("kota") or "").strip()
        produk_val = str(item.get("produk") or "").strip()
        qty_val = str(item.get("qty") if item.get("qty") is not None else "").strip()
        harga_val = str(
            item.get("harga_satuan") if item.get("harga_satuan") is not None else ""
        ).strip()
        kanal_val = str(item.get("kanal") or "").strip()
        source_val = str(item.get("source_system") or "ad_hoc_csv").strip()
        baris_val = int(item.get("baris") or idx)
        c_hash = compute_content_hash(
            trx_val, tanggal_val, kota_val, produk_val, qty_val, harga_val, kanal_val
        )
        norm_trx = trx_val.lower() if trx_val else ""
        prepared.append(
            {
                "baris": baris_val,
                "trx_id": trx_val,
                "norm_trx_id": norm_trx,
                "tanggal": tanggal_val,
                "kota": kota_val,
                "produk": produk_val,
                "qty": qty_val,
                "harga_satuan": harga_val,
                "kanal": kanal_val,
                "source_system": source_val,
                "content_hash": c_hash,
            }
        )
        hashes.append(c_hash)
        if norm_trx:
            norm_trx_ids.append(norm_trx)

    unique_hashes = list(dict.fromkeys(hashes))
    unique_norm_trx_ids = list(dict.fromkeys(norm_trx_ids))

    try:
        with pg_conn.cursor() as cur:
            if replace_pending_batch:
                cur.execute(
                    """
                    DELETE FROM app.sales_submissions
                    WHERE batch_id = %s AND approval_status = 'PENDING'
                    """,
                    (batch_id,),
                )

            cur.execute(
                """
                SELECT id, trx_id, content_hash, approval_status, batch_id
                FROM app.sales_submissions
                WHERE content_hash = ANY(%s)
                   OR (trx_id IS NOT NULL AND LOWER(TRIM(trx_id)) = ANY(%s))
                ORDER BY id ASC
                """,
                (unique_hashes, unique_norm_trx_ids),
            )
            existing_rows = cur.fetchall()

            rejected_hashes: set[str] = set()
            other_hashes: dict[str, str] = {}
            rejected_by_trx_id: dict[str, int] = {}

            for row_id, ex_trx, ex_hash, ex_status, ex_batch in existing_rows:
                status_upper = str(ex_status or "").strip().upper()
                if status_upper == "REJECTED":
                    rejected_hashes.add(str(ex_hash))
                    if ex_trx and str(ex_trx).strip():
                        rejected_by_trx_id[str(ex_trx).strip().lower()] = int(row_id)
                else:
                    other_hashes.setdefault(str(ex_hash), str(ex_batch or ""))

            to_insert: list[tuple[Any, ...]] = []
            to_update_rejected: list[tuple[Any, ...]] = []
            skipped = 0

            for rec in prepared:
                ch = rec["content_hash"]
                nt = rec["norm_trx_id"]

                if ch in rejected_hashes:
                    skipped += 1
                    continue

                if nt and nt in rejected_by_trx_id:
                    target_id = rejected_by_trx_id.pop(nt)
                    to_update_rejected.append(
                        (
                            batch_id,
                            rec["baris"],
                            rec["trx_id"],
                            rec["tanggal"],
                            rec["kota"],
                            rec["produk"],
                            rec["qty"],
                            rec["harga_satuan"],
                            rec["kanal"],
                            rec["source_system"],
                            approval_status,
                            approved_by,
                            ch,
                            target_id,
                        )
                    )
                    other_hashes[ch] = batch_id
                    continue

                if ch in other_hashes and other_hashes[ch] != batch_id:
                    skipped += 1
                    continue

                to_insert.append(
                    (
                        batch_id,
                        rec["baris"],
                        rec["trx_id"],
                        rec["tanggal"],
                        rec["kota"],
                        rec["produk"],
                        rec["qty"],
                        rec["harga_satuan"],
                        rec["kanal"],
                        rec["source_system"],
                        approval_status,
                        approved_by,
                        ch,
                    )
                )

            if to_update_rejected:
                cur.executemany(
                    """
                    UPDATE app.sales_submissions
                    SET batch_id         = %s,
                        baris            = %s,
                        trx_id           = %s,
                        tanggal          = %s,
                        kota             = %s,
                        produk           = %s,
                        qty              = %s,
                        harga_satuan     = %s,
                        kanal            = %s,
                        source_system    = %s,
                        approval_status  = %s,
                        approved_by      = %s,
                        synced_to_dwh_at = NULL,
                        content_hash     = %s,
                        ingested_at      = now()
                    WHERE id = %s
                    """,
                    to_update_rejected,
                )

            if to_insert:
                insert_sql = """
                    INSERT INTO app.sales_submissions (
                        batch_id, baris, trx_id, tanggal, kota, produk, qty,
                        harga_satuan, kanal, source_system, approval_status,
                        approved_by, content_hash, ingested_at
                    ) VALUES (
                        %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, now()
                    )
                    ON CONFLICT (content_hash) WHERE approval_status = 'REJECTED' DO NOTHING
                """
                for start in range(0, len(to_insert), CHUNK_SIZE):
                    cur.executemany(insert_sql, to_insert[start : start + CHUNK_SIZE])

        pg_conn.commit()
    except Exception:
        pg_conn.rollback()
        raise

    approved_count = (
        len(to_insert) + len(to_update_rejected)
        if approval_status.upper() == "APPROVED"
        else 0
    )
    return {
        "inserted": len(to_insert),
        "updated_rejected": len(to_update_rejected),
        "skipped": skipped,
        "approved_rows": approved_count,
    }


def get_duckdb_path() -> str:
    """Resolve persistent DuckDB file path from environment."""
    return os.getenv("MEDALLION_DUCKDB_PATH", DEFAULT_DUCKDB_PATH)

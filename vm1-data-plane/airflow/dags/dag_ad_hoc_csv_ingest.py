"""DAG Ad-Hoc CSV Ingest (Pilihan A — Single Intake Plane di VM 2 `app.sales_submissions`).

Mendukung 3 mode pemanggilan melalui dag_run.conf terhadap VM 2 database `produck`:
1. `csv_path` : baca file CSV streaming -> upsert ke `app.sales_submissions` dengan retensi REJECTED.
2. `rows`     : daftar baris JSON inline -> upsert ke `app.sales_submissions` dengan retensi REJECTED.
3. `batch_id` : verifikasi batch yang sudah dimasukkan FastAPI di `app.sales_submissions`,
                opsional auto-approve dan trigger `dag_elt_sales_pipeline`.
"""

from __future__ import annotations

import csv
import logging
import os
import uuid
from datetime import datetime, timedelta, timezone
from typing import Any

from airflow import DAG
from airflow.exceptions import AirflowException
from airflow.operators.python import PythonOperator, ShortCircuitOperator
from airflow.operators.trigger_dagrun import TriggerDagRunOperator
from airflow.providers.postgres.hooks.postgres import PostgresHook

from medallion_utils import upsert_submissions_to_vm2

logger = logging.getLogger(__name__)

POSTGRES_CONN_ID = os.getenv("DWH_POSTGRES_CONN_ID", "dwh_mart_postgres")

DEFAULT_ARGS = {
    "owner": "data-engineering",
    "depends_on_past": False,
    "retries": 1,
    "retry_delay": timedelta(minutes=1),
}


def validate_ingest_conf(**context) -> dict[str, Any]:
    """Validasi parameter dag_run.conf yang dikirim melalui Airflow REST API."""
    dag_run = context.get("dag_run")
    conf = (dag_run.conf or {}) if dag_run else {}

    csv_path = conf.get("csv_path")
    inline_rows = conf.get("rows")
    batch_id = conf.get("batch_id")

    if not csv_path and not inline_rows and not batch_id:
        raise AirflowException(
            "Konfigurasi tidak valid: wajib menyertakan 'csv_path', 'rows', atau 'batch_id' di dag_run.conf."
        )

    if csv_path and not os.path.isfile(csv_path):
        raise AirflowException(f"File CSV tidak ditemukan: {csv_path}")

    if csv_path:
        mode = "csv_file"
    elif inline_rows:
        mode = "inline_rows"
    else:
        mode = "verify_existing_batch"

    if not batch_id:
        ts = datetime.now(timezone.utc).strftime("%Y%m%d_%H%M%S")
        batch_id = f"adhoc_{ts}_{uuid.uuid4().hex[:6]}"

    source_system = conf.get("source_system") or conf.get("source") or "ad_hoc_csv"
    auto_approve = bool(conf.get("auto_approve", False))
    trigger_elt = bool(conf.get("trigger_elt", False))

    return {
        "mode": mode,
        "batch_id": str(batch_id),
        "csv_path": csv_path,
        "inline_rows": inline_rows,
        "source_system": str(source_system),
        "auto_approve": auto_approve,
        "trigger_elt": trigger_elt,
    }


def _collect_source_rows(conf: dict[str, Any], source_system: str) -> list[dict[str, Any]]:
    """Collect rows from csv_path or inline_rows into normalized submission dicts."""
    collected: list[dict[str, Any]] = []
    if conf.get("csv_path"):
        with open(conf["csv_path"], mode="r", encoding="utf-8-sig", newline="") as handle:
            reader = csv.DictReader(handle)
            for idx, row in enumerate(reader, start=1):
                collected.append(
                    {
                        "baris": idx,
                        "trx_id": row.get("trx_id"),
                        "tanggal": row.get("tanggal"),
                        "kota": row.get("kota"),
                        "produk": row.get("produk"),
                        "qty": row.get("qty"),
                        "harga_satuan": row.get("harga_satuan"),
                        "kanal": row.get("kanal"),
                        "source_system": source_system,
                    }
                )
    elif conf.get("inline_rows"):
        for idx, row in enumerate(conf["inline_rows"], start=1):
            collected.append(
                {
                    "baris": idx,
                    "trx_id": row.get("trx_id"),
                    "tanggal": row.get("tanggal"),
                    "kota": row.get("kota"),
                    "produk": row.get("produk"),
                    "qty": row.get("qty"),
                    "harga_satuan": row.get("harga_satuan"),
                    "kanal": row.get("kanal"),
                    "source_system": source_system,
                }
            )
    return collected


def ingest_or_verify_submissions(**context) -> dict[str, Any]:
    """Muat batch ke VM 2 `app.sales_submissions` atau verifikasi batch dari FastAPI."""
    conf = context["ti"].xcom_pull(task_ids="validate_conf")
    mode = conf["mode"]
    batch_id = conf["batch_id"]
    source_system = conf["source_system"]
    auto_approve = conf["auto_approve"]
    approval_status = "APPROVED" if auto_approve else "PENDING"
    approved_by = "system_ad_hoc" if auto_approve else None

    pg_conn = PostgresHook(postgres_conn_id=POSTGRES_CONN_ID).get_conn()
    try:
        if mode == "verify_existing_batch":
            with pg_conn.cursor() as cur:
                cur.execute(
                    """
                    SELECT
                        COUNT(*)::int AS total_rows,
                        COUNT(*) FILTER (
                            WHERE UPPER(TRIM(COALESCE(approval_status, ''))) = 'APPROVED'
                        )::int AS approved_rows
                    FROM app.sales_submissions
                    WHERE batch_id = %s
                    """,
                    (batch_id,),
                )
                row = cur.fetchone()
                total_rows = int(row[0]) if row else 0
                approved_rows = int(row[1]) if row else 0

                if total_rows == 0:
                    raise AirflowException(
                        f"Batch '{batch_id}' tidak ditemukan di app.sales_submissions."
                    )

                if auto_approve and approved_rows < total_rows:
                    cur.execute(
                        """
                        UPDATE app.sales_submissions
                        SET approval_status = 'APPROVED',
                            approved_by = COALESCE(approved_by, 'system_ad_hoc')
                        WHERE batch_id = %s
                          AND UPPER(TRIM(COALESCE(approval_status, ''))) = 'PENDING'
                        """,
                        (batch_id,),
                    )
                    cur.execute(
                        """
                        SELECT COUNT(*)::int
                        FROM app.sales_submissions
                        WHERE batch_id = %s
                          AND UPPER(TRIM(COALESCE(approval_status, ''))) = 'APPROVED'
                        """,
                        (batch_id,),
                    )
                    approved_rows = int(cur.fetchone()[0])
            pg_conn.commit()
            return {
                "batch_id": batch_id,
                "total_rows": total_rows,
                "approved_rows": approved_rows,
            }

        rows = _collect_source_rows(conf, source_system=source_system)
        stats = upsert_submissions_to_vm2(
            pg_conn=pg_conn,
            rows=rows,
            batch_id=batch_id,
            approval_status=approval_status,
            approved_by=approved_by,
            replace_pending_batch=True,
        )
        logger.info(
            "Upsert batch_id=%s ke VM 2 app.sales_submissions: %s",
            batch_id,
            stats,
        )
        return {
            "batch_id": batch_id,
            "total_rows": stats["inserted"] + stats["updated_rejected"],
            "skipped_rows": stats["skipped"],
            "approved_rows": stats["approved_rows"],
        }
    except Exception:
        pg_conn.rollback()
        raise
    finally:
        pg_conn.close()


def should_trigger_elt(**context) -> bool:
    """Trigger ELT pipeline hanya jika trigger_elt=True dan ada baris APPROVED di batch."""
    conf = context["ti"].xcom_pull(task_ids="validate_conf")
    result = context["ti"].xcom_pull(task_ids="ingest_csv_to_submissions") or {}
    return bool(conf.get("trigger_elt") and result.get("approved_rows", 0) > 0)


with DAG(
    dag_id="dag_ad_hoc_csv_ingest",
    description="Ad-hoc batch CSV ingest & verifikasi batch ke VM 2 app.sales_submissions (REST API)",
    default_args=DEFAULT_ARGS,
    start_date=datetime(2026, 1, 1),
    schedule=None,
    catchup=False,
    max_active_runs=1,
    tags=["ingest", "csv", "ad-hoc", "produck"],
) as dag:
    validate_conf = PythonOperator(
        task_id="validate_conf",
        python_callable=validate_ingest_conf,
    )

    ingest_to_submissions = PythonOperator(
        task_id="ingest_csv_to_submissions",
        python_callable=ingest_or_verify_submissions,
    )

    check_trigger_elt = ShortCircuitOperator(
        task_id="check_trigger_elt",
        python_callable=should_trigger_elt,
    )

    trigger_elt_pipeline = TriggerDagRunOperator(
        task_id="trigger_elt_pipeline",
        trigger_dag_id="dag_elt_sales_pipeline",
        wait_for_completion=False,
    )

    validate_conf >> ingest_to_submissions >> check_trigger_elt >> trigger_elt_pipeline

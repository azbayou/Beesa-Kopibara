"""DAG ELT Sales Pipeline: VM 2 app.sales_submissions (APPROVED) -> VM 1 DuckDB Medallion -> VM 2 produck (mart + freshness)."""

from __future__ import annotations

import logging
import os
from datetime import datetime, timedelta

from airflow import DAG
from airflow.exceptions import AirflowException
from airflow.operators.python import PythonOperator, ShortCircuitOperator
from airflow.providers.postgres.hooks.postgres import PostgresHook

from medallion_utils import (
    DEFAULT_DUCKDB_PATH,
    DQGateFailedError,
    evaluate_duckdb_dq_gate,
    open_medallion_duckdb,
    publish_gold_and_freshness_to_vm2,
    run_duckdb_dq_checks,
    run_duckdb_mart_transforms,
    run_duckdb_stg_transform,
    sync_bronze_from_vm2,
)

logger = logging.getLogger(__name__)

POSTGRES_CONN_ID = os.getenv("DWH_POSTGRES_CONN_ID", "dwh_mart_postgres")
N8N_ALERT_WEBHOOK_URL = (
    os.getenv("N8N_DQ_ALERT_URL") or os.getenv("N8N_ALERT_WEBHOOK_URL") or ""
).strip()
N8N_WEBHOOK_SECRET = os.getenv("N8N_WEBHOOK_SECRET", "").strip()
DUCKDB_PATH = os.getenv("MEDALLION_DUCKDB_PATH", DEFAULT_DUCKDB_PATH)
DUCKDB_POOL = "duckdb_write_pool"
SQL_DIR = os.path.join(os.path.dirname(__file__), "..", "sql")

DEFAULT_ARGS = {
    "owner": "data-engineering",
    "depends_on_past": False,
    "retries": 2,
    "retry_delay": timedelta(minutes=2),
}


def _open_duckdb():
    return open_medallion_duckdb(DUCKDB_PATH, os.path.join(SQL_DIR, "init_medallion.sql"))


def extract_load_bronze_task(**context) -> bool:
    """Sync VM 2 `app.ref_kota` & APPROVED `app.sales_submissions` into VM 1 DuckDB."""
    duck_conn = _open_duckdb()
    pg_conn = PostgresHook(postgres_conn_id=POSTGRES_CONN_ID).get_conn()
    try:
        res = sync_bronze_from_vm2(duck_conn, pg_conn)
    finally:
        pg_conn.close()
        duck_conn.close()

    approved_count = int(res["approved_count"])
    logger.info("Synced %d APPROVED rows from VM 2 produck into DuckDB Bronze.", approved_count)
    context["ti"].xcom_push(key="approved_raw_count", value=approved_count)
    return approved_count > 0


def transform_stg_task(**context) -> None:
    """Run DuckDB Silver transformation and 7 Data Quality checks."""
    duck_conn = _open_duckdb()
    try:
        run_duckdb_stg_transform(
            duck_conn=duck_conn,
            sql_path=os.path.join(SQL_DIR, "stg_sales.sql"),
            run_id=context["run_id"],
        )
    finally:
        duck_conn.close()


def run_dq_checks_task(**context) -> None:
    """Aggregate 7 Data Quality rules into DuckDB `raw.dq_hasil`."""
    duck_conn = _open_duckdb()
    try:
        run_duckdb_dq_checks(
            duck_conn=duck_conn,
            sql_path=os.path.join(SQL_DIR, "dq_checks.sql"),
            run_id=context["run_id"],
        )
    finally:
        duck_conn.close()


def data_quality_gate_task(**context) -> dict:
    """Halt pipeline & flag VM 2 app.freshness='gagal' if any DQ rule exceeds >2% failure."""
    duck_conn = _open_duckdb()
    pg_conn = PostgresHook(postgres_conn_id=POSTGRES_CONN_ID).get_conn()
    try:
        return evaluate_duckdb_dq_gate(
            duck_conn=duck_conn,
            pg_conn=pg_conn,
            run_id=context["run_id"],
            alert_url=N8N_ALERT_WEBHOOK_URL,
            webhook_secret=N8N_WEBHOOK_SECRET,
        )
    except DQGateFailedError as exc:
        raise AirflowException(str(exc)) from exc
    finally:
        pg_conn.close()
        duck_conn.close()


def transform_mart_task(**context) -> None:
    """Build all 4 Gold tables locally inside DuckDB `mart.*`."""
    duck_conn = _open_duckdb()
    try:
        run_duckdb_mart_transforms(
            duck_conn=duck_conn,
            kpi_sql_path=os.path.join(SQL_DIR, "mart_executive_kpi.sql"),
            regional_sql_path=os.path.join(SQL_DIR, "mart_regional_sales.sql"),
        )
    finally:
        duck_conn.close()


def publish_gold_and_freshness_task(**context) -> dict:
    """Atomically publish all 4 Gold tables + 6 freshness rows into VM 2 `produck`."""
    dq_result = context["ti"].xcom_pull(task_ids="data_quality_gate") or {}
    dq_status = dq_result.get("dq_status", "lolos")

    duck_conn = _open_duckdb()
    pg_conn = PostgresHook(postgres_conn_id=POSTGRES_CONN_ID).get_conn()
    try:
        counts = publish_gold_and_freshness_to_vm2(duck_conn, pg_conn, dq_status)
        logger.info("Published Gold & freshness to VM 2 produck: %s", counts)
        return counts
    finally:
        pg_conn.close()
        duck_conn.close()


with DAG(
    dag_id="dag_elt_sales_pipeline",
    description="Decoupled DuckDB Medallion ELT: VM2 app.sales_submissions -> DuckDB raw/stg/mart -> VM2 produck",
    default_args=DEFAULT_ARGS,
    start_date=datetime(2026, 1, 1),
    schedule="@hourly",
    catchup=False,
    max_active_runs=1,
    tags=["elt", "sales", "produck", "duckdb"],
) as dag:
    extract_load_bronze = ShortCircuitOperator(
        task_id="extract_load_bronze",
        python_callable=extract_load_bronze_task,
        pool=DUCKDB_POOL,
    )

    transform_stg = PythonOperator(
        task_id="transform_stg",
        python_callable=transform_stg_task,
        pool=DUCKDB_POOL,
    )

    run_dq_checks = PythonOperator(
        task_id="run_dq_checks",
        python_callable=run_dq_checks_task,
        pool=DUCKDB_POOL,
    )

    data_quality_gate = PythonOperator(
        task_id="data_quality_gate",
        python_callable=data_quality_gate_task,
        pool=DUCKDB_POOL,
    )

    transform_mart = PythonOperator(
        task_id="transform_mart",
        python_callable=transform_mart_task,
        pool=DUCKDB_POOL,
    )

    publish_gold_and_freshness = PythonOperator(
        task_id="publish_gold_and_freshness",
        python_callable=publish_gold_and_freshness_task,
        pool=DUCKDB_POOL,
    )

    (
        extract_load_bronze
        >> transform_stg
        >> run_dq_checks
        >> data_quality_gate
        >> transform_mart
        >> publish_gold_and_freshness
    )

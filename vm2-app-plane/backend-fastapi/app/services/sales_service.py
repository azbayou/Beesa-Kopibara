from contextlib import nullcontext
from datetime import date, datetime, timezone
from decimal import Decimal
import hashlib
import logging
from typing import Any
import uuid

import httpx
from sqlalchemy import text
from sqlalchemy.exc import IntegrityError, SQLAlchemyError
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import settings
from app.core.security import UserScope, normalize_city
from app.models.schemas import (
    ApprovalUpdateRequest,
    BulkApprovalRequest,
    FreshnessTableStatus,
    TransactionIngestRequest,
)

logger = logging.getLogger(__name__)

CHUNK_SIZE = 500


def normalize_submission_fields(
    trx_id: str | None,
    tanggal: Any,
    kota: Any,
    produk: Any,
    qty: Any,
    harga_satuan: Any,
    kanal: str | None,
) -> tuple[str, str, str, str, str, str, str]:
    """Normalize submission payload fields identically to VM 1 medallion_utils."""
    if isinstance(tanggal, datetime):
        tanggal_str = tanggal.date().isoformat()
    elif isinstance(tanggal, date):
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


def _generate_trx_id() -> str:
    """Generate a unique transaction ID when none is supplied."""
    return f"TRX-{uuid.uuid4().hex[:12].upper()}"


def _serialize_row(row: dict[str, Any]) -> dict[str, Any]:
    """Convert Decimal/date/datetime values into JSON-friendly primitives."""
    serialized: dict[str, Any] = {}
    for key, val in row.items():
        if isinstance(val, Decimal):
            serialized[key] = float(val)
        elif isinstance(val, (date, datetime)):
            serialized[key] = val.isoformat()
        else:
            serialized[key] = val
    return serialized


async def insert_transaction(
    db: AsyncSession, payload: TransactionIngestRequest
) -> dict[str, Any]:
    """Insert or deduplicate a validated transaction in app.sales_submissions."""
    trx_id = (payload.trx_id or "").strip() or _generate_trx_id()
    norm_trx_id = trx_id.lower()
    batch_id = (
        f"API-{datetime.now(timezone.utc).strftime('%Y%m%d%H%M%S')}-"
        f"{uuid.uuid4().hex[:6].upper()}"
    )
    tanggal_str = payload.tanggal.isoformat()
    qty_str = str(payload.qty)
    harga_str = str(payload.harga_satuan)
    c_hash = compute_content_hash(
        trx_id=trx_id,
        tanggal=tanggal_str,
        kota=payload.kota,
        produk=payload.produk,
        qty=qty_str,
        harga_satuan=harga_str,
        kanal=payload.kanal,
    )

    lookup_query = text(
        """
        SELECT id, trx_id, content_hash, approval_status, batch_id, ingested_at
        FROM app.sales_submissions
        WHERE content_hash = :content_hash
           OR (trx_id IS NOT NULL AND LOWER(TRIM(trx_id)) = :norm_trx_id)
        ORDER BY id ASC
        """
    )
    lookup_res = await db.execute(
        lookup_query,
        {"content_hash": c_hash, "norm_trx_id": norm_trx_id},
    )
    existing_rows = [dict(r) for r in lookup_res.mappings().all()]

    # Rule 1 & 2: Exact duplicate of existing REJECTED row -> SKIP and preserve REJECTED
    for row in existing_rows:
        if (
            str(row.get("content_hash") or "") == c_hash
            and str(row.get("approval_status") or "").strip().upper() == "REJECTED"
        ):
            return {
                "id": row["id"],
                "trx_id": row["trx_id"],
                "approval_status": row["approval_status"],
                "ingested_at": row["ingested_at"],
            }

    # Rule 3: Modified payload matching an existing REJECTED trx_id -> UPDATE in-place -> PENDING
    for row in existing_rows:
        ex_trx = str(row.get("trx_id") or "").strip().lower()
        ex_status = str(row.get("approval_status") or "").strip().upper()
        if ex_trx and ex_trx == norm_trx_id and ex_status == "REJECTED":
            update_query = text(
                """
                UPDATE app.sales_submissions
                SET batch_id         = :batch_id,
                    baris            = 1,
                    trx_id           = :trx_id,
                    tanggal          = :tanggal,
                    kota             = :kota,
                    produk           = :produk,
                    qty              = :qty,
                    harga_satuan     = :harga_satuan,
                    kanal            = :kanal,
                    source_system    = :source_system,
                    approval_status  = 'PENDING',
                    approved_by      = NULL,
                    synced_to_dwh_at = NULL,
                    content_hash     = :content_hash,
                    ingested_at      = now()
                WHERE id = :record_id
                RETURNING id, trx_id, approval_status, ingested_at
                """
            )
            upd_res = await db.execute(
                update_query,
                {
                    "record_id": row["id"],
                    "batch_id": batch_id,
                    "trx_id": trx_id,
                    "tanggal": tanggal_str,
                    "kota": payload.kota,
                    "produk": payload.produk,
                    "qty": qty_str,
                    "harga_satuan": harga_str,
                    "kanal": payload.kanal,
                    "source_system": payload.source_system,
                    "content_hash": c_hash,
                },
            )
            await db.commit()
            return dict(upd_res.mappings().one())

    # Rule 4: Exact duplicate of existing PENDING/APPROVED row from another batch -> SKIP
    for row in existing_rows:
        if (
            str(row.get("content_hash") or "") == c_hash
            and str(row.get("batch_id") or "") != batch_id
        ):
            return {
                "id": row["id"],
                "trx_id": row["trx_id"],
                "approval_status": row["approval_status"],
                "ingested_at": row["ingested_at"],
            }

    insert_query = text(
        """
        INSERT INTO app.sales_submissions (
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
            content_hash
        )
        VALUES (
            :batch_id,
            1,
            :trx_id,
            :tanggal,
            :kota,
            :produk,
            :qty,
            :harga_satuan,
            :kanal,
            :source_system,
            'PENDING',
            :content_hash
        )
        ON CONFLICT (content_hash) WHERE approval_status = 'REJECTED' DO NOTHING
        RETURNING id, trx_id, approval_status, ingested_at
        """
    )
    result = await db.execute(
        insert_query,
        {
            "batch_id": batch_id,
            "trx_id": trx_id,
            "tanggal": tanggal_str,
            "kota": payload.kota,
            "produk": payload.produk,
            "qty": qty_str,
            "harga_satuan": harga_str,
            "kanal": payload.kanal,
            "source_system": payload.source_system,
            "content_hash": c_hash,
        },
    )
    row_out = result.mappings().first()
    await db.commit()
    if row_out is not None:
        return dict(row_out)

    # Concurrent race hit uq_app_sales_sub_rejected_hash; return existing REJECTED row
    race_res = await db.execute(
        text(
            """
            SELECT id, trx_id, approval_status, ingested_at
            FROM app.sales_submissions
            WHERE content_hash = :content_hash AND approval_status = 'REJECTED'
            ORDER BY id ASC
            LIMIT 1
            """
        ),
        {"content_hash": c_hash},
    )
    return dict(race_res.mappings().one())


async def batch_insert_csv_rows(
    db: AsyncSession, batch_id: str, rows: list[dict[str, Any]]
) -> tuple[int, int]:
    """Batch insert/update CSV rows into app.sales_submissions enforcing REJECTED anti-dup.

    Returns ``(inserted_or_updated_count, skipped_dup_count)``.
    """
    if not rows:
        return 0, 0

    prepared: list[dict[str, Any]] = []
    hashes: list[str] = []
    norm_trx_ids: list[str] = []

    for item in rows:
        trx_val = (item.get("trx_id") or "").strip() or _generate_trx_id()
        norm_trx = trx_val.lower()
        c_hash = compute_content_hash(
            trx_id=trx_val,
            tanggal=item["tanggal"],
            kota=item["kota"],
            produk=item["produk"],
            qty=item["qty"],
            harga_satuan=item["harga_satuan"],
            kanal=item["kanal"],
        )
        prepared.append(
            {
                "batch_id": batch_id,
                "baris": item["baris"],
                "trx_id": trx_val,
                "norm_trx_id": norm_trx,
                "tanggal": str(item["tanggal"]),
                "kota": str(item["kota"]),
                "produk": str(item["produk"]),
                "qty": str(item["qty"]),
                "harga_satuan": str(item["harga_satuan"]),
                "kanal": str(item["kanal"]),
                "content_hash": c_hash,
            }
        )
        hashes.append(c_hash)
        norm_trx_ids.append(norm_trx)

    unique_hashes = list(dict.fromkeys(hashes))
    unique_norm_trx_ids = list(dict.fromkeys(norm_trx_ids))

    lookup_query = text(
        """
        SELECT id, trx_id, content_hash, approval_status, batch_id
        FROM app.sales_submissions
        WHERE content_hash = ANY(CAST(:hashes AS text[]))
           OR (trx_id IS NOT NULL AND LOWER(TRIM(trx_id)) = ANY(CAST(:norm_trx_ids AS text[])))
        ORDER BY id ASC
        """
    )
    lookup_res = await db.execute(
        lookup_query,
        {"hashes": unique_hashes, "norm_trx_ids": unique_norm_trx_ids},
    )
    existing_rows = lookup_res.mappings().all()

    rejected_hashes: set[str] = set()
    other_hashes: dict[str, str] = {}
    rejected_by_trx_id: dict[str, int] = {}

    for ex in existing_rows:
        status_upper = str(ex.get("approval_status") or "").strip().upper()
        ex_hash = str(ex.get("content_hash") or "")
        ex_trx = ex.get("trx_id")
        if status_upper == "REJECTED":
            rejected_hashes.add(ex_hash)
            if ex_trx and str(ex_trx).strip():
                rejected_by_trx_id[str(ex_trx).strip().lower()] = int(ex["id"])
        else:
            other_hashes.setdefault(ex_hash, str(ex.get("batch_id") or ""))

    to_insert: list[dict[str, Any]] = []
    to_update_rejected: list[dict[str, Any]] = []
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
                {
                    "record_id": target_id,
                    "batch_id": batch_id,
                    "baris": rec["baris"],
                    "trx_id": rec["trx_id"],
                    "tanggal": rec["tanggal"],
                    "kota": rec["kota"],
                    "produk": rec["produk"],
                    "qty": rec["qty"],
                    "harga_satuan": rec["harga_satuan"],
                    "kanal": rec["kanal"],
                    "content_hash": ch,
                }
            )
            other_hashes[ch] = batch_id
            continue

        if ch in other_hashes and other_hashes[ch] != batch_id:
            skipped += 1
            continue

        to_insert.append(
            {
                "batch_id": batch_id,
                "baris": rec["baris"],
                "trx_id": rec["trx_id"],
                "tanggal": rec["tanggal"],
                "kota": rec["kota"],
                "produk": rec["produk"],
                "qty": rec["qty"],
                "harga_satuan": rec["harga_satuan"],
                "kanal": rec["kanal"],
                "content_hash": ch,
            }
        )

    if to_update_rejected:
        update_query = text(
            """
            UPDATE app.sales_submissions
            SET batch_id         = :batch_id,
                baris            = :baris,
                trx_id           = :trx_id,
                tanggal          = :tanggal,
                kota             = :kota,
                produk           = :produk,
                qty              = :qty,
                harga_satuan     = :harga_satuan,
                kanal            = :kanal,
                source_system    = 'csv_upload',
                approval_status  = 'PENDING',
                approved_by      = NULL,
                synced_to_dwh_at = NULL,
                content_hash     = :content_hash,
                ingested_at      = now()
            WHERE id = :record_id
            """
        )
        await db.execute(update_query, to_update_rejected)

    if to_insert:
        insert_query = text(
            """
            INSERT INTO app.sales_submissions (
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
                content_hash
            )
            VALUES (
                :batch_id,
                :baris,
                :trx_id,
                :tanggal,
                :kota,
                :produk,
                :qty,
                :harga_satuan,
                :kanal,
                'csv_upload',
                'PENDING',
                :content_hash
            )
            ON CONFLICT (content_hash) WHERE approval_status = 'REJECTED' DO NOTHING
            """
        )
        for start in range(0, len(to_insert), CHUNK_SIZE):
            await db.execute(insert_query, to_insert[start : start + CHUNK_SIZE])

    if to_update_rejected or to_insert:
        await db.commit()

    return len(to_insert) + len(to_update_rejected), skipped


async def trigger_airflow_adhoc_dag(
    batch_id: str, row_count: int
) -> tuple[bool, str | None]:
    """Trigger the Airflow ad-hoc CSV ingest DAG via REST API."""
    url = f"{settings.AIRFLOW_API_URL.rstrip('/')}/dags/{settings.AIRFLOW_ADHOC_DAG_ID}/dagRuns"
    payload = {
        "conf": {
            "batch_id": batch_id,
            "row_count": row_count,
            "source": "fastapi_csv_ingest",
        }
    }
    try:
        async with httpx.AsyncClient(timeout=10.0) as client:
            resp = await client.post(
                url,
                json=payload,
                auth=(settings.AIRFLOW_USERNAME, settings.AIRFLOW_PASSWORD),
            )
            if resp.status_code in (200, 201):
                data = resp.json()
                return True, data.get("dag_run_id")
            logger.warning(
                "Airflow DAG trigger returned %s: %s", resp.status_code, resp.text
            )
    except Exception as exc:
        logger.warning("Failed to trigger Airflow DAG %s: %s", url, exc)
    return False, None


async def list_approvals(
    db: AsyncSession,
    user_scope: UserScope,
    status_filter: str | None = None,
    limit: int = 50,
    offset: int = 0,
) -> tuple[list[dict[str, Any]], int]:
    """Fetch app.sales_submissions filtered by approval status and user branch scope."""
    conditions: list[str] = []
    params: dict[str, Any] = {"limit": limit, "offset": offset}

    if status_filter:
        conditions.append("st.approval_status = :status")
        params["status"] = status_filter.upper()

    if user_scope.effective_branch:
        conditions.append("LOWER(COALESCE(rk.kota, st.kota)) = LOWER(:branch)")
        params["branch"] = user_scope.effective_branch

    where_clause = f"WHERE {' AND '.join(conditions)}" if conditions else ""

    count_query = text(
        f"""
        SELECT COUNT(*) AS total
        FROM app.sales_submissions st
        LEFT JOIN app.ref_kota rk ON LOWER(TRIM(st.kota)) = rk.alias
        {where_clause}
        """
    )
    count_res = await db.execute(count_query, params)
    total = int(count_res.scalar_one() or 0)

    data_query = text(
        f"""
        SELECT
            st.id,
            st.batch_id,
            st.baris,
            st.trx_id,
            st.tanggal,
            st.kota,
            st.produk,
            st.qty,
            st.harga_satuan,
            st.kanal,
            st.source_system,
            st.approval_status,
            st.approved_by,
            st.ingested_at
        FROM app.sales_submissions st
        LEFT JOIN app.ref_kota rk ON LOWER(TRIM(st.kota)) = rk.alias
        {where_clause}
        ORDER BY st.ingested_at DESC, st.id DESC
        LIMIT :limit OFFSET :offset
        """
    )
    rows_res = await db.execute(data_query, params)
    items = [dict(row) for row in rows_res.mappings().all()]
    return items, total


async def get_submission_branch(
    db: AsyncSession, record_id: int
) -> dict[str, Any] | None:
    """Return id and canonical kota for a sales submission, or None if not found."""
    query = text(
        """
        SELECT
            st.id,
            COALESCE(rk.kota, st.kota) AS canonical_kota
        FROM app.sales_submissions st
        LEFT JOIN app.ref_kota rk ON LOWER(TRIM(st.kota)) = rk.alias
        WHERE st.id = :record_id
        """
    )
    res = await db.execute(query, {"record_id": record_id})
    row = res.mappings().first()
    return dict(row) if row else None


async def update_approval_status(
    db: AsyncSession,
    record_id: int,
    payload: ApprovalUpdateRequest,
) -> dict[str, Any] | None:
    """Approve or reject a sales submission by ID."""
    query = text(
        """
        UPDATE app.sales_submissions
        SET
            approval_status = :approval_status,
            approved_by = :approved_by
        WHERE id = :record_id
        RETURNING id, trx_id, approval_status, approved_by
        """
    )
    try:
        result = await db.execute(
            query,
            {
                "record_id": record_id,
                "approval_status": payload.approval_status,
                "approved_by": payload.approved_by,
            },
        )
        await db.commit()
    except IntegrityError as exc:
        await db.rollback()
        raise ValueError(
            "Duplicate REJECTED submission with identical content_hash already exists."
        ) from exc
    row = result.mappings().first()
    return dict(row) if row else None


async def bulk_update_approval_status(
    db: AsyncSession,
    user_scope: UserScope,
    payload: BulkApprovalRequest,
) -> dict[str, Any]:
    """Bulk approve or reject PENDING submissions scoped by branch and REJECTED hash constraints."""
    clean_ids = list(
        dict.fromkeys(int(rid) for rid in (payload.record_ids or []) if int(rid) > 0)
    )
    if payload.record_ids and not clean_ids:
        raise ValueError("Invalid record_ids supplied.")

    clean_batch_id = (payload.batch_id or "").strip() or None
    if not clean_ids and not clean_batch_id and not payload.apply_to_all_pending:
        raise ValueError(
            "Provide at least one selector: record_ids, batch_id, or apply_to_all_pending=true."
        )

    conditions: list[str] = ["st.approval_status = 'PENDING'"]
    params: dict[str, Any] = {}
    if clean_ids:
        conditions.append("st.id = ANY(CAST(:record_ids AS bigint[]))")
        params["record_ids"] = clean_ids
    if clean_batch_id:
        conditions.append("st.batch_id = :batch_id")
        params["batch_id"] = clean_batch_id
    if user_scope.effective_branch:
        conditions.append("LOWER(COALESCE(rk.kota, st.kota)) = LOWER(:branch)")
        params["branch"] = user_scope.effective_branch

    where_clause = " AND ".join(conditions)
    cand_res = await db.execute(
        text(
            f"""
            SELECT st.id, st.content_hash
            FROM app.sales_submissions st
            LEFT JOIN app.ref_kota rk ON LOWER(TRIM(st.kota)) = rk.alias
            WHERE {where_clause}
            ORDER BY st.id ASC
            """
        ),
        params,
    )
    candidates = [dict(row) for row in cand_res.mappings().all()]
    if not candidates:
        return {
            "updated_count": 0,
            "skipped_conflict_count": 0,
            "approval_status": payload.approval_status,
            "message": f"0 pending transaction(s) matched for {payload.approval_status}.",
        }

    skipped_conflict_count = 0
    if payload.approval_status == "REJECTED":
        unique_hashes = list(
            dict.fromkeys(str(cand.get("content_hash") or "") for cand in candidates)
        )
        rej_res = await db.execute(
            text(
                """
                SELECT DISTINCT content_hash
                FROM app.sales_submissions
                WHERE approval_status = 'REJECTED'
                  AND content_hash = ANY(CAST(:hashes AS text[]))
                """
            ),
            {"hashes": unique_hashes},
        )
        seen_rejected_hashes = {
            str(row.get("content_hash") or "") for row in rej_res.mappings().all()
        }
        updatable_ids: list[int] = []
        for cand in candidates:
            c_hash = str(cand.get("content_hash") or "")
            if c_hash in seen_rejected_hashes:
                skipped_conflict_count += 1
            else:
                seen_rejected_hashes.add(c_hash)
                updatable_ids.append(int(cand["id"]))
    else:
        updatable_ids = [int(cand["id"]) for cand in candidates]

    updated_count = 0
    if updatable_ids:
        try:
            upd_res = await db.execute(
                text(
                    """
                    UPDATE app.sales_submissions
                    SET approval_status = :approval_status,
                        approved_by = :approved_by
                    WHERE id = ANY(CAST(:updatable_ids AS bigint[]))
                      AND approval_status = 'PENDING'
                    RETURNING id
                    """
                ),
                {
                    "updatable_ids": updatable_ids,
                    "approval_status": payload.approval_status,
                    "approved_by": payload.approved_by,
                },
            )
            updated_count = len(upd_res.mappings().all())
            await db.commit()
        except IntegrityError:
            await db.rollback()
            nested_ctx = getattr(db, "begin_nested", None)
            for record_id in updatable_ids:
                ctx = nested_ctx() if callable(nested_ctx) else nullcontext()
                try:
                    async with ctx:
                        single_res = await db.execute(
                            text(
                                """
                                UPDATE app.sales_submissions
                                SET approval_status = :approval_status,
                                    approved_by = :approved_by
                                WHERE id = :record_id
                                  AND approval_status = 'PENDING'
                                RETURNING id
                                """
                            ),
                            {
                                "record_id": record_id,
                                "approval_status": payload.approval_status,
                                "approved_by": payload.approved_by,
                            },
                        )
                        if single_res.mappings().first():
                            updated_count += 1
                except IntegrityError:
                    skipped_conflict_count += 1
            await db.commit()

    msg = f"{updated_count} transaction(s) marked as {payload.approval_status}."
    if skipped_conflict_count:
        msg += (
            f" {skipped_conflict_count} skipped due to REJECTED content_hash conflict."
        )
    return {
        "updated_count": updated_count,
        "skipped_conflict_count": skipped_conflict_count,
        "approval_status": payload.approval_status,
        "message": msg,
    }


_MONTH_ABBR_ID = {
    1: "Jan",
    2: "Feb",
    3: "Mar",
    4: "Apr",
    5: "Mei",
    6: "Jun",
    7: "Jul",
    8: "Agt",
    9: "Sep",
    10: "Okt",
    11: "Nov",
    12: "Des",
}


def _format_short_date_id(value: Any) -> str:
    """Format a date/string into short Indonesian label like '14 Sep' or '5 Okt'."""
    if isinstance(value, datetime):
        d = value.date()
    elif isinstance(value, date):
        d = value
    else:
        try:
            d = date.fromisoformat(str(value)[:10])
        except ValueError:
            return str(value or "")
    return f"{d.day} {_MONTH_ABBR_ID.get(d.month, '')}".strip()


async def _fetch_channel_and_stock_dashboard_extras(
    db: AsyncSession,
    effective_kota: str | None,
    start_date: date | None,
    end_date: date | None,
    active_kanal: str | None,
) -> dict[str, Any]:
    """Fetch channel summary, channel trend, filtered Gold overrides from mart.*, plus live low-stock alerts."""
    channel_summary: list[dict[str, Any]] = []
    channel_trend: list[dict[str, Any]] = []
    low_stock_alerts: list[dict[str, Any]] = []
    filtered_override: dict[str, Any] | None = None

    has_date_filter = start_date is not None or end_date is not None
    conds: list[str] = []
    params: dict[str, Any] = {}
    if effective_kota:
        conds.append("LOWER(kota) = LOWER(:kota)")
        params["kota"] = effective_kota
    if start_date is not None:
        conds.append("tanggal >= :start_date")
        params["start_date"] = start_date
    if end_date is not None:
        conds.append("tanggal <= :end_date")
        params["end_date"] = end_date
    where_sql = ("WHERE " + " AND ".join(conds)) if conds else ""

    use_daily_trend = (
        start_date is not None
        and end_date is not None
        and 0 <= (end_date - start_date).days <= 31
    )
    bucket_expr = "tanggal" if use_daily_trend else "DATE_TRUNC('week', tanggal)::date"

    try:
        if not effective_kota and not has_date_filter:
            ch_res = await db.execute(
                text(
                    """
                    SELECT
                        kanal,
                        total_transaksi,
                        total_unit,
                        total_omzet,
                        kontribusi_persen
                    FROM mart.channel_sales
                    ORDER BY total_omzet DESC
                    """
                )
            )
            ch_rows = [dict(r) for r in ch_res.mappings().all()]
            ch_grand = sum(float(r.get("total_omzet") or 0) for r in ch_rows)
            channel_summary = [
                {
                    "kanal": str(r.get("kanal") or "unknown"),
                    "total_transaksi": int(r.get("total_transaksi") or 0),
                    "total_unit": int(r.get("total_unit") or 0),
                    "total_omzet": float(r.get("total_omzet") or 0),
                    "kontribusi_persen": (
                        round(float(r["kontribusi_persen"]), 2)
                        if r.get("kontribusi_persen") is not None
                        else (
                            round((float(r.get("total_omzet") or 0) / ch_grand) * 100.0, 2)
                            if ch_grand > 0
                            else 0.0
                        )
                    ),
                }
                for r in ch_rows
            ]
        else:
            ch_res = await db.execute(
                text(
                    f"""
                    SELECT
                        kanal,
                        COALESCE(SUM(total_transaksi), 0)::bigint AS total_transaksi,
                        COALESCE(SUM(unit), 0)::bigint AS total_unit,
                        COALESCE(SUM(omzet), 0)::numeric AS total_omzet
                    FROM mart.gold_omzet_kanal_harian
                    {where_sql}
                    GROUP BY kanal
                    ORDER BY total_omzet DESC
                    """
                ),
                params,
            )
            ch_rows = [dict(r) for r in ch_res.mappings().all()]
            ch_grand = sum(float(r.get("total_omzet") or 0) for r in ch_rows)
            channel_summary = [
                {
                    "kanal": str(r.get("kanal") or "unknown"),
                    "total_transaksi": int(r.get("total_transaksi") or 0),
                    "total_unit": int(r.get("total_unit") or 0),
                    "total_omzet": float(r.get("total_omzet") or 0),
                    "kontribusi_persen": (
                        round((float(r.get("total_omzet") or 0) / ch_grand) * 100.0, 2)
                        if ch_grand > 0
                        else 0.0
                    ),
                }
                for r in ch_rows
            ]

        trend_res = await db.execute(
            text(
                f"""
                SELECT
                    {bucket_expr} AS period_start,
                    COALESCE(SUM(omzet) FILTER (WHERE kanal = 'toko'), 0)::numeric AS toko,
                    COALESCE(SUM(omzet) FILTER (WHERE kanal = 'marketplace'), 0)::numeric AS marketplace,
                    COALESCE(SUM(omzet) FILTER (WHERE kanal = 'web'), 0)::numeric AS web,
                    COALESCE(SUM(omzet), 0)::numeric AS total
                FROM mart.gold_omzet_kanal_harian
                {where_sql}
                GROUP BY 1
                ORDER BY 1 ASC
                """
            ),
            params,
        )
        for r in trend_res.mappings().all():
            ps = r.get("period_start")
            channel_trend.append(
                {
                    "period_start": ps.isoformat() if isinstance(ps, (date, datetime)) else str(ps or ""),
                    "label": _format_short_date_id(ps),
                    "toko": float(r.get("toko") or 0),
                    "marketplace": float(r.get("marketplace") or 0),
                    "web": float(r.get("web") or 0),
                    "total": float(r.get("total") or 0),
                }
            )

        if active_kanal or has_date_filter:
            ov_conds = list(conds)
            ov_params = dict(params)
            if active_kanal:
                ov_conds.append("kanal = :active_kanal")
                ov_params["active_kanal"] = active_kanal
            ov_where = ("WHERE " + " AND ".join(ov_conds)) if ov_conds else ""

            k_kpi_res = await db.execute(
                text(
                    f"""
                    SELECT
                        COALESCE(SUM(total_transaksi), 0)::bigint AS total_transaksi,
                        COALESCE(SUM(unit), 0)::bigint AS total_unit,
                        COALESCE(SUM(omzet), 0)::numeric AS total_omzet
                    FROM mart.gold_omzet_kanal_harian
                    {ov_where}
                    """
                ),
                ov_params,
            )
            k_kpi = dict(k_kpi_res.mappings().first() or {})
            k_omzet = float(k_kpi.get("total_omzet") or 0)
            k_trx = int(k_kpi.get("total_transaksi") or 0)
            k_unit = int(k_kpi.get("total_unit") or 0)

            if active_kanal or k_trx > 0:
                k_reg_res = await db.execute(
                    text(
                        f"""
                        SELECT
                            kota,
                            COALESCE(SUM(total_transaksi), 0)::bigint AS total_transaksi,
                            COALESCE(SUM(unit), 0)::bigint AS total_unit,
                            COALESCE(SUM(omzet), 0)::numeric AS total_omzet
                        FROM mart.gold_omzet_kanal_harian
                        {ov_where}
                        GROUP BY kota
                        ORDER BY total_omzet DESC
                        """
                    ),
                    ov_params,
                )
                k_prod_res = await db.execute(
                    text(
                        f"""
                        SELECT
                            produk,
                            COALESCE(SUM(total_transaksi), 0)::bigint AS total_transaksi,
                            COALESCE(SUM(unit), 0)::bigint AS total_unit,
                            COALESCE(SUM(omzet), 0)::numeric AS total_omzet
                        FROM mart.gold_omzet_kanal_harian
                        {ov_where}
                        GROUP BY produk
                        ORDER BY total_omzet DESC
                        LIMIT 100
                        """
                    ),
                    ov_params,
                )
                k_daily_res = await db.execute(
                    text(
                        f"""
                        SELECT
                            tanggal,
                            kota,
                            produk,
                            COALESCE(SUM(unit), 0)::int AS unit,
                            COALESCE(SUM(omzet), 0)::numeric AS omzet
                        FROM mart.gold_omzet_kanal_harian
                        {ov_where}
                        GROUP BY tanggal, kota, produk
                        ORDER BY tanggal DESC, omzet DESC
                        LIMIT 500
                        """
                    ),
                    ov_params,
                )
                filtered_override = {
                    "total_omzet": k_omzet,
                    "total_unit": k_unit,
                    "total_transaksi": k_trx,
                    "avg_order_value": round(k_omzet / k_trx, 2) if k_trx > 0 else 0.0,
                    "regional_performance": [
                        {
                            "kota": str(r["kota"]),
                            "total_transaksi": int(r["total_transaksi"] or 0),
                            "total_unit": int(r["total_unit"] or 0),
                            "total_omzet": float(r["total_omzet"] or 0),
                        }
                        for r in k_reg_res.mappings().all()
                    ],
                    "product_performance": [
                        {
                            "produk": str(r["produk"]),
                            "total_transaksi": int(r["total_transaksi"] or 0),
                            "total_unit": int(r["total_unit"] or 0),
                            "total_omzet": float(r["total_omzet"] or 0),
                        }
                        for r in k_prod_res.mappings().all()
                    ],
                    "daily_omzet": [_serialize_row(dict(r)) for r in k_daily_res.mappings().all()],
                }
    except SQLAlchemyError as exc:
        logger.debug("Mart channel analytics query skipped: %s", exc)
        await db.rollback()

    try:
        stock_params: dict[str, Any] = {}
        stock_kota_where = ""
        if effective_kota:
            stock_kota_where = "AND LOWER(kota) = LOWER(:kota)"
            stock_params["kota"] = effective_kota
        stock_res = await db.execute(
            text(
                f"""
                SELECT id, name, seller_name, kota, category, stock, price
                FROM app.shop_products
                WHERE is_active = TRUE AND stock <= 5
                {stock_kota_where}
                ORDER BY stock ASC, sold_count DESC, name ASC
                LIMIT 10
                """
            ),
            stock_params,
        )
        low_stock_alerts = [
            {
                "id": str(r["id"]),
                "name": str(r["name"]),
                "seller_name": str(r["seller_name"]),
                "kota": str(r["kota"]),
                "category": str(r["category"]),
                "stock": int(r["stock"] or 0),
                "price": int(r["price"] or 0),
            }
            for r in stock_res.mappings().all()
        ]
    except SQLAlchemyError as exc:
        logger.debug("Low stock alerts query skipped: %s", exc)
        await db.rollback()

    return {
        "channel_summary": channel_summary,
        "channel_trend": channel_trend,
        "low_stock_alerts": low_stock_alerts,
        "filtered_override": filtered_override,
    }


async def get_dashboard_data(
    db: AsyncSession,
    scope_param: str,
    user_scope: UserScope,
    start_date: date | None = None,
    end_date: date | None = None,
    kota: str | None = None,
    kanal: str | None = None,
) -> dict[str, Any]:
    """Query mart serving tables matching 03_initial_tables.sql filtered by UserScope."""
    effective_kota = user_scope.effective_branch or (
        normalize_city(kota) if kota and kota.strip().upper() != "ALL" else None
    )
    active_kanal = kanal.strip().lower() if kanal and kanal.strip() and kanal.strip().upper() != "ALL" else None
    has_date_filter = start_date is not None or end_date is not None

    executive_kpi: list[dict[str, Any]] = []
    regional_sales: list[dict[str, Any]] = []
    product_sales: list[dict[str, Any]] = []
    regional_performance: list[dict[str, Any]] = []
    product_performance: list[dict[str, Any]] = []
    daily_omzet: list[dict[str, Any]] = []

    # 1. mart.executive_kpi (single-row global KPI snapshot)
    if user_scope.is_all_branches and not effective_kota:
        try:
            kpi_res = await db.execute(
                text(
                    """
                    SELECT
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
                    FROM mart.executive_kpi
                    ORDER BY id ASC
                    """
                )
            )
            executive_kpi = [_serialize_row(dict(r)) for r in kpi_res.mappings().all()]
        except SQLAlchemyError as exc:
            logger.debug("mart.executive_kpi query skipped: %s", exc)
            await db.rollback()

    # 2. mart.regional_sales (per-kota summary table)
    reg_params: dict[str, Any] = {}
    reg_where = ""
    if effective_kota:
        reg_where = "WHERE LOWER(kota) = LOWER(:kota)"
        reg_params["kota"] = effective_kota

    try:
        reg_res = await db.execute(
            text(
                f"""
                SELECT
                    kota,
                    total_transaksi,
                    total_unit,
                    total_omzet,
                    avg_order_value,
                    kontribusi_persen,
                    last_transaction_date,
                    updated_at
                FROM mart.regional_sales
                {reg_where}
                ORDER BY total_omzet DESC
                """
            ),
            reg_params,
        )
        regional_sales = [_serialize_row(dict(r)) for r in reg_res.mappings().all()]
    except SQLAlchemyError as exc:
        logger.debug("mart.regional_sales query skipped: %s", exc)
        await db.rollback()

    # 3. mart.product_sales (per-produk summary table; global scope only)
    if not effective_kota:
        try:
            prod_res = await db.execute(
                text(
                    """
                    SELECT
                        produk,
                        total_transaksi,
                        total_unit,
                        total_omzet,
                        avg_harga_satuan,
                        kontribusi_persen,
                        updated_at
                    FROM mart.product_sales
                    ORDER BY total_omzet DESC
                    LIMIT 100
                    """
                )
            )
            product_sales = [_serialize_row(dict(r)) for r in prod_res.mappings().all()]
        except SQLAlchemyError as exc:
            logger.debug("mart.product_sales query skipped: %s", exc)
            await db.rollback()

    # 4. mart.gold_omzet_harian (daily city x product table — supports date + kota filters)
    gold_conditions: list[str] = []
    gold_params: dict[str, Any] = {}
    if effective_kota:
        gold_conditions.append("LOWER(kota) = LOWER(:kota)")
        gold_params["kota"] = effective_kota
    if start_date:
        gold_conditions.append("tanggal >= :start_date")
        gold_params["start_date"] = start_date
    if end_date:
        gold_conditions.append("tanggal <= :end_date")
        gold_params["end_date"] = end_date
    gold_where = f"WHERE {' AND '.join(gold_conditions)}" if gold_conditions else ""

    try:
        gold_res = await db.execute(
            text(
                f"""
                SELECT tanggal, kota, produk, unit, omzet
                FROM mart.gold_omzet_harian
                {gold_where}
                ORDER BY tanggal DESC, omzet DESC
                LIMIT 500
                """
            ),
            gold_params,
        )
        daily_omzet = [_serialize_row(dict(r)) for r in gold_res.mappings().all()]

        if has_date_filter:
            # Date-filtered regional breakdown from gold_omzet_harian
            gold_reg_res = await db.execute(
                text(
                    f"""
                    SELECT
                        kota,
                        COUNT(*) AS total_transaksi,
                        COALESCE(SUM(unit), 0) AS total_unit,
                        COALESCE(SUM(omzet), 0) AS total_omzet
                    FROM mart.gold_omzet_harian
                    {gold_where}
                    GROUP BY kota
                    ORDER BY total_omzet DESC
                    """
                ),
                gold_params,
            )
            regional_performance = [
                {
                    "kota": r["kota"],
                    "total_transaksi": int(r["total_transaksi"] or 0),
                    "total_unit": int(r["total_unit"] or 0),
                    "total_omzet": float(r["total_omzet"] or 0),
                }
                for r in gold_reg_res.mappings().all()
            ]

        if has_date_filter or effective_kota:
            # Date-filtered or branch-scoped product breakdown from gold_omzet_harian
            gold_prod_res = await db.execute(
                text(
                    f"""
                    SELECT
                        produk,
                        COUNT(*) AS total_transaksi,
                        COALESCE(SUM(unit), 0) AS total_unit,
                        COALESCE(SUM(omzet), 0) AS total_omzet
                    FROM mart.gold_omzet_harian
                    {gold_where}
                    GROUP BY produk
                    ORDER BY total_omzet DESC
                    LIMIT 100
                    """
                ),
                gold_params,
            )
            product_performance = [
                {
                    "produk": r["produk"],
                    "total_transaksi": int(r["total_transaksi"] or 0),
                    "total_unit": int(r["total_unit"] or 0),
                    "total_omzet": float(r["total_omzet"] or 0),
                }
                for r in gold_prod_res.mappings().all()
            ]
    except SQLAlchemyError as exc:
        logger.debug("mart.gold_omzet_harian query skipped: %s", exc)
        await db.rollback()

    # Use pre-aggregated mart tables when no date range filter is applied
    if not has_date_filter:
        regional_performance = [
            {
                "kota": r["kota"],
                "total_transaksi": int(r.get("total_transaksi") or 0),
                "total_unit": int(r.get("total_unit") or 0),
                "total_omzet": float(r.get("total_omzet") or 0),
            }
            for r in regional_sales
        ]
        if not effective_kota:
            product_performance = [
                {
                    "produk": r["produk"],
                    "total_transaksi": int(r.get("total_transaksi") or 0),
                    "total_unit": int(r.get("total_unit") or 0),
                    "total_omzet": float(r.get("total_omzet") or 0),
                }
                for r in product_sales
            ]

    # Compute KPI totals
    last_updated_at: str | None = None
    if not has_date_filter and executive_kpi:
        kpi_row = executive_kpi[0]
        total_omzet = float(kpi_row.get("total_omzet") or 0)
        total_unit = int(kpi_row.get("total_unit") or 0)
        total_transaksi = int(kpi_row.get("total_transaksi") or 0)
        avg_order_value = float(kpi_row.get("avg_order_value") or 0)
        last_updated_at = kpi_row.get("updated_at")
    elif not has_date_filter and regional_sales:
        total_omzet = sum(float(r.get("total_omzet") or 0) for r in regional_sales)
        total_unit = sum(int(r.get("total_unit") or 0) for r in regional_sales)
        total_transaksi = sum(int(r.get("total_transaksi") or 0) for r in regional_sales)
        avg_order_value = (
            round(total_omzet / total_transaksi, 2) if total_transaksi > 0 else 0.0
        )
        last_updated_at = max(
            (str(r["updated_at"]) for r in regional_sales if r.get("updated_at")),
            default=None,
        )
    else:
        total_omzet = sum(float(r.get("omzet") or 0) for r in daily_omzet)
        total_unit = sum(int(r.get("unit") or 0) for r in daily_omzet)
        total_transaksi = len(daily_omzet)
        avg_order_value = (
            round(total_omzet / total_transaksi, 2) if total_transaksi > 0 else 0.0
        )

    extras = await _fetch_channel_and_stock_dashboard_extras(
        db=db,
        effective_kota=effective_kota,
        start_date=start_date,
        end_date=end_date,
        active_kanal=active_kanal,
    )
    filtered_override = extras.get("filtered_override")
    if (active_kanal or has_date_filter) and filtered_override is not None:
        total_omzet = float(filtered_override["total_omzet"])
        total_unit = int(filtered_override["total_unit"])
        total_transaksi = int(filtered_override["total_transaksi"])
        avg_order_value = float(filtered_override["avg_order_value"])
        regional_performance = filtered_override["regional_performance"]
        product_performance = filtered_override["product_performance"]
        daily_omzet = filtered_override["daily_omzet"]

    kpi_summary = {
        "total_omzet": total_omzet,
        "total_unit": total_unit,
        "total_transaksi": total_transaksi,
        "avg_order_value": avg_order_value,
    }

    return {
        "scope": scope_param,
        "branch_id": effective_kota or "ALL",
        "total_omzet": total_omzet,
        "total_unit": total_unit,
        "total_transaksi": total_transaksi,
        "avg_order_value": avg_order_value,
        "last_updated_at": last_updated_at,
        "kpi": kpi_summary,
        "regional_performance": regional_performance,
        "product_performance": product_performance,
        "executive_kpi": executive_kpi,
        "regional_sales": regional_sales,
        "product_sales": product_sales,
        "daily_omzet": daily_omzet,
        "summary": {
            **kpi_summary,
            "record_count": len(daily_omzet),
        },
        "channel_summary": extras["channel_summary"],
        "channel_trend": extras["channel_trend"],
        "low_stock_alerts": extras["low_stock_alerts"],
        "active_kanal": active_kanal,
    }


async def check_pipeline_health(
    db: AsyncSession, default_max_age_hours: int
) -> dict[str, Any]:
    """Verify Postgres connectivity and app.freshness SLA + DQ status (!= 'gagal')."""
    now = datetime.now(timezone.utc)
    await db.execute(text("SELECT 1"))

    res = await db.execute(
        text(
            """
            SELECT
                tabel,
                last_loaded_at,
                last_data_date,
                max_age_hours,
                row_count,
                dq_status,
                GREATEST(
                    0.0,
                    ROUND((EXTRACT(EPOCH FROM (now() - last_loaded_at)) / 3600.0)::numeric, 2)
                )::double precision AS age_hours,
                (
                    now() - last_loaded_at
                    <= make_interval(
                        hours => LEAST(COALESCE(max_age_hours, :default_max_age), :default_max_age)
                    )
                ) AS age_within_sla,
                (LOWER(TRIM(dq_status)) != 'gagal') AS dq_ok
            FROM app.freshness
            ORDER BY tabel ASC
            """
        ),
        {"default_max_age": default_max_age_hours},
    )
    rows = res.mappings().all()

    freshness_items: list[FreshnessTableStatus] = []
    gold_item: FreshnessTableStatus | None = None
    all_ok = len(rows) > 0

    for row in rows:
        loaded_at: datetime = row["last_loaded_at"]
        if loaded_at.tzinfo is None:
            loaded_at = loaded_at.replace(tzinfo=timezone.utc)

        table_ok = bool(row["age_within_sla"]) and bool(row["dq_ok"])
        if not table_ok:
            all_ok = False

        item = FreshnessTableStatus(
            tabel=str(row["tabel"]),
            last_loaded_at=loaded_at,
            last_data_date=row["last_data_date"],
            max_age_hours=int(row["max_age_hours"] or default_max_age_hours),
            row_count=int(row["row_count"] or 0),
            dq_status=str(row["dq_status"]),
            age_hours=float(row["age_hours"] or 0.0),
            within_sla=table_ok,
        )
        freshness_items.append(item)
        if item.tabel == "gold_omzet_harian":
            gold_item = item

    if gold_item is None:
        all_ok = False

    primary_item = gold_item or (freshness_items[0] if freshness_items else None)

    detail: str | None = None
    if not rows:
        detail = "No freshness records found in app.freshness."
    elif gold_item is None:
        detail = "Required freshness entry 'gold_omzet_harian' is missing in app.freshness."
    elif not all_ok:
        failed_tables = [f.tabel for f in freshness_items if not f.within_sla]
        detail = (
            "Pipeline SLA or Data Quality check failed for table(s): "
            f"{', '.join(failed_tables)}."
        )

    return {
        "status": "healthy" if all_ok else "degraded",
        "database": "connected",
        "within_sla": all_ok,
        "dq_status": primary_item.dq_status if primary_item else "unknown",
        "last_loaded_at": primary_item.last_loaded_at if primary_item else None,
        "age_hours": primary_item.age_hours if primary_item else None,
        "max_age_hours": primary_item.max_age_hours if primary_item else default_max_age_hours,
        "freshness": freshness_items,
        "checked_at": now,
        "detail": detail,
    }

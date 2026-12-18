import csv
from datetime import datetime, timezone
import io
import uuid

from fastapi import APIRouter, Depends, File, HTTPException, Query, UploadFile, status
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import settings
from app.core.database import get_db
from app.core.security import UserScope, get_current_user_scope
from app.models.schemas import (
    CsvIngestResponse,
    CsvRowError,
    TransactionIngestRequest,
    TransactionIngestResponse,
)
from app.services import sales_service
from app.services.shop_service import send_division_notification

router = APIRouter(prefix="/api/v1/ingest", tags=["Ingest"])

REQUIRED_CSV_COLUMNS = {"tanggal", "kota", "produk", "qty", "harga_satuan"}


@router.post(
    "/transaction",
    response_model=TransactionIngestResponse,
    status_code=status.HTTP_201_CREATED,
)
async def ingest_transaction(
    payload: TransactionIngestRequest,
    user_scope: UserScope = Depends(get_current_user_scope),
    db: AsyncSession = Depends(get_db),
) -> TransactionIngestResponse:
    """Validate and insert a single sales transaction as PENDING."""
    if not user_scope.can_ingest:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail=f"Role '{user_scope.scope}' is not permitted to ingest transactions.",
        )

    if not user_scope.matches_branch(payload.kota):
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail=(
                f"Cross-branch ingest denied: role '{user_scope.scope}' is restricted "
                f"to branch '{user_scope.effective_branch}', cannot ingest for '{payload.kota}'."
            ),
        )

    row = await sales_service.insert_transaction(db, payload)
    if str(row.get("approval_status") or "").upper() == "PENDING":
        await send_division_notification(
            "pending_submission",
            {
                "mode": "single",
                "batch_id": str(row.get("batch_id") or ""),
                "count": 1,
                "trx_id": row["trx_id"],
                "kota": payload.kota,
                "produk": payload.produk,
                "kanal": payload.kanal,
            },
        )
    return TransactionIngestResponse(
        id=row["id"],
        trx_id=row["trx_id"],
        approval_status=row["approval_status"],
        ingested_at=row["ingested_at"],
        message="Transaction ingested and queued for approval.",
    )


@router.post(
    "/csv",
    response_model=CsvIngestResponse,
    status_code=status.HTTP_201_CREATED,
)
async def ingest_csv(
    file: UploadFile = File(...),
    trigger_airflow: bool = Query(
        default=False,
        description="Optionally trigger Airflow ad-hoc CSV ingest DAG after upload.",
    ),
    user_scope: UserScope = Depends(get_current_user_scope),
    db: AsyncSession = Depends(get_db),
) -> CsvIngestResponse:
    """Parse a CSV upload and batch-insert rows into app.sales_submissions as PENDING."""
    if not user_scope.can_ingest:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail=f"Role '{user_scope.scope}' is not permitted to upload CSV batches.",
        )

    if not file.filename or not file.filename.lower().endswith(".csv"):
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Uploaded file must have a .csv extension.",
        )

    max_bytes = settings.MAX_CSV_UPLOAD_MB * 1024 * 1024
    raw_bytes = await file.read(max_bytes + 1)
    if len(raw_bytes) > max_bytes:
        raise HTTPException(
            status_code=getattr(status, "HTTP_413_CONTENT_TOO_LARGE", 413),
            detail=f"CSV file exceeds maximum size of {settings.MAX_CSV_UPLOAD_MB} MB.",
        )
    if not raw_bytes:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Uploaded CSV file is empty.",
        )

    try:
        decoded = raw_bytes.decode("utf-8-sig")
    except UnicodeDecodeError as exc:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="CSV file must be UTF-8 encoded.",
        ) from exc

    reader = csv.DictReader(io.StringIO(decoded))
    if not reader.fieldnames:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="CSV header row is missing.",
        )

    normalized_headers = {h.strip().lower() for h in reader.fieldnames if h}
    missing = REQUIRED_CSV_COLUMNS - normalized_headers
    if missing:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=f"Missing required CSV columns: {', '.join(sorted(missing))}",
        )

    batch_id = (
        f"CSV-{datetime.now(timezone.utc).strftime('%Y%m%d%H%M%S')}-"
        f"{uuid.uuid4().hex[:6].upper()}"
    )
    valid_rows: list[dict] = []
    errors: list[CsvRowError] = []
    total_rows = 0

    for row_idx, raw_row in enumerate(reader, start=2):
        total_rows += 1
        cleaned = {
            (k.strip().lower() if k else ""): (v.strip() if isinstance(v, str) else "")
            for k, v in raw_row.items()
        }
        try:
            validated = TransactionIngestRequest(
                trx_id=cleaned.get("trx_id") or None,
                tanggal=cleaned.get("tanggal", ""),
                kota=cleaned.get("kota", ""),
                produk=cleaned.get("produk", ""),
                qty=int(cleaned.get("qty", "")),
                harga_satuan=cleaned.get("harga_satuan", ""),
                kanal=cleaned.get("kanal") or "csv",
                source_system="csv_upload",
            )
        except Exception as exc:
            errors.append(CsvRowError(row=row_idx, reason=str(exc)))
            continue

        if not user_scope.matches_branch(validated.kota):
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail=(
                    f"Cross-branch CSV ingest denied at row {row_idx}: role "
                    f"'{user_scope.scope}' is restricted to branch "
                    f"'{user_scope.effective_branch}', found kota '{validated.kota}'."
                ),
            )

        valid_rows.append(
            {
                "baris": row_idx,
                "trx_id": validated.trx_id,
                "tanggal": validated.tanggal.isoformat(),
                "kota": validated.kota,
                "produk": validated.produk,
                "qty": str(validated.qty),
                "harga_satuan": str(validated.harga_satuan),
                "kanal": validated.kanal,
            }
        )

    inserted_count, skipped_dup_count = await sales_service.batch_insert_csv_rows(
        db, batch_id, valid_rows
    )
    total_skipped = len(errors) + skipped_dup_count

    airflow_triggered = False
    dag_run_id = None
    if trigger_airflow and inserted_count > 0:
        airflow_triggered, dag_run_id = await sales_service.trigger_airflow_adhoc_dag(
            batch_id=batch_id,
            row_count=inserted_count,
        )

    if inserted_count > 0:
        kotas = sorted({str(r["kota"]) for r in valid_rows if r.get("kota")})
        kanals = sorted({str(r["kanal"]) for r in valid_rows if r.get("kanal")})
        kota_summary = ", ".join(kotas[:3]) + (f" (+{len(kotas) - 3})" if len(kotas) > 3 else "")
        await send_division_notification(
            "pending_submission",
            {
                "mode": "csv",
                "batch_id": batch_id,
                "count": inserted_count,
                "trx_id": "",
                "kota": kota_summary,
                "produk": f"{inserted_count} baris CSV",
                "kanal": ", ".join(kanals) if kanals else "csv",
            },
        )

    return CsvIngestResponse(
        batch_id=batch_id,
        inserted_count=inserted_count,
        skipped_count=total_skipped,
        total_rows=total_rows,
        errors=errors[:50],
        airflow_triggered=airflow_triggered,
        airflow_dag_run_id=dag_run_id,
        message=(
            f"Batch {batch_id} processed: {inserted_count} inserted, "
            f"{total_skipped} skipped."
        ),
    )

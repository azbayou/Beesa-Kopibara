from datetime import date, datetime
from decimal import Decimal
from typing import Any, Literal

from pydantic import BaseModel, Field, field_validator


def _parse_flexible_date(value: Any) -> date:
    """Parse ISO (YYYY-MM-DD) or DD/MM/YYYY date strings into a date object."""
    if isinstance(value, date) and not isinstance(value, datetime):
        return value
    if isinstance(value, datetime):
        return value.date()
    if isinstance(value, str):
        raw = value.strip()
        for fmt in ("%Y-%m-%d", "%d/%m/%Y", "%d-%m-%Y"):
            try:
                return datetime.strptime(raw, fmt).date()
            except ValueError:
                continue
    raise ValueError(
        f"Invalid date format '{value}'. Expected YYYY-MM-DD or DD/MM/YYYY."
    )


class TransactionIngestRequest(BaseModel):
    """Payload for single operational transaction ingestion."""

    trx_id: str | None = Field(
        default=None,
        description="Optional transaction ID; auto-generated if omitted.",
    )
    tanggal: date
    kota: str = Field(..., min_length=1, max_length=100)
    produk: str = Field(..., min_length=1, max_length=150)
    qty: int = Field(..., gt=0, le=1000)
    harga_satuan: Decimal = Field(..., gt=0)
    kanal: str = Field(default="direct", min_length=1, max_length=50)
    source_system: str = Field(default="manual", min_length=1, max_length=50)

    @field_validator("tanggal", mode="before")
    @classmethod
    def validate_tanggal(cls, value: Any) -> date:
        return _parse_flexible_date(value)

    @field_validator("kota", "produk", "kanal", "source_system", mode="before")
    @classmethod
    def strip_text(cls, value: Any) -> Any:
        return value.strip() if isinstance(value, str) else value


class TransactionIngestResponse(BaseModel):
    """Response returned after ingesting a single transaction."""

    id: int
    trx_id: str
    approval_status: str
    ingested_at: datetime
    message: str


class CsvRowError(BaseModel):
    """Details of a single invalid CSV row skipped during batch ingest."""

    row: int
    reason: str


class CsvIngestResponse(BaseModel):
    """Response returned after batch CSV ingestion."""

    batch_id: str
    inserted_count: int
    skipped_count: int
    total_rows: int
    errors: list[CsvRowError] = Field(default_factory=list)
    airflow_triggered: bool = False
    airflow_dag_run_id: str | None = None
    message: str


class ApprovalItem(BaseModel):
    """Single row from app.sales_submissions in the approval queue."""

    id: int
    batch_id: str | None = None
    baris: int | None = None
    trx_id: str | None = None
    tanggal: str | None = None
    kota: str | None = None
    produk: str | None = None
    qty: str | None = None
    harga_satuan: str | None = None
    kanal: str | None = None
    source_system: str
    approval_status: str
    approved_by: str | None = None
    ingested_at: datetime


class ApprovalListResponse(BaseModel):
    """Paginated list of transactions for approval review."""

    items: list[ApprovalItem]
    total: int
    limit: int
    offset: int


class ApprovalUpdateRequest(BaseModel):
    """Payload to approve or reject a sales submission."""

    approval_status: Literal["APPROVED", "REJECTED"]
    approved_by: str = Field(..., min_length=1, max_length=100)

    @field_validator("approved_by", mode="before")
    @classmethod
    def strip_approved_by(cls, value: Any) -> Any:
        return value.strip() if isinstance(value, str) else value


class ApprovalUpdateResponse(BaseModel):
    """Response returned after updating a transaction's approval status."""

    id: int
    trx_id: str | None = None
    approval_status: str
    approved_by: str
    message: str


class BulkApprovalRequest(BaseModel):
    """Payload to bulk approve or reject PENDING sales submissions."""

    approval_status: Literal["APPROVED", "REJECTED"]
    approved_by: str = Field(..., min_length=1, max_length=100)
    record_ids: list[int] | None = None
    batch_id: str | None = Field(default=None, max_length=100)
    apply_to_all_pending: bool = False

    @field_validator("approved_by", "batch_id", mode="before")
    @classmethod
    def strip_optional_text(cls, value: Any) -> Any:
        return value.strip() if isinstance(value, str) else value


class BulkApprovalResponse(BaseModel):
    """Response returned after bulk updating pending sales submissions."""

    updated_count: int
    skipped_conflict_count: int = 0
    approval_status: str
    message: str


class RegionalPerformanceRow(BaseModel):
    """Aggregated regional sales metrics per city."""

    kota: str
    total_transaksi: int
    total_unit: int
    total_omzet: float


class ProductPerformanceRow(BaseModel):
    """Aggregated product sales metrics."""

    produk: str
    total_transaksi: int
    total_unit: int
    total_omzet: float


class DashboardResponse(BaseModel):
    """Aggregated serving-layer metrics scoped to the caller."""

    scope: str
    branch_id: str
    total_omzet: float = 0.0
    total_unit: int = 0
    total_transaksi: int = 0
    avg_order_value: float = 0.0
    last_updated_at: str | None = None
    kpi: dict[str, Any] = Field(default_factory=dict)
    regional_performance: list[RegionalPerformanceRow] = Field(default_factory=list)
    product_performance: list[ProductPerformanceRow] = Field(default_factory=list)
    executive_kpi: list[dict[str, Any]] = Field(default_factory=list)
    regional_sales: list[dict[str, Any]] = Field(default_factory=list)
    product_sales: list[dict[str, Any]] = Field(default_factory=list)
    daily_omzet: list[dict[str, Any]] = Field(default_factory=list)
    summary: dict[str, Any] = Field(default_factory=dict)
    channel_summary: list[dict[str, Any]] = Field(default_factory=list)
    channel_trend: list[dict[str, Any]] = Field(default_factory=list)
    low_stock_alerts: list[dict[str, Any]] = Field(default_factory=list)
    active_kanal: str | None = None


class FreshnessTableStatus(BaseModel):
    """Freshness and DQ status for a single tracked table in app.freshness."""

    tabel: str
    last_loaded_at: datetime
    last_data_date: date | None = None
    max_age_hours: int
    row_count: int
    dq_status: str
    age_hours: float
    within_sla: bool


class PipelineHealthResponse(BaseModel):
    """Health check response consumed by Uptime Kuma and Ops Dashboard."""

    status: Literal["healthy", "degraded", "unhealthy"]
    database: str
    within_sla: bool
    dq_status: str | None = None
    last_loaded_at: datetime | None = None
    age_hours: float | None = None
    max_age_hours: int
    freshness: list[FreshnessTableStatus] = Field(default_factory=list)
    checked_at: datetime
    detail: str | None = None

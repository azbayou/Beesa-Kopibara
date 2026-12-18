from datetime import datetime, timezone
import logging

from fastapi import APIRouter, Depends, status
from fastapi.responses import JSONResponse
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import settings
from app.core.database import get_db
from app.models.schemas import PipelineHealthResponse
from app.services import sales_service

logger = logging.getLogger(__name__)

router = APIRouter(tags=["Health"])


@router.get("/health/pipeline", response_model=PipelineHealthResponse)
async def pipeline_health(
    db: AsyncSession = Depends(get_db),
) -> JSONResponse:
    """Verify Postgres connectivity and app.freshness SLA + DQ status for Uptime Kuma."""
    try:
        result = await sales_service.check_pipeline_health(
            db=db,
            default_max_age_hours=settings.FRESHNESS_MAX_AGE_HOURS,
        )
        payload = PipelineHealthResponse(**result)
        http_status = (
            status.HTTP_200_OK
            if payload.within_sla
            else status.HTTP_503_SERVICE_UNAVAILABLE
        )
        return JSONResponse(
            status_code=http_status,
            content=payload.model_dump(mode="json"),
        )
    except Exception:
        logger.exception("Pipeline health check failed")
        payload = PipelineHealthResponse(
            status="unhealthy",
            database="disconnected",
            within_sla=False,
            dq_status="unknown",
            last_loaded_at=None,
            age_hours=None,
            max_age_hours=settings.FRESHNESS_MAX_AGE_HOURS,
            freshness=[],
            checked_at=datetime.now(timezone.utc),
            detail="Database health check failed.",
        )
        return JSONResponse(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            content=payload.model_dump(mode="json"),
        )

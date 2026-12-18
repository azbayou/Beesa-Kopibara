"""Internal webhook router for external 3PL shipment lifecycle callbacks."""

from __future__ import annotations

import secrets
from typing import Any

from fastapi import APIRouter, Depends, Header, HTTPException, status
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import settings
from app.core.database import get_db
from app.models.shop_schemas import LogisticsWebhookRequest
from app.services import logistics_service

router = APIRouter(prefix="/api/v1/logistics", tags=["Logistics"])


async def verify_logistics_webhook_secret(
    x_webhook_secret: str | None = Header(default=None, alias="X-Webhook-Secret"),
) -> None:
    """Validate X-Webhook-Secret for external 3PL simulation callbacks."""
    configured = settings.N8N_WEBHOOK_SECRET.strip()
    if not configured:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="Webhook secret belum dikonfigurasi.",
        )
    if not x_webhook_secret or not secrets.compare_digest(
        x_webhook_secret.strip(), configured
    ):
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Header X-Webhook-Secret tidak valid.",
        )


@router.post("/webhook")
async def receive_logistics_webhook(
    payload: LogisticsWebhookRequest,
    _: None = Depends(verify_logistics_webhook_secret),
    pg_db: AsyncSession = Depends(get_db),
) -> dict[str, Any]:
    """Receive idempotent PICKUP -> IN_TRANSIT -> DELIVERED status callback."""
    return await logistics_service.handle_logistics_webhook(pg_db=pg_db, payload=payload)

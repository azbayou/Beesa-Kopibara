"""Authenticated operational notifications router & internal n8n webhook receiver."""

from __future__ import annotations

import secrets
from typing import Any

from fastapi import APIRouter, Depends, Header, HTTPException, Query, status
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import settings
from app.core.database import get_db
from app.core.security import UserScope, get_current_user_scope
from app.models.shop_schemas import (
    NotificationItem,
    NotificationListResponse,
    NotificationWebhookRequest,
)
from app.services import notifications_service

router = APIRouter(prefix="/api/v1/notifications", tags=["Notifications"])


def _verify_internal_webhook_auth(
    x_webhook_secret: str | None = Header(default=None, alias="X-Webhook-Secret"),
    x_api_key: str | None = Header(default=None, alias="X-API-Key"),
) -> None:
    """Enforce fail-closed internal secret verification for n8n/Airflow alert ingestion."""
    configured_webhook_secret = settings.N8N_WEBHOOK_SECRET.strip()
    configured_api_key = settings.API_KEY.strip()

    if (
        configured_webhook_secret
        and x_webhook_secret
        and secrets.compare_digest(x_webhook_secret.strip(), configured_webhook_secret)
    ):
        return

    if (
        configured_api_key
        and x_api_key
        and secrets.compare_digest(x_api_key.strip(), configured_api_key)
    ):
        return

    raise HTTPException(
        status_code=status.HTTP_401_UNAUTHORIZED,
        detail="Unauthorized notification webhook caller.",
    )


@router.get("", response_model=NotificationListResponse)
async def list_user_notifications(
    limit: int = Query(default=30, ge=1, le=100),
    category: str | None = Query(default=None, max_length=32),
    user_scope: UserScope = Depends(get_current_user_scope),
    db: AsyncSession = Depends(get_db),
) -> NotificationListResponse:
    """List operational notifications visible under the caller's role and branch."""
    if category is not None and category.strip():
        clean_cat = category.strip().lower()
        if clean_cat != "all" and clean_cat not in notifications_service.VALID_NOTIFICATION_CATEGORIES:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail=f"Kategori notifikasi tidak dikenal: '{category}'.",
            )

    result = await notifications_service.list_notifications(
        db=db,
        user_scope=user_scope,
        limit=limit,
        category=category,
    )
    items = [NotificationItem(**row) for row in result["items"]]
    return NotificationListResponse(
        items=items,
        unread_count=int(result["unread_count"]),
        total=int(result["total"]),
    )


@router.post("/{notification_id}/read")
async def mark_single_notification_read(
    notification_id: int,
    user_scope: UserScope = Depends(get_current_user_scope),
    db: AsyncSession = Depends(get_db),
) -> dict[str, Any]:
    """Mark one notification as read for the authenticated caller."""
    marked = await notifications_service.mark_notification_read(
        db=db,
        user_scope=user_scope,
        notification_id=notification_id,
    )
    if not marked:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Notifikasi tidak ditemukan.",
        )
    return {"ok": True, "id": notification_id}


@router.post("/read-all")
async def mark_all_user_notifications_read(
    user_scope: UserScope = Depends(get_current_user_scope),
    db: AsyncSession = Depends(get_db),
) -> dict[str, Any]:
    """Mark all currently visible unread notifications as read for the caller."""
    marked_count = await notifications_service.mark_all_notifications_read(
        db=db,
        user_scope=user_scope,
    )
    return {"ok": True, "marked_count": marked_count}


@router.post("/webhook", status_code=status.HTTP_201_CREATED)
async def ingest_notification_webhook(
    payload: NotificationWebhookRequest,
    _: None = Depends(_verify_internal_webhook_auth),
    db: AsyncSession = Depends(get_db),
) -> dict[str, Any]:
    """Internal webhook endpoint for n8n/Airflow pipeline alerts & non-FastAPI events."""
    event_data = payload.model_dump(exclude={"event"})
    created = await notifications_service.record_notification_from_event(
        payload.event,
        event_data,
        db=db,
    )
    if created is None:
        return {"ok": True, "recorded": False, "event": payload.event}
    return {
        "ok": True,
        "recorded": True,
        "item": NotificationItem(**created).model_dump(mode="json"),
    }

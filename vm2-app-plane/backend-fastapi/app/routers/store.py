"""Authenticated Store Management API router (/api/v1/store/*)."""

from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Depends, HTTPException, Query, status
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.database import get_db
from app.core.security import UserScope, get_current_user_scope
from app.models.shop_schemas import (
    OrderStatusUpdateRequest,
    ProductCreateRequest,
    ProductUpdateRequest,
    StoreChatMessageCreateRequest,
)
from app.services import store_service

router = APIRouter(prefix="/api/v1/store", tags=["Kopibara Store Management"])


async def require_store_scope(
    user_scope: UserScope = Depends(get_current_user_scope),
) -> UserScope:
    """Enforce API key + RBAC and deny 'regional' role on all /api/v1/store/* endpoints."""
    if user_scope.scope == "regional":
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail=(
                "Role 'regional' tidak diizinkan mengakses endpoint Store Management. "
                "Hanya role 'executive', 'supervisor', dan 'operator' yang memiliki akses."
            ),
        )
    return user_scope


@router.get("/summary")
async def get_summary(
    seller_id: str | None = Query(default=None),
    user_scope: UserScope = Depends(require_store_scope),
    pg_db: AsyncSession = Depends(get_db),
) -> dict[str, Any]:
    """Return store summary KPIs scoped by caller RBAC branch."""
    return await store_service.get_store_summary(
        pg_db=pg_db,
        user_scope=user_scope,
        seller_id=seller_id,
    )


@router.get("/products")
async def get_products(
    q: str | None = Query(default=None),
    category: str | None = Query(default=None),
    seller_id: str | None = Query(default=None),
    kota: str | None = Query(default=None),
    low_stock_only: bool = Query(default=False),
    include_inactive: bool = Query(default=True),
    limit: int = Query(default=100, ge=1, le=200),
    offset: int = Query(default=0, ge=0),
    user_scope: UserScope = Depends(require_store_scope),
    pg_db: AsyncSession = Depends(get_db),
) -> dict[str, Any]:
    """List branch products and low-stock alerts scoped to caller branch."""
    return await store_service.list_store_products(
        pg_db=pg_db,
        user_scope=user_scope,
        q=q,
        category=category,
        seller_id=seller_id,
        kota=kota,
        low_stock_only=low_stock_only,
        include_inactive=include_inactive,
        limit=limit,
        offset=offset,
    )


@router.post("/products", status_code=status.HTTP_201_CREATED)
async def create_product(
    payload: ProductCreateRequest,
    user_scope: UserScope = Depends(require_store_scope),
    pg_db: AsyncSession = Depends(get_db),
) -> dict[str, Any]:
    """Create a new product with JSONB specs inside the authorized branch."""
    return await store_service.create_store_product(
        pg_db=pg_db,
        user_scope=user_scope,
        payload=payload,
    )


@router.patch("/products/{product_id}")
async def patch_product(
    product_id: str,
    payload: ProductUpdateRequest,
    user_scope: UserScope = Depends(require_store_scope),
    pg_db: AsyncSession = Depends(get_db),
) -> dict[str, Any]:
    """Update product stock, price, category, JSONB specs, or active state."""
    return await store_service.update_store_product(
        pg_db=pg_db,
        user_scope=user_scope,
        product_id=product_id,
        payload=payload,
    )


@router.get("/orders")
async def get_orders(
    seller_id: str | None = Query(default=None),
    kota: str | None = Query(default=None),
    order_status: str | None = Query(default=None),
    limit: int = Query(default=50, ge=1, le=200),
    offset: int = Query(default=0, ge=0),
    user_scope: UserScope = Depends(require_store_scope),
    pg_db: AsyncSession = Depends(get_db),
) -> dict[str, Any]:
    """List incoming branch orders scoped to caller RBAC branch."""
    return await store_service.list_store_orders(
        pg_db=pg_db,
        user_scope=user_scope,
        seller_id=seller_id,
        kota=kota,
        order_status=order_status,
        limit=limit,
        offset=offset,
    )


@router.patch("/orders/{order_id}/status")
async def patch_order_status(
    order_id: str,
    payload: OrderStatusUpdateRequest,
    user_scope: UserScope = Depends(require_store_scope),
    pg_db: AsyncSession = Depends(get_db),
) -> dict[str, Any]:
    """Advance order fulfillment status and notify buyer via WAHA."""
    return await store_service.update_store_order_status(
        pg_db=pg_db,
        user_scope=user_scope,
        order_id=order_id,
        payload=payload,
    )


@router.get("/chat/threads")
async def get_chat_threads(
    seller_id: str | None = Query(default=None),
    limit: int = Query(default=100, ge=1, le=200),
    user_scope: UserScope = Depends(require_store_scope),
    pg_db: AsyncSession = Depends(get_db),
) -> dict[str, Any]:
    """List customer chat threads scoped to caller branch."""
    items = await store_service.list_store_chat_threads(
        pg_db=pg_db,
        user_scope=user_scope,
        seller_id=seller_id,
        limit=limit,
    )
    return {"items": items, "total": len(items)}


@router.get("/chat/threads/{thread_id}/messages")
async def get_chat_messages(
    thread_id: str,
    user_scope: UserScope = Depends(require_store_scope),
    pg_db: AsyncSession = Depends(get_db),
) -> dict[str, Any]:
    """Fetch customer chat messages for an authorized branch thread and clear seller unread."""
    items = await store_service.list_store_chat_messages(
        pg_db=pg_db,
        user_scope=user_scope,
        thread_id=thread_id,
    )
    return {"items": items, "total": len(items)}


@router.post("/chat/threads/{thread_id}/messages", status_code=status.HTTP_201_CREATED)
async def send_chat_message(
    thread_id: str,
    payload: StoreChatMessageCreateRequest,
    user_scope: UserScope = Depends(require_store_scope),
    pg_db: AsyncSession = Depends(get_db),
) -> dict[str, Any]:
    """Post a branch staff reply with sender_role forced to 'seller'."""
    return await store_service.post_store_chat_message(
        pg_db=pg_db,
        user_scope=user_scope,
        thread_id=thread_id,
        payload=payload,
    )

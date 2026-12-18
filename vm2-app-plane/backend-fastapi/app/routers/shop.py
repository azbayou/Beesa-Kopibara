"""Public buyer-only storefront API router for Kopibara."""

from __future__ import annotations

from typing import Any, Literal

from fastapi import APIRouter, Depends, HTTPException, Query, status
from pydantic import ValidationError
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.database import get_db
from app.models.shop_schemas import (
    AiAssistantRequest,
    BuyerChatMessageCreateRequest,
    BuyerChatMessagesQuery,
    CartCheckoutRequest,
    ChatThreadStartRequest,
    ShopEventRequest,
)
from app.services import shop_service

router = APIRouter(prefix="/api/v1/shop", tags=["Kopibara Storefront"])


_HTTP_422 = getattr(status, "HTTP_422_UNPROCESSABLE_CONTENT", 422)


def _validate_buyer_session_id(
    buyer_session_id: str = Query(..., min_length=2, max_length=100),
) -> str:
    """Trim and enforce minimum non-whitespace length on buyer_session_id query parameter."""
    cleaned = buyer_session_id.strip()
    if len(cleaned) < 2:
        raise HTTPException(
            status_code=_HTTP_422,
            detail="buyer_session_id minimal 2 karakter non-spasi.",
        )
    return cleaned


def get_buyer_chat_messages_query(
    buyer_session_id: str = Depends(_validate_buyer_session_id),
    reader_role: Literal["buyer"] = Query(default="buyer"),
) -> BuyerChatMessagesQuery:
    """Bind and validate query parameters for buyer chat message reads."""
    try:
        return BuyerChatMessagesQuery(
            buyer_session_id=buyer_session_id,
            reader_role=reader_role,
        )
    except ValidationError as exc:
        raise HTTPException(
            status_code=_HTTP_422,
            detail=[
                {"loc": list(err["loc"]), "msg": err["msg"], "type": err["type"]}
                for err in exc.errors()
            ],
        ) from exc


@router.get("/sellers")
async def get_sellers(
    pg_db: AsyncSession = Depends(get_db),
) -> dict[str, Any]:
    """List the 5 official Kopibara branches with active product counts."""
    items = await shop_service.list_sellers(pg_db)
    return {"items": items, "total": len(items)}


@router.get("/products")
async def get_products(
    q: str | None = Query(default=None),
    category: str | None = Query(default=None),
    kota: str | None = Query(default=None),
    seller_id: str | None = Query(default=None),
    core_only: bool = Query(default=False),
    in_stock_only: bool = Query(default=False),
    sort: str = Query(default="popular"),
    limit: int = Query(default=24, ge=1, le=100),
    offset: int = Query(default=0, ge=0),
    pg_db: AsyncSession = Depends(get_db),
) -> dict[str, Any]:
    """List and filter Kopibara products from catalog."""
    return await shop_service.list_products(
        pg_db=pg_db,
        q=q,
        category=category,
        kota=kota,
        seller_id=seller_id,
        core_only=core_only,
        in_stock_only=in_stock_only,
        sort_by=sort,
        limit=limit,
        offset=offset,
    )


@router.get("/products/{product_id}")
async def get_product(
    product_id: str,
    pg_db: AsyncSession = Depends(get_db),
) -> dict[str, Any]:
    """Get product detail with polymorphic JSONB specs."""
    return await shop_service.get_product_detail(pg_db, product_id)


@router.post("/checkout", status_code=status.HTTP_201_CREATED)
async def checkout(
    payload: CartCheckoutRequest,
    pg_db: AsyncSession = Depends(get_db),
) -> dict[str, Any]:
    """Process single-branch ACID checkout, bridge to app.sales_submissions, and notify WAHA."""
    return await shop_service.checkout_order(pg_db, payload)


@router.get("/orders")
async def get_orders(
    buyer_session_id: str = Depends(_validate_buyer_session_id),
    limit: int = Query(default=30, ge=1, le=100),
    pg_db: AsyncSession = Depends(get_db),
) -> dict[str, Any]:
    """List order history strictly scoped to the caller's buyer_session_id."""
    items = await shop_service.list_buyer_orders(
        pg_db=pg_db,
        buyer_session_id=buyer_session_id,
        limit=limit,
    )
    return {"items": items, "total": len(items)}


@router.post("/chat/threads")
async def start_chat_thread(
    payload: ChatThreadStartRequest,
    pg_db: AsyncSession = Depends(get_db),
) -> dict[str, Any]:
    """Start or fetch a Buyer <-> Branch chat thread."""
    return await shop_service.start_or_get_chat_thread(pg_db, payload)


@router.get("/chat/threads")
async def get_chat_threads(
    buyer_session_id: str = Depends(_validate_buyer_session_id),
    pg_db: AsyncSession = Depends(get_db),
) -> dict[str, Any]:
    """List Buyer <-> Branch chat threads strictly owned by buyer_session_id."""
    items = await shop_service.list_buyer_chat_threads(
        pg_db=pg_db,
        buyer_session_id=buyer_session_id,
    )
    return {"items": items, "total": len(items)}


@router.get("/chat/threads/{thread_id}/messages")
async def get_chat_messages(
    thread_id: str,
    query: BuyerChatMessagesQuery = Depends(get_buyer_chat_messages_query),
    pg_db: AsyncSession = Depends(get_db),
) -> dict[str, Any]:
    """Fetch messages inside a buyer-owned chat thread."""
    items = await shop_service.list_buyer_chat_messages(
        pg_db=pg_db,
        thread_id=thread_id,
        buyer_session_id=query.buyer_session_id,
    )
    return {"items": items, "total": len(items)}


@router.post("/chat/threads/{thread_id}/messages", status_code=status.HTTP_201_CREATED)
async def send_chat_message(
    thread_id: str,
    payload: BuyerChatMessageCreateRequest,
    pg_db: AsyncSession = Depends(get_db),
) -> dict[str, Any]:
    """Post a buyer message into an owned chat thread (server forces sender_role='buyer')."""
    return await shop_service.post_buyer_chat_message(pg_db, thread_id, payload)


@router.post("/ai-assistant")
async def ai_assistant(
    payload: AiAssistantRequest,
    pg_db: AsyncSession = Depends(get_db),
) -> dict[str, Any]:
    """AI Shopping Assistant querying live PostgreSQL JSONB product catalog."""
    return await shop_service.ask_shop_assistant(pg_db, payload)


@router.post("/events", status_code=status.HTTP_201_CREATED)
async def create_event(
    payload: ShopEventRequest,
    pg_db: AsyncSession = Depends(get_db),
) -> dict[str, Any]:
    """Record buyer storefront clickstream event in app.shop_events."""
    return await shop_service.log_shop_event(pg_db, payload)

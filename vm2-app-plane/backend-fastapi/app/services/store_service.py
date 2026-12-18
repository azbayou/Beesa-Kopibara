"""Authenticated branch-scoped Store Management service (PostgreSQL JSONB & WAHA)."""

from __future__ import annotations

from datetime import datetime, timezone
import json
import logging
import re
from typing import Any
import uuid

from fastapi import HTTPException, status
from sqlalchemy import text
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.security import UserScope, normalize_city
from app.models.shop_schemas import (
    OrderStatusUpdateRequest,
    ProductCreateRequest,
    ProductUpdateRequest,
    StoreChatMessageCreateRequest,
)
from app.services.kopibara_seed import _svg_data_uri
from app.services import logistics_service
from app.services.shop_service import (
    _serialize_row,
    send_division_notification,
    send_waha_notification,
)

logger = logging.getLogger(__name__)


def _ensure_not_regional(user_scope: UserScope) -> None:
    """Deny regional role across all Store Management endpoints."""
    if user_scope.scope == "regional":
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Role 'regional' tidak diizinkan mengakses manajemen toko cabang.",
        )


def _ensure_branch_access(
    user_scope: UserScope,
    kota: str,
    resource_label: str = "resource",
) -> None:
    """Enforce store branch scope for supervisor/operator while permitting executive."""
    _ensure_not_regional(user_scope)
    if not user_scope.matches_branch(kota):
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail=(
                f"Akses lintas cabang ditolak: role '{user_scope.scope}' dibatasi pada "
                f"cabang '{user_scope.effective_branch}', tidak dapat mengakses "
                f"{resource_label} cabang '{kota}'."
            ),
        )


async def _get_seller_by_id(pg_db: AsyncSession, seller_id: str) -> dict[str, Any]:
    """Fetch a Kopibara branch seller by primary key or raise 404."""
    res = await pg_db.execute(
        text(
            """
            SELECT id, prefix, name, tagline, category, kota, whatsapp_phone,
                   avatar_url, rating, created_at
            FROM app.shop_sellers
            WHERE id = :seller_id
            """
        ),
        {"seller_id": seller_id},
    )
    row = res.mappings().first()
    if not row:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Cabang toko '{seller_id}' tidak ditemukan.",
        )
    return dict(row)


async def _get_seller_by_branch(pg_db: AsyncSession, branch: str) -> dict[str, Any]:
    """Fetch the Kopibara branch seller matching a canonical city name or raise 404."""
    res = await pg_db.execute(
        text(
            """
            SELECT id, prefix, name, tagline, category, kota, whatsapp_phone,
                   avatar_url, rating, created_at
            FROM app.shop_sellers
            WHERE LOWER(kota) = LOWER(:branch)
            ORDER BY id ASC
            LIMIT 1
            """
        ),
        {"branch": branch},
    )
    row = res.mappings().first()
    if not row:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Cabang toko untuk kota '{branch}' tidak ditemukan.",
        )
    return dict(row)


async def _resolve_branch_filters(
    pg_db: AsyncSession,
    user_scope: UserScope,
    seller_id: str | None = None,
    kota: str | None = None,
    resource_label: str = "toko",
) -> tuple[str | None, str | None, dict[str, Any] | None]:
    """Validate optional seller_id/kota query params against RBAC and return effective SQL filters."""
    _ensure_not_regional(user_scope)
    clean_seller_id = (
        seller_id.strip()
        if seller_id and seller_id.strip() and seller_id.strip().upper() != "ALL"
        else None
    )
    clean_kota = (
        normalize_city(kota)
        if kota and kota.strip() and kota.strip().upper() != "ALL"
        else None
    )

    seller: dict[str, Any] | None = None
    if clean_seller_id:
        seller = await _get_seller_by_id(pg_db, clean_seller_id)
        _ensure_branch_access(user_scope, str(seller["kota"]), resource_label)
        if clean_kota and normalize_city(str(seller["kota"])).lower() != clean_kota.lower():
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail=f"Parameter kota '{clean_kota}' tidak sesuai dengan cabang '{clean_seller_id}'.",
            )
    elif clean_kota:
        _ensure_branch_access(user_scope, clean_kota, resource_label)

    effective_kota = user_scope.effective_branch or clean_kota
    return clean_seller_id, effective_kota, seller


async def get_store_summary(
    pg_db: AsyncSession,
    user_scope: UserScope,
    seller_id: str | None = None,
) -> dict[str, Any]:
    """Return real-time catalog, low-stock, order, and chat summary scoped by UserScope."""
    clean_seller_id, effective_kota, seller = await _resolve_branch_filters(
        pg_db,
        user_scope,
        seller_id=seller_id,
        resource_label="ringkasan toko",
    )

    if seller is None and effective_kota:
        seller = await _get_seller_by_branch(pg_db, effective_kota)

    if seller is None:
        seller = {
            "id": "ALL",
            "prefix": "ALL",
            "name": "Semua Cabang Kopibara",
            "tagline": "Agregasi operasional seluruh cabang Kopibara",
            "category": "Kopi & Alat Seduh",
            "kota": "ALL",
            "whatsapp_phone": "",
            "avatar_url": "/kopibara/logo.webp",
            "rating": 4.9,
        }

    filter_conds: list[str] = []
    chat_conds: list[str] = [
        "EXISTS (SELECT 1 FROM app.shop_chat_messages m WHERE m.thread_id = t.id)"
    ]
    params: dict[str, Any] = {}
    if clean_seller_id:
        filter_conds.append("seller_id = :seller_id")
        chat_conds.append("t.seller_id = :seller_id")
        params["seller_id"] = clean_seller_id
    elif effective_kota:
        filter_conds.append("LOWER(kota) = LOWER(:kota)")
        chat_conds.append("LOWER(s.kota) = LOWER(:kota)")
        params["kota"] = effective_kota

    where_sql = f"WHERE {' AND '.join(filter_conds)}" if filter_conds else ""
    chat_where_sql = f"WHERE {' AND '.join(chat_conds)}" if chat_conds else ""

    prod_res = await pg_db.execute(
        text(
            f"""
            SELECT
                COUNT(*)::int AS total_products,
                COALESCE(SUM(CASE WHEN is_active THEN 1 ELSE 0 END), 0)::int AS active_products,
                COALESCE(SUM(CASE WHEN is_active AND stock <= 5 THEN 1 ELSE 0 END), 0)::int AS low_stock_products,
                COALESCE(SUM(CASE WHEN is_active THEN stock ELSE 0 END), 0)::int AS total_stock_units,
                COALESCE(SUM(CASE WHEN is_active THEN stock::bigint * price::bigint ELSE 0 END), 0)::bigint AS total_stock_value,
                COALESCE(SUM(CASE WHEN is_active AND stock = 0 THEN 1 ELSE 0 END), 0)::int AS zero_stock_products,
                COUNT(DISTINCT CASE WHEN is_active THEN category END)::int AS total_categories
            FROM app.shop_products
            {where_sql}
            """
        ),
        params,
    )
    prod_stats = dict(prod_res.mappings().first() or {})

    order_res = await pg_db.execute(
        text(
            f"""
            SELECT
                COUNT(*)::int AS total_orders,
                COALESCE(SUM(total_amount), 0)::bigint AS total_omzet,
                COALESCE(SUM(CASE WHEN order_status = 'PAID' THEN 1 ELSE 0 END), 0)::int AS orders_paid,
                COALESCE(SUM(CASE WHEN order_status = 'PACKED' THEN 1 ELSE 0 END), 0)::int AS orders_packed,
                COALESCE(SUM(CASE WHEN order_status = 'SHIPPED' THEN 1 ELSE 0 END), 0)::int AS orders_shipped,
                COALESCE(SUM(CASE WHEN order_status = 'DELIVERED' THEN 1 ELSE 0 END), 0)::int AS orders_delivered
            FROM app.shop_orders
            {where_sql}
            """
        ),
        params,
    )
    order_stats = dict(order_res.mappings().first() or {})

    chat_res = await pg_db.execute(
        text(
            f"""
            SELECT
                COUNT(*)::int AS chat_threads,
                COALESCE(SUM(t.unread_for_seller), 0)::int AS unread_chats
            FROM app.shop_chat_threads t
            JOIN app.shop_sellers s ON s.id = t.seller_id
            {chat_where_sql}
            """
        ),
        params,
    )
    chat_stats = dict(chat_res.mappings().first() or {})

    return {
        "scope": user_scope.scope,
        "branch_id": effective_kota or "ALL",
        "seller": _serialize_row(seller),
        "stats": {
            "total_products": int(prod_stats.get("total_products") or 0),
            "active_products": int(prod_stats.get("active_products") or 0),
            "low_stock_products": int(prod_stats.get("low_stock_products") or 0),
            "total_stock_units": int(prod_stats.get("total_stock_units") or 0),
            "total_stock_value": int(prod_stats.get("total_stock_value") or 0),
            "zero_stock_products": int(prod_stats.get("zero_stock_products") or 0),
            "total_categories": int(prod_stats.get("total_categories") or 0),
            "total_orders": int(order_stats.get("total_orders") or 0),
            "total_omzet": int(order_stats.get("total_omzet") or 0),
            "orders_paid": int(order_stats.get("orders_paid") or 0),
            "orders_packed": int(order_stats.get("orders_packed") or 0),
            "orders_shipped": int(order_stats.get("orders_shipped") or 0),
            "orders_delivered": int(order_stats.get("orders_delivered") or 0),
            "chat_threads": int(chat_stats.get("chat_threads") or 0),
            "unread_chats": int(chat_stats.get("unread_chats") or 0),
        },
    }


async def list_store_products(
    pg_db: AsyncSession,
    user_scope: UserScope,
    q: str | None = None,
    category: str | None = None,
    seller_id: str | None = None,
    kota: str | None = None,
    low_stock_only: bool = False,
    include_inactive: bool = True,
    limit: int = 100,
    offset: int = 0,
) -> dict[str, Any]:
    """List branch products for store management including low-stock and inactive items."""
    clean_seller_id, effective_kota, _ = await _resolve_branch_filters(
        pg_db,
        user_scope,
        seller_id=seller_id,
        kota=kota,
        resource_label="katalog produk",
    )

    conditions: list[str] = []
    params: dict[str, Any] = {}

    if clean_seller_id:
        conditions.append("seller_id = :seller_id")
        params["seller_id"] = clean_seller_id
    if effective_kota:
        conditions.append("LOWER(kota) = LOWER(:kota)")
        params["kota"] = effective_kota
    if not include_inactive:
        conditions.append("is_active = TRUE")
    if low_stock_only:
        conditions.append("stock <= 5")
    if category and category.strip() and category.strip().upper() != "ALL":
        conditions.append("category = :category")
        params["category"] = category.strip()
    if q and q.strip():
        params["q_like"] = f"%{q.strip()}%"
        conditions.append(
            "("
            "id ILIKE :q_like "
            "OR name ILIKE :q_like "
            "OR description ILIKE :q_like "
            "OR category ILIKE :q_like "
            "OR tags::text ILIKE :q_like "
            "OR specs::text ILIKE :q_like"
            ")"
        )

    where_sql = f"WHERE {' AND '.join(conditions)}" if conditions else ""

    count_res = await pg_db.execute(
        text(f"SELECT COUNT(*) AS total FROM app.shop_products {where_sql}"),
        params,
    )
    total = int(count_res.scalar_one() or 0)

    data_params = {**params, "limit": limit, "offset": offset}
    data_res = await pg_db.execute(
        text(
            f"""
            SELECT
                id, seller_id, seller_name, kota, category, is_core,
                name, description, price, original_price, stock, image_url,
                tags, specs, sold_count, rating, is_active, updated_at
            FROM app.shop_products
            {where_sql}
            ORDER BY
              (stock <= 5) DESC,
              CASE WHEN stock <= 5 THEN stock ELSE 999999 END ASC,
              is_active DESC,
              updated_at DESC,
              id ASC
            LIMIT :limit OFFSET :offset
            """
        ),
        data_params,
    )
    items = [_serialize_row(dict(row)) for row in data_res.mappings().all()]
    return {
        "items": items,
        "total": total,
        "limit": limit,
        "offset": offset,
    }


async def create_store_product(
    pg_db: AsyncSession,
    user_scope: UserScope,
    payload: ProductCreateRequest,
) -> dict[str, Any]:
    """Create a new product with polymorphic JSONB specs inside the authorized branch."""
    _ensure_not_regional(user_scope)

    if payload.seller_id:
        seller = await _get_seller_by_id(pg_db, payload.seller_id)
    elif user_scope.effective_branch:
        seller = await _get_seller_by_branch(pg_db, user_scope.effective_branch)
    else:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Field 'seller_id' wajib diisi saat menambah produk sebagai executive.",
        )

    _ensure_branch_access(user_scope, str(seller["kota"]), "produk")

    prefix = str(seller["prefix"]).strip().upper()
    cleaned_sku = re.sub(
        r"[^A-Z0-9\-]", "", (payload.sku or "").strip().upper()
    ).strip("-")
    if cleaned_sku:
        if cleaned_sku.startswith(f"{prefix}-"):
            product_id = cleaned_sku
            sku_code = cleaned_sku[len(prefix) + 1 :].strip("-") or cleaned_sku
        elif cleaned_sku == prefix:
            sku_code = uuid.uuid4().hex[:6].upper()
            product_id = f"{prefix}-{sku_code}"
        else:
            product_id = f"{prefix}-{cleaned_sku}"
            sku_code = cleaned_sku
    else:
        sku_code = uuid.uuid4().hex[:6].upper()
        product_id = f"{prefix}-{sku_code}"

    category = (payload.category or "").strip() or "Alat Seduh"
    tags = [str(tag).strip() for tag in (payload.tags or []) if str(tag).strip()]
    kota_tag = str(seller["kota"]).strip().lower()
    if kota_tag and kota_tag not in [t.lower() for t in tags]:
        tags.append(kota_tag)

    specs = dict(payload.specs or {})
    image_url = (payload.image_url or "").strip() or _svg_data_uri(
        sku_code, payload.name, category, str(seller["kota"])
    )
    now = datetime.now(timezone.utc)

    record = {
        "id": product_id,
        "seller_id": seller["id"],
        "seller_name": seller["name"],
        "kota": seller["kota"],
        "category": category,
        "is_core": bool(payload.is_core),
        "name": payload.name,
        "description": payload.description,
        "price": int(payload.price),
        "original_price": int(payload.original_price) if payload.original_price is not None else None,
        "stock": int(payload.stock),
        "image_url": image_url,
        "tags": json.dumps(tags),
        "specs": json.dumps(specs),
        "sold_count": 0,
        "rating": 4.9,
        "is_active": True,
        "updated_at": now,
    }

    try:
        res = await pg_db.execute(
            text(
                """
                INSERT INTO app.shop_products (
                    id, seller_id, seller_name, kota, category, is_core,
                    name, description, price, original_price, stock, image_url,
                    tags, specs, sold_count, rating, is_active, updated_at
                )
                VALUES (
                    :id, :seller_id, :seller_name, :kota, :category, :is_core,
                    :name, :description, :price, :original_price, :stock, :image_url,
                    CAST(:tags AS jsonb), CAST(:specs AS jsonb),
                    :sold_count, :rating, :is_active, :updated_at
                )
                RETURNING
                    id, seller_id, seller_name, kota, category, is_core,
                    name, description, price, original_price, stock, image_url,
                    tags, specs, sold_count, rating, is_active, updated_at
                """
            ),
            record,
        )
        await pg_db.commit()
    except IntegrityError as exc:
        await pg_db.rollback()
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=f"Produk dengan ID '{product_id}' sudah ada.",
        ) from exc

    row = res.mappings().first() or record
    return _serialize_row(dict(row))


async def update_store_product(
    pg_db: AsyncSession,
    user_scope: UserScope,
    product_id: str,
    payload: ProductUpdateRequest,
) -> dict[str, Any]:
    """Partially update product stock, price, category, JSONB specs, or active state."""
    _ensure_not_regional(user_scope)

    existing_res = await pg_db.execute(
        text(
            """
            SELECT
                id, seller_id, seller_name, kota, category, is_core,
                name, description, price, original_price, stock, image_url,
                tags, specs, sold_count, rating, is_active, updated_at
            FROM app.shop_products
            WHERE id = :product_id
            """
        ),
        {"product_id": product_id},
    )
    existing = existing_res.mappings().first()
    if not existing:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Produk '{product_id}' tidak ditemukan.",
        )

    _ensure_branch_access(user_scope, str(existing["kota"]), "produk")

    updates = payload.model_dump(exclude_unset=True)
    set_clauses: list[str] = []
    params: dict[str, Any] = {
        "product_id": product_id,
        "updated_at": datetime.now(timezone.utc),
    }

    for field, value in updates.items():
        if field != "original_price" and value is None:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail=f"Field '{field}' tidak boleh bernilai null.",
            )
        if field == "tags":
            set_clauses.append("tags = CAST(:tags AS jsonb)")
            params["tags"] = json.dumps([str(t).strip() for t in value if str(t).strip()])
        elif field == "specs":
            set_clauses.append("specs = CAST(:specs AS jsonb)")
            params["specs"] = json.dumps(value)
        elif field in {
            "name",
            "description",
            "category",
            "is_core",
            "price",
            "original_price",
            "stock",
            "is_active",
            "image_url",
        }:
            set_clauses.append(f"{field} = :{field}")
            params[field] = value.strip() if isinstance(value, str) else value

    if not set_clauses:
        return _serialize_row(dict(existing))

    set_clauses.append("updated_at = :updated_at")
    upd_res = await pg_db.execute(
        text(
            f"""
            UPDATE app.shop_products
            SET {", ".join(set_clauses)}
            WHERE id = :product_id
            RETURNING
                id, seller_id, seller_name, kota, category, is_core,
                name, description, price, original_price, stock, image_url,
                tags, specs, sold_count, rating, is_active, updated_at
            """
        ),
        params,
    )
    await pg_db.commit()
    updated = upd_res.mappings().first() or dict(existing)
    return _serialize_row(dict(updated))


async def list_store_orders(
    pg_db: AsyncSession,
    user_scope: UserScope,
    seller_id: str | None = None,
    kota: str | None = None,
    order_status: str | None = None,
    limit: int = 50,
    offset: int = 0,
) -> dict[str, Any]:
    """List branch orders filtered by caller RBAC scope."""
    clean_seller_id, effective_kota, _ = await _resolve_branch_filters(
        pg_db,
        user_scope,
        seller_id=seller_id,
        kota=kota,
        resource_label="pesanan",
    )

    conditions: list[str] = []
    params: dict[str, Any] = {}
    if clean_seller_id:
        conditions.append("seller_id = :seller_id")
        params["seller_id"] = clean_seller_id
    if effective_kota:
        conditions.append("LOWER(kota) = LOWER(:kota)")
        params["kota"] = effective_kota
    if order_status and order_status.strip() and order_status.strip().upper() != "ALL":
        conditions.append("UPPER(order_status) = :order_status")
        params["order_status"] = order_status.strip().upper()

    where_sql = f"WHERE {' AND '.join(conditions)}" if conditions else ""

    count_res = await pg_db.execute(
        text(f"SELECT COUNT(*) AS total FROM app.shop_orders {where_sql}"),
        params,
    )
    total = int(count_res.scalar_one() or 0)

    data_params = {**params, "limit": limit, "offset": offset}
    data_res = await pg_db.execute(
        text(
            f"""
            SELECT
                id, seller_id, kota, buyer_session_id, buyer_name, buyer_phone,
                buyer_city, buyer_address, payment_method, payment_status,
                order_status, items, total_amount, waha_notified,
                waha_detail, dwh_synced, created_at
            FROM app.shop_orders
            {where_sql}
            ORDER BY created_at DESC
            LIMIT :limit OFFSET :offset
            """
        ),
        data_params,
    )
    items = [_serialize_row(dict(row)) for row in data_res.mappings().all()]
    await logistics_service.attach_shipments_to_orders(pg_db, items)
    return {
        "items": items,
        "total": total,
        "limit": limit,
        "offset": offset,
    }


async def update_store_order_status(
    pg_db: AsyncSession,
    user_scope: UserScope,
    order_id: str,
    payload: OrderStatusUpdateRequest,
) -> dict[str, Any]:
    """Update branch order fulfillment status and dispatch WAHA order_status_updated notification."""
    _ensure_not_regional(user_scope)

    res = await pg_db.execute(
        text(
            """
            SELECT
                id, seller_id, kota, buyer_session_id, buyer_name, buyer_phone,
                buyer_city, buyer_address, payment_method, payment_status,
                order_status, items, total_amount, waha_notified,
                waha_detail, dwh_synced, created_at
            FROM app.shop_orders
            WHERE id = :order_id
            """
        ),
        {"order_id": order_id},
    )
    order = res.mappings().first()
    if not order:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Order '{order_id}' tidak ditemukan.",
        )

    _ensure_branch_access(user_scope, str(order["kota"]), "pesanan")

    if payload.seller_id and payload.seller_id.strip() != str(order["seller_id"]):
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail=(
                f"Order '{order_id}' milik cabang '{order['seller_id']}', "
                f"bukan '{payload.seller_id}'."
            ),
        )

    upd_res = await pg_db.execute(
        text(
            """
            UPDATE app.shop_orders
            SET order_status = :order_status
            WHERE id = :order_id
            RETURNING
                id, seller_id, kota, buyer_session_id, buyer_name, buyer_phone,
                buyer_city, buyer_address, payment_method, payment_status,
                order_status, items, total_amount, waha_notified,
                waha_detail, dwh_synced, created_at
            """
        ),
        {"order_id": order_id, "order_status": payload.order_status},
    )
    await pg_db.commit()

    updated = _serialize_row(dict(upd_res.mappings().first() or order))
    updated["order_status"] = payload.order_status

    summary_text = logistics_service.summarize_order_items(updated.get("items"))

    shipment: dict[str, Any] | None = None
    logistics_dispatched = False
    logistics_detail = "not_applicable"
    if payload.order_status == "SHIPPED":
        shipment, logistics_dispatched, logistics_detail = (
            await logistics_service.dispatch_order_to_mock_logistic(
                pg_db,
                updated,
                courier_code=payload.courier_code,
            )
        )
    else:
        shipment = await logistics_service.get_shipment_for_order(pg_db, order_id)

    waha_payload: dict[str, Any] = {
        "order_id": order_id,
        "order_status": payload.order_status,
        "summary": summary_text,
        "buyer_name": str(updated.get("buyer_name") or ""),
        "buyer_city": str(updated.get("buyer_city") or ""),
    }
    div_payload: dict[str, Any] = {
        "order_id": order_id,
        "seller_id": str(updated.get("seller_id") or ""),
        "kota": str(updated.get("kota") or ""),
        "buyer_name": str(updated.get("buyer_name") or ""),
        "order_status": payload.order_status,
        "summary": summary_text,
    }
    if shipment:
        waha_payload["courier_name"] = shipment.get("courier_name", "")
        waha_payload["tracking_number"] = shipment.get("tracking_number", "")
        div_payload["courier_name"] = shipment.get("courier_name", "")
        div_payload["tracking_number"] = shipment.get("tracking_number", "")
        if payload.order_status == "DELIVERED":
            for ev in reversed(shipment.get("events") or []):
                if str(ev.get("status") or "").upper() == "DELIVERED":
                    note = str(ev.get("note") or "").strip()
                    location = str(ev.get("location") or "").strip()
                    if note:
                        waha_payload["tracking_note"] = note
                    if location:
                        waha_payload["location"] = location
                    break

    waha_ok, waha_detail = await send_waha_notification(
        "order_status_updated",
        str(updated.get("buyer_phone") or ""),
        waha_payload,
    )
    div_payload["waha_notified"] = waha_ok
    await send_division_notification(
        "order_status_updated",
        div_payload,
    )
    updated["status_waha_notified"] = waha_ok
    updated["status_waha_detail"] = waha_detail
    updated["shipment"] = shipment
    updated["logistics_dispatched"] = logistics_dispatched
    updated["logistics_detail"] = logistics_detail
    return updated


async def list_store_chat_threads(
    pg_db: AsyncSession,
    user_scope: UserScope,
    seller_id: str | None = None,
    limit: int = 100,
) -> list[dict[str, Any]]:
    """List customer chat threads scoped to the authorized Kopibara branch(es)."""
    clean_seller_id, effective_kota, _ = await _resolve_branch_filters(
        pg_db,
        user_scope,
        seller_id=seller_id,
        resource_label="chat customer",
    )

    conditions: list[str] = [
        "EXISTS (SELECT 1 FROM app.shop_chat_messages m WHERE m.thread_id = t.id)"
    ]
    params: dict[str, Any] = {"limit": limit}
    if clean_seller_id:
        conditions.append("t.seller_id = :seller_id")
        params["seller_id"] = clean_seller_id
    if effective_kota:
        conditions.append("LOWER(s.kota) = LOWER(:kota)")
        params["kota"] = effective_kota

    where_sql = f"WHERE {' AND '.join(conditions)}" if conditions else ""
    res = await pg_db.execute(
        text(
            f"""
            SELECT
                t.id, t.buyer_session_id, t.buyer_name, t.buyer_phone,
                t.seller_id, t.seller_name, s.kota AS kota,
                t.product_id, t.product_name, t.last_message,
                t.unread_for_seller, t.unread_for_buyer, t.updated_at
            FROM app.shop_chat_threads t
            JOIN app.shop_sellers s ON s.id = t.seller_id
            {where_sql}
            ORDER BY t.updated_at DESC
            LIMIT :limit
            """
        ),
        params,
    )
    return [_serialize_row(dict(row)) for row in res.mappings().all()]


async def _get_authorized_store_thread(
    pg_db: AsyncSession,
    user_scope: UserScope,
    thread_id: str,
) -> dict[str, Any]:
    """Fetch thread with its owning branch kota and verify RBAC access."""
    _ensure_not_regional(user_scope)
    res = await pg_db.execute(
        text(
            """
            SELECT
                t.id, t.buyer_session_id, t.buyer_name,
                t.seller_id, t.seller_name, s.kota AS kota
            FROM app.shop_chat_threads t
            JOIN app.shop_sellers s ON s.id = t.seller_id
            WHERE t.id = :thread_id
            """
        ),
        {"thread_id": thread_id},
    )
    thread = res.mappings().first()
    if not thread:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Thread chat '{thread_id}' tidak ditemukan.",
        )
    _ensure_branch_access(user_scope, str(thread["kota"]), "chat customer")
    return dict(thread)


def _normalize_chat_message_row(row: dict[str, Any]) -> dict[str, Any]:
    """Serialize a chat message row and ensure attachments is always a list."""
    out = _serialize_row(dict(row))
    raw_att = out.get("attachments")
    if isinstance(raw_att, str):
        try:
            raw_att = json.loads(raw_att)
        except Exception:
            raw_att = []
    out["attachments"] = raw_att if isinstance(raw_att, list) else []
    return out


async def list_store_chat_messages(
    pg_db: AsyncSession,
    user_scope: UserScope,
    thread_id: str,
) -> list[dict[str, Any]]:
    """Fetch messages in an authorized branch chat thread and reset unread_for_seller."""
    await _get_authorized_store_thread(pg_db, user_scope, thread_id)

    await pg_db.execute(
        text("UPDATE app.shop_chat_threads SET unread_for_seller = 0 WHERE id = :thread_id"),
        {"thread_id": thread_id},
    )
    await pg_db.commit()

    res = await pg_db.execute(
        text(
            """
            SELECT id, thread_id, sender_role, sender_name, text, attachments, created_at
            FROM app.shop_chat_messages
            WHERE thread_id = :thread_id
            ORDER BY created_at ASC
            LIMIT 200
            """
        ),
        {"thread_id": thread_id},
    )
    return [_normalize_chat_message_row(dict(row)) for row in res.mappings().all()]


def _derive_attachment_preview(attachments: list[dict[str, Any]]) -> str:
    """Build a short thread snippet when a message contains attachments without text."""
    if not attachments:
        return ""
    first = attachments[0]
    att_type = first.get("type")
    name = str(first.get("name") or "").strip()
    if att_type == "product":
        return f"[Produk] {name or 'Produk Etalase'}"[:140]
    if att_type == "image":
        return f"[Gambar] {name or 'Lampiran gambar'}"[:140]
    if att_type == "document":
        return f"[Dokumen] {name or 'Lampiran dokumen'}"[:140]
    return "[Lampiran]"


async def post_store_chat_message(
    pg_db: AsyncSession,
    user_scope: UserScope,
    thread_id: str,
    payload: StoreChatMessageCreateRequest,
) -> dict[str, Any]:
    """Post a branch staff reply with sender_role hardcoded to 'seller'."""
    await _get_authorized_store_thread(pg_db, user_scope, thread_id)

    now = datetime.now(timezone.utc)
    clean_text = payload.text.strip()
    attachments_list: list[dict[str, Any]] = [
        att.model_dump(exclude_none=True) for att in payload.attachments
    ]

    if attachments_list:
        enriched_attachments: list[dict[str, Any]] = []
        for att in attachments_list:
            if att.get("type") == "product" and att.get("product_id"):
                prod_res = await pg_db.execute(
                    text(
                        """
                        SELECT id, seller_id, seller_name, category, name, price, stock, image_url
                        FROM app.shop_products
                        WHERE id = :product_id
                        """
                    ),
                    {"product_id": att["product_id"]},
                )
                prod = prod_res.mappings().first()
                if prod:
                    att = {
                        **att,
                        "product_id": prod["id"],
                        "seller_id": prod["seller_id"],
                        "seller_name": prod["seller_name"],
                        "category": prod["category"],
                        "name": prod["name"],
                        "price": int(prod["price"]),
                        "stock": int(prod["stock"]),
                        "image_url": prod["image_url"] or att.get("image_url"),
                    }
            enriched_attachments.append(att)
        attachments_list = enriched_attachments

    attachments_json = json.dumps(attachments_list, ensure_ascii=False)
    last_message_preview = clean_text[:140] if clean_text else _derive_attachment_preview(attachments_list)

    msg_candidate = {
        "id": f"MSG-{uuid.uuid4().hex[:12].upper()}",
        "thread_id": thread_id,
        "sender_role": "seller",
        "sender_name": payload.sender_name,
        "text": clean_text,
        "attachments": attachments_list,
        "created_at": now,
    }
    ins_res = await pg_db.execute(
        text(
            """
            INSERT INTO app.shop_chat_messages (
                id, thread_id, sender_role, sender_name, text, attachments, created_at
            )
            VALUES (
                :id, :thread_id, 'seller', :sender_name, :text, CAST(:attachments AS jsonb), :created_at
            )
            RETURNING id, thread_id, sender_role, sender_name, text, attachments, created_at
            """
        ),
        {
            "id": msg_candidate["id"],
            "thread_id": thread_id,
            "sender_name": payload.sender_name,
            "text": clean_text,
            "attachments": attachments_json,
            "created_at": now,
        },
    )
    msg_row = dict(ins_res.mappings().first() or msg_candidate)
    msg_row["sender_role"] = "seller"

    await pg_db.execute(
        text(
            """
            UPDATE app.shop_chat_threads
            SET last_message = :last_message,
                unread_for_buyer = unread_for_buyer + 1,
                unread_for_seller = 0,
                updated_at = :updated_at
            WHERE id = :thread_id
            """
        ),
        {
            "thread_id": thread_id,
            "last_message": last_message_preview,
            "updated_at": now,
        },
    )
    await pg_db.commit()
    return _normalize_chat_message_row(msg_row)

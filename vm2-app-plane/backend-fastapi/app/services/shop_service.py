"""Business logic for Kopibara buyer storefront."""

from __future__ import annotations

from datetime import date, datetime, timezone
from decimal import Decimal
import json
import logging
import re
import time
from typing import Any
import uuid
from zoneinfo import ZoneInfo

from fastapi import HTTPException, status
import httpx
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import settings
from app.models.shop_schemas import (
    AiAssistantRequest,
    BuyerChatMessageCreateRequest,
    CartCheckoutRequest,
    ChatThreadStartRequest,
    ShopEventRequest,
)
from app.services import sales_service

logger = logging.getLogger(__name__)
JAKARTA_TZ = ZoneInfo("Asia/Jakarta")
_EVENTS_RETENTION_INTERVAL_SECONDS = 3600.0
_last_events_cleanup_at: float | None = None

_JSONB_FIELDS = frozenset(
    {
        "tags",
        "specs",
        "items",
        "attachments",
        "matched_product_ids",
        "filters_used",
        "metadata",
        "query_dipakai",
    }
)

CITY_ALIASES: dict[str, str] = {
    "jakarta": "Jakarta",
    "jkt": "Jakarta",
    "bandung": "Bandung",
    "bdg": "Bandung",
    "surabaya": "Surabaya",
    "sby": "Surabaya",
    "medan": "Medan",
    "makassar": "Makassar",
    "mks": "Makassar",
}

CATEGORY_HINTS: dict[str, str] = {
    "v60": "Alat Seduh",
    "dripper": "Alat Seduh",
    "french": "Alat Seduh",
    "press": "Alat Seduh",
    "filter": "Alat Seduh",
    "tumbler": "Alat Seduh",
    "seduh": "Alat Seduh",
    "alat": "Alat Seduh",
    "cold": "Siap Minum",
    "coldbrew": "Siap Minum",
    "botol": "Siap Minum",
    "cokelat": "Bahan Minuman",
    "kakao": "Bahan Minuman",
    "gula": "Bahan Minuman",
    "aren": "Bahan Minuman",
    "susu": "Bahan Minuman",
    "oat": "Bahan Minuman",
    "sirup": "Bahan Minuman",
    "vanila": "Bahan Minuman",
    "vanilla": "Bahan Minuman",
    "arabika": "Kopi & Teh",
    "robusta": "Kopi & Teh",
    "teh": "Kopi & Teh",
    "melati": "Kopi & Teh",
    "biji": "Kopi & Teh",
    "kopi": "Kopi & Teh",
}

STOPWORDS = frozenset(
    {
        "cari",
        "carikan",
        "tolong",
        "mau",
        "beli",
        "yang",
        "ada",
        "di",
        "ke",
        "dari",
        "dengan",
        "untuk",
        "harga",
        "bawah",
        "dibawah",
        "kurang",
        "maks",
        "maksimal",
        "stok",
        "ready",
        "dong",
        "apa",
        "rekomendasi",
        "rekomendasikan",
        "paling",
        "murah",
        "bagus",
        "toko",
        "cabang",
        "jual",
        "atau",
        "dan",
        "rp",
        "bara",
        "kopibara",
        "paket",
    }
)

_PRODUCT_SORT_SQL: dict[str, str] = {
    "price_asc": "price ASC, id ASC",
    "price_desc": "price DESC, id ASC",
    "newest": "updated_at DESC, id ASC",
    "popular": "sold_count DESC, rating DESC, id ASC",
}


def format_rupiah(amount: int) -> str:
    """Format integer amount as Indonesian Rupiah display string."""
    return "Rp " + f"{int(amount):,}".replace(",", ".")


def normalize_wa_phone(raw_phone: str) -> str:
    """Normalize Indonesian WhatsApp numbers into international digits (628...)."""
    digits = re.sub(r"[^0-9]", "", str(raw_phone or ""))
    if digits.startswith("0"):
        digits = "62" + digits[1:]
    elif digits.startswith("8"):
        digits = "62" + digits
    if not (10 <= len(digits) <= 15) or not digits.startswith("62"):
        raise ValueError(
            "Nomor WhatsApp tidak valid. Gunakan format Indonesia seperti 081234567890 atau 6281234567890."
        )
    return digits


def _serialize_row(row: dict[str, Any]) -> dict[str, Any]:
    """Convert Decimal/date/datetime and JSONB values cleanly for JSON serialization."""
    out: dict[str, Any] = {}
    for key, val in row.items():
        if isinstance(val, Decimal):
            out[key] = float(val)
        elif isinstance(val, (date, datetime)):
            out[key] = val.isoformat()
        elif key in _JSONB_FIELDS and isinstance(val, str):
            try:
                out[key] = json.loads(val)
            except ValueError:
                out[key] = val
        else:
            out[key] = val
    return out


def _format_waha_order_items(payload: dict[str, Any]) -> list[str]:
    """Format ordered items as a numbered WhatsApp list without truncating items."""
    raw_items = payload.get("items")
    if isinstance(raw_items, str):
        try:
            raw_items = json.loads(raw_items)
        except ValueError:
            raw_items = None

    if isinstance(raw_items, list):
        numbered: list[str] = []
        for idx, item in enumerate(
            (it for it in raw_items if isinstance(it, dict)),
            start=1,
        ):
            name = str(item.get("name") or "Produk").strip() or "Produk"
            qty = item.get("qty", 1)
            numbered.append(f"{idx}. {name} x{qty}")
        if numbered:
            return numbered

    summary = str(payload.get("summary") or "").strip()
    if summary:
        parts = [part.strip() for part in summary.split(",") if part.strip()]
        if parts:
            return [f"{idx}. {part}" for idx, part in enumerate(parts, start=1)]
    return ["1. -"]


def _resolve_waha_status_stage(payload: dict[str, Any]) -> str:
    """Resolve canonical Kopibara WhatsApp status stage from shipping/order status fields."""
    shipping_status = str(payload.get("shipping_status") or "").strip().upper()
    order_status = str(payload.get("order_status") or "").strip().upper()

    for candidate in (shipping_status, order_status):
        if "DELIVERED" in candidate or "SELESAI" in candidate or "TERKIRIM" in candidate:
            return "DELIVERED"
        if "IN_TRANSIT" in candidate or "DALAM PERJALANAN" in candidate:
            return "IN_TRANSIT"
        if (
            "PICKUP" in candidate
            or "SHIPPED" in candidate
            or "DIJEMPUT" in candidate
            or "DIKIRIM" in candidate
        ):
            return "SHIPPED"
        if "PACKED" in candidate or "DIKEMAS" in candidate:
            return "PACKED"

    return order_status or "UPDATED"


def build_waha_message(event_type: str, payload: dict[str, Any]) -> str:
    """Build clean Indonesian WhatsApp message text for Kopibara customer-facing events."""
    order_id = str(payload.get("order_id") or "-").strip() or "-"

    if event_type == "order_status_updated":
        stage = _resolve_waha_status_stage(payload)
        courier_name = str(payload.get("courier_name") or "").strip() or "-"
        tracking_number = str(payload.get("tracking_number") or "").strip() or "-"
        location = str(payload.get("location") or "").strip()
        tracking_note = str(payload.get("tracking_note") or "").strip()
        buyer_name = str(payload.get("buyer_name") or "").strip()
        buyer_city = str(payload.get("buyer_city") or "").strip()

        if stage == "PACKED":
            return (
                "*Kopibara - Update Pesanan*\n\n"
                "Hai, Pelanggan Kopibara!\n"
                "Paketmu sudah selesai dikemas. Pengiriman akan segera kami atur.\n\n"
                "Terima kasih.\n\n"
                f"No. Pesanan: {order_id}\n"
                "Status: Dikemas"
            )

        if stage == "SHIPPED":
            return (
                "*Kopibara - Update Pesanan*\n\n"
                "Hai, Pelanggan Kopibara!\n\n"
                "Pesananmu sudah diterima kurir.\n\n"
                "Jika terjadi kendala, hubungi Barista Kopibara via website.\n\n"
                "Terima kasih.\n\n"
                f"No. Pesanan: {order_id}\n"
                "Status: Dikirim\n"
                f"Jasa kirim: {courier_name}\n"
                f"No. Resi: {tracking_number}"
            )

        if stage == "IN_TRANSIT":
            return (
                "*Kopibara - Update Pesanan*\n\n"
                "Hai, Pelanggan Kopibara!\n\n"
                "Paketmu sudah dalam perjalanan.\n\n"
                "Jika terjadi kendala, hubungi pihak jasa kirim atau hubungi Barista Kopibara via website.\n\n"
                "Terima kasih.\n\n"
                f"No. Pesanan: {order_id}\n"
                "Status: Dalam Perjalanan\n"
                f"Jasa kirim: {courier_name}\n"
                f"No. Resi: {tracking_number}"
            )

        if stage == "DELIVERED":
            if tracking_note:
                if location and location.lower() not in tracking_note.lower():
                    keterangan = f"{tracking_note} ({location})"
                else:
                    keterangan = tracking_note
            elif buyer_name:
                city_suffix = f" ({location or buyer_city})" if (location or buyer_city) else ""
                keterangan = f"Diterima oleh {buyer_name}{city_suffix}"
            else:
                keterangan = location or buyer_city or "Paket telah diterima di alamat tujuan"

            return (
                "*Kopibara - Update Pesanan*\n\n"
                "Hai, Pelanggan Kopibara!\n\n"
                "Pesananmu sudah sampai. Untuk menjaga kualitas pesanan, harap simpan sesuai petunjuk ya.\n\n"
                "Mohon lakukan video unboxing untuk claim kerusakan paket. Jika terjadi masalah pada paket, silakan hubungi Barista Kopibara dan lampirkan foto dan video jelas.\n\n"
                "Terima kasih sudah berbelanja. Kami tunggu pesanan selanjutnya!\n\n"
                f"No. Pesanan: {order_id}\n"
                "Status: Selesai\n"
                f"Jasa kirim: {courier_name}\n"
                f"Keterangan: {keterangan}"
            )

        return (
            "*Kopibara - Update Pesanan*\n\n"
            "Hai, Pelanggan Kopibara!\n\n"
            f"No. Pesanan: {order_id}\n"
            f"Status: {payload.get('order_status', '-')}\n"
            "Terima kasih sudah berbelanja di Kopibara."
        )

    total_formatted = str(payload.get("total_formatted") or "-").strip() or "-"
    numbered_items = "\n".join(_format_waha_order_items(payload))
    return (
        "Hai, Pelanggan Kopibara! Terima kasih sudah berbelanja di Kopibara.\n\n"
        "Pesananmu sudah kami terima. Paketmu akan segera kami proses.\n\n"
        "Jika ada masalah pada pengiriman, kamu bisa hubungi Barista Kopibara via website.\n\n"
        "Terima kasih.\n\n"
        f"No. Pesanan: {order_id}\n"
        "Pesanan:\n"
        f"{numbered_items}\n"
        f"Total: {total_formatted}"
    )


async def send_waha_notification(
    event_type: str,
    phone: str,
    payload: dict[str, Any],
) -> tuple[bool, str]:
    """Send WhatsApp notification via n8n webhook or direct WAHA HTTP API (best-effort)."""
    try:
        norm_phone = normalize_wa_phone(phone)
    except ValueError as exc:
        return False, str(exc)

    n8n_url = settings.N8N_SHOP_WAHA_WEBHOOK_URL.strip()
    if n8n_url:
        headers = {"Content-Type": "application/json"}
        if settings.N8N_WEBHOOK_SECRET.strip():
            headers["X-Webhook-Secret"] = settings.N8N_WEBHOOK_SECRET.strip()
        try:
            async with httpx.AsyncClient(timeout=5.0) as client:
                resp = await client.post(
                    n8n_url,
                    json={
                        "event": event_type,
                        "phone": norm_phone,
                        "session": settings.WAHA_SESSION,
                        "text": build_waha_message(event_type, payload),
                        **payload,
                    },
                    headers=headers,
                )
                if resp.status_code in (200, 201):
                    data = resp.json() if resp.content else {}
                    if data.get("sent", True):
                        return True, f"n8n:{resp.status_code}"
                    logger.info("n8n WAHA relay reported unsent (%s), falling back direct", data)
        except Exception as exc:
            logger.debug("n8n WAHA relay unavailable (%s), trying direct WAHA", exc)

    waha_url = settings.WAHA_API_URL.strip().rstrip("/")
    if not waha_url:
        return False, "WAHA_API_URL belum dikonfigurasi"

    direct_headers = {"Content-Type": "application/json"}
    if settings.WAHA_API_KEY.strip():
        direct_headers["X-Api-Key"] = settings.WAHA_API_KEY.strip()

    try:
        async with httpx.AsyncClient(timeout=6.0) as client:
            resp = await client.post(
                f"{waha_url}/api/sendText",
                json={
                    "session": settings.WAHA_SESSION,
                    "chatId": f"{norm_phone}@c.us",
                    "text": build_waha_message(event_type, payload),
                },
                headers=direct_headers,
            )
            if 200 <= resp.status_code < 300:
                return True, f"waha:{resp.status_code}"
            return False, f"WAHA HTTP {resp.status_code}"
    except Exception as exc:
        logger.warning("Direct WAHA sendText failed (%s): %s", waha_url, exc)
        return False, f"WAHA unreachable: {exc}"


async def send_division_notification(
    event_type: str,
    payload: dict[str, Any],
) -> tuple[bool, str]:
    """Record notification to app.notifications (best-effort) and post to n8n Telegram notifier."""
    from app.services.notifications_service import record_notification_from_event

    await record_notification_from_event(event_type, payload)

    webhook_url = settings.N8N_DIVISION_NOTIFY_WEBHOOK_URL.strip()
    if not webhook_url:
        return False, "N8N_DIVISION_NOTIFY_WEBHOOK_URL belum dikonfigurasi"

    headers = {"Content-Type": "application/json"}
    if settings.N8N_WEBHOOK_SECRET.strip():
        headers["X-Webhook-Secret"] = settings.N8N_WEBHOOK_SECRET.strip()

    try:
        async with httpx.AsyncClient(timeout=4.0) as client:
            resp = await client.post(
                webhook_url,
                json={"event": event_type, **payload},
                headers=headers,
            )
        if 200 <= resp.status_code < 300:
            return True, f"n8n:{resp.status_code}"
        logger.warning(
            "n8n division notify returned HTTP %s for event %s",
            resp.status_code,
            event_type,
        )
        return False, f"n8n division notify HTTP {resp.status_code}"
    except Exception as exc:
        logger.warning("n8n division notify unreachable (%s): %s", event_type, exc)
        return False, f"n8n division notify unreachable: {exc}"


async def list_sellers(pg_db: AsyncSession) -> list[dict[str, Any]]:
    """Return all official Kopibara branches with active and low-stock product counts."""
    query = text(
        """
        SELECT
            s.id,
            s.prefix,
            s.name,
            s.tagline,
            s.category,
            s.kota,
            s.whatsapp_phone,
            s.avatar_url,
            s.rating,
            s.created_at,
            COALESCE(SUM(CASE WHEN p.is_active THEN 1 ELSE 0 END), 0)::int AS product_count,
            COALESCE(SUM(CASE WHEN p.is_active AND p.stock <= 5 THEN 1 ELSE 0 END), 0)::int AS low_stock_count
        FROM app.shop_sellers s
        LEFT JOIN app.shop_products p ON p.seller_id = s.id
        GROUP BY s.id
        ORDER BY s.name ASC
        """
    )
    res = await pg_db.execute(query)
    items: list[dict[str, Any]] = []
    for row in res.mappings().all():
        serialized = _serialize_row(dict(row))
        serialized["product_count"] = int(serialized.get("product_count") or 0)
        serialized["low_stock_count"] = int(serialized.get("low_stock_count") or 0)
        items.append(serialized)
    return items


async def list_products(
    pg_db: AsyncSession,
    q: str | None = None,
    category: str | None = None,
    kota: str | None = None,
    seller_id: str | None = None,
    core_only: bool = False,
    in_stock_only: bool = False,
    sort_by: str = "popular",
    limit: int = 24,
    offset: int = 0,
) -> dict[str, Any]:
    """Query PostgreSQL JSONB product catalog with filters and whitelisted sorting."""
    conditions: list[str] = ["is_active = TRUE"]
    filter_params: dict[str, Any] = {}

    if category and category.strip() and category.strip().upper() != "ALL":
        conditions.append("category = :category")
        filter_params["category"] = category.strip()
    if kota and kota.strip() and kota.strip().upper() != "ALL":
        norm_kota = CITY_ALIASES.get(kota.strip().lower(), kota.strip())
        conditions.append("LOWER(kota) = LOWER(:kota)")
        filter_params["kota"] = norm_kota
    if seller_id and seller_id.strip() and seller_id.strip().upper() != "ALL":
        conditions.append("seller_id = :seller_id")
        filter_params["seller_id"] = seller_id.strip()
    if core_only:
        conditions.append("is_core = TRUE")
    if in_stock_only:
        conditions.append("stock > 0")
    if q and q.strip():
        filter_params["q_like"] = f"%{q.strip()}%"
        conditions.append(
            "("
            "name ILIKE :q_like "
            "OR description ILIKE :q_like "
            "OR category ILIKE :q_like "
            "OR tags::text ILIKE :q_like "
            "OR specs::text ILIKE :q_like"
            ")"
        )

    where_sql = " AND ".join(conditions)
    order_sql = _PRODUCT_SORT_SQL.get(sort_by, _PRODUCT_SORT_SQL["popular"])

    count_res = await pg_db.execute(
        text(f"SELECT COUNT(*) AS total FROM app.shop_products WHERE {where_sql}"),
        filter_params,
    )
    total = int(count_res.scalar_one() or 0)

    data_params = {**filter_params, "limit": limit, "offset": offset}
    data_res = await pg_db.execute(
        text(
            f"""
            SELECT
                id, seller_id, seller_name, kota, category, is_core,
                name, description, price, original_price, stock, image_url,
                tags, specs, sold_count, rating, is_active, updated_at
            FROM app.shop_products
            WHERE {where_sql}
            ORDER BY {order_sql}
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


async def get_product_detail(pg_db: AsyncSession, product_id: str) -> dict[str, Any]:
    """Fetch a single product record including polymorphic JSONB specs."""
    res = await pg_db.execute(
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
    row = res.mappings().first()
    if not row:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Produk '{product_id}' tidak ditemukan.",
        )
    return _serialize_row(dict(row))


def _ensure_single_branch_cart(found_rows: list[dict[str, Any]], product_ids: list[str]) -> None:
    """Verify every item exists and all cart items belong to a single Kopibara branch."""
    found_ids = {r["id"] for r in found_rows}
    missing = [pid for pid in product_ids if pid not in found_ids]
    if missing:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Produk '{missing[0]}' tidak ditemukan.",
        )

    distinct_sellers = {r["seller_id"] for r in found_rows}
    distinct_kotas = {str(r["kota"]).strip().lower() for r in found_rows}
    if len(distinct_sellers) > 1 or len(distinct_kotas) > 1:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Satu transaksi checkout hanya berlaku untuk 1 cabang Kopibara. Silakan pisahkan keranjang per cabang.",
        )


async def checkout_order(pg_db: AsyncSession, req: CartCheckoutRequest) -> dict[str, Any]:
    """Execute single-branch ACID Postgres checkout, sales_submissions bridge, and WAHA notify."""
    try:
        norm_phone = normalize_wa_phone(req.buyer_phone)
    except ValueError as exc:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc)) from exc

    merged_qty: dict[str, int] = {}
    for item in req.items:
        merged_qty[item.product_id] = merged_qty.get(item.product_id, 0) + int(item.qty)
    product_ids = sorted(merged_qty.keys())

    lookup_res = await pg_db.execute(
        text(
            """
            SELECT id, seller_id, seller_name, kota, is_active
            FROM app.shop_products
            WHERE id = ANY(CAST(:product_ids AS text[]))
            """
        ),
        {"product_ids": product_ids},
    )
    found_rows = [dict(r) for r in lookup_res.mappings().all()]
    _ensure_single_branch_cart(found_rows, product_ids)

    now_utc = datetime.now(timezone.utc)
    now_wib = now_utc.astimezone(JAKARTA_TZ)
    suffix = uuid.uuid4().hex[:6].upper()
    order_id = f"HLU-{now_wib.strftime('%Y%m%d')}-{suffix}"
    tanggal_wib = now_wib.date().isoformat()

    decremented: list[tuple[dict[str, Any], int]] = []
    try:
        # Lock and decrement stock in deterministic product_id order to prevent deadlocks.
        for pid in product_ids:
            qty = merged_qty[pid]
            upd_res = await pg_db.execute(
                text(
                    """
                    UPDATE app.shop_products
                    SET stock = stock - :qty,
                        sold_count = sold_count + :qty,
                        updated_at = now()
                    WHERE id = :pid
                      AND is_active = TRUE
                      AND stock >= :qty
                    RETURNING id, seller_id, seller_name, kota, name, price, stock, sold_count
                    """
                ),
                {"pid": pid, "qty": qty},
            )
            updated_row = upd_res.mappings().first()
            if not updated_row:
                await pg_db.rollback()
                raise HTTPException(
                    status_code=status.HTTP_409_CONFLICT,
                    detail=f"Stok produk '{pid}' tidak mencukupi atau produk non-aktif.",
                )
            decremented.append((dict(updated_row), qty))

        branch_seller_id = decremented[0][0]["seller_id"]
        branch_kota = decremented[0][0]["kota"]

        order_items: list[dict[str, Any]] = []
        bridge_rows: list[dict[str, Any]] = []
        total_amount = 0

        for idx, (prod, qty) in enumerate(decremented, start=1):
            unit_price = int(prod["price"])
            subtotal = unit_price * qty
            total_amount += subtotal
            trx_id = f"HLU-{suffix}-{idx:02d}"
            order_items.append(
                {
                    "product_id": prod["id"],
                    "seller_id": prod["seller_id"],
                    "seller_name": prod.get("seller_name", prod["seller_id"]),
                    "kota": prod["kota"],
                    "name": prod["name"],
                    "qty": qty,
                    "unit_price": unit_price,
                    "subtotal": subtotal,
                    "trx_id": trx_id,
                    "remaining_stock": int(prod["stock"]),
                }
            )
            approval_status = "APPROVED" if qty <= 1000 else "PENDING"
            approved_by = "kopibara_auto" if approval_status == "APPROVED" else None
            c_hash = sales_service.compute_content_hash(
                trx_id=trx_id,
                tanggal=tanggal_wib,
                kota=prod["kota"],
                produk=prod["name"],
                qty=qty,
                harga_satuan=unit_price,
                kanal="web",
            )
            bridge_rows.append(
                {
                    "batch_id": order_id,
                    "baris": idx,
                    "trx_id": trx_id,
                    "tanggal": tanggal_wib,
                    "kota": prod["kota"],
                    "produk": prod["name"],
                    "qty": str(qty),
                    "harga_satuan": str(unit_price),
                    "kanal": "web",
                    "source_system": "kopibara_web",
                    "approval_status": approval_status,
                    "approved_by": approved_by,
                    "content_hash": c_hash,
                }
            )

        order_doc: dict[str, Any] = {
            "id": order_id,
            "seller_id": branch_seller_id,
            "kota": branch_kota,
            "buyer_session_id": req.buyer_session_id,
            "buyer_name": req.buyer_name,
            "buyer_phone": norm_phone,
            "buyer_city": req.buyer_city,
            "buyer_address": req.buyer_address,
            "payment_method": req.payment_method,
            "payment_status": "PAID",
            "order_status": "PAID",
            "items": order_items,
            "total_amount": total_amount,
            "waha_notified": False,
            "waha_detail": "pending",
            "dwh_synced": True,
            "created_at": now_utc,
        }

        await pg_db.execute(
            text(
                """
                INSERT INTO app.shop_orders (
                    id, seller_id, kota, buyer_session_id, buyer_name, buyer_phone,
                    buyer_city, buyer_address, payment_method, payment_status,
                    order_status, items, total_amount, waha_notified,
                    waha_detail, dwh_synced, created_at
                )
                VALUES (
                    :id, :seller_id, :kota, :buyer_session_id, :buyer_name, :buyer_phone,
                    :buyer_city, :buyer_address, :payment_method, :payment_status,
                    :order_status, CAST(:items AS jsonb), :total_amount, :waha_notified,
                    :waha_detail, :dwh_synced, :created_at
                )
                """
            ),
            {
                **order_doc,
                "items": json.dumps(order_items),
            },
        )

        await pg_db.execute(
            text(
                """
                INSERT INTO app.sales_submissions (
                    batch_id, baris, trx_id, tanggal, kota, produk, qty,
                    harga_satuan, kanal, source_system, approval_status,
                    approved_by, content_hash
                )
                VALUES (
                    :batch_id, :baris, :trx_id, :tanggal, :kota, :produk, :qty,
                    :harga_satuan, :kanal, :source_system, :approval_status,
                    :approved_by, :content_hash
                )
                ON CONFLICT (content_hash) WHERE approval_status = 'REJECTED' DO NOTHING
                """
            ),
            bridge_rows,
        )

        await pg_db.execute(
            text(
                """
                INSERT INTO app.shop_events (
                    id, event_type, buyer_session_id, product_id,
                    seller_id, metadata, created_at
                )
                VALUES (
                    :id, 'checkout', :buyer_session_id, :product_id,
                    :seller_id, CAST(:metadata AS jsonb), :created_at
                )
                """
            ),
            {
                "id": uuid.uuid4().hex,
                "buyer_session_id": req.buyer_session_id,
                "product_id": order_items[0]["product_id"],
                "seller_id": branch_seller_id,
                "metadata": json.dumps(
                    {
                        "order_id": order_id,
                        "total_amount": total_amount,
                        "item_count": len(order_items),
                    }
                ),
                "created_at": now_utc,
            },
        )

        await pg_db.commit()
    except HTTPException:
        raise
    except Exception as exc:
        await pg_db.rollback()
        logger.exception("Checkout transaction failed for session %s", req.buyer_session_id)
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail="Checkout gagal diproses karena gangguan sistem. Silakan coba lagi.",
        ) from exc

    # Post-commit non-blocking WAHA (customer-only) & Telegram division notifications
    summary_text = ", ".join(f"{it['name']} x{it['qty']}" for it in order_items[:3])
    if len(order_items) > 3:
        summary_text += f" (+{len(order_items) - 3} item lain)"

    waha_ok, waha_detail = await send_waha_notification(
        "order_paid",
        norm_phone,
        {
            "order_id": order_id,
            "buyer_name": req.buyer_name,
            "payment_method": req.payment_method,
            "total_formatted": format_rupiah(total_amount),
            "summary": summary_text,
            "items": order_items,
        },
    )

    await send_division_notification(
        "order_paid",
        {
            "order_id": order_id,
            "seller_id": branch_seller_id,
            "kota": branch_kota,
            "buyer_name": req.buyer_name,
            "buyer_phone": norm_phone,
            "payment_method": req.payment_method,
            "total_amount": total_amount,
            "total_formatted": format_rupiah(total_amount),
            "summary": summary_text,
            "waha_notified": waha_ok,
        },
    )

    low_stock_items = [prod for prod, _qty in decremented if int(prod["stock"]) <= 5]
    for prod in low_stock_items:
        await send_division_notification(
            "stock_low",
            {
                "seller_id": prod["seller_id"],
                "seller_name": prod.get("seller_name", branch_seller_id),
                "kota": prod["kota"],
                "product_id": prod["id"],
                "product_name": prod["name"],
                "stock": int(prod["stock"]),
            },
        )

    try:
        await pg_db.execute(
            text(
                """
                UPDATE app.shop_orders
                SET waha_notified = :waha_notified,
                    waha_detail = :waha_detail
                WHERE id = :order_id
                """
            ),
            {
                "order_id": order_id,
                "waha_notified": waha_ok,
                "waha_detail": waha_detail,
            },
        )
        await pg_db.commit()
    except Exception as exc:
        await pg_db.rollback()
        logger.warning("Failed updating WAHA status on order %s: %s", order_id, exc)

    order_doc["waha_notified"] = waha_ok
    order_doc["waha_detail"] = waha_detail
    return _serialize_row(order_doc)


async def list_buyer_orders(
    pg_db: AsyncSession,
    buyer_session_id: str,
    limit: int = 30,
) -> list[dict[str, Any]]:
    """List order history strictly scoped to a single buyer_session_id."""
    session_id = buyer_session_id.strip()
    if not session_id:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="buyer_session_id wajib diisi.",
        )

    res = await pg_db.execute(
        text(
            """
            SELECT
                id, seller_id, kota, buyer_session_id, buyer_name, buyer_phone,
                buyer_city, buyer_address, payment_method, payment_status,
                order_status, items, total_amount, waha_notified,
                waha_detail, dwh_synced, created_at
            FROM app.shop_orders
            WHERE buyer_session_id = :buyer_session_id
            ORDER BY created_at DESC
            LIMIT :limit
            """
        ),
        {"buyer_session_id": session_id, "limit": limit},
    )
    orders = [_serialize_row(dict(row)) for row in res.mappings().all()]
    from app.services.logistics_service import attach_shipments_to_orders

    return await attach_shipments_to_orders(pg_db, orders)


async def start_or_get_chat_thread(
    pg_db: AsyncSession,
    payload: ChatThreadStartRequest,
) -> dict[str, Any]:
    """Get or create a Buyer <-> Branch thread and optionally post an initial buyer message."""
    seller_res = await pg_db.execute(
        text("SELECT id, name, kota FROM app.shop_sellers WHERE id = :seller_id"),
        {"seller_id": payload.seller_id},
    )
    seller = seller_res.mappings().first()
    if not seller:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Cabang '{payload.seller_id}' tidak ditemukan.",
        )

    valid_product_id: str | None = None
    prod_name: str | None = None
    if payload.product_id:
        prod_res = await pg_db.execute(
            text(
                """
                SELECT id, name
                FROM app.shop_products
                WHERE id = :product_id
                  AND seller_id = :seller_id
                """
            ),
            {"product_id": payload.product_id, "seller_id": payload.seller_id},
        )
        prod_row = prod_res.mappings().first()
        if prod_row:
            valid_product_id = prod_row["id"]
            prod_name = prod_row["name"]

    now = datetime.now(timezone.utc)
    existing_res = await pg_db.execute(
        text(
            """
            SELECT *
            FROM app.shop_chat_threads
            WHERE buyer_session_id = :buyer_session_id
              AND seller_id = :seller_id
            """
        ),
        {
            "buyer_session_id": payload.buyer_session_id,
            "seller_id": payload.seller_id,
        },
    )
    existing = existing_res.mappings().first()

    if not existing:
        candidate = {
            "id": f"THR-{uuid.uuid4().hex[:10].upper()}",
            "buyer_session_id": payload.buyer_session_id,
            "buyer_name": payload.buyer_name,
            "buyer_phone": payload.buyer_phone or "",
            "seller_id": payload.seller_id,
            "seller_name": seller["name"],
            "product_id": valid_product_id,
            "product_name": prod_name,
            "last_message": "",
            "unread_for_seller": 0,
            "unread_for_buyer": 0,
            "updated_at": now,
        }
        ins_res = await pg_db.execute(
            text(
                """
                INSERT INTO app.shop_chat_threads (
                    id, buyer_session_id, buyer_name, buyer_phone,
                    seller_id, seller_name, product_id, product_name,
                    last_message, unread_for_seller, unread_for_buyer, updated_at
                )
                VALUES (
                    :id, :buyer_session_id, :buyer_name, :buyer_phone,
                    :seller_id, :seller_name, :product_id, :product_name,
                    :last_message, :unread_for_seller, :unread_for_buyer, :updated_at
                )
                ON CONFLICT (buyer_session_id, seller_id)
                DO UPDATE SET updated_at = EXCLUDED.updated_at
                RETURNING *
                """
            ),
            candidate,
        )
        thread = dict(ins_res.mappings().first() or candidate)
        await pg_db.commit()
    elif valid_product_id and prod_name:
        upd_res = await pg_db.execute(
            text(
                """
                UPDATE app.shop_chat_threads
                SET product_id = :product_id,
                    product_name = :product_name,
                    updated_at = :updated_at
                WHERE id = :thread_id
                RETURNING *
                """
            ),
            {
                "thread_id": existing["id"],
                "product_id": valid_product_id,
                "product_name": prod_name,
                "updated_at": now,
            },
        )
        thread = dict(upd_res.mappings().first() or existing)
        thread["product_id"] = valid_product_id
        thread["product_name"] = prod_name
        await pg_db.commit()
    else:
        thread = dict(existing)

    if payload.initial_message and payload.initial_message.strip():
        msg = await post_buyer_chat_message(
            pg_db,
            thread["id"],
            BuyerChatMessageCreateRequest(
                buyer_session_id=payload.buyer_session_id,
                sender_name=payload.buyer_name,
                text=payload.initial_message.strip(),
            ),
        )
        thread["last_message"] = msg["text"][:140]
        thread["unread_for_seller"] = int(thread.get("unread_for_seller") or 0) + 1
        thread["updated_at"] = msg["created_at"]

    return _serialize_row(thread)


async def list_buyer_chat_threads(
    pg_db: AsyncSession,
    buyer_session_id: str,
) -> list[dict[str, Any]]:
    """List chat threads strictly owned by buyer_session_id."""
    session_id = buyer_session_id.strip()
    if not session_id:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="buyer_session_id wajib diisi.",
        )

    res = await pg_db.execute(
        text(
            """
            SELECT *
            FROM app.shop_chat_threads
            WHERE buyer_session_id = :buyer_session_id
            ORDER BY updated_at DESC
            LIMIT 100
            """
        ),
        {"buyer_session_id": session_id},
    )
    return [_serialize_row(dict(row)) for row in res.mappings().all()]


async def _get_owned_buyer_thread(
    pg_db: AsyncSession,
    thread_id: str,
    buyer_session_id: str,
) -> dict[str, Any]:
    """Fetch a thread and enforce buyer_session_id ownership (400/404/403)."""
    session_id = buyer_session_id.strip()
    if len(session_id) < 2:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="buyer_session_id wajib diisi minimal 2 karakter.",
        )
    res = await pg_db.execute(
        text(
            """
            SELECT id, buyer_session_id, buyer_name, seller_id, seller_name, product_name
            FROM app.shop_chat_threads
            WHERE id = :thread_id
            """
        ),
        {"thread_id": thread_id},
    )
    thread = res.mappings().first()
    if not thread:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Thread '{thread_id}' tidak ditemukan.",
        )
    if thread["buyer_session_id"] != session_id:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Akses thread chat milik sesi pembeli lain ditolak.",
        )
    return dict(thread)


async def list_buyer_chat_messages(
    pg_db: AsyncSession,
    thread_id: str,
    buyer_session_id: str,
) -> list[dict[str, Any]]:
    """Fetch ordered messages for an owned buyer thread and reset unread_for_buyer."""
    await _get_owned_buyer_thread(pg_db, thread_id, buyer_session_id)

    await pg_db.execute(
        text("UPDATE app.shop_chat_threads SET unread_for_buyer = 0 WHERE id = :thread_id"),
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
    items = []
    for row in res.mappings().all():
        serialized = _serialize_row(dict(row))
        if not isinstance(serialized.get("attachments"), list):
            serialized["attachments"] = []
        items.append(serialized)
    return items


async def post_buyer_chat_message(
    pg_db: AsyncSession,
    thread_id: str,
    payload: BuyerChatMessageCreateRequest,
) -> dict[str, Any]:
    """Append a buyer message to an owned thread while forcing sender_role='buyer'."""
    owned_thread = await _get_owned_buyer_thread(pg_db, thread_id, payload.buyer_session_id)

    now = datetime.now(timezone.utc)
    clean_text = payload.text.strip()
    msg_candidate = {
        "id": f"MSG-{uuid.uuid4().hex[:12].upper()}",
        "thread_id": thread_id,
        "sender_role": "buyer",
        "sender_name": payload.sender_name,
        "text": clean_text,
        "attachments": [],
        "created_at": now,
    }
    ins_res = await pg_db.execute(
        text(
            """
            INSERT INTO app.shop_chat_messages (
                id, thread_id, sender_role, sender_name, text, attachments, created_at
            )
            VALUES (
                :id, :thread_id, 'buyer', :sender_name, :text, '[]'::jsonb, :created_at
            )
            RETURNING id, thread_id, sender_role, sender_name, text, attachments, created_at
            """
        ),
        {
            "id": msg_candidate["id"],
            "thread_id": thread_id,
            "sender_name": payload.sender_name,
            "text": clean_text,
            "created_at": now,
        },
    )
    msg_row = dict(ins_res.mappings().first() or msg_candidate)
    msg_row["sender_role"] = "buyer"

    await pg_db.execute(
        text(
            """
            UPDATE app.shop_chat_threads
            SET last_message = :last_message,
                unread_for_seller = unread_for_seller + 1,
                updated_at = :updated_at
            WHERE id = :thread_id
            """
        ),
        {
            "thread_id": thread_id,
            "last_message": clean_text[:140],
            "updated_at": now,
        },
    )
    await pg_db.commit()

    thread_meta = dict(owned_thread)
    try:
        meta_res = await pg_db.execute(
            text(
                """
                SELECT
                    t.seller_id,
                    t.seller_name,
                    t.buyer_name,
                    t.product_name,
                    s.kota AS kota
                FROM app.shop_chat_threads t
                LEFT JOIN app.shop_sellers s ON s.id = t.seller_id
                WHERE t.id = :thread_id
                """
            ),
            {"thread_id": thread_id},
        )
        meta_row = meta_res.mappings().first()
        if meta_row:
            thread_meta.update({k: v for k, v in dict(meta_row).items() if v is not None})
    except Exception as exc:
        logger.debug("Chat thread metadata lookup skipped for notify: %s", exc)

    await send_division_notification(
        "buyer_chat_message",
        {
            "thread_id": thread_id,
            "seller_id": str(thread_meta.get("seller_id") or ""),
            "seller_name": str(thread_meta.get("seller_name") or ""),
            "kota": str(thread_meta.get("kota") or ""),
            "buyer_name": str(thread_meta.get("buyer_name") or payload.sender_name),
            "product_name": thread_meta.get("product_name"),
            "text": clean_text,
        },
    )
    return _serialize_row(msg_row)


def _extract_ai_filters(question: str) -> dict[str, Any]:
    """Parse city, max budget, Kopibara category hint, and search keywords from buyer query."""
    lower = question.lower()
    detected_city = None
    for alias, canonical in CITY_ALIASES.items():
        if re.search(rf"\b{re.escape(alias)}\b", lower):
            detected_city = canonical
            break

    max_price: int | None = None
    budget_match = re.search(
        r"(?:bawah|kurang dari|maks(?:imal)?|under|<)\s*(?:rp\.?\s*)?(\d+(?:[.,]\d+)*)\s*(miliar|milyar|m|jt|juta|rb|ribu)?",
        lower,
    )
    if budget_match:
        raw_num = budget_match.group(1)
        unit = (budget_match.group(2) or "").lower()
        if unit in ("miliar", "milyar", "m"):
            max_price = int(float(raw_num.replace(",", ".")) * 1_000_000_000)
        elif unit in ("jt", "juta"):
            max_price = int(float(raw_num.replace(",", ".")) * 1_000_000)
        elif unit in ("rb", "ribu"):
            max_price = int(float(raw_num.replace(",", ".")) * 1_000)
        elif re.fullmatch(r"\d{1,3}(?:\.\d{3})+", raw_num):
            max_price = int(raw_num.replace(".", ""))
        else:
            max_price = int(float(raw_num.replace(",", ".")))

    detected_category = None
    for hint, cat in CATEGORY_HINTS.items():
        if re.search(rf"\b{re.escape(hint)}\b", lower):
            detected_category = cat
            break

    raw_tokens = re.findall(r"[a-z0-9\-]+", lower)
    keywords = [
        tok
        for tok in raw_tokens
        if len(tok) >= 3
        and tok not in STOPWORDS
        and tok not in CITY_ALIASES
        and not re.fullmatch(r"\d+(?:jt|rb|ribu|juta|m)?", tok)
    ][:4]

    return {
        "kota": detected_city,
        "max_price": max_price,
        "category": detected_category,
        "keywords": keywords,
    }


async def _query_ai_products(
    pg_db: AsyncSession,
    kota: str | None = None,
    max_price: int | None = None,
    category: str | None = None,
    keywords: list[str] | None = None,
) -> list[dict[str, Any]]:
    """Run parameterized catalog product query for Kopibara Tanya Kafi."""
    conditions = ["is_active = TRUE", "stock > 0"]
    params: dict[str, Any] = {}

    if kota:
        conditions.append("LOWER(kota) = LOWER(:kota)")
        params["kota"] = kota
    if max_price is not None:
        conditions.append("price <= :max_price")
        params["max_price"] = max_price
    if keywords:
        kw_clauses: list[str] = []
        for idx, kw in enumerate(keywords):
            key = f"kw_{idx}"
            params[key] = f"%{kw}%"
            kw_clauses.append(
                f"(name ILIKE :{key} OR description ILIKE :{key} OR category ILIKE :{key} "
                f"OR tags::text ILIKE :{key} OR specs::text ILIKE :{key})"
            )
        conditions.append(f"({' OR '.join(kw_clauses)})")
    elif category:
        conditions.append("category = :category")
        params["category"] = category

    where_sql = " AND ".join(conditions)
    res = await pg_db.execute(
        text(
            f"""
            SELECT
                id, seller_id, seller_name, kota, category, is_core,
                name, description, price, original_price, stock, image_url,
                tags, specs, sold_count, rating, is_active, updated_at
            FROM app.shop_products
            WHERE {where_sql}
            ORDER BY sold_count DESC, rating DESC, id ASC
            LIMIT 5
            """
        ),
        params,
    )
    return [dict(r) for r in res.mappings().all()]


async def _query_ai_products_by_ids(
    pg_db: AsyncSession,
    product_ids: list[str],
) -> list[dict[str, Any]]:
    """Fetch active Kopibara products by exact ID list while preserving recommendation order."""
    if not product_ids:
        return []
    res = await pg_db.execute(
        text(
            """
            SELECT
                id, seller_id, seller_name, kota, category, is_core,
                name, description, price, original_price, stock, image_url,
                tags, specs, sold_count, rating, is_active, updated_at
            FROM app.shop_products
            WHERE is_active = TRUE
              AND id = ANY(CAST(:product_ids AS text[]))
            """
        ),
        {"product_ids": product_ids},
    )
    by_id = {str(r["id"]): dict(r) for r in res.mappings().all()}
    return [by_id[pid] for pid in product_ids if pid in by_id]


async def _call_n8n_kafi(req: AiAssistantRequest) -> dict[str, Any] | None:
    """Forward Tanya Kafi question to n8n wf_kafi_chatbot when configured."""
    webhook_url = settings.N8N_KAFI_WEBHOOK_URL.strip()
    if not webhook_url:
        return None

    headers: dict[str, str] = {"Content-Type": "application/json"}
    secret = settings.N8N_WEBHOOK_SECRET.strip()
    if secret:
        headers["X-Webhook-Secret"] = secret

    session_key = (
        req.buyer_session_id
        if req.buyer_session_id.startswith("kafi:")
        else f"kafi:{req.buyer_session_id}"
    )

    try:
        async with httpx.AsyncClient(timeout=35.0) as client:
            resp = await client.post(
                webhook_url,
                headers=headers,
                json={
                    "session_id": session_key[:120],
                    "question": req.question,
                    "active_branch": req.active_branch or "",
                },
            )
        if resp.status_code != 200:
            logger.warning("n8n Kafi returned HTTP %s; using local fallback.", resp.status_code)
            return None
        payload = resp.json()
        if isinstance(payload, dict) and str(payload.get("answer") or "").strip():
            return payload
    except Exception as exc:
        logger.warning("n8n Kafi webhook unavailable (%s); using local fallback.", type(exc).__name__)
    return None


async def ask_shop_assistant(pg_db: AsyncSession, req: AiAssistantRequest) -> dict[str, Any]:
    """Tanya Kafi assistant powered by n8n AI Barista workflow with safe local catalog fallback."""
    filters = _extract_ai_filters(req.question)
    n8n_result = await _call_n8n_kafi(req)

    serialized_products: list[dict[str, Any]] = []
    answer = ""
    logged_filters: dict[str, Any]

    if n8n_result is not None:
        answer = str(n8n_result.get("answer") or "").strip()
        show_products = bool(n8n_result.get("show_products"))
        candidate_ids = n8n_result.get("recommended_product_ids")
        rec_ids: list[str] = []
        if show_products and isinstance(candidate_ids, list):
            seen_ids: set[str] = set()
            for item in candidate_ids:
                cleaned_id = str(item or "").strip()
                if cleaned_id and cleaned_id not in seen_ids:
                    seen_ids.add(cleaned_id)
                    rec_ids.append(cleaned_id)
                    if len(rec_ids) >= 5:
                        break
        if show_products and rec_ids:
            matched_rows = await _query_ai_products_by_ids(pg_db, rec_ids)
            serialized_products = [_serialize_row(m) for m in matched_rows]
        logged_filters = {
            **filters,
            "source": "n8n_kafi",
            "intent": str(n8n_result.get("intent") or "coffee_chat"),
            "show_products": bool(show_products and serialized_products),
            "active_branch": req.active_branch,
        }
    else:
        effective_kota = filters["kota"] or req.active_branch
        matches = await _query_ai_products(
            pg_db,
            kota=effective_kota,
            max_price=filters["max_price"],
            category=filters["category"],
            keywords=filters["keywords"] or None,
        )

        if not matches and (filters["category"] or effective_kota or filters["max_price"] is not None):
            matches = await _query_ai_products(
                pg_db,
                kota=effective_kota,
                max_price=filters["max_price"],
                category=filters["category"],
                keywords=None,
            )

        if not matches and not filters["kota"] and req.active_branch:
            matches = await _query_ai_products(
                pg_db,
                kota=None,
                max_price=filters["max_price"],
                category=filters["category"],
                keywords=filters["keywords"] or None,
            )

        fallback_note = ""
        if not matches:
            matches = await _query_ai_products(pg_db)
            fallback_note = " Belum ada yang persis cocok dengan sapaan itu, jadi saya pilihkan sajian paling hangat di Kopibara:"

        serialized_products = [_serialize_row(m) for m in matches]

        api_key = settings.OPENAI_API_KEY.strip()
        if api_key.startswith("sk-") and "CHANGE_ME" not in api_key and serialized_products:
            catalog_ctx = [
                {
                    "id": p["id"],
                    "name": p["name"],
                    "seller": p["seller_name"],
                    "kota": p["kota"],
                    "price": format_rupiah(p["price"]),
                    "stock": p["stock"],
                    "specs": p.get("specs", {}),
                }
                for p in serialized_products
            ]
            try:
                async with httpx.AsyncClient(timeout=12.0) as client:
                    resp = await client.post(
                        "https://api.openai.com/v1/chat/completions",
                        headers={"Authorization": f"Bearer {api_key}"},
                        json={
                            "model": settings.OPENAI_SHOP_MODEL,
                            "messages": [
                                {
                                    "role": "system",
                                    "content": (
                                        "Kamu Kafi, barista Kopibara dengan gaya bahasa puitis ala anak senja yang hangat dan ramah. "
                                        "Bantu pertanyaan soal kopi, resep seduh secara jelas, dan rekomendasi hanya dari daftar produk Kopibara berikut; "
                                        "tolak halus topik di luar kopi, jangan mengarang produk/harga lain, dan jangan sebut istilah teknis apa pun."
                                    ),
                                },
                                {
                                    "role": "user",
                                    "content": f"Cabang aktif: {req.active_branch or 'Semua Cabang'}\nPertanyaan pembeli: {req.question}\nData produk tersedia: {catalog_ctx}",
                                },
                            ],
                        },
                    )
                    if resp.status_code == 200:
                        data = resp.json()
                        answer = data["choices"][0]["message"]["content"].strip()
            except Exception as exc:
                logger.debug("OpenAI shopping fallback engaged: %s", exc)

        if not answer:
            if serialized_products:
                lines = [
                    f"Di antara aroma kopi yang pelan diseduh, berikut {len(serialized_products)} pilihan dari katalog Kopibara.{fallback_note}"
                ]
                for p in serialized_products[:3]:
                    lines.append(
                        f"• {p['name']} ({p['seller_name']}, {p['kota']}) — {format_rupiah(p['price'])}, stok {p['stock']}"
                    )
                lines.append("Klik tombol + Beli di kartu produk di bawah kalau ingin langsung menitipkannya ke keranjang Kopibara.")
                answer = "\n".join(lines)
            else:
                answer = "Maaf, rak seduh Kopibara sedang beristirahat sejenak atau stok belum tersedia."

        logged_filters = {
            **filters,
            "source": "local_fallback",
            "active_branch": req.active_branch,
        }

    now = datetime.now(timezone.utc)
    await pg_db.execute(
        text(
            """
            INSERT INTO app.shop_ai_chat_logs (
                id, buyer_session_id, question, answer,
                matched_product_ids, filters_used, created_at
            )
            VALUES (
                :id, :buyer_session_id, :question, :answer,
                CAST(:matched_product_ids AS jsonb),
                CAST(:filters_used AS jsonb),
                :created_at
            )
            """
        ),
        {
            "id": f"AI-{uuid.uuid4().hex[:10].upper()}",
            "buyer_session_id": req.buyer_session_id,
            "question": req.question,
            "answer": answer,
            "matched_product_ids": json.dumps([p["id"] for p in serialized_products]),
            "filters_used": json.dumps(logged_filters),
            "created_at": now,
        },
    )
    await pg_db.commit()

    return {
        "answer": answer,
        "filters_used": logged_filters,
        "products": serialized_products,
    }


async def cleanup_expired_shop_events(pg_db: AsyncSession, commit: bool = True) -> int:
    """Delete app.shop_events older than 30 days (replaces MongoDB TTL index)."""
    global _last_events_cleanup_at
    res = await pg_db.execute(
        text("DELETE FROM app.shop_events WHERE created_at < now() - interval '30 days'")
    )
    if commit:
        await pg_db.commit()
    _last_events_cleanup_at = time.monotonic()
    return int(getattr(res, "rowcount", 0) or 0)


async def log_shop_event(pg_db: AsyncSession, req: ShopEventRequest) -> dict[str, Any]:
    """Record buyer storefront clickstream event into app.shop_events with lazy 30d cleanup."""
    event_id = uuid.uuid4().hex
    created_at = req.created_at or datetime.now(timezone.utc)
    await pg_db.execute(
        text(
            """
            INSERT INTO app.shop_events (
                id, event_type, buyer_session_id, product_id,
                seller_id, metadata, created_at
            )
            VALUES (
                :id, :event_type, :buyer_session_id, :product_id,
                :seller_id, CAST(:metadata AS jsonb), :created_at
            )
            """
        ),
        {
            "id": event_id,
            "event_type": req.event_type,
            "buyer_session_id": req.buyer_session_id,
            "product_id": req.product_id,
            "seller_id": req.seller_id,
            "metadata": json.dumps(req.metadata or {}),
            "created_at": created_at,
        },
    )

    now_mono = time.monotonic()
    if (
        _last_events_cleanup_at is None
        or (now_mono - _last_events_cleanup_at) >= _EVENTS_RETENTION_INTERVAL_SECONDS
    ):
        await cleanup_expired_shop_events(pg_db, commit=False)

    await pg_db.commit()
    return {"logged": True, "id": event_id}

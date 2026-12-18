"""External 3PL logistics service backed by isolated `logistics` PostgreSQL schema."""

from __future__ import annotations

from datetime import datetime, timezone
import json
import logging
from typing import Any
import uuid

from fastapi import HTTPException, status
import httpx
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import settings
from app.models.shop_schemas import LogisticsWebhookRequest
from app.services import shop_service

logger = logging.getLogger(__name__)

COURIER_CATALOG: dict[str, str] = {
    "JNE": "JNE Regular",
    "SICEPAT": "SiCepat REG",
    "ANTERAJA": "AnterAja Reguler",
}

SHIPPING_STATUS_RANK: dict[str, int] = {
    "PICKUP": 1,
    "IN_TRANSIT": 2,
    "DELIVERED": 3,
}

SHIPPING_WAHA_LABELS: dict[str, str] = {
    "PICKUP": "Dijemput Kurir (PICKUP)",
    "IN_TRANSIT": "Dalam Perjalanan (IN_TRANSIT)",
    "DELIVERED": "DELIVERED",
}


def summarize_order_items(items_val: Any) -> str:
    """Build concise order items summary string for WAHA and division notifications."""
    parsed = items_val
    if isinstance(parsed, str):
        try:
            parsed = json.loads(parsed)
        except ValueError:
            parsed = []
    if isinstance(parsed, list) and parsed:
        summary = ", ".join(
            f"{it.get('name', 'Produk')} x{it.get('qty', 1)}"
            for it in parsed[:3]
            if isinstance(it, dict)
        )
        if summary and len(parsed) > 3:
            summary += f" (+{len(parsed) - 3} item lain)"
        if summary:
            return summary
    return "Pesanan Kopibara Anda"


def _serialize_shipment(
    shipment_row: dict[str, Any],
    events: list[dict[str, Any]],
) -> dict[str, Any]:
    data = shop_service._serialize_row(shipment_row)
    data["events"] = [shop_service._serialize_row(ev) for ev in events]
    return data


async def attach_shipments_to_orders(
    pg_db: AsyncSession,
    orders: list[dict[str, Any]],
) -> list[dict[str, Any]]:
    """Batch-load external 3PL shipments and checkpoints onto serialized order dicts."""
    if not orders:
        return orders

    order_ids = [str(o["id"]) for o in orders if o.get("id")]
    for order in orders:
        order["shipment"] = None

    if not order_ids:
        return orders

    ship_res = await pg_db.execute(
        text(
            """
            SELECT
                id, order_id, tracking_number, courier_code, courier_name,
                origin_city, destination_city, destination_address,
                current_status, dispatched_at, delivered_at, updated_at
            FROM logistics.shipments
            WHERE order_id = ANY(CAST(:order_ids AS text[]))
            """
        ),
        {"order_ids": order_ids},
    )
    ship_rows = [dict(r) for r in ship_res.mappings().all()]
    if not ship_rows:
        return orders

    shipment_ids = [str(r["id"]) for r in ship_rows if r.get("id")]
    events_by_shipment: dict[str, list[dict[str, Any]]] = {}
    if shipment_ids:
        ev_res = await pg_db.execute(
            text(
                """
                SELECT id, shipment_id, status, location, note, occurred_at
                FROM logistics.shipment_events
                WHERE shipment_id = ANY(CAST(:shipment_ids AS text[]))
                ORDER BY occurred_at ASC, id ASC
                """
            ),
            {"shipment_ids": shipment_ids},
        )
        for ev in ev_res.mappings().all():
            sid = str(ev["shipment_id"])
            events_by_shipment.setdefault(sid, []).append(dict(ev))

    shipments_by_order: dict[str, dict[str, Any]] = {}
    for row in ship_rows:
        sid = str(row["id"])
        shipments_by_order[str(row["order_id"])] = _serialize_shipment(
            row, events_by_shipment.get(sid, [])
        )

    for order in orders:
        oid = str(order.get("id") or "")
        if oid in shipments_by_order:
            order["shipment"] = shipments_by_order[oid]

    return orders


async def get_shipment_for_order(
    pg_db: AsyncSession,
    order_id: str,
) -> dict[str, Any] | None:
    """Fetch a single order's external 3PL shipment and events, or None."""
    probe = [{"id": order_id}]
    await attach_shipments_to_orders(pg_db, probe)
    return probe[0].get("shipment")


async def dispatch_order_to_mock_logistic(
    pg_db: AsyncSession,
    order: dict[str, Any],
    courier_code: str | None = None,
) -> tuple[dict[str, Any] | None, bool, str]:
    """Dispatch packed merchant order to external 3PL simulator in n8n (best-effort)."""
    order_id = str(order.get("id") or "").strip()
    if not order_id:
        return None, False, "missing_order_id"

    existing = await get_shipment_for_order(pg_db, order_id)
    if existing is not None:
        return existing, False, "already_dispatched"

    webhook_url = settings.N8N_MOCK_LOGISTIC_WEBHOOK_URL.strip()
    if not webhook_url:
        return None, False, "unconfigured"

    chosen_code = (courier_code or "JNE").strip().upper()
    if chosen_code not in COURIER_CATALOG:
        chosen_code = "JNE"
    chosen_name = COURIER_CATALOG[chosen_code]

    origin_city = str(order.get("kota") or "Jakarta")
    destination_city = str(order.get("buyer_city") or origin_city)
    destination_address = str(order.get("buyer_address") or "")
    recipient_name = str(order.get("buyer_name") or "Pelanggan Kopibara")
    merchant_name = f"Kopibara {origin_city}"

    headers = {"Content-Type": "application/json"}
    secret = settings.N8N_WEBHOOK_SECRET.strip()
    if secret:
        headers["X-Webhook-Secret"] = secret

    try:
        async with httpx.AsyncClient(timeout=8.0) as client:
            resp = await client.post(
                webhook_url,
                headers=headers,
                json={
                    "order_id": order_id,
                    "courier_code": chosen_code,
                    "courier_name": chosen_name,
                    "origin_city": origin_city,
                    "destination_city": destination_city,
                    "destination_address": destination_address,
                    "merchant_name": merchant_name,
                    "recipient_name": recipient_name,
                },
            )
    except Exception as exc:
        logger.warning(
            "Mock logistic webhook unreachable for order %s: %s",
            order_id,
            type(exc).__name__,
        )
        return None, False, f"unreachable:{type(exc).__name__}"

    if resp.status_code not in (200, 202):
        logger.warning(
            "Mock logistic webhook returned HTTP %s for order %s.",
            resp.status_code,
            order_id,
        )
        return None, False, f"http:{resp.status_code}"

    try:
        body = resp.json()
    except ValueError:
        body = {}

    tracking_number = str((body or {}).get("tracking_number") or "").strip()
    if not tracking_number:
        return None, False, "missing_tracking_number"

    res_code = str((body or {}).get("courier_code") or chosen_code).strip().upper()
    res_name = str((body or {}).get("courier_name") or COURIER_CATALOG.get(res_code, chosen_name)).strip()

    now = datetime.now(timezone.utc)
    shipment_id = f"SHP-{uuid.uuid4().hex[:12].upper()}"
    pickup_note = (
        f"Paket diserahkan oleh {merchant_name} ke jasa kirim {res_name} (No. Resi {tracking_number})."
    )

    ins_ship = await pg_db.execute(
        text(
            """
            INSERT INTO logistics.shipments (
                id, order_id, tracking_number, courier_code, courier_name,
                origin_city, destination_city, destination_address,
                current_status, dispatched_at, delivered_at, updated_at
            )
            VALUES (
                :id, :order_id, :tracking_number, :courier_code, :courier_name,
                :origin_city, :destination_city, :destination_address,
                'PICKUP', :now, NULL, :now
            )
            ON CONFLICT (order_id) DO NOTHING
            RETURNING id
            """
        ),
        {
            "id": shipment_id,
            "order_id": order_id,
            "tracking_number": tracking_number,
            "courier_code": res_code,
            "courier_name": res_name,
            "origin_city": origin_city,
            "destination_city": destination_city,
            "destination_address": destination_address,
            "now": now,
        },
    )
    created_row = ins_ship.mappings().first()
    if created_row:
        await pg_db.execute(
            text(
                """
                INSERT INTO logistics.shipment_events (
                    shipment_id, status, location, note, occurred_at
                )
                VALUES (
                    :shipment_id, 'PICKUP', :location, :note, :occurred_at
                )
                ON CONFLICT (shipment_id, status) DO NOTHING
                """
            ),
            {
                "shipment_id": str(created_row["id"]),
                "location": f"Gerai {merchant_name} ({origin_city})",
                "note": pickup_note,
                "occurred_at": now,
            },
        )
    await pg_db.commit()

    shipment = await get_shipment_for_order(pg_db, order_id)
    return shipment, True, f"n8n:{resp.status_code}"


async def handle_logistics_webhook(
    pg_db: AsyncSession,
    payload: LogisticsWebhookRequest,
) -> dict[str, Any]:
    """Process an idempotent, monotonic 3PL tracking callback into `logistics` schema."""
    order_res = await pg_db.execute(
        text(
            """
            SELECT
                id, seller_id, kota, buyer_name, buyer_phone,
                buyer_city, buyer_address, order_status, items
            FROM app.shop_orders
            WHERE id = :order_id
            """
        ),
        {"order_id": payload.order_id},
    )
    order = order_res.mappings().first()
    if not order:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Order '{payload.order_id}' tidak ditemukan.",
        )

    existing = await get_shipment_for_order(pg_db, payload.order_id)
    current_order_status = str(order.get("order_status") or "PAID").upper()

    if current_order_status == "DELIVERED" and payload.status != "DELIVERED":
        return {
            "ok": True,
            "ignored": True,
            "reason": "order_already_delivered",
            "order_id": payload.order_id,
            "order_status": current_order_status,
            "shipment": existing,
            "waha_notified": False,
        }

    if existing is not None:
        existing_rank = SHIPPING_STATUS_RANK.get(str(existing.get("current_status") or ""), 0)
        incoming_rank = SHIPPING_STATUS_RANK[payload.status]
        if existing_rank > incoming_rank:
            return {
                "ok": True,
                "ignored": True,
                "reason": "stale_status",
                "order_id": payload.order_id,
                "order_status": current_order_status,
                "shipment": existing,
                "waha_notified": False,
            }

    occurred_at = payload.occurred_at or datetime.now(timezone.utc)
    courier_code = payload.courier_code.upper()
    courier_name = payload.courier_name or COURIER_CATALOG.get(courier_code, "JNE Regular")
    origin_city = str(order.get("kota") or "Jakarta")
    destination_city = str(order.get("buyer_city") or origin_city)
    destination_address = str(order.get("buyer_address") or "")
    shipment_id = str(existing["id"]) if existing else f"SHP-{uuid.uuid4().hex[:12].upper()}"
    delivered_at = occurred_at if payload.status == "DELIVERED" else None

    upsert_res = await pg_db.execute(
        text(
            """
            INSERT INTO logistics.shipments (
                id, order_id, tracking_number, courier_code, courier_name,
                origin_city, destination_city, destination_address,
                current_status, dispatched_at, delivered_at, updated_at
            )
            VALUES (
                :id, :order_id, :tracking_number, :courier_code, :courier_name,
                :origin_city, :destination_city, :destination_address,
                :current_status, :occurred_at, :delivered_at, :occurred_at
            )
            ON CONFLICT (order_id) DO UPDATE
            SET current_status = EXCLUDED.current_status,
                courier_code = COALESCE(NULLIF(logistics.shipments.courier_code, ''), EXCLUDED.courier_code),
                courier_name = COALESCE(NULLIF(logistics.shipments.courier_name, ''), EXCLUDED.courier_name),
                delivered_at = CASE
                    WHEN EXCLUDED.current_status = 'DELIVERED'
                        THEN COALESCE(logistics.shipments.delivered_at, EXCLUDED.delivered_at)
                    ELSE logistics.shipments.delivered_at
                END,
                updated_at = EXCLUDED.updated_at
            RETURNING id, tracking_number, courier_name
            """
        ),
        {
            "id": shipment_id,
            "order_id": payload.order_id,
            "tracking_number": payload.tracking_number,
            "courier_code": courier_code,
            "courier_name": courier_name,
            "origin_city": origin_city,
            "destination_city": destination_city,
            "destination_address": destination_address,
            "current_status": payload.status,
            "occurred_at": occurred_at,
            "delivered_at": delivered_at,
        },
    )
    ship_row = upsert_res.mappings().first()
    resolved_shipment_id = str(ship_row["id"]) if ship_row else shipment_id
    resolved_tracking = str(ship_row["tracking_number"]) if ship_row else payload.tracking_number
    resolved_courier = str(ship_row["courier_name"]) if ship_row else courier_name

    ev_res = await pg_db.execute(
        text(
            """
            INSERT INTO logistics.shipment_events (
                shipment_id, status, location, note, occurred_at
            )
            VALUES (
                :shipment_id, :status, :location, :note, :occurred_at
            )
            ON CONFLICT (shipment_id, status) DO NOTHING
            RETURNING id
            """
        ),
        {
            "shipment_id": resolved_shipment_id,
            "status": payload.status,
            "location": payload.location,
            "note": payload.note,
            "occurred_at": occurred_at,
        },
    )
    event_inserted = ev_res.mappings().first() is not None

    order_transitioned = False
    effective_order_status = current_order_status
    if payload.status == "DELIVERED" and current_order_status != "DELIVERED":
        await pg_db.execute(
            text(
                """
                UPDATE app.shop_orders
                SET order_status = 'DELIVERED'
                WHERE id = :order_id
                """
            ),
            {"order_id": payload.order_id},
        )
        effective_order_status = "DELIVERED"
        order_transitioned = True

    await pg_db.commit()

    shipment = await get_shipment_for_order(pg_db, payload.order_id)

    waha_ok = False
    if event_inserted or order_transitioned:
        summary_text = summarize_order_items(order.get("items"))
        waha_status_label = SHIPPING_WAHA_LABELS.get(payload.status, payload.status)
        waha_ok, _waha_detail = await shop_service.send_waha_notification(
            "order_status_updated",
            str(order.get("buyer_phone") or ""),
            {
                "order_id": payload.order_id,
                "order_status": waha_status_label,
                "shipping_status": payload.status,
                "courier_name": resolved_courier,
                "tracking_number": resolved_tracking,
                "location": payload.location,
                "tracking_note": payload.note,
                "buyer_name": str(order.get("buyer_name") or ""),
                "buyer_city": destination_city,
                "summary": summary_text,
            },
        )
        if order_transitioned:
            await shop_service.send_division_notification(
                "order_status_updated",
                {
                    "order_id": payload.order_id,
                    "seller_id": str(order.get("seller_id") or ""),
                    "kota": origin_city,
                    "buyer_name": str(order.get("buyer_name") or ""),
                    "order_status": "DELIVERED",
                    "courier_name": resolved_courier,
                    "tracking_number": resolved_tracking,
                    "summary": summary_text,
                    "waha_notified": waha_ok,
                },
            )

    return {
        "ok": True,
        "ignored": False,
        "idempotent": not (event_inserted or order_transitioned),
        "order_id": payload.order_id,
        "order_status": effective_order_status,
        "shipment": shipment,
        "waha_notified": waha_ok,
    }

"""Operational notifications persistence, role/branch filtering, and read receipts."""

from __future__ import annotations

import asyncio
import json
import logging
from typing import Any

from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.database import AsyncSessionLocal
from app.core.security import UserScope, normalize_city

logger = logging.getLogger(__name__)

VALID_NOTIFICATION_CATEGORIES: tuple[str, ...] = (
    "stock",
    "approval",
    "chat",
    "error",
    "order",
)


def allowed_categories_for_role(role: str) -> tuple[str, ...]:
    """Return allowed notification categories aligned with Beesa Control Center RBAC."""
    clean_role = (role or "").strip().lower()
    if clean_role == "executive":
        return ("stock", "approval", "chat", "error", "order")
    if clean_role == "supervisor":
        return ("stock", "approval", "chat", "order", "error")
    if clean_role == "operator":
        return ("stock", "chat", "order", "approval")
    if clean_role == "regional":
        return ("error",)
    return ("error",)


def resolve_reader_key(user_scope: UserScope) -> str:
    """Derive a stable per-user key for app.notification_reads."""
    if user_scope.user_id is not None:
        return f"user:{int(user_scope.user_id)}"
    if user_scope.email:
        return f"email:{user_scope.email.strip().lower()}"
    return f"scope:{user_scope.scope}:{user_scope.branch_id}"


def _resolve_branch(raw_branch: Any) -> str:
    if not raw_branch or not isinstance(raw_branch, str):
        return "ALL"
    cleaned = raw_branch.strip()
    if not cleaned or cleaned.upper() == "ALL":
        return "ALL"
    normalized = normalize_city(cleaned)
    return normalized or "ALL"


def _parse_metadata(raw: Any) -> dict[str, Any]:
    if isinstance(raw, dict):
        return raw
    if isinstance(raw, str):
        try:
            parsed = json.loads(raw)
            return parsed if isinstance(parsed, dict) else {}
        except ValueError:
            return {}
    return {}


def _format_rupiah(value: Any) -> str:
    try:
        amount = round(float(value))
        return f"Rp {amount:,.0f}".replace(",", ".")
    except (TypeError, ValueError):
        return str(value or "-")


def build_notification_record(
    event_type: str,
    payload: dict[str, Any] | None = None,
) -> dict[str, Any] | None:
    """Map an operational webhook/service event into a persisted notification row."""
    clean_event = (event_type or "").strip()
    if not clean_event:
        return None
    data = dict(payload or {})

    if clean_event == "stock_low":
        branch = _resolve_branch(data.get("kota") or data.get("branch_id"))
        product_name = str(data.get("product_name") or "Produk Kopibara").strip()
        seller_name = str(data.get("seller_name") or branch).strip()
        stock_val = int(data.get("stock") or 0)
        return {
            "event_type": clean_event,
            "category": "stock",
            "severity": "warning",
            "title": f"Stok Menipis: {product_name}",
            "message": f"{seller_name} · sisa {stock_val} unit",
            "branch_id": branch,
            "target_page": "store",
            "metadata": {
                "seller_id": data.get("seller_id"),
                "product_id": data.get("product_id"),
                "stock": stock_val,
            },
        }

    if clean_event == "pending_submission":
        branch = _resolve_branch(data.get("kota") or data.get("branch_id"))
        mode_label = "Upload CSV" if data.get("mode") == "csv" else "Input Manual"
        count = int(data.get("count") or 1)
        product_summary = str(
            data.get("produk") or data.get("kanal") or "transaksi penjualan"
        ).strip()
        return {
            "event_type": clean_event,
            "category": "approval",
            "severity": "warning",
            "title": f"Persetujuan Penjualan Masuk ({mode_label})",
            "message": f"{branch} · {count} baris ({product_summary})",
            "branch_id": branch,
            "target_page": "approval",
            "metadata": {
                "batch_id": data.get("batch_id"),
                "trx_id": data.get("trx_id"),
                "count": count,
            },
        }

    if clean_event == "approval_updated":
        branch = _resolve_branch(data.get("kota") or data.get("branch_id"))
        approval_status = str(data.get("approval_status") or "UPDATED").strip().upper()
        updated_count = int(data.get("updated_count") or 1)
        approved_by = str(data.get("approved_by") or "Supervisor").strip()
        return {
            "event_type": clean_event,
            "category": "approval",
            "severity": "info",
            "title": f"Status Persetujuan: {approval_status}",
            "message": f"{branch} · {updated_count} catatan oleh {approved_by}",
            "branch_id": branch,
            "target_page": "approval",
            "metadata": {
                "approval_status": approval_status,
                "updated_count": updated_count,
                "approved_by": approved_by,
            },
        }

    if clean_event == "buyer_chat_message":
        branch = _resolve_branch(data.get("kota") or data.get("branch_id"))
        buyer_name = str(data.get("buyer_name") or "Pelanggan").strip()
        seller_name = str(data.get("seller_name") or branch).strip()
        text_preview = " ".join(str(data.get("text") or "").split())[:140]
        message = f"{seller_name} · {text_preview}" if text_preview else seller_name
        return {
            "event_type": clean_event,
            "category": "chat",
            "severity": "info",
            "title": f"Pesan Baru dari {buyer_name}",
            "message": message,
            "branch_id": branch,
            "target_page": "chat",
            "metadata": {
                "thread_id": data.get("thread_id"),
                "seller_id": data.get("seller_id"),
                "product_name": data.get("product_name"),
            },
        }

    if clean_event == "order_paid":
        branch = _resolve_branch(data.get("kota") or data.get("branch_id"))
        order_id = str(data.get("order_id") or "-").strip()
        buyer_name = str(data.get("buyer_name") or "Pembeli").strip()
        total_txt = str(
            data.get("total_formatted") or _format_rupiah(data.get("total_amount"))
        ).strip()
        return {
            "event_type": clean_event,
            "category": "order",
            "severity": "info",
            "title": f"Order Baru Terbayar ({order_id})",
            "message": f"{branch} · {buyer_name} · {total_txt}",
            "branch_id": branch,
            "target_page": "store",
            "metadata": {
                "order_id": order_id,
                "seller_id": data.get("seller_id"),
            },
        }

    if clean_event == "order_status_updated":
        branch = _resolve_branch(data.get("kota") or data.get("branch_id"))
        order_id = str(data.get("order_id") or "-").strip()
        order_status = str(data.get("order_status") or "-").strip()
        buyer_name = str(data.get("buyer_name") or "Pembeli").strip()
        return {
            "event_type": clean_event,
            "category": "order",
            "severity": "info",
            "title": f"Status Order {order_id}: {order_status}",
            "message": f"{branch} · {buyer_name}",
            "branch_id": branch,
            "target_page": "store",
            "metadata": {
                "order_id": order_id,
                "order_status": order_status,
            },
        }

    if clean_event in {"pipeline_alert", "workflow_error"}:
        branch = _resolve_branch(data.get("branch_id") or data.get("kota"))
        if clean_event == "pipeline_alert":
            dag_id = str(data.get("dag_id") or "dag_elt_sales_pipeline").strip()
            run_id = str(data.get("run_id") or "unknown").strip()
            rules = data.get("failed_rules")
            failed_count = int(
                data.get("failed_count")
                or (len(rules) if isinstance(rules, list) else 1)
            )
            title = str(data.get("title") or "Data Quality Gate Gagal (ELT)").strip()
            message = str(
                data.get("message")
                or f"{dag_id} ({run_id}) · {failed_count} aturan gagal"
            ).strip()
        else:
            title = str(
                data.get("title") or "Terjadi Error Workflow / Sistem"
            ).strip()
            message = str(
                data.get("message")
                or data.get("detail")
                or data.get("error")
                or "Periksa eksekusi workflow atau log layanan."
            ).strip()
        return {
            "event_type": clean_event,
            "category": "error",
            "severity": "error",
            "title": title[:160],
            "message": message[:320],
            "branch_id": branch,
            "target_page": "dashboard",
            "metadata": data,
        }

    if clean_event == "elt_synced":
        dq_status = str(data.get("dq_status") or "").strip().lower()
        failed_count = int(data.get("failed_count") or 0)
        is_problematic = failed_count > 0 or (
            dq_status != "" and dq_status not in {"lolos", "ok", "passed", "healthy", "success"}
        )
        if not is_problematic:
            return None
        run_id = str(data.get("run_id") or "manual").strip()
        return {
            "event_type": clean_event,
            "category": "error",
            "severity": "error",
            "title": f"Peringatan Kualitas Data ELT ({data.get('dq_status') or 'gagal'})",
            "message": f"Run {run_id} melaporkan status DQ perlu pemeriksaan.",
            "branch_id": "ALL",
            "target_page": "dashboard",
            "metadata": {
                "run_id": run_id,
                "dq_status": data.get("dq_status"),
                "failed_count": failed_count,
            },
        }

    if "error" in clean_event.lower() or "alert" in clean_event.lower():
        branch = _resolve_branch(data.get("branch_id") or data.get("kota"))
        return {
            "event_type": clean_event,
            "category": "error",
            "severity": "error",
            "title": str(data.get("title") or f"Alert Sistem ({clean_event})")[:160],
            "message": str(
                data.get("message") or data.get("detail") or "Terjadi gangguan sistem."
            )[:320],
            "branch_id": branch,
            "target_page": "dashboard",
            "metadata": data,
        }

    return None


def _serialize_notification(row: dict[str, Any]) -> dict[str, Any]:
    return {
        "id": int(row["id"]),
        "event_type": str(row["event_type"]),
        "category": str(row["category"]),
        "severity": str(row.get("severity") or "info"),
        "title": str(row["title"]),
        "message": str(row["message"]),
        "branch_id": str(row.get("branch_id") or "ALL"),
        "target_page": str(row.get("target_page") or "dashboard"),
        "is_read": bool(row.get("is_read", False)),
        "metadata": _parse_metadata(row.get("metadata")),
        "created_at": row["created_at"],
    }


async def _insert_notification_row(
    db: AsyncSession,
    record: dict[str, Any],
) -> dict[str, Any]:
    res = await db.execute(
        text(
            """
            INSERT INTO app.notifications (
                event_type, category, severity, title, message, branch_id, target_page, metadata
            )
            VALUES (
                :event_type, :category, :severity, :title, :message, :branch_id, :target_page, CAST(:metadata AS jsonb)
            )
            RETURNING id, event_type, category, severity, title, message, branch_id, target_page, metadata, created_at
            """
        ),
        {
            "event_type": record["event_type"],
            "category": record["category"],
            "severity": record["severity"],
            "title": record["title"],
            "message": record["message"],
            "branch_id": record["branch_id"],
            "target_page": record["target_page"],
            "metadata": json.dumps(record.get("metadata") or {}, default=str),
        },
    )
    created = dict(res.mappings().one())
    await db.commit()
    created["is_read"] = False
    return _serialize_notification(created)


async def record_notification_from_event(
    event_type: str,
    payload: dict[str, Any] | None = None,
    *,
    db: AsyncSession | None = None,
) -> dict[str, Any] | None:
    """Persist an operational event as a notification row (best-effort when db is None)."""
    record = build_notification_record(event_type, payload)
    if record is None:
        return None

    if db is not None:
        return await _insert_notification_row(db, record)

    async def _standalone_insert() -> dict[str, Any]:
        async with AsyncSessionLocal() as session:
            return await _insert_notification_row(session, record)

    try:
        return await asyncio.wait_for(_standalone_insert(), timeout=1.5)
    except Exception as exc:
        logger.warning(
            "Notification persistence skipped for event %s: %s",
            event_type,
            exc,
        )
        return None


def _build_visibility_clause(
    user_scope: UserScope,
    selected_categories: list[str],
) -> tuple[str, dict[str, Any]]:
    params: dict[str, Any] = {
        "categories": selected_categories,
        "user_key": resolve_reader_key(user_scope),
    }
    clauses = ["n.category = ANY(:categories)"]
    effective_branch = user_scope.effective_branch
    if effective_branch is not None:
        clauses.append(
            "(LOWER(n.branch_id) = LOWER(:branch_id) OR (n.branch_id = 'ALL' AND n.category = 'error'))"
        )
        params["branch_id"] = effective_branch
    return " AND ".join(clauses), params


async def list_notifications(
    db: AsyncSession,
    user_scope: UserScope,
    *,
    limit: int = 30,
    category: str | None = None,
) -> dict[str, Any]:
    """List notifications visible to the caller with per-user read state and unread count."""
    safe_limit = max(1, min(int(limit), 100))
    allowed = list(allowed_categories_for_role(user_scope.scope))

    base_where, base_params = _build_visibility_clause(user_scope, allowed)
    unread_res = await db.execute(
        text(
            f"""
            SELECT COUNT(*) AS unread_count
            FROM app.notifications n
            LEFT JOIN app.notification_reads nr
              ON nr.notification_id = n.id AND nr.user_key = :user_key
            WHERE {base_where}
              AND nr.notification_id IS NULL
            """
        ),
        base_params,
    )
    unread_row = unread_res.mappings().first()
    unread_count = int(unread_row["unread_count"]) if unread_row else 0

    clean_cat = (category or "").strip().lower()
    if clean_cat and clean_cat != "all":
        if clean_cat not in allowed:
            return {"items": [], "unread_count": unread_count, "total": 0}
        item_categories = [clean_cat]
    else:
        item_categories = allowed

    item_where, item_params = _build_visibility_clause(user_scope, item_categories)
    item_params["limit"] = safe_limit
    list_res = await db.execute(
        text(
            f"""
            SELECT n.id, n.event_type, n.category, n.severity, n.title, n.message,
                   n.branch_id, n.target_page, n.metadata, n.created_at,
                   (nr.notification_id IS NOT NULL) AS is_read
            FROM app.notifications n
            LEFT JOIN app.notification_reads nr
              ON nr.notification_id = n.id AND nr.user_key = :user_key
            WHERE {item_where}
            ORDER BY n.created_at DESC, n.id DESC
            LIMIT :limit
            """
        ),
        item_params,
    )
    items = [_serialize_notification(dict(row)) for row in list_res.mappings().all()]
    return {
        "items": items,
        "unread_count": unread_count,
        "total": len(items),
    }


async def mark_notification_read(
    db: AsyncSession,
    user_scope: UserScope,
    notification_id: int,
) -> bool:
    """Mark one visible notification as read for the caller."""
    allowed = list(allowed_categories_for_role(user_scope.scope))
    visibility_where, params = _build_visibility_clause(user_scope, allowed)
    params["notification_id"] = int(notification_id)

    visible_res = await db.execute(
        text(
            f"""
            SELECT n.id
            FROM app.notifications n
            WHERE n.id = :notification_id AND {visibility_where}
            """
        ),
        params,
    )
    if not visible_res.mappings().first():
        return False

    await db.execute(
        text(
            """
            INSERT INTO app.notification_reads (notification_id, user_key)
            VALUES (:notification_id, :user_key)
            ON CONFLICT (notification_id, user_key) DO NOTHING
            """
        ),
        {
            "notification_id": int(notification_id),
            "user_key": resolve_reader_key(user_scope),
        },
    )
    await db.commit()
    return True


async def mark_all_notifications_read(
    db: AsyncSession,
    user_scope: UserScope,
) -> int:
    """Mark all visible unread notifications as read for the caller."""
    allowed = list(allowed_categories_for_role(user_scope.scope))
    visibility_where, params = _build_visibility_clause(user_scope, allowed)

    res = await db.execute(
        text(
            f"""
            INSERT INTO app.notification_reads (notification_id, user_key)
            SELECT n.id, :user_key
            FROM app.notifications n
            LEFT JOIN app.notification_reads nr
              ON nr.notification_id = n.id AND nr.user_key = :user_key
            WHERE {visibility_where}
              AND nr.notification_id IS NULL
            ON CONFLICT (notification_id, user_key) DO NOTHING
            RETURNING notification_id
            """
        ),
        params,
    )
    marked = len(res.mappings().all())
    await db.commit()
    return marked

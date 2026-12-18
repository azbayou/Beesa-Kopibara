from datetime import datetime, timezone
import json
import unittest
from unittest.mock import AsyncMock, patch

from fastapi import FastAPI, HTTPException
from fastapi.testclient import TestClient
import httpx
from pydantic import ValidationError

from app.core.database import get_db
from app.models.shop_schemas import (
    AiAssistantRequest,
    BuyerChatMessageCreateRequest,
    CartCheckoutItem,
    CartCheckoutRequest,
    ChatThreadStartRequest,
    ShopEventRequest,
)
from app.routers import shop as shop_router
from app.services import sales_service, shop_service
from app.services.kopibara_seed import BUILD_PRODUCTS, BUILD_SELLERS, CSV_CORE_PRODUCTS, seed_kopibara_if_empty


class _FakeMappingsResult:
    def __init__(self, rows: list[dict]):
        self._rows = rows

    def all(self) -> list[dict]:
        return list(self._rows)

    def first(self) -> dict | None:
        return self._rows[0] if self._rows else None

    def one(self) -> dict:
        if not self._rows:
            raise AssertionError("Expected one row, got zero")
        return self._rows[0]


class _FakeExecuteResult:
    def __init__(
        self,
        rows: list[dict] | None = None,
        scalar: int | None = None,
        rowcount: int | None = None,
    ):
        self._rows = rows or []
        self._scalar = scalar
        self.rowcount = rowcount if rowcount is not None else len(self._rows)

    def mappings(self) -> _FakeMappingsResult:
        return _FakeMappingsResult(self._rows)

    def fetchall(self) -> list[tuple]:
        return [tuple(r.values()) for r in self._rows]

    def scalar_one(self):
        return self._scalar


class _RecordingAsyncSession:
    """Scriptable fake AsyncSession recording SQL statements, commits, and rollbacks."""

    def __init__(self, responder=None):
        self._responder = responder
        self.executed: list[tuple[str, object]] = []
        self.committed = 0
        self.rolled_back = 0

    async def execute(self, statement, params=None):
        sql = str(statement)
        self.executed.append((sql, params))
        if self._responder is not None:
            return self._responder(sql, params)
        return _FakeExecuteResult()

    async def commit(self):
        self.committed += 1

    async def rollback(self):
        self.rolled_back += 1


def _build_test_app(session: _RecordingAsyncSession) -> FastAPI:
    """Create isolated FastAPI app mounting only shop.router (app.main updated in Task 3)."""
    test_app = FastAPI()
    test_app.include_router(shop_router.router)

    async def _override_get_db():
        yield session

    test_app.dependency_overrides[get_db] = _override_get_db
    return test_app


class TestKopibaraSeedAndBuyerShop(unittest.IsolatedAsyncioTestCase):
    def test_checkout_rejects_legacy_payment_method(self):
        req = CartCheckoutRequest(
            buyer_session_id="sess-test-1",
            buyer_name="Pelanggan Kopibara",
            buyer_phone="081234567890",
            items=[CartCheckoutItem(product_id="SBY-ARB", qty=1)],
        )
        self.assertEqual(req.payment_method, "SALDO_KOPIBARA")
        with self.assertRaises(ValidationError):
            CartCheckoutRequest(
                buyer_session_id="sess-test-1",
                buyer_name="Pelanggan Kopibara",
                buyer_phone="081234567890",
                payment_method="SALDO_HALU",
                items=[CartCheckoutItem(product_id="SBY-ARB", qty=1)],
            )

    def test_build_waha_message_uses_kopibara_branding(self):
        paid_msg = shop_service.build_waha_message(
            "order_paid",
            {
                "order_id": "ORD-101",
                "buyer_name": "Pelanggan Kopibara",
                "payment_method": "SALDO_KOPIBARA",
                "total_formatted": "Rp 352.000",
                "items": [
                    {"name": "Kopi Arabika 250g", "qty": 2},
                    {"name": "Susu Oat 1L", "qty": 1},
                    {"name": "Gula Aren Cair 500ml", "qty": 1},
                    {"name": "Cold Brew Botol 250ml", "qty": 3},
                ],
                "summary": "Kopi Arabika 250g x2, Susu Oat 1L x1, Gula Aren Cair 500ml x1 (+1 item lain)",
            },
        )
        self.assertIn("Hai, Pelanggan Kopibara! Terima kasih sudah berbelanja di Kopibara.", paid_msg)
        self.assertIn("Pesananmu sudah kami terima. Paketmu akan segera kami proses.", paid_msg)
        self.assertIn("Jika ada masalah pada pengiriman, kamu bisa hubungi Barista Kopibara via website.", paid_msg)
        self.assertIn("No. Pesanan: ORD-101", paid_msg)
        self.assertIn(
            "Pesanan:\n1. Kopi Arabika 250g x2\n2. Susu Oat 1L x1\n3. Gula Aren Cair 500ml x1\n4. Cold Brew Botol 250ml x3",
            paid_msg,
        )
        self.assertIn("Total: Rp 352.000", paid_msg)
        self.assertNotIn("Toko Halu", paid_msg)
        self.assertNotIn("Beeli", paid_msg)
        self.assertNotIn("pipeline analitik", paid_msg.lower())

        paid_fallback_msg = shop_service.build_waha_message(
            "order_paid",
            {
                "order_id": "ORD-102",
                "total_formatted": "Rp 161.000",
                "summary": "Kopi Arabika 250g x1, Teh Melati 100g x2",
            },
        )
        self.assertIn("Pesanan:\n1. Kopi Arabika 250g x1\n2. Teh Melati 100g x2", paid_fallback_msg)

        packed_msg = shop_service.build_waha_message(
            "order_status_updated",
            {"order_id": "ORD-101", "order_status": "PACKED"},
        )
        self.assertIn("*Kopibara - Update Pesanan*", packed_msg)
        self.assertIn("Hai, Pelanggan Kopibara!", packed_msg)
        self.assertIn("Paketmu sudah selesai dikemas. Pengiriman akan segera kami atur.", packed_msg)
        self.assertIn("No. Pesanan: ORD-101", packed_msg)
        self.assertIn("Status: Dikemas", packed_msg)

        for extra in ({"order_status": "SHIPPED"}, {"order_status": "Dijemput Kurir (PICKUP)", "shipping_status": "PICKUP"}):
            shipped_msg = shop_service.build_waha_message(
                "order_status_updated",
                {
                    "order_id": "ORD-101",
                    "courier_name": "JNE Regular",
                    "tracking_number": "JNE-JKT-001",
                    **extra,
                },
            )
            self.assertIn("*Kopibara - Update Pesanan*", shipped_msg)
            self.assertIn("Pesananmu sudah diterima kurir.", shipped_msg)
            self.assertIn("Jika terjadi kendala, hubungi Barista Kopibara via website.", shipped_msg)
            self.assertIn("No. Pesanan: ORD-101", shipped_msg)
            self.assertIn("Status: Dikirim", shipped_msg)
            self.assertIn("Jasa kirim: JNE Regular", shipped_msg)
            self.assertIn("No. Resi: JNE-JKT-001", shipped_msg)

        for extra in (
            {"order_status": "Dalam Perjalanan (IN_TRANSIT)", "shipping_status": "IN_TRANSIT"},
            {"order_status": "Dalam Perjalanan (IN_TRANSIT)"},
        ):
            transit_msg = shop_service.build_waha_message(
                "order_status_updated",
                {
                    "order_id": "ORD-101",
                    "courier_name": "SiCepat REG",
                    "tracking_number": "SCP-BDG-002",
                    **extra,
                },
            )
            self.assertIn("*Kopibara - Update Pesanan*", transit_msg)
            self.assertIn("Hai, Pelanggan Kopibara!", transit_msg)
            self.assertIn("Paketmu sudah dalam perjalanan.", transit_msg)
            self.assertIn(
                "Jika terjadi kendala, hubungi pihak jasa kirim atau hubungi Barista Kopibara via website.",
                transit_msg,
            )
            self.assertIn("Status: Dalam Perjalanan", transit_msg)
            self.assertIn("Jasa kirim: SiCepat REG", transit_msg)
            self.assertIn("No. Resi: SCP-BDG-002", transit_msg)

        delivered_msg = shop_service.build_waha_message(
            "order_status_updated",
            {
                "order_id": "ORD-101",
                "order_status": "DELIVERED",
                "shipping_status": "DELIVERED",
                "courier_name": "JNE Regular",
                "tracking_note": "Paket telah diterima oleh Andi di Bandung melalui JNE Regular.",
                "location": "Bandung",
            },
        )
        self.assertIn("*Kopibara - Update Pesanan*", delivered_msg)
        self.assertIn(
            "Pesananmu sudah sampai. Untuk menjaga kualitas pesanan, harap simpan sesuai petunjuk ya.",
            delivered_msg,
        )
        self.assertIn(
            "Mohon lakukan video unboxing untuk claim kerusakan paket. Jika terjadi masalah pada paket, silakan hubungi Barista Kopibara dan lampirkan foto dan video jelas.",
            delivered_msg,
        )
        self.assertIn("Terima kasih sudah berbelanja. Kami tunggu pesanan selanjutnya!", delivered_msg)
        self.assertIn("Status: Selesai", delivered_msg)
        self.assertIn("Jasa kirim: JNE Regular", delivered_msg)
        self.assertIn(
            "Keterangan: Paket telah diterima oleh Andi di Bandung melalui JNE Regular.",
            delivered_msg,
        )
        self.assertNotIn("melalui JNE Regular. (Bandung)", delivered_msg)

        manual_delivered_msg = shop_service.build_waha_message(
            "order_status_updated",
            {
                "order_id": "ORD-103",
                "order_status": "DELIVERED",
                "courier_name": "JNE Regular",
                "buyer_name": "Budi",
                "buyer_city": "Jakarta",
            },
        )
        self.assertIn("Keterangan: Diterima oleh Budi (Jakarta)", manual_delivered_msg)

        # WAHA is strictly customer-facing; stock_low must not render internal staff alert text
        non_customer_msg = shop_service.build_waha_message(
            "stock_low",
            {
                "seller_name": "Kopibara Surabaya",
                "product_name": "Kopi Arabika 250g",
                "stock": 3,
            },
        )
        self.assertNotIn("Stok Menipis", non_customer_msg)

    async def test_send_division_notification_skips_when_unconfigured(self):
        with (
            patch.object(shop_service.settings, "N8N_DIVISION_NOTIFY_WEBHOOK_URL", ""),
            patch("app.services.shop_service.httpx.AsyncClient.post") as mock_post,
        ):
            ok, detail = await shop_service.send_division_notification(
                "order_paid", {"order_id": "ORD-1"}
            )
        self.assertFalse(ok)
        self.assertIn("belum dikonfigurasi", detail)
        mock_post.assert_not_called()

    async def test_send_division_notification_swallows_network_errors(self):
        with (
            patch.object(
                shop_service.settings,
                "N8N_DIVISION_NOTIFY_WEBHOOK_URL",
                "http://n8n:5678/webhook/beesa-notify",
            ),
            patch(
                "app.services.shop_service.httpx.AsyncClient.post",
                side_effect=httpx.ConnectTimeout("timeout"),
            ),
        ):
            ok, detail = await shop_service.send_division_notification(
                "order_paid", {"order_id": "ORD-1"}
            )
        self.assertFalse(ok)
        self.assertIn("unreachable", detail.lower())

        with (
            patch.object(
                shop_service.settings,
                "N8N_DIVISION_NOTIFY_WEBHOOK_URL",
                "http://n8n:5678/webhook/beesa-notify",
            ),
            patch(
                "app.services.shop_service.httpx.AsyncClient.post",
                return_value=httpx.Response(502, text="Bad Gateway"),
            ),
        ):
            ok_502, detail_502 = await shop_service.send_division_notification(
                "order_paid", {"order_id": "ORD-1"}
            )
        self.assertFalse(ok_502)
        self.assertIn("502", detail_502)

    async def test_checkout_low_stock_triggers_telegram_only_not_waha(self):
        def responder(sql: str, params):
            upper = sql.upper()
            if "SELECT ID, SELLER_ID" in upper and "FROM APP.SHOP_PRODUCTS" in upper:
                return _FakeExecuteResult(
                    rows=[
                        {
                            "id": "SBY-ARB",
                            "seller_id": "kopibara-surabaya",
                            "seller_name": "Kopibara Surabaya",
                            "kota": "Surabaya",
                            "is_active": True,
                        }
                    ]
                )
            if "UPDATE APP.SHOP_PRODUCTS" in upper:
                return _FakeExecuteResult(
                    rows=[
                        {
                            "id": "SBY-ARB",
                            "seller_id": "kopibara-surabaya",
                            "seller_name": "Kopibara Surabaya",
                            "kota": "Surabaya",
                            "name": "Kopi Arabika 250g",
                            "price": 85000,
                            "stock": 3,
                            "sold_count": 11,
                        }
                    ]
                )
            return _FakeExecuteResult()

        db = _RecordingAsyncSession(responder)
        req = CartCheckoutRequest(
            buyer_session_id="sess-lowstock-1",
            buyer_name="Buyer Surabaya",
            buyer_phone="081234567890",
            buyer_city="Surabaya",
            buyer_address="Jl. Darmo 10",
            payment_method="SALDO_KOPIBARA",
            items=[CartCheckoutItem(product_id="SBY-ARB", qty=1)],
        )
        with (
            patch.object(
                shop_service,
                "send_waha_notification",
                new=AsyncMock(return_value=(True, "n8n:200")),
            ) as mock_waha,
            patch.object(
                shop_service,
                "send_division_notification",
                new=AsyncMock(return_value=(True, "n8n:200")),
            ) as mock_div,
        ):
            order = await shop_service.checkout_order(db, req)

        self.assertEqual(order["payment_status"], "PAID")
        mock_waha.assert_awaited_once()
        self.assertEqual(mock_waha.await_args.args[0], "order_paid")
        div_events = [call.args[0] for call in mock_div.await_args_list]
        self.assertEqual(div_events, ["order_paid", "stock_low"])
        self.assertEqual(mock_div.await_args_list[1].args[1]["product_id"], "SBY-ARB")
        self.assertEqual(mock_div.await_args_list[1].args[1]["stock"], 3)

    async def test_post_buyer_chat_message_triggers_division_notify(self):
        thread_row = {
            "id": "THR-CHAT1",
            "buyer_session_id": "sess-chat-1",
            "buyer_name": "Budi",
            "seller_id": "kopibara-jakarta",
            "seller_name": "Kopibara Jakarta",
            "kota": "Jakarta",
            "product_id": "JKT-ARB",
            "product_name": "Kopi Arabika 250g",
        }

        def responder(sql: str, params):
            upper = sql.upper()
            if "FROM APP.SHOP_CHAT_THREADS" in upper:
                return _FakeExecuteResult(rows=[thread_row])
            if "INSERT INTO APP.SHOP_CHAT_MESSAGES" in upper:
                return _FakeExecuteResult(
                    rows=[
                        {
                            "id": params["id"],
                            "thread_id": params["thread_id"],
                            "sender_role": "buyer",
                            "sender_name": params["sender_name"],
                            "text": params["text"],
                            "created_at": params["created_at"],
                        }
                    ]
                )
            return _FakeExecuteResult()

        db = _RecordingAsyncSession(responder)
        with patch.object(
            shop_service,
            "send_division_notification",
            new=AsyncMock(return_value=(True, "n8n:200")),
        ) as mock_div:
            msg = await shop_service.post_buyer_chat_message(
                db,
                "THR-CHAT1",
                BuyerChatMessageCreateRequest(
                    buyer_session_id="sess-chat-1",
                    sender_name="Budi",
                    text="Apakah ready kirim hari ini?",
                ),
            )
        self.assertEqual(msg["sender_role"], "buyer")
        mock_div.assert_awaited_once()
        self.assertEqual(mock_div.await_args.args[0], "buyer_chat_message")
        self.assertEqual(mock_div.await_args.args[1]["thread_id"], "THR-CHAT1")
        self.assertEqual(mock_div.await_args.args[1]["seller_id"], "kopibara-jakarta")

    async def test_start_chat_with_initial_message_triggers_division_notify(self):
        now = datetime(2026, 12, 13, 10, 0, tzinfo=timezone.utc)

        def responder(sql: str, params):
            upper = sql.upper()
            if "FROM APP.SHOP_SELLERS" in upper:
                return _FakeExecuteResult(
                    rows=[{"id": "kopibara-bandung", "name": "Kopibara Bandung", "kota": "Bandung"}]
                )
            if "INSERT INTO APP.SHOP_CHAT_THREADS" in upper:
                return _FakeExecuteResult(
                    rows=[
                        {
                            "id": params["id"],
                            "buyer_session_id": params["buyer_session_id"],
                            "buyer_name": params["buyer_name"],
                            "buyer_phone": params["buyer_phone"],
                            "seller_id": params["seller_id"],
                            "seller_name": params["seller_name"],
                            "product_id": params["product_id"],
                            "product_name": params["product_name"],
                            "last_message": "",
                            "unread_for_seller": 0,
                            "unread_for_buyer": 0,
                            "updated_at": now,
                        }
                    ]
                )
            if "FROM APP.SHOP_CHAT_THREADS" in upper and params and "thread_id" in params:
                return _FakeExecuteResult(
                    rows=[
                        {
                            "id": params["thread_id"],
                            "buyer_session_id": "sess-init-1",
                            "buyer_name": "Sari",
                            "seller_id": "kopibara-bandung",
                            "seller_name": "Kopibara Bandung",
                            "kota": "Bandung",
                            "product_id": None,
                            "product_name": None,
                        }
                    ]
                )
            if "INSERT INTO APP.SHOP_CHAT_MESSAGES" in upper:
                return _FakeExecuteResult(
                    rows=[
                        {
                            "id": params["id"],
                            "thread_id": params["thread_id"],
                            "sender_role": "buyer",
                            "sender_name": params["sender_name"],
                            "text": params["text"],
                            "created_at": params["created_at"],
                        }
                    ]
                )
            return _FakeExecuteResult()

        db = _RecordingAsyncSession(responder)
        with patch.object(
            shop_service,
            "send_division_notification",
            new=AsyncMock(return_value=(True, "n8n:200")),
        ) as mock_div:
            thread = await shop_service.start_or_get_chat_thread(
                db,
                ChatThreadStartRequest(
                    buyer_session_id="sess-init-1",
                    buyer_name="Sari",
                    seller_id="kopibara-bandung",
                    initial_message="Halo Kopibara Bandung!",
                ),
            )
        self.assertEqual(thread["seller_id"], "kopibara-bandung")
        mock_div.assert_awaited_once()
        self.assertEqual(mock_div.await_args.args[0], "buyer_chat_message")

    def test_extract_ai_filters_uses_alat_seduh_and_strips_kopi_bara(self):
        filters = shop_service._extract_ai_filters(
            "Rekomendasi paket alat seduh v60 Kopibara di Surabaya di bawah 250rb"
        )
        self.assertEqual(filters["kota"], "Surabaya")
        self.assertEqual(filters["max_price"], 250000)
        self.assertEqual(filters["category"], "Alat Seduh")
        self.assertNotIn("bara", filters["keywords"])
        self.assertNotIn("kopibara", filters["keywords"])

    def test_normalize_wa_phone(self):
        self.assertEqual(shop_service.normalize_wa_phone("0812-3456-7890"), "6281234567890")
        self.assertEqual(shop_service.normalize_wa_phone("+62 813 9999 0000"), "6281399990000")
        self.assertEqual(shop_service.normalize_wa_phone("6285711112222"), "6285711112222")
        with self.assertRaises(ValueError):
            shop_service.normalize_wa_phone("12345")
        with self.assertRaises(ValueError):
            shop_service.normalize_wa_phone("not-a-phone")

    def test_kopibara_seed_has_5_branches_12_skus_and_csv_core_prices(self):
        sellers = BUILD_SELLERS()
        products = BUILD_PRODUCTS()

        self.assertEqual(len(sellers), 5)
        self.assertEqual(len(products), 60)

        cities = {s["kota"] for s in sellers}
        self.assertEqual(cities, {"Jakarta", "Bandung", "Surabaya", "Medan", "Makassar"})
        seller_ids = {s["id"] for s in sellers}
        self.assertEqual(
            seller_ids,
            {"kopibara-jakarta", "kopibara-bandung", "kopibara-surabaya", "kopibara-medan", "kopibara-makassar"},
        )

        seller_names = {s["name"] for s in sellers}
        self.assertEqual(
            seller_names,
            {
                "Kopibara Jakarta",
                "Kopibara Bandung",
                "Kopibara Surabaya",
                "Kopibara Medan",
                "Kopibara Makassar",
            },
        )
        for s in sellers:
            self.assertEqual(s["avatar_url"], "/kopibara/logo.webp")

        core = [p for p in products if p["is_core"]]
        non_core = [p for p in products if not p["is_core"]]
        self.assertEqual(len(core), 40)
        self.assertEqual(len(non_core), 20)
        for p in non_core:
            self.assertEqual(p["category"], "Alat Seduh")

        self.assertEqual(len(CSV_CORE_PRODUCTS), 8)
        for p in core:
            self.assertIn(p["name"], CSV_CORE_PRODUCTS)
            self.assertEqual(p["price"], CSV_CORE_PRODUCTS[p["name"]])

        seen_ids = set()
        for p in products:
            self.assertIn(p["seller_id"], seller_ids)
            self.assertNotIn(p["id"], seen_ids)
            seen_ids.add(p["id"])
            self.assertGreater(p["price"], 0)
            self.assertGreater(p["stock"], 0)
            self.assertIsInstance(p["specs"], dict)
            self.assertTrue(len(p["specs"]) >= 3)
            self.assertIsInstance(p["tags"], list)
            self.assertTrue(
                str(p["image_url"]).startswith("/kopibara/products/")
                and str(p["image_url"]).endswith(".webp"),
                f"Expected /kopibara/products/*.webp for {p['id']}",
            )

        sby_tmb = next(p for p in products if p["id"] == "SBY-TMB")
        self.assertEqual(sby_tmb["name"], "Tumbler Kopibara Insulated 500ml")
        self.assertEqual(sby_tmb["specs"].get("warna"), "Sage Kapibara")

        sby_arb = next(p for p in products if p["id"] == "SBY-ARB")
        self.assertEqual(sby_arb["price"], 85000)
        self.assertEqual(sby_arb["stock"], 4)

        sby_cld = next(p for p in products if p["id"] == "SBY-CLD")
        self.assertEqual(sby_cld["price"], 28000)
        self.assertEqual(sby_cld["stock"], 3)

    async def test_seed_kopibara_if_empty_is_idempotent(self):
        empty_db = _RecordingAsyncSession(lambda sql, params: _FakeExecuteResult(scalar=0))
        res_seeded = await seed_kopibara_if_empty(empty_db)
        self.assertTrue(res_seeded["seeded"])
        self.assertEqual(res_seeded["sellers"], 5)
        self.assertEqual(res_seeded["products"], 60)
        self.assertEqual(empty_db.committed, 1)
        self.assertTrue(
            any("INSERT INTO APP.SHOP_SELLERS" in sql.upper() for sql, _ in empty_db.executed)
        )
        self.assertTrue(
            any("INSERT INTO APP.SHOP_PRODUCTS" in sql.upper() for sql, _ in empty_db.executed)
        )

        populated_db = _RecordingAsyncSession(lambda sql, params: _FakeExecuteResult(scalar=5))
        res_skipped = await seed_kopibara_if_empty(populated_db)
        self.assertFalse(res_skipped["seeded"])
        self.assertEqual(populated_db.committed, 0)
        self.assertFalse(
            any("INSERT INTO" in sql.upper() for sql, _ in populated_db.executed)
        )

    async def test_checkout_rejects_cross_branch_cart_400(self):
        def responder(sql: str, params):
            if "FROM app.shop_products" in sql:
                return _FakeExecuteResult(
                    rows=[
                        {
                            "id": "JKT-ARB",
                            "seller_id": "kopibara-jakarta",
                            "seller_name": "Kopibara Jakarta",
                            "kota": "Jakarta",
                            "is_active": True,
                        },
                        {
                            "id": "SBY-ROB",
                            "seller_id": "kopibara-surabaya",
                            "seller_name": "Kopibara Surabaya",
                            "kota": "Surabaya",
                            "is_active": True,
                        },
                    ]
                )
            return _FakeExecuteResult()

        db = _RecordingAsyncSession(responder)
        req = CartCheckoutRequest(
            buyer_session_id="sess-cross-1",
            buyer_name="Buyer Cross",
            buyer_phone="081234567890",
            items=[
                CartCheckoutItem(product_id="JKT-ARB", qty=1),
                CartCheckoutItem(product_id="SBY-ROB", qty=1),
            ],
        )

        with self.assertRaises(HTTPException) as ctx:
            await shop_service.checkout_order(db, req)

        self.assertEqual(ctx.exception.status_code, 400)
        self.assertIn("Kopibara", ctx.exception.detail)
        self.assertNotIn("Beeli", ctx.exception.detail)
        self.assertEqual(db.committed, 0)
        self.assertFalse(any("UPDATE APP.SHOP_PRODUCTS" in s.upper() for s, _ in db.executed))
        self.assertFalse(any("INSERT INTO" in s.upper() for s, _ in db.executed))

    async def test_checkout_partial_out_of_stock_rolls_back_atomically_409(self):
        def responder(sql: str, params):
            upper = sql.upper()
            if "SELECT ID, SELLER_ID" in upper and "FROM APP.SHOP_PRODUCTS" in upper:
                return _FakeExecuteResult(
                    rows=[
                        {
                            "id": "SBY-ARB",
                            "seller_id": "kopibara-surabaya",
                            "seller_name": "Kopibara Surabaya",
                            "kota": "Surabaya",
                            "is_active": True,
                        },
                        {
                            "id": "SBY-CLD",
                            "seller_id": "kopibara-surabaya",
                            "seller_name": "Kopibara Surabaya",
                            "kota": "Surabaya",
                            "is_active": True,
                        },
                    ]
                )
            if "UPDATE APP.SHOP_PRODUCTS" in upper:
                if params and params.get("pid") == "SBY-ARB":
                    return _FakeExecuteResult(
                        rows=[
                            {
                                "id": "SBY-ARB",
                                "seller_id": "kopibara-surabaya",
                                "seller_name": "Kopibara Surabaya",
                                "kota": "Surabaya",
                                "name": "Kopi Arabika 250g",
                                "price": 85000,
                                "stock": 3,
                                "sold_count": 11,
                            }
                        ]
                    )
                return _FakeExecuteResult(rows=[])
            return _FakeExecuteResult()

        db = _RecordingAsyncSession(responder)
        req = CartCheckoutRequest(
            buyer_session_id="sess-oos-1",
            buyer_name="Buyer OOS",
            buyer_phone="081234567890",
            items=[
                CartCheckoutItem(product_id="SBY-ARB", qty=1),
                CartCheckoutItem(product_id="SBY-CLD", qty=5),
            ],
        )

        with self.assertRaises(HTTPException) as ctx:
            await shop_service.checkout_order(db, req)

        self.assertEqual(ctx.exception.status_code, 409)
        self.assertEqual(db.rolled_back, 1)
        self.assertEqual(db.committed, 0)
        self.assertFalse(any("INSERT INTO APP.SHOP_ORDERS" in s.upper() for s, _ in db.executed))
        self.assertFalse(any("INSERT INTO APP.SALES_SUBMISSIONS" in s.upper() for s, _ in db.executed))

    async def test_checkout_bridges_kanal_web_and_outlier_pending(self):
        def make_responder(stock_after: int):
            def responder(sql: str, params):
                upper = sql.upper()
                if "SELECT ID, SELLER_ID" in upper and "FROM APP.SHOP_PRODUCTS" in upper:
                    return _FakeExecuteResult(
                        rows=[
                            {
                                "id": "SBY-ARB",
                                "seller_id": "kopibara-surabaya",
                                "seller_name": "Kopibara Surabaya",
                                "kota": "Surabaya",
                                "is_active": True,
                            }
                        ]
                    )
                if "UPDATE APP.SHOP_PRODUCTS" in upper:
                    return _FakeExecuteResult(
                        rows=[
                            {
                                "id": "SBY-ARB",
                                "seller_id": "kopibara-surabaya",
                                "seller_name": "Kopibara Surabaya",
                                "kota": "Surabaya",
                                "name": "Kopi Arabika 250g",
                                "price": 85000,
                                "stock": stock_after,
                                "sold_count": 11,
                            }
                        ]
                    )
                if "FROM APP.SHOP_SELLERS" in upper:
                    return _FakeExecuteResult(
                        rows=[
                            {
                                "id": "kopibara-surabaya",
                                "name": "Kopibara Surabaya",
                                "whatsapp_phone": "628111000003",
                            }
                        ]
                    )
                return _FakeExecuteResult()

            return responder

        # Case 1: Normal qty=1 -> APPROVED / beeli_auto + low-stock WAHA alert triggered
        db_ok = _RecordingAsyncSession(make_responder(stock_after=3))
        req_ok = CartCheckoutRequest(
            buyer_session_id="sess-kopibara-1",
            buyer_name="Buyer Surabaya",
            buyer_phone="0812-3456-7890",
            buyer_city="Surabaya",
            buyer_address="Jl. Tunjungan No. 10",
            payment_method="SALDO_KOPIBARA",
            items=[CartCheckoutItem(product_id="SBY-ARB", qty=1)],
        )
        with (
            patch.object(
                shop_service,
                "send_waha_notification",
                new=AsyncMock(return_value=(True, "n8n:200")),
            ) as mock_waha,
            patch.object(
                shop_service,
                "send_division_notification",
                new=AsyncMock(return_value=(True, "n8n:200")),
            ) as mock_div,
        ):
            order = await shop_service.checkout_order(db_ok, req_ok)

        self.assertTrue(order["id"].startswith("HLU-"))
        self.assertEqual(order["seller_id"], "kopibara-surabaya")
        self.assertEqual(order["kota"], "Surabaya")
        self.assertEqual(order["payment_status"], "PAID")
        self.assertEqual(order["buyer_phone"], "6281234567890")
        self.assertTrue(order["waha_notified"])
        self.assertTrue(order["dwh_synced"])
        self.assertGreaterEqual(db_ok.committed, 1)

        # Verify WAHA is strictly customer-facing (order_paid only) and Telegram gets order_paid + stock_low
        waha_events = [call.args[0] for call in mock_waha.await_args_list]
        self.assertEqual(waha_events, ["order_paid"])
        div_events = [call.args[0] for call in mock_div.await_args_list]
        self.assertEqual(div_events, ["order_paid", "stock_low"])

        sub_inserts = [
            params
            for sql, params in db_ok.executed
            if "INSERT INTO APP.SALES_SUBMISSIONS" in sql.upper()
        ]
        self.assertEqual(len(sub_inserts), 1)
        row_param = sub_inserts[0][0]
        self.assertEqual(row_param["kanal"], "web")
        self.assertEqual(row_param["source_system"], "kopibara_web")
        self.assertEqual(row_param["approval_status"], "APPROVED")
        self.assertEqual(row_param["approved_by"], "kopibara_auto")
        self.assertEqual(len(row_param["content_hash"]), 64)
        expected_hash = sales_service.compute_content_hash(
            trx_id=row_param["trx_id"],
            tanggal=row_param["tanggal"],
            kota="Surabaya",
            produk="Kopi Arabika 250g",
            qty=1,
            harga_satuan=85000,
            kanal="web",
        )
        self.assertEqual(row_param["content_hash"], expected_hash)

        # Case 2: Outlier qty=1200 (>1000) -> PENDING, approved_by=None
        db_outlier = _RecordingAsyncSession(make_responder(stock_after=10))
        req_outlier = CartCheckoutRequest(
            buyer_session_id="sess-kopibara-2",
            buyer_name="Buyer Grosir",
            buyer_phone="081234567890",
            items=[CartCheckoutItem(product_id="SBY-ARB", qty=1200)],
        )
        with (
            patch.object(
                shop_service,
                "send_waha_notification",
                new=AsyncMock(return_value=(True, "n8n:200")),
            ),
            patch.object(
                shop_service,
                "send_division_notification",
                new=AsyncMock(return_value=(True, "n8n:200")),
            ),
        ):
            await shop_service.checkout_order(db_outlier, req_outlier)

        outlier_inserts = [
            params
            for sql, params in db_outlier.executed
            if "INSERT INTO APP.SALES_SUBMISSIONS" in sql.upper()
        ]
        self.assertEqual(len(outlier_inserts), 1)
        outlier_row = outlier_inserts[0][0]
        self.assertEqual(outlier_row["kanal"], "web")
        self.assertEqual(outlier_row["source_system"], "kopibara_web")
        self.assertEqual(outlier_row["approval_status"], "PENDING")
        self.assertIsNone(outlier_row["approved_by"])

    async def test_buyer_chat_and_orders_enforce_session_ownership(self):
        thread_owner = {
            "id": "THR-ABC1234567",
            "buyer_session_id": "sess-owner",
            "buyer_name": "Andi",
            "buyer_phone": "",
            "seller_id": "kopibara-jakarta",
            "seller_name": "Kopibara Jakarta",
            "product_id": "JKT-ARB",
            "product_name": "Kopi Arabika 250g",
            "last_message": "Halo",
            "unread_for_seller": 0,
            "unread_for_buyer": 1,
            "updated_at": datetime(2026, 12, 13, 10, 0, tzinfo=timezone.utc),
        }

        def responder(sql: str, params):
            upper = sql.upper()
            if "FROM APP.SHOP_CHAT_THREADS" in upper and "WHERE ID =" in upper:
                return _FakeExecuteResult(rows=[thread_owner])
            if "FROM APP.SHOP_CHAT_MESSAGES" in upper:
                return _FakeExecuteResult(
                    rows=[
                        {
                            "id": "MSG-1",
                            "thread_id": "THR-ABC1234567",
                            "sender_role": "seller",
                            "sender_name": "Kopibara Jakarta",
                            "text": "Ready kak!",
                            "created_at": datetime(2026, 12, 13, 10, 1, tzinfo=timezone.utc),
                        }
                    ]
                )
            if "INSERT INTO APP.SHOP_CHAT_MESSAGES" in upper:
                return _FakeExecuteResult(
                    rows=[
                        {
                            "id": params["id"],
                            "thread_id": params["thread_id"],
                            "sender_role": "buyer",
                            "sender_name": params["sender_name"],
                            "text": params["text"],
                            "created_at": params["created_at"],
                        }
                    ]
                )
            if "FROM APP.SHOP_ORDERS" in upper:
                return _FakeExecuteResult(rows=[])
            return _FakeExecuteResult()

        db = _RecordingAsyncSession(responder)
        client = TestClient(_build_test_app(db))

        # Removed seller endpoints must not exist on /api/v1/shop/*
        self.assertIn(client.get("/api/v1/shop/seller/kopibara-jakarta/summary").status_code, (404, 405))
        self.assertIn(client.post("/api/v1/shop/products", json={}).status_code, (404, 405))
        self.assertIn(client.patch("/api/v1/shop/products/JKT-ARB", json={}).status_code, (404, 405))
        self.assertIn(client.patch("/api/v1/shop/orders/HLU-1/status", json={}).status_code, (404, 405))

        # Missing buyer_session_id must fail 422
        self.assertEqual(client.get("/api/v1/shop/orders").status_code, 422)
        self.assertEqual(client.get("/api/v1/shop/chat/threads").status_code, 422)
        self.assertEqual(client.get("/api/v1/shop/chat/threads/THR-ABC1234567/messages").status_code, 422)

        # Reading another buyer's thread -> 403
        res_read_other = client.get(
            "/api/v1/shop/chat/threads/THR-ABC1234567/messages?buyer_session_id=sess-attacker"
        )
        self.assertEqual(res_read_other.status_code, 403)

        # Posting to another buyer's thread -> 403
        res_post_other = client.post(
            "/api/v1/shop/chat/threads/THR-ABC1234567/messages",
            json={
                "buyer_session_id": "sess-attacker",
                "sender_name": "Attacker",
                "sender_role": "seller",
                "text": "Halo palsu",
            },
        )
        self.assertEqual(res_post_other.status_code, 403)

        # Posting on own thread even with injected sender_role='seller' -> 201 and forced sender_role='buyer'
        with patch.object(
            shop_service,
            "send_division_notification",
            new=AsyncMock(return_value=(True, "n8n:200")),
        ):
            res_post_own = client.post(
                "/api/v1/shop/chat/threads/THR-ABC1234567/messages",
                json={
                    "buyer_session_id": "sess-owner",
                    "sender_name": "Andi",
                    "sender_role": "seller",
                    "text": "Apakah masih ready?",
                },
            )
        self.assertEqual(res_post_own.status_code, 201)
        body = res_post_own.json()
        self.assertEqual(body["sender_role"], "buyer")
        self.assertEqual(body["text"], "Apakah masih ready?")

        # Schema itself rejects/ignores sender_role so buyer cannot forge it
        parsed = BuyerChatMessageCreateRequest(
            buyer_session_id="sess-owner",
            sender_name="Andi",
            text="Test",
        )
        self.assertFalse(hasattr(parsed, "sender_role"))

        # Reading own thread succeeds and resets unread_for_buyer
        res_read_own = client.get(
            "/api/v1/shop/chat/threads/THR-ABC1234567/messages?buyer_session_id=sess-owner"
        )
        self.assertEqual(res_read_own.status_code, 200)
        self.assertEqual(len(res_read_own.json()["items"]), 1)

    def test_whitespace_padded_buyer_session_id_never_causes_500(self):
        db = _RecordingAsyncSession()
        client = TestClient(_build_test_app(db), raise_server_exceptions=False)

        for path in (
            "/api/v1/shop/chat/threads/THR-ABC1234567/messages?buyer_session_id=%20%20",
            "/api/v1/shop/chat/threads/THR-ABC1234567/messages?buyer_session_id=%20a",
            "/api/v1/shop/chat/threads/THR-ABC1234567/messages?buyer_session_id=sess-owner&reader_role=seller",
            "/api/v1/shop/orders?buyer_session_id=%20%20",
            "/api/v1/shop/orders?buyer_session_id=%20a",
            "/api/v1/shop/chat/threads?buyer_session_id=%20%20",
            "/api/v1/shop/chat/threads?buyer_session_id=%20a",
        ):
            res = client.get(path)
            self.assertIn(res.status_code, (400, 422), f"Unexpected {res.status_code} for {path}")
        self.assertEqual(len(db.executed), 0)

    async def test_list_products_supports_core_only_and_jsonb_serialization(self):
        def responder(sql: str, params):
            upper = sql.upper()
            if "SELECT COUNT(*)" in upper:
                return _FakeExecuteResult(scalar=1)
            return _FakeExecuteResult(
                rows=[
                    {
                        "id": "SBY-ARB",
                        "seller_id": "kopibara-surabaya",
                        "seller_name": "Kopibara Surabaya",
                        "kota": "Surabaya",
                        "category": "Kopi & Teh",
                        "is_core": True,
                        "name": "Kopi Arabika 250g",
                        "description": "Kopi arabika",
                        "price": 85000,
                        "original_price": None,
                        "stock": 4,
                        "image_url": "data:image/svg+xml;charset=utf-8,test",
                        "tags": json.dumps(["kopi", "arabika"]),
                        "specs": json.dumps({"origin": "Gayo", "berat": "250g"}),
                        "sold_count": 10,
                        "rating": 4.9,
                        "is_active": True,
                        "updated_at": datetime(2026, 12, 13, 10, 0, tzinfo=timezone.utc),
                    }
                ]
            )

        db = _RecordingAsyncSession(responder)
        client = TestClient(_build_test_app(db))
        res = client.get("/api/v1/shop/products?kota=Surabaya&core_only=true&q=arabika")
        self.assertEqual(res.status_code, 200)
        data = res.json()
        self.assertEqual(data["total"], 1)
        self.assertEqual(data["items"][0]["id"], "SBY-ARB")
        self.assertTrue(data["items"][0]["is_core"])
        self.assertEqual(data["items"][0]["tags"], ["kopi", "arabika"])
        self.assertEqual(data["items"][0]["specs"]["origin"], "Gayo")
        self.assertTrue(
            any("IS_CORE = TRUE" in sql.upper() for sql, _ in db.executed)
        )

    async def test_ai_assistant_filters_pg_by_city_budget_and_logs_jsonb(self):
        def responder(sql: str, params):
            upper = sql.upper()
            if "FROM APP.SHOP_PRODUCTS" in upper:
                return _FakeExecuteResult(
                    rows=[
                        {
                            "id": "BDG-ROB",
                            "seller_id": "kopibara-bandung",
                            "seller_name": "Kopibara Bandung",
                            "kota": "Bandung",
                            "category": "Kopi & Teh",
                            "is_core": True,
                            "name": "Kopi Robusta 250g",
                            "description": "Robusta body tebal",
                            "price": 65000,
                            "original_price": None,
                            "stock": 25,
                            "image_url": "data:image/svg+xml;charset=utf-8,rob",
                            "tags": ["kopi", "robusta"],
                            "specs": {"origin": "Lampung", "roast": "Dark", "berat": "250g"},
                            "sold_count": 40,
                            "rating": 4.9,
                            "is_active": True,
                            "updated_at": datetime(2026, 12, 13, 10, 0, tzinfo=timezone.utc),
                        }
                    ]
                )
            return _FakeExecuteResult()

        db = _RecordingAsyncSession(responder)
        req = AiAssistantRequest(
            buyer_session_id="sess-ai-1",
            question="Carikan kopi di Bandung di bawah 70rb",
        )
        res = await shop_service.ask_shop_assistant(db, req)
        self.assertEqual(res["filters_used"]["kota"], "Bandung")
        self.assertEqual(res["filters_used"]["max_price"], 70000)
        self.assertEqual(res["filters_used"]["category"], "Kopi & Teh")
        self.assertIn("Kopibara", res["answer"])
        self.assertNotIn("Beeli", res["answer"])
        self.assertNotIn("JSONB", res["answer"])
        self.assertNotIn("PostgreSQL", res["answer"])
        self.assertEqual(len(res["products"]), 1)
        self.assertEqual(res["products"][0]["id"], "BDG-ROB")
        self.assertEqual(db.committed, 1)
        self.assertTrue(
            any("INSERT INTO APP.SHOP_AI_CHAT_LOGS" in s.upper() for s, _ in db.executed)
        )

    async def test_log_shop_event_and_cleanup_expired_events(self):
        db = _RecordingAsyncSession(lambda sql, params: _FakeExecuteResult(rowcount=3))
        res = await shop_service.log_shop_event(
            db,
            ShopEventRequest(
                event_type="view",
                buyer_session_id="sess-ev-1",
                product_id="JKT-ARB",
                seller_id="kopibara-jakarta",
                metadata={"source": "catalog"},
            ),
        )
        self.assertTrue(res["logged"])
        self.assertTrue(any("INSERT INTO APP.SHOP_EVENTS" in s.upper() for s, _ in db.executed))

        deleted = await shop_service.cleanup_expired_shop_events(db)
        self.assertEqual(deleted, 3)
        self.assertTrue(
            any(
                "DELETE FROM APP.SHOP_EVENTS" in s.upper() and "30 DAYS" in s.upper()
                for s, _ in db.executed
            )
        )

    def test_shop_router_remaining_endpoints_via_testclient(self):
        now = datetime(2026, 12, 13, 10, 0, tzinfo=timezone.utc)

        def responder(sql: str, params):
            upper = sql.upper()
            if "FROM APP.SHOP_SELLERS S" in upper:
                return _FakeExecuteResult(
                    rows=[
                        {
                            "id": "kopibara-surabaya",
                            "prefix": "SBY",
                            "name": "Kopibara Surabaya",
                            "tagline": "Hub Surabaya",
                            "category": "Kopi & Bahan Minuman",
                            "kota": "Surabaya",
                            "whatsapp_phone": "628111000003",
                            "avatar_url": "/kopibara/logo.webp",
                            "rating": 4.8,
                            "created_at": now,
                            "product_count": 12,
                            "low_stock_count": 2,
                        }
                    ]
                )
            if "FROM APP.SHOP_SELLERS" in upper:
                return _FakeExecuteResult(
                    rows=[{"id": "kopibara-surabaya", "name": "Kopibara Surabaya", "kota": "Surabaya"}]
                )
            if "FROM APP.SHOP_PRODUCTS" in upper and "WHERE ID = :PRODUCT_ID" in upper:
                if params and params.get("product_id") == "SBY-ARB":
                    return _FakeExecuteResult(
                        rows=[
                            {
                                "id": "SBY-ARB",
                                "seller_id": "kopibara-surabaya",
                                "seller_name": "Kopibara Surabaya",
                                "kota": "Surabaya",
                                "category": "Kopi & Teh",
                                "is_core": True,
                                "name": "Kopi Arabika 250g",
                                "description": "Kopi Arabika",
                                "price": 85000,
                                "original_price": 98000,
                                "stock": 4,
                                "image_url": "data:image/svg+xml;charset=utf-8,sby",
                                "tags": ["kopi", "arabika"],
                                "specs": {"origin": "Gayo Aceh"},
                                "sold_count": 165,
                                "rating": 4.9,
                                "is_active": True,
                                "updated_at": now,
                            }
                        ]
                    )
                return _FakeExecuteResult(rows=[])
            if "FROM APP.SHOP_PRODUCTS" in upper:
                return _FakeExecuteResult(rows=[])
            if "FROM APP.SHOP_ORDERS" in upper:
                return _FakeExecuteResult(
                    rows=[
                        {
                            "id": "HLU-20261213-AAAAAA",
                            "seller_id": "kopibara-surabaya",
                            "kota": "Surabaya",
                            "buyer_session_id": "sess-http-1",
                            "buyer_name": "Rina",
                            "buyer_phone": "6281234567890",
                            "buyer_city": "Surabaya",
                            "buyer_address": "Jl. Basuki Rahmat",
                            "payment_method": "SALDO_KOPIBARA",
                            "payment_status": "PAID",
                            "order_status": "PAID",
                            "items": [{"product_id": "SBY-ARB", "qty": 1}],
                            "total_amount": 85000,
                            "waha_notified": True,
                            "waha_detail": "n8n:200",
                            "dwh_synced": True,
                            "created_at": now,
                        }
                    ]
                )
            if "INSERT INTO APP.SHOP_CHAT_THREADS" in upper:
                return _FakeExecuteResult(
                    rows=[
                        {
                            "id": params["id"],
                            "buyer_session_id": params["buyer_session_id"],
                            "buyer_name": params["buyer_name"],
                            "buyer_phone": params["buyer_phone"],
                            "seller_id": params["seller_id"],
                            "seller_name": params["seller_name"],
                            "product_id": params["product_id"],
                            "product_name": params["product_name"],
                            "last_message": "",
                            "unread_for_seller": 0,
                            "unread_for_buyer": 0,
                            "updated_at": now,
                        }
                    ]
                )
            if "FROM APP.SHOP_CHAT_THREADS" in upper:
                if "WHERE BUYER_SESSION_ID = :BUYER_SESSION_ID" in upper and "AND SELLER_ID" not in upper:
                    return _FakeExecuteResult(
                        rows=[
                            {
                                "id": "THR-HTTP1",
                                "buyer_session_id": "sess-http-1",
                                "buyer_name": "Rina",
                                "buyer_phone": "",
                                "seller_id": "kopibara-surabaya",
                                "seller_name": "Kopibara Surabaya",
                                "product_id": None,
                                "product_name": None,
                                "last_message": "Halo",
                                "unread_for_seller": 0,
                                "unread_for_buyer": 0,
                                "updated_at": now,
                            }
                        ]
                    )
                return _FakeExecuteResult(rows=[])
            return _FakeExecuteResult()

        db = _RecordingAsyncSession(responder)
        client = TestClient(_build_test_app(db))

        sellers_res = client.get("/api/v1/shop/sellers")
        self.assertEqual(sellers_res.status_code, 200)
        self.assertEqual(sellers_res.json()["items"][0]["id"], "kopibara-surabaya")

        prod_ok = client.get("/api/v1/shop/products/SBY-ARB")
        self.assertEqual(prod_ok.status_code, 200)
        self.assertEqual(prod_ok.json()["price"], 85000)

        prod_404 = client.get("/api/v1/shop/products/NOPE-999")
        self.assertEqual(prod_404.status_code, 404)

        orders_res = client.get("/api/v1/shop/orders?buyer_session_id=sess-http-1")
        self.assertEqual(orders_res.status_code, 200)
        self.assertEqual(orders_res.json()["total"], 1)

        thr_start = client.post(
            "/api/v1/shop/chat/threads",
            json={"buyer_session_id": "sess-http-1", "buyer_name": "Rina", "seller_id": "kopibara-surabaya"},
        )
        self.assertEqual(thr_start.status_code, 200)
        self.assertEqual(thr_start.json()["seller_id"], "kopibara-surabaya")

        thr_list = client.get("/api/v1/shop/chat/threads?buyer_session_id=sess-http-1")
        self.assertEqual(thr_list.status_code, 200)
        self.assertEqual(thr_list.json()["total"], 1)

        ai_res = client.post(
            "/api/v1/shop/ai-assistant",
            json={"buyer_session_id": "sess-http-1", "question": "cari kopi di surabaya"},
        )
        self.assertEqual(ai_res.status_code, 200)
        self.assertIn("answer", ai_res.json())

        ev_res = client.post(
            "/api/v1/shop/events",
            json={"event_type": "view", "buyer_session_id": "sess-http-1", "product_id": "SBY-ARB"},
        )
        self.assertEqual(ev_res.status_code, 201)
        self.assertTrue(ev_res.json()["logged"])

    async def test_start_chat_thread_scopes_product_to_seller_branch(self):
        now = datetime(2026, 12, 13, 10, 0, tzinfo=timezone.utc)

        def responder(sql: str, params):
            upper = sql.upper()
            if "FROM APP.SHOP_SELLERS" in upper:
                return _FakeExecuteResult(
                    rows=[{"id": "kopibara-surabaya", "name": "Kopibara Surabaya", "kota": "Surabaya"}]
                )
            if "FROM APP.SHOP_PRODUCTS" in upper:
                if (
                    params
                    and params.get("product_id") == "SBY-ARB"
                    and params.get("seller_id") == "kopibara-surabaya"
                ):
                    return _FakeExecuteResult(
                        rows=[{"id": "SBY-ARB", "name": "Kopi Arabika 250g"}]
                    )
                return _FakeExecuteResult(rows=[])
            if "INSERT INTO APP.SHOP_CHAT_THREADS" in upper:
                return _FakeExecuteResult(
                    rows=[
                        {
                            "id": params["id"],
                            "buyer_session_id": params["buyer_session_id"],
                            "buyer_name": params["buyer_name"],
                            "buyer_phone": params["buyer_phone"],
                            "seller_id": params["seller_id"],
                            "seller_name": params["seller_name"],
                            "product_id": params["product_id"],
                            "product_name": params["product_name"],
                            "last_message": "",
                            "unread_for_seller": 0,
                            "unread_for_buyer": 0,
                            "updated_at": now,
                        }
                    ]
                )
            return _FakeExecuteResult()

        # Cross-branch product_id (Jakarta product on Surabaya thread) must not link
        db_cross = _RecordingAsyncSession(responder)
        thread_cross = await shop_service.start_or_get_chat_thread(
            db_cross,
            ChatThreadStartRequest(
                buyer_session_id="sess-scope-1",
                buyer_name="Rina",
                seller_id="kopibara-surabaya",
                product_id="JKT-ARB",
            ),
        )
        self.assertIsNone(thread_cross["product_id"])
        self.assertIsNone(thread_cross["product_name"])
        prod_queries = [
            (sql, params)
            for sql, params in db_cross.executed
            if "FROM APP.SHOP_PRODUCTS" in sql.upper()
        ]
        self.assertEqual(len(prod_queries), 1)
        self.assertIn("AND SELLER_ID = :SELLER_ID", prod_queries[0][0].upper())
        self.assertEqual(prod_queries[0][1]["seller_id"], "kopibara-surabaya")

        # Same-branch product_id links cleanly
        db_same = _RecordingAsyncSession(responder)
        thread_same = await shop_service.start_or_get_chat_thread(
            db_same,
            ChatThreadStartRequest(
                buyer_session_id="sess-scope-2",
                buyer_name="Rina",
                seller_id="kopibara-surabaya",
                product_id="SBY-ARB",
            ),
        )
        self.assertEqual(thread_same["product_id"], "SBY-ARB")
        self.assertEqual(thread_same["product_name"], "Kopi Arabika 250g")


if __name__ == "__main__":
    unittest.main()

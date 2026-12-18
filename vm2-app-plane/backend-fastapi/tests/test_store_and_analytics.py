from datetime import datetime, timezone
import json
import unittest
from unittest.mock import AsyncMock, patch

from fastapi.testclient import TestClient
import httpx

from app.core.config import settings
from app.core.database import get_db
from app.main import app
from app.services import analytics_service, store_service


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


def _client_with_session(session: _RecordingAsyncSession) -> TestClient:
    """Return TestClient bound to real app.main.app with overridden DB session."""

    async def _override_get_db():
        yield session

    app.dependency_overrides[get_db] = _override_get_db
    return TestClient(app)


def _auth_headers(extra: dict[str, str] | None = None) -> dict[str, str]:
    """Attach X-API-Key automatically when settings.API_KEY is populated by compose env."""
    headers = dict(extra or {})
    if settings.API_KEY.strip():
        headers.setdefault("X-API-Key", settings.API_KEY.strip())
    return headers


class TestStoreAndAnalyticsApi(unittest.IsolatedAsyncioTestCase):
    def tearDown(self):
        app.dependency_overrides.clear()

    def test_main_app_removes_mongo_and_mounts_store_and_analytics_routes(self):
        import app.main as main_mod

        self.assertFalse(hasattr(main_mod, "get_mongo_db"))
        self.assertFalse(hasattr(main_mod, "seed_tokohalu_if_empty"))
        openapi_paths = list(app.openapi()["paths"].keys())
        route_paths = set(openapi_paths)
        self.assertIn("/api/v1/store/summary", route_paths)
        self.assertIn("/api/v1/store/products", route_paths)
        self.assertIn("/api/v1/store/products/{product_id}", route_paths)
        self.assertIn("/api/v1/store/orders", route_paths)
        self.assertIn("/api/v1/store/orders/{order_id}/status", route_paths)
        self.assertIn("/api/v1/store/chat/threads", route_paths)
        self.assertIn("/api/v1/store/chat/threads/{thread_id}/messages", route_paths)
        self.assertIn("/api/v1/analytics/chat", route_paths)
        self.assertIn("/api/v1/analytics/voice", route_paths)
        self.assertIn("/api/v1/analytics/audit", route_paths)
        self.assertIn("/api/v1/approvals/bulk", route_paths)
        self.assertLess(
            openapi_paths.index("/api/v1/approvals/bulk"),
            openapi_paths.index("/api/v1/approvals/{record_id}"),
        )
        self.assertEqual(settings.APP_NAME, "Beesa Omnichannel API")
        self.assertEqual(settings.WAHA_API_URL, "http://waha:3000")
        self.assertTrue(settings.N8N_DIVISION_NOTIFY_WEBHOOK_URL.endswith("/webhook/beesa-notify"))

    async def test_main_lifespan_runs_kopibara_seed_and_shop_events_cleanup(self):
        import app.main as main_mod

        fake_session = _RecordingAsyncSession()
        fake_engine = AsyncMock()

        class _FakeSessionCtx:
            async def __aenter__(self):
                return fake_session

            async def __aexit__(self, exc_type, exc, tb):
                return False

        with (
            patch.object(main_mod, "AsyncSessionLocal", return_value=_FakeSessionCtx()),
            patch.object(main_mod, "seed_kopibara_if_empty", new=AsyncMock()) as mock_seed,
            patch.object(
                main_mod, "cleanup_expired_shop_events", new=AsyncMock()
            ) as mock_cleanup,
            patch.object(main_mod, "engine", fake_engine),
        ):
            async with main_mod.lifespan(app):
                pass

        mock_seed.assert_awaited_once_with(fake_session)
        mock_cleanup.assert_awaited_once_with(fake_session, commit=True)
        fake_engine.dispose.assert_awaited_once()

    def test_regional_role_denied_403_on_all_store_endpoints(self):
        db = _RecordingAsyncSession()
        client = _client_with_session(db)
        headers = _auth_headers({"X-User-Scope": "regional", "X-Branch-Id": "Bandung"})

        requests = [
            ("GET", "/api/v1/store/summary", None),
            ("GET", "/api/v1/store/products", None),
            (
                "POST",
                "/api/v1/store/products",
                {
                    "seller_id": "kopibara-bandung",
                    "name": "Matcha Powder 100g",
                    "description": "Matcha premium cabang Bandung",
                    "price": 75000,
                    "stock": 12,
                },
            ),
            ("PATCH", "/api/v1/store/products/BDG-ARB", {"stock": 25}),
            ("GET", "/api/v1/store/orders", None),
            (
                "PATCH",
                "/api/v1/store/orders/HLU-20261213-AAAAAA/status",
                {"seller_id": "kopibara-bandung", "order_status": "SHIPPED"},
            ),
            ("GET", "/api/v1/store/chat/threads", None),
            ("GET", "/api/v1/store/chat/threads/THR-BDG1/messages", None),
            (
                "POST",
                "/api/v1/store/chat/threads/THR-BDG1/messages",
                {"sender_name": "Admin Bandung", "text": "Halo"},
            ),
        ]

        for method, path, body in requests:
            res = client.request(method, path, headers=headers, json=body)
            self.assertEqual(
                res.status_code,
                403,
                f"Expected 403 for regional {method} {path}, got {res.status_code}: {res.text}",
            )

        self.assertEqual(len(db.executed), 0)

    def test_api_key_enforced_on_store_and_analytics_endpoints(self):
        db = _RecordingAsyncSession()
        client = _client_with_session(db)

        with patch.object(settings, "API_KEY", "super-secret-api-key"):
            self.assertEqual(
                client.get(
                    "/api/v1/store/summary",
                    headers={"X-User-Scope": "executive", "X-Branch-Id": "ALL"},
                ).status_code,
                401,
            )
            self.assertEqual(
                client.post(
                    "/api/v1/analytics/chat",
                    headers={"X-User-Scope": "regional", "X-Branch-Id": "Jakarta"},
                    json={"pertanyaan": "Kota mana yang omzetnya tertinggi?"},
                ).status_code,
                401,
            )
            self.assertEqual(
                client.get(
                    "/api/v1/analytics/audit",
                    headers={
                        "X-User-Scope": "regional",
                        "X-Branch-Id": "Jakarta",
                        "X-API-Key": "wrong-key",
                    },
                ).status_code,
                401,
            )

    def test_supervisor_cross_branch_store_mutation_denied_403(self):
        now = datetime(2026, 12, 13, 10, 0, tzinfo=timezone.utc)

        def responder(sql: str, params):
            upper = sql.upper()
            if "FROM APP.SHOP_ORDERS" in upper:
                return _FakeExecuteResult(
                    rows=[
                        {
                            "id": "HLU-20261213-SBY001",
                            "seller_id": "kopibara-surabaya",
                            "kota": "Surabaya",
                            "buyer_session_id": "sess-sby",
                            "buyer_name": "Budi",
                            "buyer_phone": "6281234567890",
                            "buyer_city": "Surabaya",
                            "buyer_address": "Jl. Darmo",
                            "payment_method": "SALDO_KOPIBARA",
                            "payment_status": "PAID",
                            "order_status": "PAID",
                            "items": [{"product_id": "SBY-ARB", "name": "Kopi Arabika 250g", "qty": 1}],
                            "total_amount": 85000,
                            "created_at": now,
                        }
                    ]
                )
            if "FROM APP.SHOP_PRODUCTS" in upper:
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
                            "description": "Arabika Surabaya",
                            "price": 85000,
                            "original_price": None,
                            "stock": 4,
                            "image_url": "",
                            "tags": ["kopi"],
                            "specs": {"origin": "Gayo"},
                            "sold_count": 10,
                            "rating": 4.9,
                            "is_active": True,
                            "updated_at": now,
                        }
                    ]
                )
            if "FROM APP.SHOP_SELLERS" in upper:
                return _FakeExecuteResult(
                    rows=[
                        {
                            "id": "kopibara-surabaya",
                            "prefix": "SBY",
                            "name": "Kopibara Surabaya",
                            "kota": "Surabaya",
                            "category": "Kopi & Bahan Minuman",
                        }
                    ]
                )
            if "FROM APP.SHOP_CHAT_THREADS" in upper:
                return _FakeExecuteResult(
                    rows=[
                        {
                            "id": "THR-SBY1",
                            "seller_id": "kopibara-surabaya",
                            "seller_name": "Kopibara Surabaya",
                            "kota": "Surabaya",
                        }
                    ]
                )
            return _FakeExecuteResult()

        db = _RecordingAsyncSession(responder)
        client = _client_with_session(db)
        bdg_headers = _auth_headers({"X-User-Scope": "supervisor", "X-Branch-Id": "Bandung"})

        res_order = client.patch(
            "/api/v1/store/orders/HLU-20261213-SBY001/status",
            headers=bdg_headers,
            json={"seller_id": "kopibara-surabaya", "order_status": "SHIPPED"},
        )
        self.assertEqual(res_order.status_code, 403)

        res_prod_patch = client.patch(
            "/api/v1/store/products/SBY-ARB",
            headers=bdg_headers,
            json={"stock": 50},
        )
        self.assertEqual(res_prod_patch.status_code, 403)

        res_prod_create = client.post(
            "/api/v1/store/products",
            headers=bdg_headers,
            json={
                "seller_id": "kopibara-surabaya",
                "name": "Biji Kopi Toraja 250g",
                "description": "Kopi Toraja cabang Surabaya",
                "price": 92000,
                "stock": 15,
            },
        )
        self.assertEqual(res_prod_create.status_code, 403)

        res_orders_get = client.get(
            "/api/v1/store/orders?seller_id=kopibara-surabaya",
            headers=_auth_headers({"X-User-Scope": "operator", "X-Branch-Id": "Bandung"}),
        )
        self.assertEqual(res_orders_get.status_code, 403)

        res_chat_post = client.post(
            "/api/v1/store/chat/threads/THR-SBY1/messages",
            headers=_auth_headers({"X-User-Scope": "operator", "X-Branch-Id": "Bandung"}),
            json={"sender_name": "Op Bandung", "text": "Coba balas thread Surabaya"},
        )
        self.assertEqual(res_chat_post.status_code, 403)
        self.assertEqual(db.committed, 0)

    def test_store_crud_order_status_waha_and_seller_chat_flow(self):
        now = datetime(2026, 12, 13, 11, 0, tzinfo=timezone.utc)

        def responder(sql: str, params):
            upper = sql.upper()
            if "FROM APP.SHOP_SELLERS" in upper and "GROUP BY" not in upper:
                return _FakeExecuteResult(
                    rows=[
                        {
                            "id": "kopibara-surabaya",
                            "prefix": "SBY",
                            "name": "Kopibara Surabaya",
                            "tagline": "Hub Jawa Timur",
                            "category": "Kopi & Bahan Minuman",
                            "kota": "Surabaya",
                            "whatsapp_phone": "628111000003",
                            "avatar_url": "/kopibara/logo.webp",
                            "rating": 4.8,
                            "created_at": now,
                        }
                    ]
                )
            if "INSERT INTO APP.SHOP_PRODUCTS" in upper:
                return _FakeExecuteResult(
                    rows=[
                        {
                            "id": params["id"],
                            "seller_id": params["seller_id"],
                            "seller_name": params["seller_name"],
                            "kota": params["kota"],
                            "category": params["category"],
                            "is_core": params["is_core"],
                            "name": params["name"],
                            "description": params["description"],
                            "price": params["price"],
                            "original_price": params["original_price"],
                            "stock": params["stock"],
                            "image_url": params["image_url"],
                            "tags": params["tags"],
                            "specs": params["specs"],
                            "sold_count": 0,
                            "rating": 4.9,
                            "is_active": True,
                            "updated_at": now,
                        }
                    ]
                )
            if "UPDATE APP.SHOP_ORDERS" in upper:
                return _FakeExecuteResult(
                    rows=[
                        {
                            "id": "HLU-20261213-SBY001",
                            "seller_id": "kopibara-surabaya",
                            "kota": "Surabaya",
                            "buyer_session_id": "sess-sby",
                            "buyer_name": "Budi",
                            "buyer_phone": "6281234567890",
                            "buyer_city": "Surabaya",
                            "buyer_address": "Jl. Darmo",
                            "payment_method": "SALDO_KOPIBARA",
                            "payment_status": "PAID",
                            "order_status": params["order_status"],
                            "items": json.dumps(
                                [{"product_id": "SBY-ARB", "name": "Kopi Arabika 250g", "qty": 2}]
                            ),
                            "total_amount": 170000,
                            "waha_notified": True,
                            "waha_detail": "n8n:200",
                            "dwh_synced": True,
                            "created_at": now,
                        }
                    ]
                )
            if "FROM APP.SHOP_ORDERS" in upper:
                return _FakeExecuteResult(
                    rows=[
                        {
                            "id": "HLU-20261213-SBY001",
                            "seller_id": "kopibara-surabaya",
                            "kota": "Surabaya",
                            "buyer_session_id": "sess-sby",
                            "buyer_name": "Budi",
                            "buyer_phone": "6281234567890",
                            "buyer_city": "Surabaya",
                            "buyer_address": "Jl. Darmo",
                            "payment_method": "SALDO_KOPIBARA",
                            "payment_status": "PAID",
                            "order_status": "PAID",
                            "items": [{"product_id": "SBY-ARB", "name": "Kopi Arabika 250g", "qty": 2}],
                            "total_amount": 170000,
                            "created_at": now,
                        }
                    ]
                )
            if "FROM APP.SHOP_CHAT_THREADS" in upper:
                return _FakeExecuteResult(
                    rows=[
                        {
                            "id": "THR-SBY1",
                            "buyer_session_id": "sess-sby",
                            "buyer_name": "Budi",
                            "seller_id": "kopibara-surabaya",
                            "seller_name": "Kopibara Surabaya",
                            "kota": "Surabaya",
                            "unread_for_seller": 2,
                            "unread_for_buyer": 0,
                            "updated_at": now,
                        }
                    ]
                )
            if "INSERT INTO APP.SHOP_CHAT_MESSAGES" in upper:
                return _FakeExecuteResult(
                    rows=[
                        {
                            "id": params["id"],
                            "thread_id": params["thread_id"],
                            "sender_role": "seller",
                            "sender_name": params["sender_name"],
                            "text": params["text"],
                            "created_at": params["created_at"],
                        }
                    ]
                )
            return _FakeExecuteResult()

        db = _RecordingAsyncSession(responder)
        client = _client_with_session(db)
        sby_headers = _auth_headers({"X-User-Scope": "supervisor", "X-Branch-Id": "Surabaya"})

        res_create = client.post(
            "/api/v1/store/products",
            headers=sby_headers,
            json={
                "sku": "MTC",
                "category": "Bahan Minuman",
                "name": "Matcha Uji 100g",
                "description": "Bubuk matcha ceremonial untuk latte dingin.",
                "price": 78000,
                "stock": 14,
                "tags": ["matcha", "latte"],
                "specs": {"origin": "Uji Kyoto", "berat": "100g"},
            },
        )
        self.assertEqual(res_create.status_code, 201, res_create.text)
        created_prod = res_create.json()
        self.assertEqual(created_prod["id"], "SBY-MTC")
        self.assertEqual(created_prod["kota"], "Surabaya")
        self.assertEqual(created_prod["specs"]["origin"], "Uji Kyoto")

        with (
            patch.object(
                store_service,
                "send_waha_notification",
                new=AsyncMock(return_value=(True, "n8n:200")),
            ) as mock_waha,
            patch.object(
                store_service,
                "send_division_notification",
                new=AsyncMock(return_value=(True, "n8n:200")),
            ) as mock_div,
        ):
            res_order = client.patch(
                "/api/v1/store/orders/HLU-20261213-SBY001/status",
                headers=sby_headers,
                json={"seller_id": "kopibara-surabaya", "order_status": "SHIPPED"},
            )

        self.assertEqual(res_order.status_code, 200, res_order.text)
        order_body = res_order.json()
        self.assertEqual(order_body["order_status"], "SHIPPED")
        self.assertTrue(order_body["status_waha_notified"])
        mock_waha.assert_awaited_once()
        self.assertEqual(mock_waha.await_args.args[0], "order_status_updated")
        self.assertEqual(mock_waha.await_args.args[1], "6281234567890")
        mock_div.assert_awaited_once()
        self.assertEqual(mock_div.await_args.args[0], "order_status_updated")

        # Seller chat reply forces sender_role='seller' even if payload tries to inject 'buyer'
        res_msg = client.post(
            "/api/v1/store/chat/threads/THR-SBY1/messages",
            headers=_auth_headers({"X-User-Scope": "operator", "X-Branch-Id": "Surabaya"}),
            json={
                "sender_name": "Barista Surabaya",
                "sender_role": "buyer",
                "text": "Pesanan segera kami kirim ya kak!",
            },
        )
        self.assertEqual(res_msg.status_code, 201, res_msg.text)
        msg_body = res_msg.json()
        self.assertEqual(msg_body["sender_role"], "seller")
        self.assertEqual(msg_body["text"], "Pesanan segera kami kirim ya kak!")

    async def test_analytics_proxy_injects_webhook_secret_to_n8n(self):
        captured_calls: list[dict] = []

        class _FakeAsyncClient:
            def __init__(self, timeout=None):
                self.timeout = timeout

            async def __aenter__(self):
                return self

            async def __aexit__(self, exc_type, exc, tb):
                return False

            async def post(self, url, **kwargs):
                captured_calls.append({"url": url, "timeout": self.timeout, **kwargs})
                if url.endswith("/webhook/tanya-data"):
                    return httpx.Response(
                        200,
                        json={
                            "status": "dijawab",
                            "jawaban": "Omzet Surabaya turun 18% dalam 2 minggu terakhir.",
                            "periode": "2026-11-29 s/d 2026-12-13",
                            "chart_url": "https://quickchart.io/chart?c=abc",
                            "query_dipakai": [{"tool": "bandingkan_kota"}],
                        },
                    )
                if url.endswith("/webhook/tanya-suara"):
                    return httpx.Response(
                        200,
                        json={
                            "pertanyaan_terbaca": "Bagaimana omzet kopi arabika di Surabaya?",
                            "status": "dijawab",
                            "jawaban": "Omzet Kopi Arabika Surabaya Rp 1.700.000.",
                            "chart_url": None,
                            "query_dipakai": [{"tool": "top_produk"}],
                            "audio_mime": "audio/ogg",
                            "audio_base64": "T2dnUw==",
                        },
                    )
                return httpx.Response(404, json={"detail": "Not found"})

        now = datetime(2026, 12, 13, 12, 0, tzinfo=timezone.utc)
        db = _RecordingAsyncSession(
            lambda sql, params: _FakeExecuteResult(
                rows=[
                    {
                        "id": 101,
                        "waktu": now,
                        "kanal": "web",
                        "pertanyaan": "Kota mana yang omzetnya turun?",
                        "status": "dijawab",
                        "jawaban": "Surabaya",
                        "query_dipakai": json.dumps([{"tool": "bandingkan_kota"}]),
                        "chart_url": "https://quickchart.io/chart?c=abc",
                    }
                ]
            )
        )
        client = _client_with_session(db)
        regional_headers = _auth_headers({"X-User-Scope": "regional", "X-Branch-Id": "Surabaya"})

        with (
            patch.object(settings, "N8N_BASE_URL", "http://n8n-internal:5678/"),
            patch.object(settings, "N8N_WEBHOOK_SECRET", "n8n-secret-xyz"),
            patch.object(analytics_service.httpx, "AsyncClient", _FakeAsyncClient),
        ):
            chat_res = client.post(
                "/api/v1/analytics/chat",
                headers=regional_headers,
                json={"pertanyaan": "Kota mana yang omzetnya turun paling besar?"},
            )
            self.assertEqual(chat_res.status_code, 200, chat_res.text)
            chat_json = chat_res.json()
            self.assertEqual(chat_json["status"], "dijawab")
            self.assertIn("Surabaya", chat_json["jawaban"])
            self.assertEqual(chat_json["query_dipakai"], [{"tool": "bandingkan_kota"}])

            voice_res = client.post(
                "/api/v1/analytics/voice",
                headers=regional_headers,
                files={"suara": ("tanya.ogg", b"OggS-fake-audio-bytes", "audio/ogg")},
            )
            self.assertEqual(voice_res.status_code, 200, voice_res.text)
            voice_json = voice_res.json()
            self.assertEqual(
                voice_json["pertanyaan_terbaca"],
                "Bagaimana omzet kopi arabika di Surabaya?",
            )
            self.assertEqual(voice_json["audio_mime"], "audio/ogg")
            self.assertEqual(voice_json["audio_base64"], "T2dnUw==")

            empty_voice = client.post(
                "/api/v1/analytics/voice",
                headers=regional_headers,
                files={"suara": ("empty.ogg", b"", "audio/ogg")},
            )
            self.assertEqual(empty_voice.status_code, 400)

        self.assertEqual(len(captured_calls), 2)
        self.assertEqual(
            captured_calls[0]["url"], "http://n8n-internal:5678/webhook/tanya-data"
        )
        self.assertEqual(
            captured_calls[0]["headers"]["X-Webhook-Secret"], "n8n-secret-xyz"
        )
        self.assertEqual(
            captured_calls[0]["json"],
            {
                "pertanyaan": "Kota mana yang omzetnya turun paling besar?",
                "kanal": "web",
                "user_role": "regional",
                "branch_id": "Surabaya",
            },
        )
        self.assertEqual(
            captured_calls[1]["url"], "http://n8n-internal:5678/webhook/tanya-suara"
        )
        self.assertEqual(
            captured_calls[1]["headers"]["X-Webhook-Secret"], "n8n-secret-xyz"
        )
        self.assertIn("suara", captured_calls[1]["files"])
        self.assertEqual(
            captured_calls[1]["data"],
            {"user_role": "regional", "branch_id": "Surabaya"},
        )

        audit_res = client.get("/api/v1/analytics/audit?limit=10", headers=regional_headers)
        self.assertEqual(audit_res.status_code, 200, audit_res.text)
        audit_body = audit_res.json()
        self.assertEqual(audit_body["total"], 1)
        self.assertEqual(audit_body["items"][0]["id"], 101)
        self.assertEqual(audit_body["items"][0]["query_dipakai"], [{"tool": "bandingkan_kota"}])

    async def test_analytics_proxy_wraps_upstream_timeout_and_error_as_502(self):
        class _TimeoutAsyncClient:
            def __init__(self, timeout=None):
                pass

            async def __aenter__(self):
                return self

            async def __aexit__(self, exc_type, exc, tb):
                return False

            async def post(self, url, **kwargs):
                raise httpx.ReadTimeout("n8n timed out")

        class _Error503AsyncClient:
            def __init__(self, timeout=None):
                pass

            async def __aenter__(self):
                return self

            async def __aexit__(self, exc_type, exc, tb):
                return False

            async def post(self, url, **kwargs):
                return httpx.Response(
                    503,
                    json={"status": "error", "message": "Database mart tidak dapat diakses."},
                )

        class _ConnectErrorAsyncClient:
            def __init__(self, timeout=None):
                pass

            async def __aenter__(self):
                return self

            async def __aexit__(self, exc_type, exc, tb):
                return False

            async def post(self, url, **kwargs):
                raise httpx.ConnectError(
                    "All connection attempts failed for http://n8n-internal:5678/webhook/tanya-data"
                )

        class _UnexpectedErrorAsyncClient:
            def __init__(self, timeout=None):
                pass

            async def __aenter__(self):
                return self

            async def __aexit__(self, exc_type, exc, tb):
                return False

            async def post(self, url, **kwargs):
                raise RuntimeError("internal-secret-stack-token")

        db = _RecordingAsyncSession()
        client = _client_with_session(db)
        headers = _auth_headers({"X-User-Scope": "executive", "X-Branch-Id": "ALL"})

        with patch.object(analytics_service.httpx, "AsyncClient", _TimeoutAsyncClient):
            res_timeout = client.post(
                "/api/v1/analytics/chat",
                headers=headers,
                json={"pertanyaan": "Berapa omzet kemarin?"},
            )
            self.assertEqual(res_timeout.status_code, 502)
            self.assertNotIn("n8n", res_timeout.json()["detail"].lower())

        with patch.object(analytics_service.httpx, "AsyncClient", _Error503AsyncClient):
            res_503 = client.post(
                "/api/v1/analytics/voice",
                headers=headers,
                files={"suara": ("voice.ogg", b"OggS-audio", "audio/ogg")},
            )
            self.assertEqual(res_503.status_code, 502)
            self.assertNotIn("n8n", res_503.json()["detail"].lower())

        with patch.object(analytics_service.httpx, "AsyncClient", _ConnectErrorAsyncClient):
            res_conn = client.post(
                "/api/v1/analytics/chat",
                headers=headers,
                json={"pertanyaan": "Berapa omzet kemarin?"},
            )
            self.assertEqual(res_conn.status_code, 502)
            self.assertNotIn("n8n", res_conn.json()["detail"].lower())
            self.assertNotIn("n8n-internal", res_conn.json()["detail"])
            self.assertNotIn("5678", res_conn.json()["detail"])

        with patch.object(analytics_service.httpx, "AsyncClient", _UnexpectedErrorAsyncClient):
            res_unexp = client.post(
                "/api/v1/analytics/chat",
                headers=headers,
                json={"pertanyaan": "Berapa omzet kemarin?"},
            )
            self.assertEqual(res_unexp.status_code, 502)
            self.assertNotIn("n8n", res_unexp.json()["detail"].lower())
            self.assertNotIn("internal-secret-stack-token", res_unexp.json()["detail"])

    def test_store_summary_products_orders_and_chat_read_flows(self):
        now = datetime(2026, 12, 13, 13, 0, tzinfo=timezone.utc)

        def responder(sql: str, params):
            upper = sql.upper()
            if "FROM APP.SHOP_SELLERS" in upper and "SELECT ID, PREFIX" in upper:
                return _FakeExecuteResult(
                    rows=[
                        {
                            "id": "kopibara-surabaya",
                            "prefix": "SBY",
                            "name": "Kopibara Surabaya",
                            "tagline": "Hub Jawa Timur",
                            "category": "Kopi & Bahan Minuman",
                            "kota": "Surabaya",
                            "whatsapp_phone": "628111000003",
                            "avatar_url": "/kopibara/logo.webp",
                            "rating": 4.8,
                            "created_at": now,
                        }
                    ]
                )
            if "AS TOTAL_PRODUCTS" in upper:
                return _FakeExecuteResult(
                    rows=[
                        {
                            "total_products": 12,
                            "active_products": 12,
                            "low_stock_products": 2,
                            "total_stock_units": 247,
                            "total_stock_value": 15393400,
                            "zero_stock_products": 0,
                            "total_categories": 4,
                        }
                    ]
                )
            if "AS TOTAL_ORDERS" in upper:
                return _FakeExecuteResult(
                    rows=[
                        {
                            "total_orders": 5,
                            "total_omzet": 425000,
                            "orders_paid": 1,
                            "orders_packed": 1,
                            "orders_shipped": 1,
                            "orders_delivered": 2,
                        }
                    ]
                )
            if "AS CHAT_THREADS" in upper:
                return _FakeExecuteResult(rows=[{"chat_threads": 2, "unread_chats": 3}])
            if "SELECT COUNT(*) AS TOTAL FROM APP.SHOP_PRODUCTS" in upper:
                return _FakeExecuteResult(scalar=1)
            if "UPDATE APP.SHOP_PRODUCTS" in upper:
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
                            "description": "Arabika",
                            "price": 85000,
                            "original_price": 98000,
                            "stock": params["stock"],
                            "image_url": "",
                            "tags": ["kopi"],
                            "specs": params["specs"],
                            "sold_count": 165,
                            "rating": 4.9,
                            "is_active": True,
                            "updated_at": now,
                        }
                    ]
                )
            if "FROM APP.SHOP_PRODUCTS" in upper:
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
                            "description": "Arabika",
                            "price": 85000,
                            "original_price": 98000,
                            "stock": 4,
                            "image_url": "",
                            "tags": json.dumps(["kopi"]),
                            "specs": json.dumps({"origin": "Gayo Aceh"}),
                            "sold_count": 165,
                            "rating": 4.9,
                            "is_active": True,
                            "updated_at": now,
                        }
                    ]
                )
            if "SELECT COUNT(*) AS TOTAL FROM APP.SHOP_ORDERS" in upper:
                return _FakeExecuteResult(scalar=1)
            if "FROM APP.SHOP_ORDERS" in upper:
                return _FakeExecuteResult(
                    rows=[
                        {
                            "id": "HLU-20261213-SBY001",
                            "seller_id": "kopibara-surabaya",
                            "kota": "Surabaya",
                            "buyer_session_id": "sess-sby",
                            "buyer_name": "Budi",
                            "buyer_phone": "6281234567890",
                            "buyer_city": "Surabaya",
                            "buyer_address": "Jl. Darmo",
                            "payment_method": "SALDO_KOPIBARA",
                            "payment_status": "PAID",
                            "order_status": "PAID",
                            "items": json.dumps([{"product_id": "SBY-ARB", "qty": 1}]),
                            "total_amount": 85000,
                            "waha_notified": True,
                            "waha_detail": "n8n:200",
                            "dwh_synced": True,
                            "created_at": now,
                        }
                    ]
                )
            if "FROM APP.SHOP_CHAT_THREADS" in upper:
                return _FakeExecuteResult(
                    rows=[
                        {
                            "id": "THR-SBY1",
                            "buyer_session_id": "sess-sby",
                            "buyer_name": "Budi",
                            "buyer_phone": "6281234567890",
                            "seller_id": "kopibara-surabaya",
                            "seller_name": "Kopibara Surabaya",
                            "kota": "Surabaya",
                            "product_id": "SBY-ARB",
                            "product_name": "Kopi Arabika 250g",
                            "last_message": "Stok ready?",
                            "unread_for_seller": 1,
                            "unread_for_buyer": 0,
                            "updated_at": now,
                        }
                    ]
                )
            if "FROM APP.SHOP_CHAT_MESSAGES" in upper:
                return _FakeExecuteResult(
                    rows=[
                        {
                            "id": "MSG-1",
                            "thread_id": "THR-SBY1",
                            "sender_role": "buyer",
                            "sender_name": "Budi",
                            "text": "Stok ready?",
                            "created_at": now,
                        }
                    ]
                )
            return _FakeExecuteResult()

        db = _RecordingAsyncSession(responder)
        client = _client_with_session(db)
        exec_headers = _auth_headers({"X-User-Scope": "executive", "X-Branch-Id": "ALL"})
        sby_headers = _auth_headers({"X-User-Scope": "supervisor", "X-Branch-Id": "Surabaya"})

        # Executive global summary
        res_exec_sum = client.get("/api/v1/store/summary", headers=exec_headers)
        self.assertEqual(res_exec_sum.status_code, 200, res_exec_sum.text)
        self.assertEqual(res_exec_sum.json()["branch_id"], "ALL")
        self.assertEqual(res_exec_sum.json()["seller"]["name"], "Semua Cabang Kopibara")
        self.assertEqual(res_exec_sum.json()["seller"]["category"], "Kopi & Alat Seduh")
        self.assertEqual(res_exec_sum.json()["seller"]["avatar_url"], "/kopibara/logo.webp")
        self.assertEqual(res_exec_sum.json()["stats"]["low_stock_products"], 2)
        self.assertEqual(res_exec_sum.json()["stats"]["total_stock_units"], 247)
        self.assertEqual(res_exec_sum.json()["stats"]["total_stock_value"], 15393400)
        self.assertEqual(res_exec_sum.json()["stats"]["zero_stock_products"], 0)
        self.assertEqual(res_exec_sum.json()["stats"]["total_categories"], 4)
        self.assertEqual(res_exec_sum.json()["stats"]["orders_paid"], 1)
        self.assertEqual(res_exec_sum.json()["stats"]["orders_delivered"], 2)

        # Supervisor branch summary
        res_sby_sum = client.get("/api/v1/store/summary", headers=sby_headers)
        self.assertEqual(res_sby_sum.status_code, 200, res_sby_sum.text)
        self.assertEqual(res_sby_sum.json()["branch_id"], "Surabaya")
        self.assertEqual(res_sby_sum.json()["seller"]["id"], "kopibara-surabaya")

        # List products & PATCH stock + specs JSONB
        res_prods = client.get("/api/v1/store/products?low_stock_only=true", headers=sby_headers)
        self.assertEqual(res_prods.status_code, 200, res_prods.text)
        self.assertEqual(res_prods.json()["items"][0]["specs"], {"origin": "Gayo Aceh"})

        res_patch = client.patch(
            "/api/v1/store/products/SBY-ARB",
            headers=sby_headers,
            json={"stock": 25, "specs": {"origin": "Gayo Aceh", "roast": "Medium"}},
        )
        self.assertEqual(res_patch.status_code, 200, res_patch.text)
        self.assertEqual(res_patch.json()["stock"], 25)
        self.assertEqual(res_patch.json()["specs"]["roast"], "Medium")

        # List orders
        res_orders = client.get("/api/v1/store/orders", headers=sby_headers)
        self.assertEqual(res_orders.status_code, 200, res_orders.text)
        self.assertEqual(res_orders.json()["items"][0]["id"], "HLU-20261213-SBY001")

        # Chat threads & messages (resets unread_for_seller = 0)
        res_threads = client.get("/api/v1/store/chat/threads", headers=sby_headers)
        self.assertEqual(res_threads.status_code, 200, res_threads.text)
        self.assertEqual(res_threads.json()["items"][0]["id"], "THR-SBY1")

        res_msgs = client.get("/api/v1/store/chat/threads/THR-SBY1/messages", headers=sby_headers)
        self.assertEqual(res_msgs.status_code, 200, res_msgs.text)
        self.assertEqual(res_msgs.json()["items"][0]["text"], "Stok ready?")
        self.assertTrue(
            any("SET UNREAD_FOR_SELLER = 0" in sql.upper() for sql, _ in db.executed)
        )

    def test_patch_store_product_rejects_whitespace_only_name_and_description_422(self):
        db = _RecordingAsyncSession()
        client = _client_with_session(db)
        sby_headers = _auth_headers({"X-User-Scope": "supervisor", "X-Branch-Id": "Surabaya"})

        for payload in (
            {"name": "   "},
            {"name": " a "},
            {"description": "     "},
            {"description": "  abcd  "},
            {"name": "  \t  ", "description": "   \n   "},
        ):
            res = client.patch(
                "/api/v1/store/products/SBY-ARB",
                headers=sby_headers,
                json=payload,
            )
            self.assertEqual(
                res.status_code,
                422,
                f"Expected 422 for payload {payload!r}, got {res.status_code}: {res.text}",
            )

        self.assertEqual(len(db.executed), 0)
        self.assertEqual(db.committed, 0)

    async def test_update_order_status_triggers_waha_and_division_notify(self):
        now = datetime(2026, 12, 13, 14, 0, tzinfo=timezone.utc)

        def responder(sql: str, params):
            upper = sql.upper()
            if "UPDATE APP.SHOP_ORDERS" in upper:
                return _FakeExecuteResult(
                    rows=[
                        {
                            "id": "HLU-20261213-SBY002",
                            "seller_id": "kopibara-surabaya",
                            "kota": "Surabaya",
                            "buyer_session_id": "sess-sby-2",
                            "buyer_name": "Dewi",
                            "buyer_phone": "6281234567890",
                            "buyer_city": "Surabaya",
                            "buyer_address": "Jl. Basuki Rahmat",
                            "payment_method": "SALDO_KOPIBARA",
                            "payment_status": "PAID",
                            "order_status": params["order_status"],
                            "items": json.dumps([{"product_id": "SBY-ARB", "name": "Kopi Arabika 250g", "qty": 1}]),
                            "total_amount": 85000,
                            "waha_notified": True,
                            "waha_detail": "n8n:200",
                            "dwh_synced": True,
                            "created_at": now,
                        }
                    ]
                )
            if "FROM APP.SHOP_ORDERS" in upper:
                return _FakeExecuteResult(
                    rows=[
                        {
                            "id": "HLU-20261213-SBY002",
                            "seller_id": "kopibara-surabaya",
                            "kota": "Surabaya",
                            "buyer_session_id": "sess-sby-2",
                            "buyer_name": "Dewi",
                            "buyer_phone": "6281234567890",
                            "buyer_city": "Surabaya",
                            "buyer_address": "Jl. Basuki Rahmat",
                            "payment_method": "SALDO_KOPIBARA",
                            "payment_status": "PAID",
                            "order_status": "PAID",
                            "items": [{"product_id": "SBY-ARB", "name": "Kopi Arabika 250g", "qty": 1}],
                            "total_amount": 85000,
                            "created_at": now,
                        }
                    ]
                )
            return _FakeExecuteResult()

        db = _RecordingAsyncSession(responder)
        client = _client_with_session(db)
        sby_headers = _auth_headers({"X-User-Scope": "supervisor", "X-Branch-Id": "Surabaya"})

        with (
            patch.object(
                store_service,
                "send_waha_notification",
                new=AsyncMock(return_value=(True, "n8n:200")),
            ) as mock_waha,
            patch.object(
                store_service,
                "send_division_notification",
                new=AsyncMock(return_value=(False, "n8n division notify unreachable: timeout")),
            ) as mock_div,
        ):
            res = client.patch(
                "/api/v1/store/orders/HLU-20261213-SBY002/status",
                headers=sby_headers,
                json={"seller_id": "kopibara-surabaya", "order_status": "DELIVERED"},
            )

        self.assertEqual(res.status_code, 200, res.text)
        self.assertEqual(res.json()["order_status"], "DELIVERED")
        mock_waha.assert_awaited_once()
        self.assertEqual(mock_waha.await_args.args[0], "order_status_updated")
        mock_div.assert_awaited_once()
        self.assertEqual(mock_div.await_args.args[0], "order_status_updated")
        self.assertEqual(mock_div.await_args.args[1]["order_id"], "HLU-20261213-SBY002")
        self.assertEqual(mock_div.await_args.args[1]["order_status"], "DELIVERED")

    def test_store_chat_threads_require_messages_and_support_product_attachments(self):
        now = datetime(2026, 12, 15, 11, 0, tzinfo=timezone.utc)

        def responder(sql: str, params):
            upper = sql.upper()
            if "FROM APP.SHOP_CHAT_THREADS" in upper:
                return _FakeExecuteResult(
                    rows=[
                        {
                            "id": "THR-JKT1",
                            "buyer_session_id": "sess-jkt",
                            "buyer_name": "Pelanggan Kopibara",
                            "buyer_phone": "",
                            "seller_id": "kopibara-jakarta",
                            "seller_name": "Kopibara Jakarta",
                            "kota": "Jakarta",
                            "product_id": None,
                            "product_name": None,
                            "last_message": "Halo",
                            "unread_for_seller": 1,
                            "unread_for_buyer": 0,
                            "updated_at": now,
                        }
                    ]
                )
            if "FROM APP.SHOP_PRODUCTS" in upper:
                return _FakeExecuteResult(
                    rows=[
                        {
                            "id": "JKT-RBT",
                            "seller_id": "kopibara-jakarta",
                            "seller_name": "Kopibara Jakarta",
                            "category": "Kopi & Teh",
                            "name": "Kopi Robusta 250g",
                            "price": 68000,
                            "stock": 48,
                            "image_url": "/kopibara/products/kopi-robusta.webp",
                        }
                    ]
                )
            if "INSERT INTO APP.SHOP_CHAT_MESSAGES" in upper:
                return _FakeExecuteResult(
                    rows=[
                        {
                            "id": params["id"],
                            "thread_id": params["thread_id"],
                            "sender_role": "seller",
                            "sender_name": params["sender_name"],
                            "text": params["text"],
                            "attachments": params["attachments"],
                            "created_at": now,
                        }
                    ]
                )
            return _FakeExecuteResult()

        db = _RecordingAsyncSession(responder)
        client = _client_with_session(db)
        exec_headers = _auth_headers({"X-User-Scope": "executive", "X-Branch-Id": "ALL"})

        res_threads = client.get("/api/v1/store/chat/threads", headers=exec_headers)
        self.assertEqual(res_threads.status_code, 200, res_threads.text)
        self.assertTrue(
            any("EXISTS (SELECT 1 FROM APP.SHOP_CHAT_MESSAGES" in sql.upper() for sql, _ in db.executed)
        )

        # Empty text without attachments must be rejected
        res_empty = client.post(
            "/api/v1/store/chat/threads/THR-JKT1/messages",
            headers=exec_headers,
            json={"sender_name": "Kopibara Jakarta", "text": "   ", "attachments": []},
        )
        self.assertEqual(res_empty.status_code, 422, res_empty.text)

        # Product attachment without text is valid and enriches from app.shop_products
        res_prod = client.post(
            "/api/v1/store/chat/threads/THR-JKT1/messages",
            headers=exec_headers,
            json={
                "sender_name": "Kopibara Jakarta",
                "text": "",
                "attachments": [{"type": "product", "product_id": "JKT-RBT"}],
            },
        )
        self.assertEqual(res_prod.status_code, 201, res_prod.text)
        body = res_prod.json()
        self.assertEqual(len(body["attachments"]), 1)
        self.assertEqual(body["attachments"][0]["name"], "Kopi Robusta 250g")
        self.assertEqual(body["attachments"][0]["price"], 68000)
        thread_update_params = [
            p for sql, p in db.executed if "UPDATE APP.SHOP_CHAT_THREADS" in sql.upper()
        ][-1]
        self.assertEqual(thread_update_params["last_message"], "[Produk] Kopi Robusta 250g")


if __name__ == "__main__":
    unittest.main()

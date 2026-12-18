from datetime import datetime, timezone
import json
from pathlib import Path
import re
import unittest
from unittest.mock import AsyncMock, patch

from fastapi.testclient import TestClient
import httpx

from app.core.config import settings
from app.core.database import get_db
from app.main import app
from app.services import shop_service, store_service


def _find_repo_root() -> Path | None:
    for parent in Path(__file__).resolve().parents:
        if (parent / "vm2-app-plane" / "postgres" / "init" / "03_initial_tables.sql").is_file():
            return parent
    return None


class _FakeMappingsResult:
    def __init__(self, rows: list[dict]):
        self._rows = rows

    def all(self) -> list[dict]:
        return list(self._rows)

    def first(self) -> dict | None:
        return self._rows[0] if self._rows else None


class _FakeExecuteResult:
    def __init__(self, rows: list[dict] | None = None):
        self._rows = rows or []
        self.rowcount = len(self._rows)

    def mappings(self) -> _FakeMappingsResult:
        return _FakeMappingsResult(self._rows)


class _RecordingAsyncSession:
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
    async def _override_get_db():
        yield session

    app.dependency_overrides[get_db] = _override_get_db
    return TestClient(app)


def _api_headers(extra: dict[str, str] | None = None) -> dict[str, str]:
    headers = dict(extra or {})
    if settings.API_KEY.strip():
        headers.setdefault("X-API-Key", settings.API_KEY.strip())
    return headers


class TestExternalLogisticsFlow(unittest.TestCase):
    def tearDown(self):
        app.dependency_overrides.clear()

    def test_logistics_webhook_requires_valid_secret_401_and_503(self):
        db = _RecordingAsyncSession()
        client = _client_with_session(db)
        payload = {
            "order_id": "KBR-20261214-001",
            "tracking_number": "JNE-JKT-20261214-AA11BB",
            "courier_code": "JNE",
            "courier_name": "JNE Regular",
            "status": "PICKUP",
            "location": "Gerai Kopibara Jakarta",
            "note": "Paket dijemput kurir",
        }

        with patch.object(settings, "N8N_WEBHOOK_SECRET", ""):
            res_503 = client.post("/api/v1/logistics/webhook", json=payload)
            self.assertEqual(res_503.status_code, 503)

        with patch.object(settings, "N8N_WEBHOOK_SECRET", "secret-3pl-valid"):
            res_missing = client.post("/api/v1/logistics/webhook", json=payload)
            self.assertEqual(res_missing.status_code, 401)

            res_wrong = client.post(
                "/api/v1/logistics/webhook",
                headers={"X-Webhook-Secret": "wrong-secret"},
                json=payload,
            )
            self.assertEqual(res_wrong.status_code, 401)

    def test_logistics_webhook_unknown_order_returns_404(self):
        db = _RecordingAsyncSession(lambda sql, params: _FakeExecuteResult(rows=[]))
        client = _client_with_session(db)

        with patch.object(settings, "N8N_WEBHOOK_SECRET", "secret-3pl-valid"):
            res = client.post(
                "/api/v1/logistics/webhook",
                headers={"X-Webhook-Secret": "secret-3pl-valid"},
                json={
                    "order_id": "KBR-NO-SUCH-ORDER",
                    "tracking_number": "JNE-JKT-20261214-NOPE",
                    "status": "PICKUP",
                },
            )
        self.assertEqual(res.status_code, 404)

    def test_logistics_webhook_lifecycle_pickup_transit_delivered_and_idempotency(self):
        now = datetime(2026, 12, 14, 15, 0, tzinfo=timezone.utc)
        orders_store = {
            "KBR-20261214-JKT01": {
                "id": "KBR-20261214-JKT01",
                "seller_id": "kopibara-jakarta",
                "kota": "Jakarta",
                "buyer_session_id": "buyer-1",
                "buyer_name": "Andi",
                "buyer_phone": "6281234567890",
                "buyer_city": "Bandung",
                "buyer_address": "Jl. Braga No. 12",
                "payment_method": "SALDO_KOPIBARA",
                "payment_status": "PAID",
                "order_status": "SHIPPED",
                "items": [{"product_id": "JKT-ARB", "name": "Kopi Arabika 250g", "qty": 2}],
                "total_amount": 170000,
                "waha_notified": True,
                "waha_detail": "ok",
                "dwh_synced": False,
                "created_at": now,
            }
        }
        shipments_store: dict[str, dict] = {}
        events_store: list[dict] = []
        event_seq = {"n": 0}

        def responder(sql: str, params):
            upper = sql.upper()
            if "FROM APP.SHOP_ORDERS" in upper and "WHERE ID = :ORDER_ID" in upper:
                row = orders_store.get(params["order_id"])
                return _FakeExecuteResult(rows=[dict(row)] if row else [])
            if "UPDATE APP.SHOP_ORDERS" in upper and "SET ORDER_STATUS = 'DELIVERED'" in upper:
                oid = params["order_id"]
                if oid in orders_store:
                    orders_store[oid]["order_status"] = "DELIVERED"
                return _FakeExecuteResult()
            if "FROM LOGISTICS.SHIPMENTS" in upper:
                order_ids = params.get("order_ids") or []
                rows = [
                    dict(s) for s in shipments_store.values() if s["order_id"] in order_ids
                ]
                return _FakeExecuteResult(rows=rows)
            if "FROM LOGISTICS.SHIPMENT_EVENTS" in upper:
                sids = params.get("shipment_ids") or []
                rows = [dict(ev) for ev in events_store if ev["shipment_id"] in sids]
                return _FakeExecuteResult(rows=rows)
            if "INSERT INTO LOGISTICS.SHIPMENTS" in upper:
                oid = params["order_id"]
                existing = next((s for s in shipments_store.values() if s["order_id"] == oid), None)
                if existing:
                    existing["current_status"] = params["current_status"]
                    if params["delivered_at"] is not None:
                        existing["delivered_at"] = existing["delivered_at"] or params["delivered_at"]
                    existing["updated_at"] = params["occurred_at"]
                    row = existing
                else:
                    row = {
                        "id": params["id"],
                        "order_id": oid,
                        "tracking_number": params["tracking_number"],
                        "courier_code": params["courier_code"],
                        "courier_name": params["courier_name"],
                        "origin_city": params["origin_city"],
                        "destination_city": params["destination_city"],
                        "destination_address": params["destination_address"],
                        "current_status": params["current_status"],
                        "dispatched_at": params["occurred_at"],
                        "delivered_at": params["delivered_at"],
                        "updated_at": params["occurred_at"],
                    }
                    shipments_store[row["id"]] = row
                return _FakeExecuteResult(
                    rows=[
                        {
                            "id": row["id"],
                            "tracking_number": row["tracking_number"],
                            "courier_name": row["courier_name"],
                        }
                    ]
                )
            if "INSERT INTO LOGISTICS.SHIPMENT_EVENTS" in upper:
                sid = params["shipment_id"]
                st = params["status"]
                if any(ev["shipment_id"] == sid and ev["status"] == st for ev in events_store):
                    return _FakeExecuteResult(rows=[])
                event_seq["n"] += 1
                ev_id = event_seq["n"]
                events_store.append(
                    {
                        "id": ev_id,
                        "shipment_id": sid,
                        "status": st,
                        "location": params["location"],
                        "note": params["note"],
                        "occurred_at": params["occurred_at"],
                    }
                )
                return _FakeExecuteResult(rows=[{"id": ev_id}])
            return _FakeExecuteResult()

        db = _RecordingAsyncSession(responder)
        client = _client_with_session(db)
        headers = {"X-Webhook-Secret": "secret-3pl-valid"}

        with (
            patch.object(settings, "N8N_WEBHOOK_SECRET", "secret-3pl-valid"),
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
            # 1. PICKUP
            r_pickup = client.post(
                "/api/v1/logistics/webhook",
                headers=headers,
                json={
                    "order_id": "KBR-20261214-JKT01",
                    "tracking_number": "JNE-JKT-20261214-AB12CD",
                    "courier_code": "JNE",
                    "courier_name": "JNE Regular",
                    "status": "PICKUP",
                    "location": "Gerai Kopibara Jakarta (Jakarta)",
                    "note": "Paket dijemput kurir JNE Regular",
                },
            )
            self.assertEqual(r_pickup.status_code, 200, r_pickup.text)
            self.assertEqual(r_pickup.json()["order_status"], "SHIPPED")
            self.assertEqual(r_pickup.json()["shipment"]["current_status"], "PICKUP")
            self.assertEqual(mock_waha.await_count, 1)

            # 2. Duplicate PICKUP -> idempotent, zero duplicate WAHA
            r_dup = client.post(
                "/api/v1/logistics/webhook",
                headers=headers,
                json={
                    "order_id": "KBR-20261214-JKT01",
                    "tracking_number": "JNE-JKT-20261214-AB12CD",
                    "courier_code": "JNE",
                    "courier_name": "JNE Regular",
                    "status": "PICKUP",
                    "location": "Gerai Kopibara Jakarta (Jakarta)",
                    "note": "Paket dijemput kurir JNE Regular",
                },
            )
            self.assertEqual(r_dup.status_code, 200)
            self.assertTrue(r_dup.json()["idempotent"])
            self.assertEqual(mock_waha.await_count, 1)

            # 3. IN_TRANSIT
            r_transit = client.post(
                "/api/v1/logistics/webhook",
                headers=headers,
                json={
                    "order_id": "KBR-20261214-JKT01",
                    "tracking_number": "JNE-JKT-20261214-AB12CD",
                    "courier_code": "JNE",
                    "courier_name": "JNE Regular",
                    "status": "IN_TRANSIT",
                    "location": "Hub Sortir JNE (Jakarta -> Bandung)",
                    "note": "Dalam perjalanan ke Bandung",
                },
            )
            self.assertEqual(r_transit.status_code, 200)
            self.assertEqual(r_transit.json()["shipment"]["current_status"], "IN_TRANSIT")
            self.assertEqual(mock_waha.await_count, 2)

            # 4. DELIVERED -> also promotes app.shop_orders to DELIVERED & notifies divisions
            r_deliv = client.post(
                "/api/v1/logistics/webhook",
                headers=headers,
                json={
                    "order_id": "KBR-20261214-JKT01",
                    "tracking_number": "JNE-JKT-20261214-AB12CD",
                    "courier_code": "JNE",
                    "courier_name": "JNE Regular",
                    "status": "DELIVERED",
                    "location": "Bandung",
                    "note": "Diterima oleh Andi",
                },
            )
            self.assertEqual(r_deliv.status_code, 200)
            self.assertEqual(r_deliv.json()["order_status"], "DELIVERED")
            self.assertEqual(orders_store["KBR-20261214-JKT01"]["order_status"], "DELIVERED")
            self.assertEqual(len(r_deliv.json()["shipment"]["events"]), 3)
            self.assertEqual(mock_waha.await_count, 3)
            self.assertEqual(mock_div.await_count, 1)

            # 5. Late stale IN_TRANSIT after DELIVERED -> ignored, no downgrade
            r_stale = client.post(
                "/api/v1/logistics/webhook",
                headers=headers,
                json={
                    "order_id": "KBR-20261214-JKT01",
                    "tracking_number": "JNE-JKT-20261214-AB12CD",
                    "courier_code": "JNE",
                    "courier_name": "JNE Regular",
                    "status": "IN_TRANSIT",
                    "location": "Hub Sortir",
                    "note": "Callback telat",
                },
            )
            self.assertEqual(r_stale.status_code, 200)
            self.assertTrue(r_stale.json()["ignored"])
            self.assertEqual(orders_store["KBR-20261214-JKT01"]["order_status"], "DELIVERED")
            self.assertEqual(mock_waha.await_count, 3)

    def test_shipped_dispatches_to_mock_logistic_and_falls_back_when_unreachable(self):
        now = datetime(2026, 12, 14, 15, 0, tzinfo=timezone.utc)

        def make_session():
            shipments_store: dict[str, dict] = {}
            events_store: list[dict] = []

            def responder(sql: str, params):
                upper = sql.upper()
                if "FROM APP.SHOP_ORDERS" in upper:
                    return _FakeExecuteResult(
                        rows=[
                            {
                                "id": "KBR-20261214-SBY09",
                                "seller_id": "kopibara-surabaya",
                                "kota": "Surabaya",
                                "buyer_session_id": "buyer-sby",
                                "buyer_name": "Sinta",
                                "buyer_phone": "628111222333",
                                "buyer_city": "Surabaya",
                                "buyer_address": "Jl. Tunjungan No. 5",
                                "payment_method": "QRIS_KOPIBARA",
                                "payment_status": "PAID",
                                "order_status": "PACKED",
                                "items": [{"product_id": "SBY-ARB", "name": "Kopi Arabika 250g", "qty": 1}],
                                "total_amount": 85000,
                                "waha_notified": True,
                                "waha_detail": "ok",
                                "dwh_synced": False,
                                "created_at": now,
                            }
                        ]
                    )
                if "UPDATE APP.SHOP_ORDERS" in upper:
                    return _FakeExecuteResult(
                        rows=[
                            {
                                "id": "KBR-20261214-SBY09",
                                "seller_id": "kopibara-surabaya",
                                "kota": "Surabaya",
                                "buyer_session_id": "buyer-sby",
                                "buyer_name": "Sinta",
                                "buyer_phone": "628111222333",
                                "buyer_city": "Surabaya",
                                "buyer_address": "Jl. Tunjungan No. 5",
                                "payment_method": "QRIS_KOPIBARA",
                                "payment_status": "PAID",
                                "order_status": "SHIPPED",
                                "items": [{"product_id": "SBY-ARB", "name": "Kopi Arabika 250g", "qty": 1}],
                                "total_amount": 85000,
                                "waha_notified": True,
                                "waha_detail": "ok",
                                "dwh_synced": False,
                                "created_at": now,
                            }
                        ]
                    )
                if "FROM LOGISTICS.SHIPMENTS" in upper:
                    return _FakeExecuteResult(rows=list(shipments_store.values()))
                if "FROM LOGISTICS.SHIPMENT_EVENTS" in upper:
                    return _FakeExecuteResult(rows=list(events_store))
                if "INSERT INTO LOGISTICS.SHIPMENTS" in upper:
                    row = {
                        "id": params["id"],
                        "order_id": params["order_id"],
                        "tracking_number": params["tracking_number"],
                        "courier_code": params["courier_code"],
                        "courier_name": params["courier_name"],
                        "origin_city": params["origin_city"],
                        "destination_city": params["destination_city"],
                        "destination_address": params["destination_address"],
                        "current_status": "PICKUP",
                        "dispatched_at": params["now"],
                        "delivered_at": None,
                        "updated_at": params["now"],
                    }
                    shipments_store[row["id"]] = row
                    return _FakeExecuteResult(rows=[{"id": row["id"]}])
                if "INSERT INTO LOGISTICS.SHIPMENT_EVENTS" in upper:
                    events_store.append(
                        {
                            "id": 1,
                            "shipment_id": params["shipment_id"],
                            "status": "PICKUP",
                            "location": params["location"],
                            "note": params["note"],
                            "occurred_at": params["occurred_at"],
                        }
                    )
                    return _FakeExecuteResult(rows=[{"id": 1}])
                return _FakeExecuteResult()

            return _RecordingAsyncSession(responder)

        sby_headers = _api_headers({"X-User-Scope": "supervisor", "X-Branch-Id": "Surabaya"})

        # Case A: n8n returns 202 with generated 3PL waybill
        captured: dict = {}

        async def fake_post(self, url, *, headers=None, json=None, **kwargs):
            captured["url"] = url
            captured["headers"] = dict(headers or {})
            captured["json"] = dict(json or {})
            return httpx.Response(
                202,
                json={
                    "accepted": True,
                    "order_id": json["order_id"],
                    "tracking_number": "SCP-SBY-20261214-XYZ123",
                    "courier_code": "SICEPAT",
                    "courier_name": "SiCepat REG",
                    "status": "PICKUP",
                },
                request=httpx.Request("POST", url),
            )

        client_a = _client_with_session(make_session())
        with (
            patch.object(settings, "N8N_MOCK_LOGISTIC_WEBHOOK_URL", "http://n8n:5678/webhook/mock-logistic"),
            patch.object(settings, "N8N_WEBHOOK_SECRET", "dispatch-secret"),
            patch.object(httpx.AsyncClient, "post", new=fake_post),
            patch.object(store_service, "send_waha_notification", new=AsyncMock(return_value=(True, "n8n:200"))) as mock_waha,
            patch.object(store_service, "send_division_notification", new=AsyncMock(return_value=(True, "n8n:200"))),
        ):
            res_ok = client_a.patch(
                "/api/v1/store/orders/KBR-20261214-SBY09/status",
                headers=sby_headers,
                json={
                    "seller_id": "kopibara-surabaya",
                    "order_status": "SHIPPED",
                    "courier_code": "SICEPAT",
                },
            )
        self.assertEqual(res_ok.status_code, 200, res_ok.text)
        body_ok = res_ok.json()
        self.assertTrue(body_ok["logistics_dispatched"])
        self.assertEqual(body_ok["shipment"]["tracking_number"], "SCP-SBY-20261214-XYZ123")
        self.assertEqual(body_ok["shipment"]["courier_name"], "SiCepat REG")
        self.assertEqual(captured["headers"].get("X-Webhook-Secret"), "dispatch-secret")
        self.assertEqual(mock_waha.await_args.args[2]["tracking_number"], "SCP-SBY-20261214-XYZ123")

        # Case B: n8n unreachable -> order still marked SHIPPED cleanly
        client_b = _client_with_session(make_session())
        with (
            patch.object(settings, "N8N_MOCK_LOGISTIC_WEBHOOK_URL", "http://n8n:5678/webhook/mock-logistic"),
            patch.object(httpx.AsyncClient, "post", new=AsyncMock(side_effect=httpx.ConnectError("n8n down"))),
            patch.object(store_service, "send_waha_notification", new=AsyncMock(return_value=(True, "n8n:200"))),
            patch.object(store_service, "send_division_notification", new=AsyncMock(return_value=(True, "n8n:200"))),
        ):
            res_down = client_b.patch(
                "/api/v1/store/orders/KBR-20261214-SBY09/status",
                headers=sby_headers,
                json={"seller_id": "kopibara-surabaya", "order_status": "SHIPPED"},
            )
        self.assertEqual(res_down.status_code, 200, res_down.text)
        self.assertEqual(res_down.json()["order_status"], "SHIPPED")
        self.assertFalse(res_down.json()["logistics_dispatched"])
        self.assertIsNone(res_down.json()["shipment"])

    def test_logistics_migration_init_and_n8n_workflow_json(self):
        repo_root = _find_repo_root()
        if repo_root is None:
            self.skipTest("Repo root artifacts not present in container")

        mig = (
            repo_root / "vm2-app-plane/postgres/migrations/2026-12-14_add_logistics_schema.sql"
        ).read_text(encoding="utf-8")
        init_roles = (
            repo_root / "vm2-app-plane/postgres/init/02_create_schemas_and_roles.sh"
        ).read_text(encoding="utf-8")
        init_tables = (
            repo_root / "vm2-app-plane/postgres/init/03_initial_tables.sql"
        ).read_text(encoding="utf-8")

        self.assertIn("GRANT USAGE ON SCHEMA logistics TO role_fastapi", mig)
        self.assertIn("logistics", init_roles)
        for sql_text in (mig, init_tables):
            self.assertIn("CREATE TABLE IF NOT EXISTS logistics.shipments", sql_text)
            self.assertIn("CREATE TABLE IF NOT EXISTS logistics.shipment_events", sql_text)
            self.assertIn("UNIQUE (shipment_id, status)", sql_text)
            self.assertIn("role_airflow, role_readonly_mart", sql_text)

        # Ensure app.shop_orders DDL was not altered with tracking columns
        shop_orders_ddl = init_tables.split("CREATE TABLE IF NOT EXISTS app.shop_orders")[1].split(");")[0]
        self.assertNotIn("tracking_number", shop_orders_ddl)

        wf_text = (repo_root / "vm2-app-plane/n8n/workflows/wf_mock_logistic.json").read_text(
            encoding="utf-8"
        )
        self.assertNotIn("Kopibara Express", wf_text)
        self.assertNotIn("$env.", wf_text)
        self.assertNotIn("sk-", wf_text)

        wf = json.loads(wf_text)
        nodes = {n["name"]: n for n in wf["nodes"]}

        trigger = nodes["Terima Permintaan Kirim"]
        self.assertEqual(trigger["parameters"]["path"], "mock-logistic")
        self.assertEqual(trigger["parameters"]["authentication"], "headerAuth")
        self.assertEqual(trigger["credentials"]["httpHeaderAuth"]["id"], "GANTI-ID-WEBHOOK-SECRET")

        resp202 = nodes["Balas 202 Diterima"]
        self.assertEqual(resp202["parameters"]["options"]["responseCode"], 202)
        self.assertEqual(
            wf["connections"]["Balas 202 Diterima"]["main"][0][0]["node"],
            "Kirim Status PICKUP",
        )

        for http_name in (
            "Kirim Status PICKUP",
            "Kirim Status IN_TRANSIT",
            "Kirim Status DELIVERED",
        ):
            http_node = nodes[http_name]
            self.assertEqual(http_node["type"], "n8n-nodes-base.httpRequest")
            self.assertEqual(http_node["typeVersion"], 4.5)
            self.assertTrue(http_node["retryOnFail"])
            self.assertEqual(http_node["onError"], "continueErrorOutput")
            self.assertEqual(http_node["credentials"]["httpHeaderAuth"]["id"], "GANTI-ID-WEBHOOK-SECRET")
            self.assertEqual(
                wf["connections"][http_name]["main"][1][0]["node"],
                "Catat Error Callback",
            )

        for wait_name in ("Tunggu Transit", "Tunggu Diterima"):
            wait_node = nodes[wait_name]
            self.assertEqual(wait_node["type"], "n8n-nodes-base.wait")
            self.assertEqual(wait_node["typeVersion"], 1.2)
            self.assertEqual(wait_node["parameters"]["resume"], "timeInterval")
            self.assertEqual(wait_node["parameters"]["unit"], "seconds")

        # Confirm zero raw./stg. pattern matches across logistics files
        for rel in (
            "vm2-app-plane/backend-fastapi/app/services/logistics_service.py",
            "vm2-app-plane/backend-fastapi/app/routers/logistics.py",
            "vm2-app-plane/backend-fastapi/app/services/store_service.py",
        ):
            txt = (repo_root / rel).read_text(encoding="utf-8")
            self.assertIsNone(re.search(r"\b(?:raw|stg)\.", txt), rel)

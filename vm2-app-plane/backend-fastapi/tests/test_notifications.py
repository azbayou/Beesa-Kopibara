from datetime import datetime, timezone
import json
from pathlib import Path
import unittest
from unittest.mock import AsyncMock, patch

from fastapi.testclient import TestClient

from app.core.config import settings
from app.core.database import get_db
from app.main import app
from app.services import auth_service, notifications_service, shop_service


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

    def one(self) -> dict:
        if not self._rows:
            raise AssertionError("Expected one row, got zero")
        return self._rows[0]


class _FakeExecuteResult:
    def __init__(self, rows: list[dict] | None = None):
        self._rows = rows or []

    def mappings(self) -> _FakeMappingsResult:
        return _FakeMappingsResult(self._rows)


class _InMemoryNotificationsSession:
    def __init__(self, users_by_id: dict[int, dict]):
        self.users_by_id = users_by_id
        self.notifications: list[dict] = []
        self.reads: set[tuple[int, str]] = set()
        self._seq = 0
        self.committed = 0

    def _filter_visible(self, params: dict) -> list[dict]:
        cats = set(params.get("categories") or [])
        branch_filter = params.get("branch_id")
        rows = []
        for n in self.notifications:
            if n["category"] not in cats:
                continue
            if branch_filter is not None:
                same_branch = n["branch_id"].lower() == str(branch_filter).lower()
                all_err = n["branch_id"] == "ALL" and n["category"] == "error"
                if not (same_branch or all_err):
                    continue
            rows.append(n)
        rows.sort(key=lambda r: (r["created_at"], r["id"]), reverse=True)
        return rows

    async def execute(self, statement, params=None):
        sql = str(statement)
        upper = sql.upper()
        p = params or {}

        if "FROM APP.USERS WHERE ID" in upper:
            u = self.users_by_id.get(int(p["id"]))
            return _FakeExecuteResult(rows=[u] if u else [])

        if "INSERT INTO APP.NOTIFICATIONS" in upper:
            self._seq += 1
            row = {
                "id": self._seq,
                "event_type": p["event_type"],
                "category": p["category"],
                "severity": p["severity"],
                "title": p["title"],
                "message": p["message"],
                "branch_id": p["branch_id"],
                "target_page": p["target_page"],
                "metadata": json.loads(p["metadata"]),
                "created_at": datetime(2026, 12, 15, 10, self._seq, tzinfo=timezone.utc),
            }
            self.notifications.append(row)
            return _FakeExecuteResult(rows=[dict(row)])

        if "SELECT COUNT(*) AS UNREAD_COUNT" in upper:
            user_key = str(p["user_key"])
            visible = self._filter_visible(p)
            unread = sum(1 for n in visible if (n["id"], user_key) not in self.reads)
            return _FakeExecuteResult(rows=[{"unread_count": unread}])

        if "FROM APP.NOTIFICATIONS N" in upper and "ORDER BY N.CREATED_AT DESC" in upper:
            user_key = str(p["user_key"])
            limit = int(p.get("limit") or 30)
            visible = self._filter_visible(p)[:limit]
            out = []
            for n in visible:
                copy_row = dict(n)
                copy_row["is_read"] = (n["id"], user_key) in self.reads
                out.append(copy_row)
            return _FakeExecuteResult(rows=out)

        if "INSERT INTO APP.NOTIFICATION_READS" in upper and "SELECT N.ID" in upper:
            user_key = str(p["user_key"])
            marked = []
            for n in self._filter_visible(p):
                key = (n["id"], user_key)
                if key not in self.reads:
                    self.reads.add(key)
                    marked.append({"notification_id": n["id"]})
            return _FakeExecuteResult(rows=marked)

        if "INSERT INTO APP.NOTIFICATION_READS" in upper:
            self.reads.add((int(p["notification_id"]), str(p["user_key"])))
            return _FakeExecuteResult()

        if "SELECT N.ID" in upper and "FROM APP.NOTIFICATIONS N" in upper:
            nid = int(p["notification_id"])
            visible_ids = {n["id"] for n in self._filter_visible(p)}
            return _FakeExecuteResult(rows=[{"id": nid}] if nid in visible_ids else [])

        return _FakeExecuteResult()

    async def commit(self):
        self.committed += 1


def _client_with_session(session: _InMemoryNotificationsSession) -> TestClient:
    async def _override_get_db():
        yield session

    app.dependency_overrides[get_db] = _override_get_db
    return TestClient(app)


_TEST_SETTINGS = {
    "GOOGLE_AUTH_ENABLED": True,
    "GOOGLE_CLIENT_ID": "test-google-client-id",
    "GOOGLE_CLIENT_SECRET": "test-google-client-secret",
    "AUTH_SESSION_SECRET": "test-session-secret-notif-0123456789",
    "AUTH_SESSION_TTL_HOURS": 24,
    "API_KEY": "server-api-key-test",
    "N8N_BASE_URL": "http://n8n-internal:5678",
    "N8N_WEBHOOK_SECRET": "n8n-secret-notif",
}


class TestNotificationsCenter(unittest.IsolatedAsyncioTestCase):
    def tearDown(self):
        app.dependency_overrides.clear()

    async def test_webhook_auth_rbac_branch_isolation_and_per_user_reads(self):
        users = {
            1: {
                "id": 1,
                "email": "exec@kopibara.id",
                "name": "Executive",
                "avatar_url": "",
                "role": "executive",
                "branch_id": "ALL",
                "is_active": True,
            },
            2: {
                "id": 2,
                "email": "sup.jkt@kopibara.id",
                "name": "Sup Jakarta",
                "avatar_url": "",
                "role": "supervisor",
                "branch_id": "Jakarta",
                "is_active": True,
            },
            3: {
                "id": 3,
                "email": "reg.jkt@kopibara.id",
                "name": "Regional Jakarta",
                "avatar_url": "",
                "role": "regional",
                "branch_id": "Jakarta",
                "is_active": True,
            },
        }
        db = _InMemoryNotificationsSession(users)
        client = _client_with_session(db)

        with patch.multiple(settings, **_TEST_SETTINGS):
            cookie_exec = auth_service.build_session_token(
                1, "exec@kopibara.id", settings.AUTH_SESSION_SECRET, 24
            )
            cookie_sup_jkt = auth_service.build_session_token(
                2, "sup.jkt@kopibara.id", settings.AUTH_SESSION_SECRET, 24
            )
            cookie_reg_jkt = auth_service.build_session_token(
                3, "reg.jkt@kopibara.id", settings.AUTH_SESSION_SECRET, 24
            )

            # 1. Fail-closed webhook authentication
            unauth = client.post(
                "/api/v1/notifications/webhook",
                json={"event": "pipeline_alert", "dag_id": "dag_elt", "failed_count": 2},
            )
            self.assertEqual(unauth.status_code, 401)

            wrong_secret = client.post(
                "/api/v1/notifications/webhook",
                headers={"X-Webhook-Secret": "wrong"},
                json={"event": "pipeline_alert", "dag_id": "dag_elt", "failed_count": 2},
            )
            self.assertEqual(wrong_secret.status_code, 401)

            # 2. Valid webhook ingests pipeline_alert -> category='error'
            ok_alert = client.post(
                "/api/v1/notifications/webhook",
                headers={"X-Webhook-Secret": "n8n-secret-notif"},
                json={"event": "pipeline_alert", "dag_id": "dag_elt_sales_pipeline", "run_id": "r1", "failed_count": 3},
            )
            self.assertEqual(ok_alert.status_code, 201, ok_alert.text)
            self.assertTrue(ok_alert.json()["recorded"])
            self.assertEqual(ok_alert.json()["item"]["category"], "error")

            # Routine healthy elt_synced is ignored (not noise)
            healthy_elt = client.post(
                "/api/v1/notifications/webhook",
                headers={"X-Webhook-Secret": "n8n-secret-notif"},
                json={"event": "elt_synced", "dq_status": "lolos", "run_id": "r2"},
            )
            self.assertEqual(healthy_elt.status_code, 201)
            self.assertFalse(healthy_elt.json()["recorded"])

            # 3. Record branch operational events directly via service
            await notifications_service.record_notification_from_event(
                "stock_low",
                {"kota": "Jakarta", "seller_name": "Kopibara Jakarta", "product_name": "Kopi Arabika", "stock": 3},
                db=db,
            )
            await notifications_service.record_notification_from_event(
                "pending_submission",
                {"kota": "Bandung", "mode": "csv", "count": 5, "produk": "Espresso Blend"},
                db=db,
            )
            await notifications_service.record_notification_from_event(
                "buyer_chat_message",
                {"kota": "Jakarta", "buyer_name": "Rina", "text": "Ready kak?"},
                db=db,
            )

            # Executive sees all 4 notifications
            res_exec = client.get(
                "/api/v1/notifications",
                cookies={settings.AUTH_COOKIE_NAME: cookie_exec},
            )
            self.assertEqual(res_exec.status_code, 200)
            self.assertEqual(res_exec.json()["total"], 4)
            self.assertEqual(res_exec.json()["unread_count"], 4)

            # Supervisor Jakarta sees ALL error + Jakarta stock + Jakarta chat (NOT Bandung approval)
            res_sup = client.get(
                "/api/v1/notifications",
                cookies={settings.AUTH_COOKIE_NAME: cookie_sup_jkt},
            )
            self.assertEqual(res_sup.status_code, 200)
            sup_titles = [item["title"] for item in res_sup.json()["items"]]
            self.assertEqual(len(sup_titles), 3)
            self.assertFalse(any("CSV" in t for t in sup_titles))

            # Regional Jakarta sees ONLY error notifications
            res_reg = client.get(
                "/api/v1/notifications",
                cookies={settings.AUTH_COOKIE_NAME: cookie_reg_jkt},
            )
            self.assertEqual(res_reg.status_code, 200)
            self.assertEqual(res_reg.json()["total"], 1)
            self.assertEqual(res_reg.json()["items"][0]["category"], "error")

            # Supervisor Jakarta cannot mark Bandung's notification as read
            bandung_id = next(n["id"] for n in db.notifications if n["branch_id"] == "Bandung")
            self.assertEqual(
                client.post(
                    f"/api/v1/notifications/{bandung_id}/read",
                    cookies={settings.AUTH_COOKIE_NAME: cookie_sup_jkt},
                ).status_code,
                404,
            )

            # Executive marks one read -> unread_count drops for exec, stays intact for sup_jkt
            err_id = db.notifications[0]["id"]
            self.assertEqual(
                client.post(
                    f"/api/v1/notifications/{err_id}/read",
                    cookies={settings.AUTH_COOKIE_NAME: cookie_exec},
                ).status_code,
                200,
            )
            self.assertEqual(
                client.get("/api/v1/notifications", cookies={settings.AUTH_COOKIE_NAME: cookie_exec}).json()["unread_count"],
                3,
            )
            self.assertEqual(
                client.get("/api/v1/notifications", cookies={settings.AUTH_COOKIE_NAME: cookie_sup_jkt}).json()["unread_count"],
                3,
            )

            # Supervisor marks all visible read -> 0 unread for sup_jkt, still 3 unread for exec
            read_all_sup = client.post(
                "/api/v1/notifications/read-all",
                cookies={settings.AUTH_COOKIE_NAME: cookie_sup_jkt},
            )
            self.assertEqual(read_all_sup.status_code, 200)
            self.assertEqual(read_all_sup.json()["marked_count"], 3)
            self.assertEqual(
                client.get("/api/v1/notifications", cookies={settings.AUTH_COOKIE_NAME: cookie_sup_jkt}).json()["unread_count"],
                0,
            )
            self.assertEqual(
                client.get("/api/v1/notifications", cookies={settings.AUTH_COOKIE_NAME: cookie_exec}).json()["unread_count"],
                3,
            )

    async def test_send_division_notification_records_notification_best_effort(self):
        with (
            patch.object(shop_service.settings, "N8N_DIVISION_NOTIFY_WEBHOOK_URL", ""),
            patch(
                "app.services.notifications_service.record_notification_from_event",
                new=AsyncMock(return_value={"id": 1}),
            ) as mock_record,
        ):
            ok, _detail = await shop_service.send_division_notification(
                "stock_low",
                {"kota": "Bandung", "product_name": "Kopi Arabika", "stock": 2},
            )
            self.assertFalse(ok)
            mock_record.assert_awaited_once()

    def test_migration_init_and_n8n_workflows_wire_dashboard_notifications(self):
        repo_root = _find_repo_root()
        if repo_root is None:
            self.skipTest("Repo root artifacts not present in container")

        mig = (
            repo_root / "vm2-app-plane/postgres/migrations/2026-12-15_add_app_notifications.sql"
        ).read_text(encoding="utf-8")
        init_tables = (
            repo_root / "vm2-app-plane/postgres/init/03_initial_tables.sql"
        ).read_text(encoding="utf-8")

        for sql in (mig, init_tables):
            self.assertIn("CREATE TABLE IF NOT EXISTS app.notifications", sql)
            self.assertIn("CREATE TABLE IF NOT EXISTS app.notification_reads", sql)
            self.assertIn("GRANT SELECT, INSERT, UPDATE, DELETE ON TABLE app.notifications, app.notification_reads TO role_fastapi", sql)

        wf_alert = json.loads(
            (repo_root / "vm2-app-plane/n8n/workflows/wf_pipeline_alert.json").read_text(encoding="utf-8")
        )
        alert_http = next(n for n in wf_alert["nodes"] if n["name"] == "Catat Alert ke Beesa Dashboard")
        self.assertEqual(alert_http["parameters"]["url"], "http://fastapi:8000/api/v1/notifications/webhook")
        self.assertEqual(alert_http["onError"], "continueErrorOutput")

        wf_div = json.loads(
            (repo_root / "vm2-app-plane/n8n/workflows/wf_telegram_division_notify.json").read_text(encoding="utf-8")
        )
        elt_http = next(n for n in wf_div["nodes"] if n["name"] == "Catat ELT ke Beesa Dashboard")
        self.assertEqual(elt_http["parameters"]["url"], "http://fastapi:8000/api/v1/notifications/webhook")
        self.assertEqual(elt_http["onError"], "continueErrorOutput")

    def test_wf_n8n_error_handler_and_tanya_data_autofix_contract(self):
        repo_root = _find_repo_root()
        if repo_root is None:
            self.skipTest("Repo root artifacts not present in container")

        wf_dir = repo_root / "vm2-app-plane/n8n/workflows"
        wf_err_path = wf_dir / "wf_n8n_error_handler.json"
        self.assertTrue(wf_err_path.is_file(), "Missing wf_n8n_error_handler.json")
        wf_err = json.loads(wf_err_path.read_text(encoding="utf-8"))
        self.assertEqual(wf_err["name"], "Beesa · Global n8n Error Handler (Telegram Ops + Dashboard)")
        self.assertNotIn("errorWorkflow", wf_err.get("settings") or {})

        by_name = {n["name"]: n for n in wf_err["nodes"]}
        self.assertEqual(by_name["Error Trigger"]["type"], "n8n-nodes-base.errorTrigger")

        dash_http = by_name["Catat Error ke Beesa Dashboard"]
        self.assertEqual(dash_http["parameters"]["url"], "http://fastapi:8000/api/v1/notifications/webhook")
        self.assertIn("workflow_error", dash_http["parameters"]["jsonBody"])
        self.assertEqual(dash_http["onError"], "continueErrorOutput")
        self.assertEqual(dash_http["credentials"]["httpHeaderAuth"]["id"], "GANTI-ID-WEBHOOK-SECRET")

        tg_node = by_name["Kirim Alert Telegram Ops"]
        self.assertEqual(tg_node["type"], "n8n-nodes-base.telegram")
        self.assertEqual(tg_node["credentials"]["telegramApi"]["id"], "GANTI-ID-TELEGRAM")

        err_conns = wf_err["connections"]
        self.assertEqual(err_conns["Error Trigger"]["main"][0][0]["node"], "Format Error Alert")
        self.assertEqual(err_conns["Format Error Alert"]["main"][0][0]["node"], "Catat Error ke Beesa Dashboard")
        self.assertEqual(err_conns["Catat Error ke Beesa Dashboard"]["main"][0][0]["node"], "Chat ID Tersedia?")
        self.assertEqual(err_conns["Catat Error ke Beesa Dashboard"]["main"][1][0]["node"], "Chat ID Tersedia?")
        self.assertEqual(err_conns["Chat ID Tersedia?"]["main"][0][0]["node"], "Kirim Alert Telegram Ops")

        wf_data = json.loads((wf_dir / "wf_tanya_data.json").read_text(encoding="utf-8"))
        data_by_name = {n["name"]: n for n in wf_data["nodes"]}
        main_parser = data_by_name["Structured Output Parser"]
        self.assertTrue(main_parser["parameters"].get("autoFix"))
        llm_targets = {e["node"] for e in wf_data["connections"]["OpenAI Chat Model"]["ai_languageModel"][0]}
        self.assertIn("Structured Output Parser", llm_targets)

        operational = sorted(p for p in wf_dir.glob("wf_*.json") if p.name != "wf_n8n_error_handler.json")
        self.assertEqual(len(operational), 12)
        for wf_path in operational:
            raw = wf_path.read_text(encoding="utf-8")
            self.assertNotRegex(raw, r"\}\s*catch\s*\{", f"Bare catch found in {wf_path.name}")
            wf_obj = json.loads(raw)
            self.assertEqual(
                (wf_obj.get("settings") or {}).get("errorWorkflow"),
                "GANTI-ID-WF-ERROR-HANDLER",
                f"{wf_path.name} missing settings.errorWorkflow",
            )

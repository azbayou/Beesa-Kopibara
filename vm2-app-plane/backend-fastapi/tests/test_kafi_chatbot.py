from datetime import datetime, timezone
import json
from pathlib import Path
import re
import unittest
from unittest.mock import AsyncMock, patch

import httpx

from app.core.config import settings
from app.models.shop_schemas import AiAssistantRequest
from app.services import shop_service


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


def _sample_product(product_id: str, name: str, kota: str = "Surabaya", price: int = 85000) -> dict:
    return {
        "id": product_id,
        "seller_id": f"kopibara-{kota.lower()}",
        "seller_name": f"Kopibara {kota}",
        "kota": kota,
        "category": "Alat Seduh" if "V60" in product_id else "Kopi & Teh",
        "is_core": "V60" not in product_id,
        "name": name,
        "description": "Koleksi seduh pilihan Kopibara",
        "price": price,
        "original_price": None,
        "stock": 18,
        "image_url": "data:image/svg+xml;charset=utf-8,kopi",
        "tags": ["kopi", "kopibara"],
        "specs": {"catatan": "karamel bersih"},
        "sold_count": 32,
        "rating": 4.9,
        "is_active": True,
        "updated_at": datetime(2026, 12, 14, 12, 0, tzinfo=timezone.utc),
    }


class TestKafiChatbotIntegration(unittest.IsolatedAsyncioTestCase):
    async def test_kafi_n8n_catalog_hydrates_only_valid_ids_and_preserves_order(self):
        captured: dict = {}

        async def fake_post(self, url, *, headers=None, json=None, **kwargs):
            captured["url"] = url
            captured["headers"] = dict(headers or {})
            captured["json"] = dict(json or {})
            return httpx.Response(
                200,
                json={
                    "status": "ok",
                    "session_id": json["session_id"],
                    "answer": "Senja memang paling pas ditemani seduhan V60 yang manis dan bersih.",
                    "intent": "recipe",
                    "show_products": True,
                    "recommended_product_ids": ["SBY-V60", "PALSU-999", "SBY-ARB", "SBY-V60"],
                },
                request=httpx.Request("POST", url),
            )

        def responder(sql: str, params):
            upper = sql.upper()
            if "FROM APP.SHOP_PRODUCTS" in upper:
                self.assertEqual(params["product_ids"], ["SBY-V60", "PALSU-999", "SBY-ARB"])
                return _FakeExecuteResult(
                    rows=[
                        _sample_product("SBY-ARB", "Kopi Arabika 250g", "Surabaya", 85000),
                        _sample_product("SBY-V60", "V60 Glass Dripper 02", "Surabaya", 115000),
                    ]
                )
            return _FakeExecuteResult()

        db = _RecordingAsyncSession(responder)
        req = AiAssistantRequest(
            buyer_session_id="kopibara-visitor1",
            question="Bagi resep V60 dan alatnya di cabang sini",
            active_branch="Surabaya",
        )

        with (
            patch.object(settings, "N8N_KAFI_WEBHOOK_URL", "http://n8n:5678/webhook/kafi-chat"),
            patch.object(settings, "N8N_WEBHOOK_SECRET", "test-secret-kafi"),
            patch.object(httpx.AsyncClient, "post", new=fake_post),
        ):
            res = await shop_service.ask_shop_assistant(db, req)

        self.assertEqual(captured["url"], "http://n8n:5678/webhook/kafi-chat")
        self.assertEqual(captured["headers"].get("X-Webhook-Secret"), "test-secret-kafi")
        self.assertEqual(captured["json"]["session_id"], "kafi:kopibara-visitor1")
        self.assertEqual(captured["json"]["active_branch"], "Surabaya")

        self.assertEqual([p["id"] for p in res["products"]], ["SBY-V60", "SBY-ARB"])
        self.assertEqual(res["filters_used"]["source"], "n8n_kafi")
        self.assertEqual(res["filters_used"]["intent"], "recipe")
        self.assertTrue(res["filters_used"]["show_products"])
        self.assertEqual(db.committed, 1)

        log_calls = [
            (s, p) for s, p in db.executed if "INSERT INTO APP.SHOP_AI_CHAT_LOGS" in s.upper()
        ]
        self.assertEqual(len(log_calls), 1)
        self.assertEqual(json.loads(log_calls[0][1]["matched_product_ids"]), ["SBY-V60", "SBY-ARB"])

    async def test_kafi_n8n_off_topic_or_general_chat_hides_product_cards(self):
        async def fake_post(self, url, **kwargs):
            return httpx.Response(
                200,
                json={
                    "status": "ok",
                    "session_id": "kafi:visitor-offtopic",
                    "answer": "Sore ini mari kita simpan dulu soal politik, bagaimana kalau seduhan Arabika?",
                    "intent": "off_topic",
                    "show_products": False,
                    "recommended_product_ids": [],
                },
                request=httpx.Request("POST", url),
            )

        db = _RecordingAsyncSession()
        req = AiAssistantRequest(
            buyer_session_id="visitor-offtopic",
            question="Siapa pemenang pemilu kemarin?",
            active_branch="Jakarta",
        )

        with (
            patch.object(settings, "N8N_KAFI_WEBHOOK_URL", "http://n8n:5678/webhook/kafi-chat"),
            patch.object(httpx.AsyncClient, "post", new=fake_post),
        ):
            res = await shop_service.ask_shop_assistant(db, req)

        self.assertEqual(res["products"], [])
        self.assertFalse(res["filters_used"]["show_products"])
        self.assertEqual(res["filters_used"]["intent"], "off_topic")
        self.assertFalse(any("FROM APP.SHOP_PRODUCTS" in s.upper() for s, _ in db.executed))
        log_calls = [
            (s, p) for s, p in db.executed if "INSERT INTO APP.SHOP_AI_CHAT_LOGS" in s.upper()
        ]
        self.assertEqual(json.loads(log_calls[0][1]["matched_product_ids"]), [])

    async def test_kafi_n8n_error_falls_back_gracefully_to_catalog(self):
        for scenario in ("connect_error", "http_503"):
            with self.subTest(scenario=scenario):
                if scenario == "connect_error":
                    mock_post = AsyncMock(side_effect=httpx.ConnectError("n8n down"))
                else:
                    mock_post = AsyncMock(
                        return_value=httpx.Response(
                            503,
                            json={"status": "error", "message": "temporary unavailable"},
                            request=httpx.Request("POST", "http://n8n:5678/webhook/kafi-chat"),
                        )
                    )

                def responder(sql: str, params):
                    if "FROM APP.SHOP_PRODUCTS" in sql.upper():
                        return _FakeExecuteResult(
                            rows=[_sample_product("JKT-ARB", "Kopi Arabika 250g", "Jakarta", 85000)]
                        )
                    return _FakeExecuteResult()

                db = _RecordingAsyncSession(responder)
                req = AiAssistantRequest(
                    buyer_session_id="visitor-fallback",
                    question="Stok arabika di Jakarta ada?",
                    active_branch="Jakarta",
                )

                with (
                    patch.object(settings, "N8N_KAFI_WEBHOOK_URL", "http://n8n:5678/webhook/kafi-chat"),
                    patch.object(settings, "OPENAI_API_KEY", ""),
                    patch.object(httpx.AsyncClient, "post", new=mock_post),
                ):
                    res = await shop_service.ask_shop_assistant(db, req)

                self.assertEqual(res["filters_used"]["source"], "local_fallback")
                self.assertEqual(len(res["products"]), 1)
                self.assertEqual(res["products"][0]["id"], "JKT-ARB")
                self.assertIn("Kopibara", res["answer"])
                for forbidden in ("PostgreSQL", "JSONB", "n8n", "Beeli", "SQL"):
                    self.assertNotIn(forbidden, res["answer"])


class TestKafiSchemaAndWorkflowArtifacts(unittest.TestCase):
    def test_kafi_request_schema_handles_optional_and_all_active_branch(self):
        omitted = AiAssistantRequest(buyer_session_id="sess-1", question="Halo Kafi")
        self.assertIsNone(omitted.active_branch)

        trimmed = AiAssistantRequest(
            buyer_session_id="  sess-1  ",
            question="  Resep V60 dong  ",
            active_branch="  Jakarta  ",
        )
        self.assertEqual(trimmed.buyer_session_id, "sess-1")
        self.assertEqual(trimmed.question, "Resep V60 dong")
        self.assertEqual(trimmed.active_branch, "Jakarta")

        all_branch = AiAssistantRequest(
            buyer_session_id="sess-1",
            question="Cek stok kopi",
            active_branch=" ALL ",
        )
        self.assertIsNone(all_branch.active_branch)

    def test_kafi_migration_and_workflow_json_structure(self):
        repo_root = _find_repo_root()
        if repo_root is None:
            self.skipTest("Repo root artifacts not present in container")

        mig = (
            repo_root / "vm2-app-plane/postgres/migrations/2026-12-14_grant_ro_kafi_catalog.sql"
        ).read_text(encoding="utf-8")
        init_sql = (
            repo_root / "vm2-app-plane/postgres/init/03_initial_tables.sql"
        ).read_text(encoding="utf-8")

        self.assertIn("GRANT SELECT ON TABLE app.shop_products TO role_readonly_mart;", mig)
        self.assertIn("GRANT SELECT ON TABLE app.shop_products TO role_readonly_mart;", init_sql)
        self.assertIn("role_airflow, role_readonly_mart;", init_sql)

        wf_text = (repo_root / "vm2-app-plane/n8n/workflows/wf_kafi_chatbot.json").read_text(
            encoding="utf-8"
        )
        self.assertNotIn("sk-", wf_text)
        self.assertNotIn("$env.", wf_text)

        wf = json.loads(wf_text)
        nodes_by_name = {n["name"]: n for n in wf["nodes"]}

        trigger = nodes_by_name["Terima Pesan Kafi"]
        self.assertEqual(trigger["parameters"]["path"], "kafi-chat")
        self.assertEqual(trigger["parameters"]["authentication"], "headerAuth")
        self.assertEqual(trigger["parameters"]["responseMode"], "responseNode")
        self.assertEqual(
            trigger["credentials"]["httpHeaderAuth"]["id"], "GANTI-ID-WEBHOOK-SECRET"
        )

        agent = nodes_by_name["Kafi AI Agent"]
        self.assertEqual(agent["type"], "@n8n/n8n-nodes-langchain.agent")
        self.assertTrue(agent["parameters"]["hasOutputParser"])
        self.assertEqual(agent["onError"], "continueErrorOutput")
        self.assertEqual(wf["connections"]["Kafi AI Agent"]["main"][0][0]["node"], "Balas Kafi")
        self.assertEqual(wf["connections"]["Kafi AI Agent"]["main"][1][0]["node"], "Balas Error Kafi")

        mem = nodes_by_name["Postgres Chat Memory"]
        self.assertEqual(mem["type"], "@n8n/n8n-nodes-langchain.memoryPostgresChat")
        self.assertEqual(mem["parameters"]["tableName"], "chat_memory.n8n_chat_histories")
        self.assertEqual(mem["parameters"]["contextWindowLength"], 8)
        self.assertEqual(mem["credentials"]["postgres"]["id"], "GANTI-ID-PG-RW")
        self.assertEqual(
            wf["connections"]["Postgres Chat Memory"]["ai_memory"][0][0]["node"], "Kafi AI Agent"
        )

        tool = nodes_by_name["Cari Katalog Kopibara"]
        self.assertEqual(tool["type"], "n8n-nodes-base.postgresTool")
        self.assertEqual(tool["typeVersion"], 2.6)
        self.assertEqual(tool["credentials"]["postgres"]["id"], "GANTI-ID-PG-RO")
        sql_query = tool["parameters"]["query"]
        self.assertNotIn("{{", sql_query)
        for placeholder in ("$1", "$2", "$3", "$4"):
            self.assertIn(placeholder, sql_query)
        for category in ("Alat Seduh", "Bahan Minuman", "Kopi & Teh", "Siap Minum"):
            self.assertIn(category, tool["parameters"]["toolDescription"])
        self.assertEqual(
            wf["connections"]["Cari Katalog Kopibara"]["ai_tool"][0][0]["node"], "Kafi AI Agent"
        )

        parser = nodes_by_name["Structured Output Parser"]
        self.assertEqual(parser["type"], "@n8n/n8n-nodes-langchain.outputParserStructured")
        self.assertEqual(parser["parameters"]["schemaType"], "manual")
        self.assertTrue(parser["parameters"]["autoFix"])
        self.assertEqual(
            wf["connections"]["OpenAI Fixer Model"]["ai_languageModel"][0][0]["node"],
            "Structured Output Parser",
        )
        self.assertEqual(
            wf["connections"]["Structured Output Parser"]["ai_outputParser"][0][0]["node"],
            "Kafi AI Agent",
        )

        # Ensure app code maintains no raw./stg. references invariant cleanly
        shop_svc = (
            repo_root / "vm2-app-plane/backend-fastapi/app/services/shop_service.py"
        ).read_text(encoding="utf-8")
        self.assertIsNone(re.search(r"\b(?:raw|stg)\.", shop_svc))

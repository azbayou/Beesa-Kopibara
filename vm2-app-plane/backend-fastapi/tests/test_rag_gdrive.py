from datetime import datetime, timezone
import json
from pathlib import Path
import re
import unittest
from unittest.mock import patch

from fastapi.testclient import TestClient
import httpx

from app.core.config import settings
from app.core.database import get_db
from app.main import app
from app.services import analytics_service, auth_service


def _find_repo_root() -> Path | None:
    """Locate repository root when mounted so infra and workflow contracts can be tested."""
    for parent in Path(__file__).resolve().parents:
        if (parent / "vm2-app-plane" / "docker-compose.yml").is_file() and (
            parent / "vm2-app-plane" / "postgres" / "init" / "03_initial_tables.sql"
        ).is_file():
            return parent
    return None


REPO_ROOT = _find_repo_root()


class TestRagInfraAndSqlInvariants(unittest.TestCase):
    def _require_repo_root(self) -> Path:
        if REPO_ROOT is None:
            self.skipTest("Repo root artifacts not present in container")
        return REPO_ROOT

    def test_postgres_pgvector_dockerfile_migration_init_and_compose_invariants(self):
        repo_root = self._require_repo_root()

        dockerfile = (repo_root / "vm2-app-plane/postgres/Dockerfile").read_text(
            encoding="utf-8"
        )
        self.assertIn("FROM postgres:15.20-alpine", dockerfile)
        self.assertIn("v0.8.0", dockerfile)
        self.assertIn('OPTFLAGS="" with_llvm=no', dockerfile)
        self.assertIn("apk del .build-deps", dockerfile)
        self.assertNotIn("FROM pgvector/", dockerfile)

        mig = (
            repo_root
            / "vm2-app-plane/postgres/migrations/2026-12-15_add_rag_pgvector.sql"
        ).read_text(encoding="utf-8")
        self.assertIn("BEGIN;", mig)
        self.assertIn("COMMIT;", mig)
        self.assertIn("CREATE EXTENSION IF NOT EXISTS vector SCHEMA public;", mig)
        self.assertIn("GRANT USAGE ON SCHEMA public TO role_fastapi;", mig)
        self.assertIn("REVOKE CREATE ON SCHEMA public FROM PUBLIC, role_fastapi;", mig)
        self.assertIn(
            "REVOKE ALL ON SCHEMA public FROM role_airflow, role_readonly_mart;", mig
        )
        self.assertIn("CREATE SCHEMA IF NOT EXISTS rag;", mig)
        self.assertIn("REVOKE ALL ON SCHEMA rag FROM PUBLIC;", mig)
        self.assertIn("GRANT USAGE ON SCHEMA rag TO role_fastapi;", mig)
        self.assertIn("CREATE TABLE IF NOT EXISTS rag.documents", mig)
        self.assertIn("CREATE TABLE IF NOT EXISTS rag.document_chunks", mig)
        self.assertIn("vector(1536)", mig)
        self.assertIn("USING hnsw (embedding vector_cosine_ops)", mig)
        self.assertIn("USING GIN (allowed_roles)", mig)
        self.assertIn(
            "REVOKE ALL ON TABLE rag.documents, rag.document_chunks FROM PUBLIC, role_airflow, role_readonly_mart;",
            mig,
        )
        self.assertIn(
            "GRANT SELECT, INSERT, UPDATE, DELETE ON TABLE rag.documents, rag.document_chunks TO role_fastapi;",
            mig,
        )
        self.assertIn("ALTER TABLE app.audit_query", mig)
        self.assertIn("ADD COLUMN IF NOT EXISTS user_role text", mig)
        self.assertIn("ADD COLUMN IF NOT EXISTS used_rag boolean NOT NULL DEFAULT false", mig)
        self.assertIn("idx_app_audit_query_role_waktu", mig)

        init_roles = (
            repo_root / "vm2-app-plane/postgres/init/02_create_schemas_and_roles.sh"
        ).read_text(encoding="utf-8")
        self.assertIn("CREATE SCHEMA IF NOT EXISTS rag;", init_roles)
        self.assertIn("GRANT USAGE ON SCHEMA public TO role_fastapi;", init_roles)
        self.assertIn("REVOKE CREATE ON SCHEMA public FROM PUBLIC, role_fastapi;", init_roles)
        self.assertIn("REVOKE ALL ON SCHEMA public FROM role_airflow, role_readonly_mart;", init_roles)
        self.assertIn("GRANT USAGE ON SCHEMA mart, app, logistics, rag TO role_fastapi;", init_roles)
        self.assertIn("IN SCHEMA rag", init_roles)

        init_tables = (
            repo_root / "vm2-app-plane/postgres/init/03_initial_tables.sql"
        ).read_text(encoding="utf-8")
        self.assertIn("CREATE EXTENSION IF NOT EXISTS vector SCHEMA public;", init_tables)
        self.assertIn("CREATE TABLE IF NOT EXISTS rag.documents", init_tables)
        self.assertIn("CREATE TABLE IF NOT EXISTS rag.document_chunks", init_tables)
        self.assertIn("USING hnsw (embedding vector_cosine_ops)", init_tables)
        self.assertIn("USING GIN (allowed_roles)", init_tables)
        self.assertIn(
            "REVOKE ALL ON TABLE rag.documents, rag.document_chunks FROM PUBLIC, role_airflow, role_readonly_mart;",
            init_tables,
        )
        self.assertIn("user_role     text", init_tables)
        self.assertIn("used_rag      boolean NOT NULL DEFAULT false", init_tables)

        compose = (repo_root / "vm2-app-plane/docker-compose.yml").read_text(
            encoding="utf-8"
        )
        self.assertIn("image: vm2-postgres-pgvector:15.20-alpine", compose)
        self.assertIn("context: ./postgres", compose)
        self.assertRegex(compose, r"postgres-data:[\s\S]*?mem_limit:\s*512m")
        self.assertIn("GDRIVE_RAG_ROOT_FOLDER_ID:", compose)
        self.assertNotIn("qdrant", compose.lower())

        env_ex = (repo_root / "vm2-app-plane/.env.example").read_text(encoding="utf-8")
        self.assertIn("GDRIVE_RAG_ROOT_FOLDER_ID=", env_ex)


class _FakeMappings:
    def __init__(self, rows: list[dict]):
        self._rows = rows

    def all(self) -> list[dict]:
        return list(self._rows)

    def first(self) -> dict | None:
        return self._rows[0] if self._rows else None


class _FakeResult:
    def __init__(self, rows: list[dict] | None = None):
        self._rows = rows or []

    def mappings(self) -> _FakeMappings:
        return _FakeMappings(self._rows)


class _RecordingDb:
    def __init__(self, responder=None):
        self._responder = responder
        self.executed: list[tuple[str, object]] = []
        self.committed = 0

    async def execute(self, statement, params=None):
        sql = str(statement)
        self.executed.append((sql, params))
        if self._responder is not None:
            return self._responder(sql, params)
        return _FakeResult()

    async def commit(self):
        self.committed += 1


class TestAnalyticsRbacAndAuditIsolation(unittest.IsolatedAsyncioTestCase):
    def tearDown(self):
        app.dependency_overrides.clear()

    async def test_chat_and_voice_forward_verified_role_and_ignore_body_spoofing(self):
        captured: list[dict] = []

        class _FakeAsyncClient:
            def __init__(self, timeout=None):
                self.timeout = timeout

            async def __aenter__(self):
                return self

            async def __aexit__(self, exc_type, exc, tb):
                return False

            async def post(self, url, headers=None, **kwargs):
                captured.append({"url": url, "headers": headers, **kwargs})
                if url.endswith("/webhook/tanya-data"):
                    return httpx.Response(
                        200,
                        json={
                            "status": "dijawab",
                            "jawaban": "Sesuai SOP operator cabang Bandung.",
                            "periode": "",
                            "chart_url": None,
                            "query_dipakai": [{"tool": "cari_dokumen_perusahaan"}],
                        },
                    )
                return httpx.Response(
                    200,
                    json={
                        "pertanyaan_terbaca": "Bagaimana SOP stok rendah?",
                        "status": "dijawab",
                        "jawaban": "Restock saat stok <= 5.",
                        "periode": "",
                        "chart_url": None,
                        "query_dipakai": [{"tool": "cari_dokumen_perusahaan"}],
                        "audio_mime": "audio/ogg",
                        "audio_base64": "T2dnUw==",
                    },
                )

        db = _RecordingDb()

        async def _override_get_db():
            yield db

        app.dependency_overrides[get_db] = _override_get_db
        client = TestClient(app)

        headers = {"X-User-Scope": "operator", "X-Branch-Id": "Bandung"}
        if settings.API_KEY.strip():
            headers["X-API-Key"] = settings.API_KEY.strip()

        with (
            patch.object(settings, "GOOGLE_AUTH_ENABLED", False),
            patch.object(settings, "N8N_BASE_URL", "http://n8n-internal:5678"),
            patch.object(settings, "N8N_WEBHOOK_SECRET", "n8n-secret-xyz"),
            patch.object(analytics_service.httpx, "AsyncClient", _FakeAsyncClient),
        ):
            res_chat = client.post(
                "/api/v1/analytics/chat",
                headers=headers,
                json={
                    "pertanyaan": "Apa SOP stok menipis?",
                    "user_role": "executive",
                    "branch_id": "ALL",
                },
            )
            self.assertEqual(res_chat.status_code, 200, res_chat.text)

            res_voice = client.post(
                "/api/v1/analytics/voice",
                headers=headers,
                files={"suara": ("sop.ogg", b"OggS-test", "audio/ogg")},
                data={"user_role": "executive", "branch_id": "ALL"},
            )
            self.assertEqual(res_voice.status_code, 200, res_voice.text)

        self.assertEqual(len(captured), 2)
        self.assertEqual(captured[0]["json"]["user_role"], "operator")
        self.assertEqual(captured[0]["json"]["branch_id"], "Bandung")
        self.assertEqual(captured[1]["data"]["user_role"], "operator")
        self.assertEqual(captured[1]["data"]["branch_id"], "Bandung")

    async def test_proxy_tanya_data_and_suara_fail_closed_for_unknown_role(self):
        captured: list[dict] = []

        class _FakeAsyncClient:
            def __init__(self, timeout=None):
                pass

            async def __aenter__(self):
                return self

            async def __aexit__(self, exc_type, exc, tb):
                return False

            async def post(self, url, headers=None, **kwargs):
                captured.append({"url": url, **kwargs})
                return httpx.Response(200, json={"status": "dijawab", "jawaban": "ok"})

        with (
            patch.object(settings, "N8N_BASE_URL", "http://n8n-internal:5678"),
            patch.object(settings, "N8N_WEBHOOK_SECRET", "n8n-secret-xyz"),
            patch.object(analytics_service.httpx, "AsyncClient", _FakeAsyncClient),
        ):
            await analytics_service.proxy_tanya_data(
                "Apa aturan umum?", user_role=None, branch_id=None
            )
            await analytics_service.proxy_tanya_suara(
                "q.ogg",
                b"bytes",
                "audio/ogg",
                user_role="superadmin",
                branch_id="",
            )

        self.assertEqual(captured[0]["json"]["user_role"], "umum_only")
        self.assertEqual(captured[0]["json"]["branch_id"], "ALL")
        self.assertEqual(captured[1]["data"]["user_role"], "umum_only")
        self.assertEqual(captured[1]["data"]["branch_id"], "ALL")

    async def test_audit_endpoint_isolates_non_executive_sql_and_keeps_200(self):
        now = datetime(2026, 12, 15, 12, 0, tzinfo=timezone.utc)
        rows = [
            {
                "id": 201,
                "waktu": now,
                "kanal": "web",
                "pertanyaan": "Standar pelaporan regional?",
                "status": "dijawab",
                "jawaban": "Gunakan margin bersih regional.",
                "query_dipakai": json.dumps([{"tool": "cari_dokumen_perusahaan"}]),
                "chart_url": None,
                "user_role": "regional",
                "used_rag": True,
            }
        ]
        db = _RecordingDb(lambda sql, params: _FakeResult(rows=rows))

        async def _override_get_db():
            yield db

        app.dependency_overrides[get_db] = _override_get_db
        client = TestClient(app)

        reg_headers = {"X-User-Scope": "regional", "X-Branch-Id": "Surabaya"}
        exec_headers = {"X-User-Scope": "executive", "X-Branch-Id": "ALL"}
        if settings.API_KEY.strip():
            reg_headers["X-API-Key"] = settings.API_KEY.strip()
            exec_headers["X-API-Key"] = settings.API_KEY.strip()

        with patch.object(settings, "GOOGLE_AUTH_ENABLED", False):
            res_reg = client.get("/api/v1/analytics/audit?limit=10", headers=reg_headers)
            self.assertEqual(res_reg.status_code, 200, res_reg.text)
            body_reg = res_reg.json()
            self.assertEqual(body_reg["items"][0]["user_role"], "regional")
            self.assertTrue(body_reg["items"][0]["used_rag"])

            reg_sql, reg_params = db.executed[-1]
            self.assertIn("user_role = :user_role", reg_sql)
            self.assertIn("used_rag = false", reg_sql)
            self.assertEqual((reg_params or {}).get("user_role"), "regional")

            res_exec = client.get("/api/v1/analytics/audit?limit=10", headers=exec_headers)
            self.assertEqual(res_exec.status_code, 200, res_exec.text)
            exec_sql, exec_params = db.executed[-1]
            self.assertNotIn("user_role = :user_role", exec_sql)
            self.assertNotIn("user_role", exec_params or {})


def _assert_workflow_graph_valid(test_case: unittest.TestCase, wf: dict, expected_name: str):
    test_case.assertEqual(wf.get("name"), expected_name)
    test_case.assertFalse(wf.get("active", True))
    test_case.assertEqual(wf.get("settings", {}).get("timezone"), "Asia/Jakarta")
    raw_txt = json.dumps(wf)
    test_case.assertNotRegex(raw_txt, r"GOCSPX-|sk-[A-Za-z0-9]{10,}")
    nodes = wf.get("nodes", [])
    node_names = [n["name"] for n in nodes]
    test_case.assertEqual(len(node_names), len(set(node_names)), "Duplicate node names")
    node_ids = [n["id"] for n in nodes]
    test_case.assertEqual(len(node_ids), len(set(node_ids)), "Duplicate node IDs")
    name_set = set(node_names)
    for src, conns in (wf.get("connections") or {}).items():
        test_case.assertIn(src, name_set, f"Connection source missing: {src}")
        for branch_list in conns.values():
            for group in branch_list:
                for edge in group:
                    test_case.assertIn(
                        edge["node"], name_set, f"Connection target missing: {edge['node']}"
                    )
    return {n["name"]: n for n in nodes}


class TestRagWorkflowContracts(unittest.TestCase):
    def _require_repo_root(self) -> Path:
        if REPO_ROOT is None:
            self.skipTest("Repo root artifacts not present in container")
        return REPO_ROOT

    def test_wf_rag_search_contract(self):
        repo_root = self._require_repo_root()
        wf_path = repo_root / "vm2-app-plane/n8n/workflows/wf_rag_search.json"
        wf = json.loads(wf_path.read_text(encoding="utf-8"))
        by_name = _assert_workflow_graph_valid(self, wf, "Beesa · RAG Search (Sub-Workflow)")
        tags = {t["name"] for t in wf.get("tags", [])}
        self.assertTrue({"beesa", "rag", "subworkflow", "tool"}.issubset(tags))

        trig = by_name["Trigger Sub-Workflow RAG"]
        self.assertEqual(trig["type"], "n8n-nodes-base.executeWorkflowTrigger")
        self.assertEqual(trig["parameters"]["inputSource"], "workflowInputs")
        input_names = [v["name"] for v in trig["parameters"]["workflowInputs"]["values"]]
        self.assertEqual(input_names, ["query", "user_role", "branch_id"])

        norm_js = by_name["Validasi & Kunci Role"]["parameters"]["jsCode"]
        self.assertIn("ALLOWED = new Set(['executive', 'supervisor', 'operator', 'regional'])", norm_js)
        self.assertIn("'umum_only'", norm_js)

        if_valid = wf["connections"]["IF Query Valid?"]["main"]
        self.assertEqual(if_valid[0][0]["node"], "Embed Query (OpenAI)")
        self.assertEqual(if_valid[1][0]["node"], "Return Kosong")

        embed = by_name["Embed Query (OpenAI)"]
        self.assertEqual(embed["type"], "n8n-nodes-base.httpRequest")
        self.assertEqual(embed["credentials"]["openAiApi"]["id"], "GANTI-ID-OPENAI")
        self.assertIn("text-embedding-3-small", embed["parameters"]["jsonBody"])
        self.assertTrue(embed.get("retryOnFail"))
        self.assertEqual(embed.get("onError"), "continueErrorOutput")

        pg = by_name["Cari Chunk pgvector"]
        self.assertEqual(pg["type"], "n8n-nodes-base.postgres")
        self.assertEqual(pg["credentials"]["postgres"]["id"], "GANTI-ID-PG-RW")
        self.assertTrue(pg.get("alwaysOutputData"))
        self.assertEqual(pg.get("onError"), "continueErrorOutput")
        sql = pg["parameters"]["query"]
        self.assertIn("WHERE $2 = ANY(allowed_roles)", sql)
        self.assertIn(">= 0.25", sql)
        self.assertIn("ORDER BY embedding <=> $1::vector ASC", sql)
        self.assertIn("LIMIT 5", sql)

        self.assertEqual(
            wf["connections"]["Embed Query (OpenAI)"]["main"][1][0]["node"],
            "Return Error Aman",
        )
        self.assertEqual(
            wf["connections"]["Cari Chunk pgvector"]["main"][1][0]["node"],
            "Return Error Aman",
        )

    def test_wf_rag_ingest_gdrive_contract(self):
        repo_root = self._require_repo_root()
        wf_path = repo_root / "vm2-app-plane/n8n/workflows/wf_rag_ingest_gdrive.json"
        wf = json.loads(wf_path.read_text(encoding="utf-8"))
        by_name = _assert_workflow_graph_valid(
            self, wf, "Beesa · RAG Ingest Google Drive"
        )
        tags = {t["name"] for t in wf.get("tags", [])}
        self.assertTrue({"beesa", "rag", "gdrive"}.issubset(tags))

        node_types = {n["type"] for n in wf["nodes"]}
        self.assertIn("n8n-nodes-base.manualTrigger", node_types)
        self.assertIn("n8n-nodes-base.scheduleTrigger", node_types)
        self.assertIn("n8n-nodes-base.webhook", node_types)
        self.assertIn("n8n-nodes-base.extractFromFile", node_types)
        self.assertIn("n8n-nodes-base.splitInBatches", node_types)

        wh = by_name["Webhook Sync RAG"]
        self.assertEqual(wh["parameters"]["httpMethod"], "POST")
        self.assertEqual(wh["parameters"]["path"], "rag-sync-gdrive")
        self.assertEqual(wh["parameters"]["authentication"], "headerAuth")
        self.assertEqual(wh["parameters"]["responseMode"], "responseNode")
        self.assertEqual(
            wh["credentials"]["httpHeaderAuth"]["id"], "GANTI-ID-WEBHOOK-SECRET"
        )

        sched = by_name["Schedule 7 hari"]
        self.assertEqual(
            sched["parameters"]["rule"]["interval"][0],
            {"daysInterval": 7},
        )

        raw_wf = json.dumps(wf)
        self.assertIn("GDRIVE_RAG_ROOT_FOLDER_ID", raw_wf)
        self.assertIn("supportsAllDrives", raw_wf)
        self.assertIn("includeItemsFromAllDrives", raw_wf)
        self.assertIn("nextPageToken", raw_wf)
        self.assertIn("text-embedding-3-small", raw_wf)
        self.assertIn("GANTI-ID-GDRIVE", raw_wf)
        self.assertIn("GANTI-ID-OPENAI", raw_wf)
        self.assertIn("GANTI-ID-PG-RW", raw_wf)
        self.assertIn("googleDriveOAuth2Api", raw_wf)
        self.assertIn("maxChunks = 200", raw_wf)
        self.assertIn("batchSize = 50", raw_wf)
        self.assertIn("'umum_only'", raw_wf)
        self.assertIn("$('Loop Per File').first(1, -1)", raw_wf)
        self.assertNotIn("$('Loop Per File').first()", raw_wf)
        self.assertNotIn("require('crypto')", raw_wf)
        self.assertNotIn('require("crypto")', raw_wf)

        list_files = by_name["Daftar File Per Subfolder"]
        self.assertEqual(list_files.get("onError"), "continueRegularOutput")
        err_gate = by_name["IF Error List File Drive?"]
        self.assertTrue(err_gate.get("executeOnce"))
        self.assertEqual(
            wf["connections"]["Daftar File Per Subfolder"]["main"][0][0]["node"],
            "IF Error List File Drive?",
        )
        self.assertEqual(
            wf["connections"]["IF Error List File Drive?"]["main"][0][0]["node"],
            "Susun Error Fatal",
        )
        self.assertEqual(
            wf["connections"]["IF Error List File Drive?"]["main"][1][0]["node"],
            "Baca Dokumen Eksisting (PG)",
        )

        resp_400 = by_name["Balas 400 Config Hilang"]
        self.assertEqual(resp_400["parameters"]["options"]["responseCode"], 400)

        extract_pdf = by_name["Ekstrak Teks PDF"]
        self.assertEqual(extract_pdf["parameters"]["operation"], "pdf")
        self.assertEqual(extract_pdf.get("onError"), "continueErrorOutput")

        upsert_pg = by_name["Simpan Dokumen & Chunks (PG)"]
        upsert_sql = upsert_pg["parameters"]["query"]
        self.assertIn("INSERT INTO rag.documents", upsert_sql)
        self.assertIn("ON CONFLICT (drive_file_id) DO UPDATE", upsert_sql)
        self.assertNotIn("cleared AS", upsert_sql)
        self.assertIn("ON CONFLICT (document_id, chunk_index) DO UPDATE", upsert_sql)
        self.assertIn("chunk_index >= $9::int", upsert_sql)
        self.assertIn("INSERT INTO rag.document_chunks", upsert_sql)

        prune_pg = by_name["Hapus Dokumen Hilang (PG)"]
        self.assertIn("DELETE FROM rag.documents", prune_pg["parameters"]["query"])

    def test_wf_tanya_data_rag_dual_branch_and_audit_contract(self):
        repo_root = self._require_repo_root()
        wf_path = repo_root / "vm2-app-plane/n8n/workflows/wf_tanya_data.json"
        wf = json.loads(wf_path.read_text(encoding="utf-8"))
        by_name = _assert_workflow_graph_valid(self, wf, "Beesa · Agent Tanya Data")

        gate_js = by_name["Putuskan Gate"]["parameters"]["jsCode"]
        self.assertIn("ALLOWED_ROLES = new Set(['executive', 'supervisor', 'operator', 'regional'])", gate_js)
        self.assertIn("'umum_only'", gate_js)
        self.assertIn("pertanyaan_kosong", gate_js)
        self.assertIn("branch_id", gate_js)

        empty_if = wf["connections"]["Pertanyaan Kosong?"]["main"]
        self.assertEqual(empty_if[0][0]["node"], "Jawaban Ditahan")
        self.assertEqual(empty_if[1][0]["node"], "Data Basi?")

        stale_if = wf["connections"]["Data Basi?"]["main"]
        self.assertEqual(stale_if[0][0]["node"], "Asisten SOP (Data Omzet Ditahan)")
        self.assertEqual(stale_if[1][0]["node"], "Asisten Data")

        mcp_targets = [
            e["node"] for e in wf["connections"]["MCP Client Tool"]["ai_tool"][0]
        ]
        self.assertEqual(mcp_targets, ["Asisten Data"])

        rag_tool = by_name["Cari Dokumen Perusahaan"]
        self.assertEqual(rag_tool["type"], "@n8n/n8n-nodes-langchain.toolWorkflow")
        self.assertEqual(rag_tool["parameters"]["workflowId"]["value"], "GANTI-ID-WF-RAG-SEARCH")
        wf_inputs = rag_tool["parameters"]["workflowInputs"]["value"]
        self.assertIn("$fromAI(", wf_inputs["query"])
        self.assertNotIn("$fromAI", wf_inputs["user_role"])
        self.assertNotIn("$fromAI", wf_inputs["branch_id"])
        self.assertIn("$('Putuskan Gate').first().json.user_role", wf_inputs["user_role"])
        self.assertIn("$('Putuskan Gate').first().json.branch_id", wf_inputs["branch_id"])

        rag_targets = {
            e["node"] for e in wf["connections"]["Cari Dokumen Perusahaan"]["ai_tool"][0]
        }
        self.assertEqual(rag_targets, {"Asisten Data", "Asisten SOP (Data Omzet Ditahan)"})

        mem_targets = [
            e["node"] for e in wf["connections"]["Postgres Chat Memory"]["ai_memory"][0]
        ]
        self.assertEqual(mem_targets[0], "Asisten Data")
        self.assertIn("Asisten SOP (Data Omzet Ditahan)", mem_targets)

        llm_targets = {
            e["node"] for e in wf["connections"]["OpenAI Chat Model"]["ai_languageModel"][0]
        }
        self.assertTrue(
            {
                "Asisten Data",
                "Asisten SOP (Data Omzet Ditahan)",
                "Structured Output Parser SOP",
            }.issubset(llm_targets)
        )

        sop_parser = by_name["Structured Output Parser SOP"]
        self.assertEqual(sop_parser["type"], "@n8n/n8n-nodes-langchain.outputParserStructured")
        self.assertTrue(sop_parser["parameters"].get("autoFix"))
        self.assertIn("tahan_omzet", sop_parser["parameters"]["inputSchema"])
        self.assertIn("omzet/kinerja cabang", sop_parser["parameters"]["inputSchema"])
        self.assertNotIn("penjualan, cabang,", sop_parser["parameters"]["inputSchema"])
        self.assertEqual(
            wf["connections"]["Structured Output Parser SOP"]["ai_outputParser"][0][0]["node"],
            "Asisten SOP (Data Omzet Ditahan)",
        )

        sop_agent_conns = wf["connections"]["Asisten SOP (Data Omzet Ditahan)"]["main"]
        self.assertEqual(sop_agent_conns[0][0]["node"], "Susun Jawaban SOP")
        self.assertEqual(sop_agent_conns[1][0]["node"], "Jawaban Gagal")

        self.assertIn("Sumber:", by_name["Asisten Data"]["parameters"]["options"]["systemMessage"])
        sop_sys_msg = by_name["Asisten SOP (Data Omzet Ditahan)"]["parameters"]["options"]["systemMessage"]
        self.assertIn("Sumber:", sop_sys_msg)
        self.assertIn("chat memory", sop_sys_msg)

        for node_name in ("Susun Jawaban", "Susun Jawaban SOP"):
            js = by_name[node_name]["parameters"]["jsCode"]
            self.assertIn("cari_dokumen_perusahaan", js)
            self.assertIn("used_rag", js)
            self.assertIn("user_role", js)
        self.assertIn("tahan_omzet", by_name["Susun Jawaban SOP"]["parameters"]["jsCode"])

        audit_pg = by_name["Catat Audit"]
        self.assertIn("user_role, used_rag", audit_pg["parameters"]["query"])
        self.assertIn("$7, $8", audit_pg["parameters"]["query"])

    def test_wf_tanya_data_and_mcp_inject_wib_today_date_context(self):
        repo_root = self._require_repo_root()
        wf_td = json.loads(
            (repo_root / "vm2-app-plane/n8n/workflows/wf_tanya_data.json").read_text(
                encoding="utf-8"
            )
        )
        by_name = _assert_workflow_graph_valid(self, wf_td, "Beesa · Agent Tanya Data")

        freshness_sql = by_name["Baca Freshness"]["parameters"]["query"]
        self.assertIn("Asia/Jakarta", freshness_sql)
        self.assertIn("tanggal_hari_ini_wib", freshness_sql)
        self.assertIn("waktu_sekarang_wib", freshness_sql)

        gate_js = by_name["Putuskan Gate"]["parameters"]["jsCode"]
        for key in ("tanggal_hari_ini", "tanggal_kemarin", "waktu_sekarang_wib"):
            self.assertIn(key, gate_js)

        data_sys_msg = by_name["Asisten Data"]["parameters"]["options"]["systemMessage"]
        self.assertIn("$('Putuskan Gate').first().json.tanggal_hari_ini", data_sys_msg)
        self.assertIn("$('Putuskan Gate').first().json.tanggal_kemarin", data_sys_msg)
        self.assertIn('"hari ini" SELALU berarti', data_sys_msg)
        self.assertIn('"kemarin" SELALU berarti', data_sys_msg)

        sop_sys_msg = by_name["Asisten SOP (Data Omzet Ditahan)"]["parameters"]["options"]["systemMessage"]
        self.assertIn("$('Putuskan Gate').first().json.tanggal_hari_ini", sop_sys_msg)

        wf_mcp = json.loads(
            (repo_root / "vm2-app-plane/n8n/workflows/wf_mcp_server.json").read_text(
                encoding="utf-8"
            )
        )
        mcp_by_name = _assert_workflow_graph_valid(
            self, wf_mcp, "Beesa · MCP Server Data (Read-Only)"
        )
        cek_freshness_sql = mcp_by_name["cek_freshness"]["parameters"]["query"]
        self.assertIn("tanggal_hari_ini_wib", cek_freshness_sql)
        self.assertIn("last_loaded_wib", cek_freshness_sql)
        self.assertIn(" ".join(cek_freshness_sql.split()), by_name["Susun Jawaban"]["parameters"]["jsCode"])

    def test_wf_tanya_suara_telegram_and_dashboard_api_rbac_contract(self):
        repo_root = self._require_repo_root()

        suara = json.loads(
            (repo_root / "vm2-app-plane/n8n/workflows/wf_tanya_suara.json").read_text(
                encoding="utf-8"
            )
        )
        suara_nodes = _assert_workflow_graph_valid(
            self, suara, "Beesa · Tanya Suara (STT + Agent + TTS)"
        )
        suara_body = suara_nodes["Tanya Agent"]["parameters"]["jsonBody"]
        self.assertIn("user_role", suara_body)
        self.assertIn("branch_id", suara_body)

        tg = json.loads(
            (repo_root / "vm2-app-plane/n8n/workflows/wf_entry_telegram.json").read_text(
                encoding="utf-8"
            )
        )
        tg_nodes = _assert_workflow_graph_valid(
            self, tg, "Beesa · Entry Telegram (Teks & Suara)"
        )
        tg_js = tg_nodes["Ekstrak Pesan Telegram"]["parameters"]["jsCode"]
        self.assertIn("TELEGRAM_CHAT_ID_EXECUTIVE", tg_js)
        self.assertIn("'executive'", tg_js)
        self.assertIn("'operator'", tg_js)
        self.assertIn("'umum_only'", tg_js)
        self.assertIn("user_role", tg_nodes["Tanya Agent (Teks)"]["parameters"]["jsonBody"])
        self.assertIn("branch_id", tg_nodes["Tanya Agent (Teks)"]["parameters"]["jsonBody"])
        voice_params = [
            p["name"]
            for p in tg_nodes["Kirim ke Tanya Suara"]["parameters"]["bodyParameters"]["parameters"]
        ]
        self.assertIn("user_role", voice_params)
        self.assertIn("branch_id", voice_params)

        dash = json.loads(
            (repo_root / "vm2-app-plane/n8n/workflows/wf_dashboard_api.json").read_text(
                encoding="utf-8"
            )
        )
        dash_nodes = _assert_workflow_graph_valid(
            self, dash, "Beesa · Dashboard API (Freshness, Audit, Demo Basi)"
        )
        audit_sql = dash_nodes["Baca Audit"]["parameters"]["query"]
        self.assertIn("user_role", audit_sql)
        self.assertIn("used_rag", audit_sql)


class TestKnowledgePackAndFrontend(unittest.TestCase):
    def _require_repo_root(self) -> Path:
        if REPO_ROOT is None:
            self.skipTest("Repo root artifacts not present in container")
        return REPO_ROOT

    def test_kopibara_starter_knowledge_pack_exists_and_matches_repo_rules(self):
        repo_root = self._require_repo_root()
        docs_dir = repo_root / "docs/kopibara-knowledge"
        expected_files = [
            "umum/01-profil-kopibara-dan-aturan-umum-karyawan.md",
            "operator/02-sop-operasional-cabang-pesanan-stok-dan-chat.md",
            "supervisor/03-sop-persetujuan-penjualan-dan-eskalasi-cabang.md",
            "regional/04-panduan-analisis-regional-dan-standar-pelaporan.md",
            "executive/05-kebijakan-eksekutif-margin-ekspansi-dan-tata-kelola-rbac.md",
        ]
        all_contents = {}
        for rel in expected_files:
            content = (docs_dir / rel).read_text(encoding="utf-8")
            self.assertGreater(len(content.strip()), 500, f"{rel} too short")
            self.assertNotRegex(content, r"GOCSPX-|sk-[A-Za-z0-9]{10,}")
            all_contents[rel] = content

        umum = all_contents[expected_files[0]]
        for city in ("Jakarta", "Bandung", "Surabaya", "Medan", "Makassar"):
            self.assertIn(city, umum)
        for role in ("executive", "supervisor", "operator", "regional"):
            self.assertIn(role, umum)

        operator = all_contents[expected_files[1]]
        self.assertIn("<= 5", operator)
        for st in ("PAID", "PACKED", "SHIPPED", "DELIVERED"):
            self.assertIn(st, operator)
        self.assertIn("4", operator)

        supervisor = all_contents[expected_files[2]]
        self.assertIn("APPROVED", supervisor)
        self.assertIn("1000", supervisor)
        self.assertIn("PENDING", supervisor)
        self.assertIn("REJECTED", supervisor)

        regional = all_contents[expected_files[3]]
        self.assertIn("2%", regional)
        self.assertIn("-5%", regional)

        executive = all_contents[expected_files[4]]
        for folder in ("umum", "operator", "supervisor", "regional", "executive"):
            self.assertIn(folder, executive)

    def test_frontend_quick_prompts_inspector_and_audit_types_updated(self):
        repo_root = self._require_repo_root()
        chat_tsx = (
            repo_root / "vm2-app-plane/frontend-ops/src/pages/AnalyticsChatPage.tsx"
        ).read_text(encoding="utf-8")
        self.assertIn("function getQuickPrompts(role: UserScopeRole)", chat_tsx)
        self.assertIn("getQuickPrompts(scopeContext.scope)", chat_tsx)
        self.assertIn("Pencarian Dokumen SOP (RAG)", chat_tsx)
        self.assertIn("cari_dokumen_perusahaan", chat_tsx)

        api_ts = (
            repo_root / "vm2-app-plane/frontend-ops/src/services/api.ts"
        ).read_text(encoding="utf-8")
        self.assertRegex(
            api_ts,
            r"export interface AuditQueryItem[\s\S]*?user_role\?:\s*string \| null[\s\S]*?used_rag\?:\s*boolean",
        )

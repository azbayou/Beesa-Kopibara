from datetime import datetime, timezone
import json
from pathlib import Path
import unittest
from unittest.mock import patch

from fastapi.testclient import TestClient
import httpx

from app.core.config import settings
from app.core.database import get_db
from app.main import app
from app.services import analytics_service, auth_service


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


class _RecordingAsyncSession:
    def __init__(self, responder=None):
        self._responder = responder
        self.executed: list[tuple[str, object]] = []
        self.committed = 0

    async def execute(self, statement, params=None):
        sql = str(statement)
        self.executed.append((sql, params))
        if self._responder is not None:
            return self._responder(sql, params)
        return _FakeExecuteResult()

    async def commit(self):
        self.committed += 1


def _client_with_session(session: _RecordingAsyncSession) -> TestClient:
    async def _override_get_db():
        yield session

    app.dependency_overrides[get_db] = _override_get_db
    return TestClient(app)


_TEST_AUTH_SETTINGS = {
    "GOOGLE_AUTH_ENABLED": True,
    "GOOGLE_CLIENT_ID": "test-google-client-id",
    "GOOGLE_CLIENT_SECRET": "test-google-client-secret",
    "AUTH_SESSION_SECRET": "test-session-secret-analytics-0123456",
    "AUTH_SESSION_TTL_HOURS": 24,
    "API_KEY": "server-api-key-test",
    "N8N_BASE_URL": "http://n8n-internal:5678",
    "N8N_WEBHOOK_SECRET": "n8n-secret-xyz",
}


class TestAnalyticsSessions(unittest.IsolatedAsyncioTestCase):
    def tearDown(self):
        app.dependency_overrides.clear()

    def test_session_crud_isolation_and_text_voice_memory_persistence(self):
        now = datetime(2026, 12, 14, 23, 0, tzinfo=timezone.utc)
        users_by_id = {
            1: {
                "id": 1,
                "email": "usera@kopibara.id",
                "name": "User A",
                "avatar_url": "",
                "role": "executive",
                "branch_id": "ALL",
                "is_active": True,
            },
            2: {
                "id": 2,
                "email": "userb@kopibara.id",
                "name": "User B",
                "avatar_url": "",
                "role": "supervisor",
                "branch_id": "Jakarta",
                "is_active": True,
            },
        }
        sessions_store: dict[str, dict] = {}
        chat_memories: dict[str, list[dict]] = {}

        def responder(sql: str, params):
            upper = sql.upper()
            p = params or {}
            if "FROM APP.USERS WHERE ID" in upper:
                user = users_by_id.get(int(p["id"]))
                return _FakeExecuteResult(rows=[user] if user else [])

            if "INSERT INTO APP.ANALYTICS_SESSIONS" in upper:
                row = {
                    "id": p["id"],
                    "owner_key": p["owner_key"],
                    "user_id": p["user_id"],
                    "user_email": p["user_email"],
                    "kanal": "web",
                    "title": p["title"],
                    "messages": [],
                    "message_count": 0,
                    "is_pinned": False,
                    "created_at": now,
                    "updated_at": now,
                }
                sessions_store[p["id"]] = row
                return _FakeExecuteResult(rows=[dict(row)])

            if "FROM APP.ANALYTICS_SESSIONS" in upper and "WHERE OWNER_KEY = :OWNER_KEY" in upper:
                matched = sorted(
                    (dict(s) for s in sessions_store.values() if s["owner_key"] == p["owner_key"]),
                    key=lambda s: (bool(s.get("is_pinned")), s["updated_at"]),
                    reverse=True,
                )
                return _FakeExecuteResult(rows=matched)

            if "DELETE FROM APP.ANALYTICS_SESSIONS" in upper:
                s = sessions_store.get(p["id"])
                if s and s["owner_key"] == p["owner_key"]:
                    del sessions_store[p["id"]]
                    return _FakeExecuteResult(rows=[{"id": p["id"]}])
                return _FakeExecuteResult(rows=[])

            if "DELETE FROM CHAT_MEMORY.N8N_CHAT_HISTORIES" in upper:
                chat_memories.pop(p["id"], None)
                return _FakeExecuteResult()

            if "SELECT ID, TITLE, MESSAGES" in upper and "FROM APP.ANALYTICS_SESSIONS" in upper:
                s = sessions_store.get(p["id"])
                if s and s["owner_key"] == p["owner_key"]:
                    return _FakeExecuteResult(rows=[dict(s)])
                return _FakeExecuteResult(rows=[])

            if "FROM APP.ANALYTICS_SESSIONS" in upper and "WHERE ID = :ID AND OWNER_KEY = :OWNER_KEY" in upper:
                s = sessions_store.get(p["id"])
                if s and s["owner_key"] == p["owner_key"]:
                    return _FakeExecuteResult(rows=[dict(s)])
                return _FakeExecuteResult(rows=[])

            if "UPDATE APP.ANALYTICS_SESSIONS" in upper:
                s = sessions_store.get(p["id"])
                if not s or s["owner_key"] != p["owner_key"]:
                    return _FakeExecuteResult(rows=[])
                if "SET IS_PINNED" in upper:
                    s["is_pinned"] = bool(p["is_pinned"])
                    return _FakeExecuteResult(rows=[dict(s)])
                s["title"] = p["title"]
                s["messages"] = json.loads(p["messages"])
                s["message_count"] = p["message_count"]
                s["updated_at"] = now
                return _FakeExecuteResult(rows=[dict(s)])

            return _FakeExecuteResult()

        db = _RecordingAsyncSession(responder=responder)
        client = _client_with_session(db)
        captured_n8n_calls: list[dict] = []

        class _MockN8nAsyncClient:
            def __init__(self, timeout=None):
                self.timeout = timeout

            async def __aenter__(self):
                return self

            async def __aexit__(self, exc_type, exc, tb):
                return False

            async def post(self, url, headers=None, **kwargs):
                captured_n8n_calls.append({"url": url, "headers": headers, **kwargs})
                if url.endswith("/webhook/tanya-data"):
                    body = kwargs.get("json", {})
                    sid = body.get("session_id")
                    chat_memories.setdefault(sid, []).append({"q": body.get("pertanyaan")})
                    return httpx.Response(
                        200,
                        json={
                            "status": "dijawab",
                            "session_id": sid,
                            "jawaban": "Surabaya turun 18% dibanding 2 minggu sebelumnya.",
                            "periode": "2026-12-01 s/d 2026-12-14",
                            "chart_url": "https://quickchart.io/chart?c=ok",
                            "query_dipakai": [{"tool": "bandingkan_kota"}],
                        },
                    )
                sid = (kwargs.get("data") or {}).get("session_id")
                chat_memories.setdefault(sid, []).append({"q": "voice"})
                return httpx.Response(
                    200,
                    json={
                        "pertanyaan_terbaca": "Produk apa yang paling laku di kota itu?",
                        "status": "dijawab",
                        "session_id": sid,
                        "jawaban": "Di Surabaya, Kopi Arabika 250g terlaris.",
                        "periode": "2026-12-01 s/d 2026-12-14",
                        "chart_url": "https://quickchart.io/chart?c=top",
                        "query_dipakai": [{"tool": "top_produk", "parameter": {"kota": "Surabaya"}}],
                        "audio_mime": "audio/ogg",
                        "audio_base64": "T2dnUw==",
                    },
                )

        with (
            patch.multiple(settings, **_TEST_AUTH_SETTINGS),
            patch.object(analytics_service.httpx, "AsyncClient", _MockN8nAsyncClient),
        ):
            cookie_a = auth_service.build_session_token(
                1, "usera@kopibara.id", settings.AUTH_SESSION_SECRET, 24
            )
            cookie_b = auth_service.build_session_token(
                2, "userb@kopibara.id", settings.AUTH_SESSION_SECRET, 24
            )

            # 1. Text chat with session_id="new" creates session and stores turn in JSONB
            res_chat = client.post(
                "/api/v1/analytics/chat",
                cookies={settings.AUTH_COOKIE_NAME: cookie_a},
                json={
                    "pertanyaan": "Kota mana yang omzetnya turun paling besar?",
                    "session_id": "new",
                },
            )
            self.assertEqual(res_chat.status_code, 200, res_chat.text)
            chat_body = res_chat.json()
            sid = chat_body["session_id"]
            self.assertTrue(sid.startswith("ses-"))
            self.assertEqual(chat_body["session_title"], "Kota mana yang omzetnya turun paling besar?")
            self.assertEqual(captured_n8n_calls[0]["json"]["session_id"], sid)

            # 2. Voice follow-up inside the SAME session_id appends voice transcript & answer
            #    while NEVER persisting audio_base64 into app.analytics_sessions
            res_voice = client.post(
                "/api/v1/analytics/voice",
                cookies={settings.AUTH_COOKIE_NAME: cookie_a},
                data={"session_id": sid},
                files={"suara": ("tanya.ogg", b"OggS-bytes", "audio/ogg")},
            )
            self.assertEqual(res_voice.status_code, 200, res_voice.text)
            voice_body = res_voice.json()
            self.assertEqual(voice_body["session_id"], sid)
            self.assertEqual(voice_body["audio_base64"], "T2dnUw==")
            self.assertEqual(captured_n8n_calls[1]["data"]["session_id"], sid)

            # 3. Session detail shows 4 messages (text pair + voice pair), zero audio_base64 in DB
            res_detail = client.get(
                f"/api/v1/analytics/sessions/{sid}",
                cookies={settings.AUTH_COOKIE_NAME: cookie_a},
            )
            self.assertEqual(res_detail.status_code, 200)
            detail = res_detail.json()
            self.assertEqual(detail["message_count"], 4)
            self.assertEqual(len(detail["messages"]), 4)
            self.assertEqual(detail["messages"][2]["mode"], "voice")
            self.assertEqual(
                detail["messages"][2]["content"],
                "Produk apa yang paling laku di kota itu?",
            )
            self.assertNotIn("T2dnUw==", json.dumps(sessions_store[sid]["messages"]))

            # 4. List sessions for User A vs User B (isolation)
            list_a = client.get(
                "/api/v1/analytics/sessions",
                cookies={settings.AUTH_COOKIE_NAME: cookie_a},
            )
            self.assertEqual(list_a.status_code, 200)
            self.assertEqual(list_a.json()["total"], 1)

            list_b = client.get(
                "/api/v1/analytics/sessions",
                cookies={settings.AUTH_COOKIE_NAME: cookie_b},
            )
            self.assertEqual(list_b.status_code, 200)
            self.assertEqual(list_b.json()["total"], 0)

            # User B cannot read, chat in, pin, or delete User A's session
            self.assertEqual(
                client.get(
                    f"/api/v1/analytics/sessions/{sid}",
                    cookies={settings.AUTH_COOKIE_NAME: cookie_b},
                ).status_code,
                404,
            )
            self.assertEqual(
                client.post(
                    "/api/v1/analytics/chat",
                    cookies={settings.AUTH_COOKIE_NAME: cookie_b},
                    json={"pertanyaan": "Lihat sesi orang", "session_id": sid},
                ).status_code,
                404,
            )
            self.assertEqual(
                client.patch(
                    f"/api/v1/analytics/sessions/{sid}",
                    cookies={settings.AUTH_COOKIE_NAME: cookie_b},
                    json={"is_pinned": True},
                ).status_code,
                404,
            )
            self.assertEqual(
                client.delete(
                    f"/api/v1/analytics/sessions/{sid}",
                    cookies={settings.AUTH_COOKIE_NAME: cookie_b},
                ).status_code,
                404,
            )

            # 4b. User A can pin and unpin their own session
            res_pin = client.patch(
                f"/api/v1/analytics/sessions/{sid}",
                cookies={settings.AUTH_COOKIE_NAME: cookie_a},
                json={"is_pinned": True},
            )
            self.assertEqual(res_pin.status_code, 200, res_pin.text)
            self.assertTrue(res_pin.json()["is_pinned"])

            list_a_pinned = client.get(
                "/api/v1/analytics/sessions",
                cookies={settings.AUTH_COOKIE_NAME: cookie_a},
            )
            self.assertEqual(list_a_pinned.status_code, 200)
            self.assertTrue(list_a_pinned.json()["items"][0]["is_pinned"])

            res_unpin = client.patch(
                f"/api/v1/analytics/sessions/{sid}",
                cookies={settings.AUTH_COOKIE_NAME: cookie_a},
                json={"is_pinned": False},
            )
            self.assertEqual(res_unpin.status_code, 200, res_unpin.text)
            self.assertFalse(res_unpin.json()["is_pinned"])

            # 5. User A deletes session -> clears both app.analytics_sessions and chat_memory
            self.assertIn(sid, chat_memories)
            res_del = client.delete(
                f"/api/v1/analytics/sessions/{sid}",
                cookies={settings.AUTH_COOKIE_NAME: cookie_a},
            )
            self.assertEqual(res_del.status_code, 200)
            self.assertTrue(res_del.json()["ok"])
            self.assertNotIn(sid, sessions_store)
            self.assertNotIn(sid, chat_memories)

            # 6. Explicit POST /sessions creates empty session
            res_new = client.post(
                "/api/v1/analytics/sessions",
                cookies={settings.AUTH_COOKIE_NAME: cookie_a},
                json={"title": "Analisis Kopi Bandung"},
            )
            self.assertEqual(res_new.status_code, 201)
            self.assertEqual(res_new.json()["title"], "Analisis Kopi Bandung")
            self.assertEqual(res_new.json()["message_count"], 0)

    def test_migration_init_and_n8n_workflows_wire_postgres_chat_memory(self):
        repo_root = _find_repo_root()
        if repo_root is None:
            self.skipTest("Repo root artifacts not present in container")

        mig = (
            repo_root / "vm2-app-plane/postgres/migrations/2026-12-14_add_analytics_chat_memory.sql"
        ).read_text(encoding="utf-8")
        init_roles = (
            repo_root / "vm2-app-plane/postgres/init/02_create_schemas_and_roles.sh"
        ).read_text(encoding="utf-8")
        init_tables = (
            repo_root / "vm2-app-plane/postgres/init/03_initial_tables.sql"
        ).read_text(encoding="utf-8")

        self.assertIn("GRANT USAGE, CREATE ON SCHEMA chat_memory TO role_fastapi", mig)
        self.assertIn("GRANT USAGE, CREATE ON SCHEMA chat_memory TO role_fastapi", init_roles)
        for sql in (mig, init_tables):
            self.assertIn("CREATE TABLE IF NOT EXISTS chat_memory.n8n_chat_histories", sql)
            self.assertIn("CREATE TABLE IF NOT EXISTS app.analytics_sessions", sql)
            self.assertIn("REVOKE ALL ON TABLE chat_memory.n8n_chat_histories, app.analytics_sessions", sql) if sql == init_tables else self.assertIn("REVOKE ALL ON TABLE app.analytics_sessions", sql)

        wf_data = json.loads(
            (repo_root / "vm2-app-plane/n8n/workflows/wf_tanya_data.json").read_text(encoding="utf-8")
        )
        mem_node = next(n for n in wf_data["nodes"] if n["name"] == "Postgres Chat Memory")
        self.assertEqual(mem_node["type"], "@n8n/n8n-nodes-langchain.memoryPostgresChat")
        self.assertEqual(mem_node["parameters"]["sessionIdType"], "customKey")
        self.assertEqual(mem_node["parameters"]["tableName"], "chat_memory.n8n_chat_histories")
        self.assertEqual(mem_node["parameters"]["contextWindowLength"], 8)
        self.assertEqual(
            wf_data["connections"]["Postgres Chat Memory"]["ai_memory"][0][0]["node"],
            "Asisten Data",
        )

        wf_suara = (repo_root / "vm2-app-plane/n8n/workflows/wf_tanya_suara.json").read_text(
            encoding="utf-8"
        )
        self.assertIn("session_id", wf_suara)

        wf_tg = (repo_root / "vm2-app-plane/n8n/workflows/wf_entry_telegram.json").read_text(
            encoding="utf-8"
        )
        self.assertEqual(wf_tg.count("'telegram:' + $('Ekstrak Pesan Telegram').first().json.chat_id"), 2)

    def test_two_stage_voice_transcribe_and_voice_mode_chat_with_fail_soft_tts(self):
        import base64

        now = datetime(2026, 12, 17, 12, 0, tzinfo=timezone.utc)
        sessions_store: dict[str, dict] = {}
        user_row = {
            "id": 1,
            "email": "usera@kopibara.id",
            "name": "User A",
            "avatar_url": "",
            "role": "executive",
            "branch_id": "ALL",
            "is_active": True,
        }

        def responder(sql: str, params):
            upper = sql.upper()
            p = params or {}
            if "FROM APP.USERS WHERE ID" in upper:
                return _FakeExecuteResult(rows=[user_row] if int(p["id"]) == 1 else [])
            if "INSERT INTO APP.ANALYTICS_SESSIONS" in upper:
                row = {
                    "id": p["id"],
                    "owner_key": p["owner_key"],
                    "user_id": p["user_id"],
                    "user_email": p["user_email"],
                    "kanal": "web",
                    "title": p["title"],
                    "messages": [],
                    "message_count": 0,
                    "is_pinned": False,
                    "created_at": now,
                    "updated_at": now,
                }
                sessions_store[p["id"]] = row
                return _FakeExecuteResult(rows=[dict(row)])
            if "SELECT ID, TITLE, MESSAGES" in upper and "FROM APP.ANALYTICS_SESSIONS" in upper:
                s = sessions_store.get(p["id"])
                return _FakeExecuteResult(rows=[dict(s)] if s and s["owner_key"] == p["owner_key"] else [])
            if "FROM APP.ANALYTICS_SESSIONS" in upper and "WHERE ID = :ID AND OWNER_KEY = :OWNER_KEY" in upper:
                s = sessions_store.get(p["id"])
                return _FakeExecuteResult(rows=[dict(s)] if s and s["owner_key"] == p["owner_key"] else [])
            if "UPDATE APP.ANALYTICS_SESSIONS" in upper:
                s = sessions_store.get(p["id"])
                s["title"] = p["title"]
                s["messages"] = json.loads(p["messages"])
                s["message_count"] = p["message_count"]
                s["updated_at"] = now
                return _FakeExecuteResult(rows=[dict(s)])
            return _FakeExecuteResult()

        db = _RecordingAsyncSession(responder=responder)
        client = _client_with_session(db)
        captured_calls: list[dict] = []
        tts_should_fail = {"flag": False}

        class _MockVoiceHttpClient:
            def __init__(self, timeout=None):
                self.timeout = timeout

            async def __aenter__(self):
                return self

            async def __aexit__(self, exc_type, exc, tb):
                return False

            async def post(self, url, headers=None, **kwargs):
                captured_calls.append({"url": url, "headers": headers, **kwargs})
                if url == "https://api.openai.com/v1/audio/transcriptions":
                    return httpx.Response(200, json={"text": "Tolong rekap penjualan hari ini."})
                if url == "https://api.openai.com/v1/audio/speech":
                    if tts_should_fail["flag"]:
                        return httpx.Response(500, json={"error": "tts_unavailable"})
                    return httpx.Response(200, content=b"OggS-tts-reply")
                if url.endswith("/webhook/tanya-data"):
                    body = kwargs.get("json", {})
                    return httpx.Response(
                        200,
                        json={
                            "status": "dijawab",
                            "session_id": body.get("session_id"),
                            "jawaban": "Total omzet hari ini Rp930.000.",
                            "periode": "2026-12-17 s/d 2026-12-17",
                            "chart_url": None,
                            "query_dipakai": [],
                        },
                    )
                raise AssertionError(f"Unexpected URL: {url}")

        cookie_a = auth_service.build_session_token(
            1, "usera@kopibara.id", _TEST_AUTH_SETTINGS["AUTH_SESSION_SECRET"], 24
        )

        # 1. Missing OPENAI_API_KEY -> 503 for direct transcribe
        with (
            patch.multiple(settings, **_TEST_AUTH_SETTINGS, OPENAI_API_KEY=""),
            patch.object(analytics_service.httpx, "AsyncClient", _MockVoiceHttpClient),
        ):
            res_unconfigured = client.post(
                "/api/v1/analytics/voice/transcribe",
                cookies={settings.AUTH_COOKIE_NAME: cookie_a},
                files={"suara": ("mic-query.webm", b"webm-bytes", "audio/webm;codecs=opus")},
            )
            self.assertEqual(res_unconfigured.status_code, 503)

        # 2. Valid STT + voice-mode chat + TTS
        with (
            patch.multiple(settings, **_TEST_AUTH_SETTINGS, OPENAI_API_KEY="sk-test-123"),
            patch.object(analytics_service.httpx, "AsyncClient", _MockVoiceHttpClient),
        ):
            res_empty = client.post(
                "/api/v1/analytics/voice/transcribe",
                cookies={settings.AUTH_COOKIE_NAME: cookie_a},
                files={"suara": ("empty.webm", b"", "audio/webm")},
            )
            self.assertEqual(res_empty.status_code, 400)

            res_stt = client.post(
                "/api/v1/analytics/voice/transcribe",
                cookies={settings.AUTH_COOKIE_NAME: cookie_a},
                files={"suara": ("mic-query.webm", b"webm-bytes", "audio/webm;codecs=opus")},
            )
            self.assertEqual(res_stt.status_code, 200, res_stt.text)
            transcript = res_stt.json()["text"]
            self.assertEqual(transcript, "Tolong rekap penjualan hari ini.")

            stt_call = next(c for c in captured_calls if c["url"].endswith("/audio/transcriptions"))
            self.assertEqual(stt_call["data"], {"model": "gpt-transcribe", "language": "id"})
            self.assertEqual(stt_call["files"]["file"][0], "mic-query.webm")
            self.assertEqual(stt_call["files"]["file"][2], "audio/webm")

            res_chat = client.post(
                "/api/v1/analytics/chat",
                cookies={settings.AUTH_COOKIE_NAME: cookie_a},
                json={
                    "pertanyaan": transcript,
                    "session_id": "new",
                    "mode": "voice",
                    "include_audio": True,
                },
            )
            self.assertEqual(res_chat.status_code, 200, res_chat.text)
            body = res_chat.json()
            self.assertEqual(body["status"], "dijawab")
            self.assertEqual(body["session_title"], transcript)
            self.assertEqual(body["audio_mime"], "audio/ogg")
            self.assertEqual(
                base64.b64decode(body["audio_base64"]),
                b"OggS-tts-reply",
            )

            n8n_call = next(c for c in captured_calls if c["url"].endswith("/webhook/tanya-data"))
            self.assertEqual(n8n_call["json"]["kanal"], "suara")

            sid = body["session_id"]
            self.assertEqual(sessions_store[sid]["title"], transcript)
            self.assertEqual(sessions_store[sid]["messages"][0]["mode"], "voice")
            self.assertEqual(sessions_store[sid]["messages"][0]["content"], transcript)
            self.assertEqual(sessions_store[sid]["messages"][1]["mode"], "voice")

            # 3. Fail-soft TTS: chat still succeeds without audio when TTS fails
            tts_should_fail["flag"] = True
            res_soft = client.post(
                "/api/v1/analytics/chat",
                cookies={settings.AUTH_COOKIE_NAME: cookie_a},
                json={
                    "pertanyaan": "Hari ini tanggal berapa?",
                    "session_id": sid,
                    "mode": "voice",
                    "include_audio": True,
                },
            )
            self.assertEqual(res_soft.status_code, 200, res_soft.text)
            soft_body = res_soft.json()
            self.assertEqual(soft_body["jawaban"], "Total omzet hari ini Rp930.000.")
            self.assertIsNone(soft_body["audio_mime"])
            self.assertIsNone(soft_body["audio_base64"])

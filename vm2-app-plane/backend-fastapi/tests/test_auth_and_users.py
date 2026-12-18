from datetime import datetime, timezone
import base64
import hashlib
from pathlib import Path
import time
import unittest
from unittest.mock import AsyncMock, patch
from urllib.parse import parse_qs, urlsplit

from fastapi.testclient import TestClient

from app.core.config import settings
from app.core.database import get_db
from app.main import app
from app.routers import approval as approval_router
from app.services import auth_service, sales_service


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
    def __init__(self, rows: list[dict] | None = None, rowcount: int = 0):
        self._rows = rows or []
        self.rowcount = rowcount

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


def _sample_user(
    *,
    user_id: int = 1,
    email: str = "exec@kopibara.id",
    name: str = "Owner Kopibara",
    avatar_url: str = "https://example.com/avatar.png",
    google_sub: str | None = "sub-exec-1",
    role: str = "executive",
    branch_id: str = "ALL",
    is_active: bool = True,
) -> dict:
    now = datetime(2026, 12, 14, 15, 0, tzinfo=timezone.utc)
    return {
        "id": user_id,
        "email": email,
        "name": name,
        "avatar_url": avatar_url,
        "google_sub": google_sub,
        "role": role,
        "branch_id": branch_id,
        "is_active": is_active,
        "created_by": "bootstrap",
        "last_login_at": now,
        "created_at": now,
        "updated_at": now,
    }


_TEST_AUTH_SETTINGS = {
    "GOOGLE_AUTH_ENABLED": True,
    "GOOGLE_CLIENT_ID": "test-google-client-id",
    "GOOGLE_CLIENT_SECRET": "test-google-client-secret",
    "GOOGLE_REDIRECT_URI": "",
    "AUTH_SESSION_SECRET": "test-session-secret-0123456789abcdef",
    "AUTH_SESSION_TTL_HOURS": 24,
    "API_KEY": "server-api-key-test",
}


class TestAuthAndUsers(unittest.IsolatedAsyncioTestCase):
    def tearDown(self):
        app.dependency_overrides.clear()

    def test_signed_tokens_pkce_and_expiry(self):
        secret = "unit-test-hmac-secret"
        token = auth_service.build_session_token(
            user_id=7,
            email="spv@kopibara.id",
            secret=secret,
            ttl_hours=24,
        )
        self.assertEqual(auth_service.verify_session_token(token, secret), (7, "spv@kopibara.id"))
        self.assertIsNone(auth_service.verify_session_token(token + "tamper", secret))
        self.assertIsNone(auth_service.verify_session_token(token, "wrong-secret"))

        expired = auth_service.sign_token(
            {"typ": "session", "uid": 7, "email": "spv@kopibara.id", "exp": int(time.time()) - 10},
            secret,
        )
        self.assertIsNone(auth_service.verify_session_token(expired, secret))

        verifier, challenge = auth_service.generate_pkce_pair()
        expected = (
            base64.urlsafe_b64encode(hashlib.sha256(verifier.encode("ascii")).digest())
            .rstrip(b"=")
            .decode("ascii")
        )
        self.assertEqual(challenge, expected)

        state_tok = auth_service.build_oauth_state_token("state-abc", verifier, secret)
        self.assertEqual(auth_service.verify_oauth_state_token(state_tok, secret), ("state-abc", verifier))

    def test_google_login_redirect_sets_pkce_and_state_cookie(self):
        db = _RecordingAsyncSession()
        client = _client_with_session(db)

        with patch.multiple(settings, **_TEST_AUTH_SETTINGS):
            res = client.get(
                "/api/v1/auth/google/login",
                headers={"Host": "localhost:8088"},
                follow_redirects=False,
            )
            self.assertEqual(res.status_code, 302)
            location = res.headers["location"]
            self.assertTrue(location.startswith("https://accounts.google.com/o/oauth2/v2/auth?"))
            qs = parse_qs(urlsplit(location).query)
            self.assertEqual(qs["client_id"], ["test-google-client-id"])
            self.assertEqual(qs["code_challenge_method"], ["S256"])
            self.assertEqual(
                qs["redirect_uri"],
                ["http://localhost:8088/api/v1/auth/google/callback"],
            )
            self.assertIn(settings.AUTH_STATE_COOKIE_NAME, res.cookies)

            untrusted = client.get(
                "/api/v1/auth/google/login",
                headers={"Host": "evil.example.com"},
                follow_redirects=False,
            )
            self.assertEqual(untrusted.status_code, 302)
            self.assertEqual(untrusted.headers["location"], "/?auth_error=oauth_failed")

    def test_resolve_redirect_uri_requires_env_for_production_host(self):
        from starlette.requests import Request

        def _make_request(host: str, proto: str = "https") -> Request:
            scope = {
                "type": "http",
                "scheme": proto,
                "server": (host.split(":")[0], 443 if proto == "https" else 80),
                "path": "/api/v1/auth/google/login",
                "headers": [
                    (b"host", host.encode("ascii")),
                    (b"x-forwarded-proto", proto.encode("ascii")),
                ],
            }
            return Request(scope)

        # Without DOMAIN or CORS_ORIGINS containing app.beesa.duckdns.org, it must NOT be trusted implicitly.
        with (
            patch.multiple(
                settings,
                GOOGLE_REDIRECT_URI="",
                CORS_ORIGINS=["http://localhost:8088"],
            ),
            patch.dict("os.environ", {"DOMAIN": ""}, clear=False),
        ):
            with self.assertRaises(ValueError):
                auth_service.resolve_redirect_uri(_make_request("app.beesa.duckdns.org"))

        # When DOMAIN or CORS_ORIGINS includes it, it IS trusted.
        with (
            patch.multiple(
                settings,
                GOOGLE_REDIRECT_URI="",
                CORS_ORIGINS=["https://app.custom-beesa.example"],
            ),
            patch.dict("os.environ", {"DOMAIN": "custom-beesa.example"}, clear=False),
        ):
            self.assertEqual(
                auth_service.resolve_redirect_uri(_make_request("app.custom-beesa.example")),
                "https://app.custom-beesa.example/api/v1/auth/google/callback",
            )

    def test_google_callback_error_cases_and_success_24h_cookie(self):
        db = _RecordingAsyncSession()
        client = _client_with_session(db)

        with patch.multiple(settings, **_TEST_AUTH_SETTINGS):
            # 1. Cancelled by user
            res_cancel = client.get(
                "/api/v1/auth/google/callback?error=access_denied",
                follow_redirects=False,
            )
            self.assertEqual(res_cancel.status_code, 302)
            self.assertEqual(res_cancel.headers["location"], "/?auth_error=cancelled")

            # 2. Bad / missing state cookie
            res_bad_state = client.get(
                "/api/v1/auth/google/callback?code=abc&state=xyz",
                follow_redirects=False,
            )
            self.assertEqual(res_bad_state.status_code, 302)
            self.assertEqual(res_bad_state.headers["location"], "/?auth_error=oauth_state")

            # Prepare valid state cookie via /login
            login_res = client.get(
                "/api/v1/auth/google/login",
                headers={"Host": "localhost:8088"},
                follow_redirects=False,
            )
            oauth_state = parse_qs(urlsplit(login_res.headers["location"]).query)["state"][0]
            state_cookie = login_res.cookies[settings.AUTH_STATE_COOKIE_NAME]

            # 3. Unregistered email
            with (
                patch.object(
                    auth_service,
                    "exchange_google_code_and_fetch_userinfo",
                    new=AsyncMock(
                        return_value={
                            "email": "stranger@gmail.com",
                            "sub": "sub-999",
                            "name": "Stranger",
                            "picture": "",
                        }
                    ),
                ),
                patch.object(
                    auth_service,
                    "complete_google_login",
                    new=AsyncMock(return_value=(None, "not_registered")),
                ),
            ):
                res_unreg = client.get(
                    f"/api/v1/auth/google/callback?code=ok&state={oauth_state}",
                    headers={"Host": "localhost:8088"},
                    cookies={settings.AUTH_STATE_COOKIE_NAME: state_cookie},
                    follow_redirects=False,
                )
                self.assertEqual(res_unreg.headers["location"], "/?auth_error=not_registered")

            # 4. Inactive user
            with (
                patch.object(
                    auth_service,
                    "exchange_google_code_and_fetch_userinfo",
                    new=AsyncMock(
                        return_value={
                            "email": "off@kopibara.id",
                            "sub": "sub-off",
                            "name": "Off",
                            "picture": "",
                        }
                    ),
                ),
                patch.object(
                    auth_service,
                    "complete_google_login",
                    new=AsyncMock(return_value=(None, "inactive")),
                ),
            ):
                res_inact = client.get(
                    f"/api/v1/auth/google/callback?code=ok&state={oauth_state}",
                    headers={"Host": "localhost:8088"},
                    cookies={settings.AUTH_STATE_COOKIE_NAME: state_cookie},
                    follow_redirects=False,
                )
                self.assertEqual(res_inact.headers["location"], "/?auth_error=inactive")

            # 5. google_sub mismatch
            with (
                patch.object(
                    auth_service,
                    "exchange_google_code_and_fetch_userinfo",
                    new=AsyncMock(
                        return_value={
                            "email": "exec@kopibara.id",
                            "sub": "sub-other",
                            "name": "Other",
                            "picture": "",
                        }
                    ),
                ),
                patch.object(
                    auth_service,
                    "complete_google_login",
                    new=AsyncMock(return_value=(None, "account_mismatch")),
                ),
            ):
                res_mismatch = client.get(
                    f"/api/v1/auth/google/callback?code=ok&state={oauth_state}",
                    headers={"Host": "localhost:8088"},
                    cookies={settings.AUTH_STATE_COOKIE_NAME: state_cookie},
                    follow_redirects=False,
                )
                self.assertEqual(res_mismatch.headers["location"], "/?auth_error=account_mismatch")

            # 6. Success -> sets 24h HttpOnly session cookie & redirects /
            active_exec = _sample_user(user_id=10, email="exec@kopibara.id")
            with (
                patch.object(
                    auth_service,
                    "exchange_google_code_and_fetch_userinfo",
                    new=AsyncMock(
                        return_value={
                            "email": "exec@kopibara.id",
                            "sub": "sub-exec-1",
                            "name": "Owner Kopibara",
                            "picture": "https://example.com/a.png",
                        }
                    ),
                ),
                patch.object(
                    auth_service,
                    "complete_google_login",
                    new=AsyncMock(return_value=(active_exec, None)),
                ),
            ):
                res_ok = client.get(
                    f"/api/v1/auth/google/callback?code=ok&state={oauth_state}",
                    headers={"Host": "localhost:8088"},
                    cookies={settings.AUTH_STATE_COOKIE_NAME: state_cookie},
                    follow_redirects=False,
                )
                self.assertEqual(res_ok.status_code, 302)
                self.assertEqual(res_ok.headers["location"], "/")
                set_cookie_headers = res_ok.headers.get_list("set-cookie")
                session_cookie_hdr = next(
                    h for h in set_cookie_headers if h.startswith(f"{settings.AUTH_COOKIE_NAME}=")
                )
                self.assertIn("HttpOnly", session_cookie_hdr)
                self.assertIn("Max-Age=86400", session_cookie_hdr)

    def test_auth_me_logout_and_rbac_header_spoof_prevention(self):
        op_user = _sample_user(
            user_id=22,
            email="op.bdg@kopibara.id",
            name="Operator Bandung",
            role="operator",
            branch_id="Bandung",
            is_active=True,
        )
        inactive_user = dict(op_user, is_active=False)

        def responder(sql: str, params):
            if "FROM APP.USERS WHERE ID" in sql.upper():
                uid = int((params or {}).get("id") or 0)
                if uid == 22:
                    return _FakeExecuteResult(rows=[op_user])
                if uid == 99:
                    return _FakeExecuteResult(rows=[inactive_user])
            return _FakeExecuteResult()

        db = _RecordingAsyncSession(responder=responder)
        client = _client_with_session(db)

        with patch.multiple(settings, **_TEST_AUTH_SETTINGS):
            # Unauthenticated /me returns 401 even with spoofed executive headers
            res_unauth = client.get(
                "/api/v1/auth/me",
                headers={"X-User-Scope": "executive", "X-Branch-Id": "ALL"},
            )
            self.assertEqual(res_unauth.status_code, 401)

            # Unauthenticated dashboard without cookie or valid API key returns 401
            self.assertEqual(
                client.get(
                    "/api/v1/dashboard/executive",
                    headers={"X-User-Scope": "executive", "X-Branch-Id": "ALL"},
                ).status_code,
                401,
            )

            # Valid session cookie for operator Bandung
            op_cookie = auth_service.build_session_token(
                22, "op.bdg@kopibara.id", settings.AUTH_SESSION_SECRET, 24
            )
            res_me = client.get(
                "/api/v1/auth/me",
                cookies={settings.AUTH_COOKIE_NAME: op_cookie},
            )
            self.assertEqual(res_me.status_code, 200)
            self.assertEqual(res_me.json()["user"]["role"], "operator")
            self.assertEqual(res_me.json()["user"]["branch_id"], "Bandung")

            # Spoofed executive header with operator session cookie MUST be ignored -> 403
            res_exec_dash = client.get(
                "/api/v1/dashboard/executive",
                headers={"X-User-Scope": "executive", "X-Branch-Id": "ALL"},
                cookies={settings.AUTH_COOKIE_NAME: op_cookie},
            )
            self.assertEqual(res_exec_dash.status_code, 403)

            res_users = client.get(
                "/api/v1/users",
                headers={"X-User-Scope": "executive", "X-Branch-Id": "ALL"},
                cookies={settings.AUTH_COOKIE_NAME: op_cookie},
            )
            self.assertEqual(res_users.status_code, 403)

            # Deactivated user session immediately gets 401
            inact_cookie = auth_service.build_session_token(
                99, "op.bdg@kopibara.id", settings.AUTH_SESSION_SECRET, 24
            )
            self.assertEqual(
                client.get(
                    "/api/v1/auth/me",
                    cookies={settings.AUTH_COOKIE_NAME: inact_cookie},
                ).status_code,
                401,
            )

            # Valid X-API-Key server-to-server fallback still works when GOOGLE_AUTH_ENABLED=True
            with patch.object(
                sales_service,
                "get_dashboard_data",
                new=AsyncMock(return_value={"scope": "executive", "branch_id": "ALL"}),
            ):
                res_s2s = client.get(
                    "/api/v1/dashboard/executive",
                    headers={
                        "X-API-Key": settings.API_KEY,
                        "X-User-Scope": "executive",
                        "X-Branch-Id": "ALL",
                    },
                )
                self.assertEqual(res_s2s.status_code, 200)

            # Logout clears cookie
            res_logout = client.post("/api/v1/auth/logout")
            self.assertEqual(res_logout.status_code, 200)
            self.assertTrue(res_logout.json()["ok"])
            self.assertIn(f"{settings.AUTH_COOKIE_NAME}=", res_logout.headers.get("set-cookie", ""))

    def test_approval_uses_verified_session_email(self):
        spv_user = _sample_user(
            user_id=31,
            email="spv.jkt@kopibara.id",
            name="SPV Jakarta",
            role="supervisor",
            branch_id="Jakarta",
            is_active=True,
        )

        def responder(sql: str, params):
            if "FROM APP.USERS WHERE ID" in sql.upper():
                return _FakeExecuteResult(rows=[spv_user])
            return _FakeExecuteResult()

        db = _RecordingAsyncSession(responder=responder)
        client = _client_with_session(db)

        with patch.multiple(settings, **_TEST_AUTH_SETTINGS):
            spv_cookie = auth_service.build_session_token(
                31, "spv.jkt@kopibara.id", settings.AUTH_SESSION_SECRET, 24
            )
            with (
                patch.object(
                    sales_service,
                    "get_submission_branch",
                    new=AsyncMock(return_value={"id": 401, "canonical_kota": "Jakarta"}),
                ),
                patch.object(
                    sales_service,
                    "update_approval_status",
                    new=AsyncMock(
                        return_value={
                            "id": 401,
                            "trx_id": "TRX-401",
                            "approval_status": "APPROVED",
                            "approved_by": "spv.jkt@kopibara.id",
                        }
                    ),
                ) as mock_update,
                patch.object(
                    approval_router,
                    "send_division_notification",
                    new=AsyncMock(return_value=(True, "n8n:200")),
                ),
            ):
                res = client.patch(
                    "/api/v1/approvals/401",
                    cookies={settings.AUTH_COOKIE_NAME: spv_cookie},
                    json={"approval_status": "APPROVED", "approved_by": "spoofed-someone"},
                )
                self.assertEqual(res.status_code, 200)
                sent_payload = mock_update.await_args.kwargs["payload"]
                self.assertEqual(sent_payload.approved_by, "spv.jkt@kopibara.id")

            with (
                patch.object(
                    sales_service,
                    "bulk_update_approval_status",
                    new=AsyncMock(
                        return_value={
                            "updated_count": 2,
                            "skipped_conflict_count": 0,
                            "approval_status": "APPROVED",
                            "message": "2 transaction(s) marked as APPROVED.",
                        }
                    ),
                ) as mock_bulk,
                patch.object(
                    approval_router,
                    "send_division_notification",
                    new=AsyncMock(return_value=(True, "n8n:200")),
                ),
            ):
                res_bulk = client.patch(
                    "/api/v1/approvals/bulk",
                    cookies={settings.AUTH_COOKIE_NAME: spv_cookie},
                    json={
                        "approval_status": "APPROVED",
                        "approved_by": "spoofed-someone",
                        "apply_to_all_pending": True,
                    },
                )
                self.assertEqual(res_bulk.status_code, 200)
                bulk_payload = mock_bulk.await_args.kwargs["payload"]
                self.assertEqual(bulk_payload.approved_by, "spv.jkt@kopibara.id")

    def test_users_crud_and_anti_lockout_guards(self):
        exec_user = _sample_user(user_id=1, email="owner@kopibara.id", role="executive", branch_id="ALL")
        spv_user = _sample_user(user_id=2, email="spv@kopibara.id", role="supervisor", branch_id="Jakarta")
        users_store = {1: dict(exec_user), 2: dict(spv_user)}
        next_id = [3]

        def responder(sql: str, params):
            upper = sql.upper()
            p = params or {}
            if "SELECT COUNT(*) AS CNT" in upper:
                cnt = sum(
                    1 for u in users_store.values() if u["role"] == "executive" and u["is_active"]
                )
                return _FakeExecuteResult(rows=[{"cnt": cnt}])
            if "FROM APP.USERS WHERE ID" in upper:
                row = users_store.get(int(p["id"]))
                return _FakeExecuteResult(rows=[row] if row else [])
            if "LOWER(TRIM(EMAIL)) = :EMAIL" in upper:
                target = str(p["email"]).strip().lower()
                matches = [u for u in users_store.values() if u["email"].lower() == target]
                return _FakeExecuteResult(rows=matches)
            if "FROM APP.USERS" in upper and "ORDER BY" in upper:
                return _FakeExecuteResult(rows=list(users_store.values()))
            if "INSERT INTO APP.USERS" in upper:
                uid = next_id[0]
                next_id[0] += 1
                created = _sample_user(
                    user_id=uid,
                    email=p["email"],
                    name=p["name"],
                    role=p["role"],
                    branch_id=p["branch_id"],
                )
                created["created_by"] = p["created_by"]
                users_store[uid] = created
                return _FakeExecuteResult(rows=[created])
            if "UPDATE APP.USERS" in upper:
                uid = int(p["id"])
                u = dict(users_store[uid])
                u["name"] = p["name"]
                u["role"] = p["role"]
                u["branch_id"] = p["branch_id"]
                u["is_active"] = p["is_active"]
                users_store[uid] = u
                return _FakeExecuteResult(rows=[u])
            if "DELETE FROM APP.USERS" in upper:
                users_store.pop(int(p["id"]), None)
                return _FakeExecuteResult()
            return _FakeExecuteResult()

        db = _RecordingAsyncSession(responder=responder)
        client = _client_with_session(db)

        with patch.multiple(settings, **_TEST_AUTH_SETTINGS):
            exec_cookie = auth_service.build_session_token(
                1, "owner@kopibara.id", settings.AUTH_SESSION_SECRET, 24
            )
            spv_cookie = auth_service.build_session_token(
                2, "spv@kopibara.id", settings.AUTH_SESSION_SECRET, 24
            )

            # Non-executive denied 403
            self.assertEqual(
                client.get("/api/v1/users", cookies={settings.AUTH_COOKIE_NAME: spv_cookie}).status_code,
                403,
            )

            # List works for executive
            res_list = client.get("/api/v1/users", cookies={settings.AUTH_COOKIE_NAME: exec_cookie})
            self.assertEqual(res_list.status_code, 200)
            self.assertEqual(res_list.json()["total"], 2)

            # Invalid branch for non-executive -> 400
            res_bad_branch = client.post(
                "/api/v1/users",
                cookies={settings.AUTH_COOKIE_NAME: exec_cookie},
                json={"email": "new@kopibara.id", "role": "operator", "branch_id": "ALL"},
            )
            self.assertEqual(res_bad_branch.status_code, 400)

            # Create user -> 201
            res_create = client.post(
                "/api/v1/users",
                cookies={settings.AUTH_COOKIE_NAME: exec_cookie},
                json={"email": "Op.Mdn@kopibara.id", "name": "Op Medan", "role": "operator", "branch_id": "Medan"},
            )
            self.assertEqual(res_create.status_code, 201)
            created = res_create.json()
            self.assertEqual(created["email"], "op.mdn@kopibara.id")
            self.assertEqual(created["created_by"], "owner@kopibara.id")

            # Duplicate email -> 409
            res_dup = client.post(
                "/api/v1/users",
                cookies={settings.AUTH_COOKIE_NAME: exec_cookie},
                json={"email": "op.mdn@kopibara.id", "role": "operator", "branch_id": "Medan"},
            )
            self.assertEqual(res_dup.status_code, 409)

            # Self-deactivation -> 400
            self.assertEqual(
                client.patch(
                    "/api/v1/users/1",
                    cookies={settings.AUTH_COOKIE_NAME: exec_cookie},
                    json={"is_active": False},
                ).status_code,
                400,
            )

            # Demoting last active executive -> 400
            self.assertEqual(
                client.patch(
                    "/api/v1/users/1",
                    cookies={settings.AUTH_COOKIE_NAME: exec_cookie},
                    json={"role": "supervisor", "branch_id": "Jakarta"},
                ).status_code,
                400,
            )

            # Self-deletion -> 400
            self.assertEqual(
                client.delete(
                    "/api/v1/users/1",
                    cookies={settings.AUTH_COOKIE_NAME: exec_cookie},
                ).status_code,
                400,
            )

            # Patch & delete other user -> 200
            res_patch = client.patch(
                f"/api/v1/users/{created['id']}",
                cookies={settings.AUTH_COOKIE_NAME: exec_cookie},
                json={"role": "supervisor", "branch_id": "Surabaya"},
            )
            self.assertEqual(res_patch.status_code, 200)
            self.assertEqual(res_patch.json()["branch_id"], "Surabaya")

            res_del = client.delete(
                f"/api/v1/users/{created['id']}",
                cookies={settings.AUTH_COOKIE_NAME: exec_cookie},
            )
            self.assertEqual(res_del.status_code, 200)
            self.assertTrue(res_del.json()["ok"])

    def test_migration_and_initial_tables_define_app_users_and_grants(self):
        repo_root = _find_repo_root()
        if repo_root is None:
            self.skipTest("Repo root artifacts not present in container")

        mig = (
            repo_root / "vm2-app-plane/postgres/migrations/2026-12-14_add_app_users.sql"
        ).read_text(encoding="utf-8")
        init = (
            repo_root / "vm2-app-plane/postgres/init/03_initial_tables.sql"
        ).read_text(encoding="utf-8")

        for sql in (mig, init):
            self.assertIn("CREATE TABLE IF NOT EXISTS app.users", sql)
            self.assertIn("uq_app_users_lower_email", sql)
            self.assertIn("chk_app_users_role_branch", sql)
            self.assertIn("REVOKE ALL ON TABLE app.users FROM PUBLIC, role_airflow, role_readonly_mart", sql)
            self.assertIn("GRANT SELECT, INSERT, UPDATE, DELETE ON TABLE app.users TO role_fastapi", sql)
            self.assertIn("GRANT USAGE, SELECT ON SEQUENCE app.users_id_seq TO role_fastapi", sql)

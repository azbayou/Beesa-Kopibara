"""Google OAuth2 (Authorization Code + PKCE), HMAC session cookies, and app.users RBAC CRUD."""

from __future__ import annotations

import base64
import hashlib
import hmac
import json
import os
import re
import secrets
import time
from typing import Any
from urllib.parse import urlencode, urlsplit

from fastapi import Request
import httpx
from sqlalchemy import text
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import settings
from app.core.security import ALLOWED_SCOPES, normalize_city

VALID_NON_EXEC_BRANCHES: frozenset[str] = frozenset(
    {"Jakarta", "Bandung", "Surabaya", "Medan", "Makassar"}
)

GOOGLE_AUTH_URI = "https://accounts.google.com/o/oauth2/v2/auth"
GOOGLE_TOKEN_URI = "https://oauth2.googleapis.com/token"
GOOGLE_USERINFO_URI = "https://openidconnect.googleapis.com/v1/userinfo"

_EMAIL_RE = re.compile(r"^[^@\s]+@[^@\s]+\.[^@\s]+$")

_USER_SELECT_COLUMNS = """
    id, email, name, avatar_url, google_sub, role, branch_id,
    is_active, created_by, last_login_at, created_at, updated_at
"""


class DuplicateUserError(ValueError):
    """Raised when attempting to register an email that already exists in app.users."""


class UserNotFoundError(LookupError):
    """Raised when a target user ID does not exist in app.users."""


def _b64url_encode(data: bytes) -> str:
    return base64.urlsafe_b64encode(data).rstrip(b"=").decode("ascii")


def _b64url_decode(encoded: str) -> bytes:
    padding = "=" * (-len(encoded) % 4)
    return base64.urlsafe_b64decode((encoded + padding).encode("ascii"))


def sign_token(payload: dict[str, Any], secret: str) -> str:
    """Create an HMAC-SHA256 signed URL-safe token."""
    clean_secret = secret.strip()
    if not clean_secret:
        raise ValueError("AUTH_SESSION_SECRET must be configured.")
    body_bytes = json.dumps(payload, separators=(",", ":"), sort_keys=True).encode("utf-8")
    body_b64 = _b64url_encode(body_bytes)
    sig_bytes = hmac.new(
        clean_secret.encode("utf-8"),
        body_b64.encode("ascii"),
        hashlib.sha256,
    ).digest()
    return f"{body_b64}.{_b64url_encode(sig_bytes)}"


def verify_token(token: str, secret: str) -> dict[str, Any] | None:
    """Verify HMAC-SHA256 signature and expiration; return payload dict or None."""
    clean_secret = secret.strip()
    if not token or not clean_secret or "." not in token:
        return None
    parts = token.split(".")
    if len(parts) != 2:
        return None
    body_b64, sig_b64 = parts
    if not body_b64 or not sig_b64:
        return None

    expected_sig_bytes = hmac.new(
        clean_secret.encode("utf-8"),
        body_b64.encode("ascii"),
        hashlib.sha256,
    ).digest()
    expected_sig_b64 = _b64url_encode(expected_sig_bytes)
    if not hmac.compare_digest(sig_b64, expected_sig_b64):
        return None

    try:
        payload = json.loads(_b64url_decode(body_b64).decode("utf-8"))
    except Exception:
        return None

    if not isinstance(payload, dict):
        return None
    exp = payload.get("exp")
    if isinstance(exp, bool) or not isinstance(exp, (int, float)):
        return None
    if exp <= time.time():
        return None
    return payload


def generate_pkce_pair() -> tuple[str, str]:
    """Generate RFC 7636 S256 (code_verifier, code_challenge) pair."""
    code_verifier = secrets.token_urlsafe(48)
    digest = hashlib.sha256(code_verifier.encode("ascii")).digest()
    return code_verifier, _b64url_encode(digest)


def build_session_token(
    user_id: int,
    email: str,
    secret: str,
    ttl_hours: int,
) -> str:
    """Build a signed session token for an authenticated user."""
    now = int(time.time())
    ttl_seconds = max(1, int(ttl_hours)) * 3600
    return sign_token(
        {
            "typ": "session",
            "uid": int(user_id),
            "email": email,
            "iat": now,
            "exp": now + ttl_seconds,
        },
        secret,
    )


def verify_session_token(token: str, secret: str) -> tuple[int, str] | None:
    """Return (user_id, email) if token is a valid active session token."""
    payload = verify_token(token, secret)
    if not payload or payload.get("typ") != "session":
        return None
    uid = payload.get("uid")
    email = payload.get("email")
    if isinstance(uid, bool) or not isinstance(uid, int) or uid <= 0:
        return None
    if not isinstance(email, str) or not email.strip():
        return None
    return uid, email.strip().lower()


def build_oauth_state_token(
    state: str,
    code_verifier: str,
    secret: str,
    ttl_seconds: int = 600,
) -> str:
    """Build a short-lived signed cookie token holding OAuth state + PKCE code_verifier."""
    now = int(time.time())
    return sign_token(
        {
            "typ": "oauth_state",
            "state": state,
            "cv": code_verifier,
            "iat": now,
            "exp": now + max(60, int(ttl_seconds)),
        },
        secret,
    )


def verify_oauth_state_token(token: str, secret: str) -> tuple[str, str] | None:
    """Return (state, code_verifier) from a valid signed OAuth state token."""
    payload = verify_token(token, secret)
    if not payload or payload.get("typ") != "oauth_state":
        return None
    state = payload.get("state")
    code_verifier = payload.get("cv")
    if not isinstance(state, str) or not state or not isinstance(code_verifier, str) or not code_verifier:
        return None
    return state, code_verifier


def is_https_request(request: Request) -> bool:
    """Detect whether the external client request arrived over HTTPS."""
    forwarded_proto = (
        (request.headers.get("x-forwarded-proto") or "")
        .split(",")[0]
        .strip()
        .lower()
    )
    if forwarded_proto:
        return forwarded_proto == "https"
    return request.url.scheme.lower() == "https"


def resolve_redirect_uri(request: Request) -> str:
    """Resolve and validate the Google OAuth callback URL for local or production origins."""
    configured = settings.GOOGLE_REDIRECT_URI.strip()
    if configured:
        return configured

    raw_host = (
        request.headers.get("x-forwarded-host")
        or request.headers.get("host")
        or request.url.netloc
        or ""
    )
    host = raw_host.split(",")[0].strip()
    if not host:
        raise ValueError("Cannot determine request host for OAuth redirect URI.")

    scheme = "https" if is_https_request(request) else "http"
    parsed = urlsplit(f"{scheme}://{host}")
    hostname = (parsed.hostname or "").lower()

    trusted_hosts = {"localhost", "127.0.0.1"}
    domain_env = os.getenv("DOMAIN", "").strip().lower()
    if domain_env and domain_env != "localhost":
        trusted_hosts.add(domain_env)
        trusted_hosts.add(f"app.{domain_env}")

    trusted_origins: set[tuple[str, str]] = set()
    for origin in settings.CORS_ORIGINS:
        cleaned = origin.strip()
        if not cleaned or cleaned == "*":
            continue
        parsed_origin = urlsplit(cleaned)
        if parsed_origin.scheme and parsed_origin.netloc:
            trusted_origins.add((parsed_origin.scheme.lower(), parsed_origin.netloc.lower()))
        if parsed_origin.hostname:
            trusted_hosts.add(parsed_origin.hostname.lower())

    if (scheme, host.lower()) not in trusted_origins and hostname not in trusted_hosts:
        raise ValueError(f"Untrusted OAuth redirect host '{host}'.")

    return f"{scheme}://{host}/api/v1/auth/google/callback"


def build_google_authorize_url(
    redirect_uri: str,
    state: str,
    code_challenge: str,
) -> str:
    """Construct the Google OAuth2 authorization URL with PKCE S256."""
    query = urlencode(
        {
            "client_id": settings.GOOGLE_CLIENT_ID.strip(),
            "redirect_uri": redirect_uri,
            "response_type": "code",
            "scope": "openid email profile",
            "state": state,
            "code_challenge": code_challenge,
            "code_challenge_method": "S256",
            "prompt": "select_account",
        }
    )
    return f"{GOOGLE_AUTH_URI}?{query}"


async def exchange_google_code_and_fetch_userinfo(
    code: str,
    code_verifier: str,
    redirect_uri: str,
) -> dict[str, Any]:
    """Exchange OAuth authorization code for tokens and return verified Google userinfo."""
    async with httpx.AsyncClient(timeout=15.0) as client:
        token_resp = await client.post(
            GOOGLE_TOKEN_URI,
            data={
                "client_id": settings.GOOGLE_CLIENT_ID.strip(),
                "client_secret": settings.GOOGLE_CLIENT_SECRET.strip(),
                "code": code,
                "code_verifier": code_verifier,
                "grant_type": "authorization_code",
                "redirect_uri": redirect_uri,
            },
        )
        if token_resp.status_code != 200:
            raise ValueError(f"Google token exchange failed ({token_resp.status_code}).")
        token_data = token_resp.json()
        access_token = str(token_data.get("access_token") or "").strip()
        if not access_token:
            raise ValueError("Google token response missing access_token.")

        user_resp = await client.get(
            GOOGLE_USERINFO_URI,
            headers={"Authorization": f"Bearer {access_token}"},
        )
        if user_resp.status_code != 200:
            raise ValueError(f"Google userinfo request failed ({user_resp.status_code}).")
        info = user_resp.json()

    email = str(info.get("email") or "").strip().lower()
    sub = str(info.get("sub") or "").strip()
    if info.get("email_verified") is not True or not email or not sub:
        raise ValueError("Google account email is not verified.")

    return {
        "email": email,
        "sub": sub,
        "name": str(info.get("name") or "").strip(),
        "picture": str(info.get("picture") or "").strip(),
    }


def normalize_email(email: str) -> str:
    """Normalize and validate an email address."""
    cleaned = (email or "").strip().lower()
    if not cleaned or len(cleaned) > 254 or not _EMAIL_RE.match(cleaned):
        raise ValueError("Format email tidak valid.")
    return cleaned


def validate_role_and_branch(role: str, branch_id: str | None) -> tuple[str, str]:
    """Validate RBAC role + canonical branch pair."""
    norm_role = (role or "").strip().lower()
    if norm_role not in ALLOWED_SCOPES:
        raise ValueError(
            f"Peran '{role}' tidak valid. Harus salah satu dari: {', '.join(sorted(ALLOWED_SCOPES))}."
        )
    if norm_role == "executive":
        return "executive", "ALL"

    norm_branch = normalize_city(branch_id or "")
    if norm_branch not in VALID_NON_EXEC_BRANCHES:
        raise ValueError(
            f"Cabang '{branch_id or ''}' tidak valid untuk peran non-eksekutif. "
            f"Pilih salah satu: {', '.join(sorted(VALID_NON_EXEC_BRANCHES))}."
        )
    return norm_role, norm_branch


async def bootstrap_executive_users(db: AsyncSession) -> int:
    """Idempotently seed initial executive emails from AUTH_BOOTSTRAP_EXECUTIVE_EMAILS."""
    raw_emails = settings.AUTH_BOOTSTRAP_EXECUTIVE_EMAILS.strip()
    if not raw_emails:
        return 0

    emails: list[str] = []
    seen: set[str] = set()
    for part in raw_emails.split(","):
        cleaned = part.strip().lower()
        if not cleaned or cleaned in seen:
            continue
        if not _EMAIL_RE.match(cleaned):
            continue
        seen.add(cleaned)
        emails.append(cleaned)

    if not emails:
        return 0

    inserted = 0
    for email in emails:
        res = await db.execute(
            text(
                """
                INSERT INTO app.users (email, name, role, branch_id, is_active, created_by)
                VALUES (:email, '', 'executive', 'ALL', true, 'bootstrap')
                ON CONFLICT (LOWER(TRIM(email))) DO NOTHING
                """
            ),
            {"email": email},
        )
        inserted += int(res.rowcount or 0)
    await db.commit()
    return inserted


async def get_user_by_id(db: AsyncSession, user_id: int) -> dict[str, Any] | None:
    """Fetch a user row from app.users by primary key ID."""
    result = await db.execute(
        text(f"SELECT {_USER_SELECT_COLUMNS} FROM app.users WHERE id = :id"),
        {"id": int(user_id)},
    )
    row = result.mappings().first()
    return dict(row) if row else None


async def get_user_by_email(db: AsyncSession, email: str) -> dict[str, Any] | None:
    """Fetch a user row from app.users by normalized email."""
    cleaned = email.strip().lower()
    result = await db.execute(
        text(
            f"SELECT {_USER_SELECT_COLUMNS} FROM app.users "
            "WHERE LOWER(TRIM(email)) = :email"
        ),
        {"email": cleaned},
    )
    row = result.mappings().first()
    return dict(row) if row else None


async def complete_google_login(
    db: AsyncSession,
    *,
    email: str,
    google_sub: str,
    name: str,
    avatar_url: str,
) -> tuple[dict[str, Any] | None, str | None]:
    """Verify user allowlist status, bind google_sub, and update login metadata."""
    user = await get_user_by_email(db, email)
    if not user:
        return None, "not_registered"
    if not bool(user.get("is_active")):
        return None, "inactive"

    existing_sub = str(user.get("google_sub") or "").strip()
    if existing_sub and existing_sub != google_sub:
        return None, "account_mismatch"

    next_name = name.strip() or str(user.get("name") or "").strip()
    next_avatar = avatar_url.strip() or str(user.get("avatar_url") or "").strip()

    result = await db.execute(
        text(
            f"""
            UPDATE app.users
            SET google_sub = :google_sub,
                name = :name,
                avatar_url = :avatar_url,
                last_login_at = now(),
                updated_at = now()
            WHERE id = :id
            RETURNING {_USER_SELECT_COLUMNS}
            """
        ),
        {
            "id": user["id"],
            "google_sub": google_sub,
            "name": next_name,
            "avatar_url": next_avatar,
        },
    )
    updated = result.mappings().first()
    await db.commit()
    return (dict(updated) if updated else None), None


async def list_users(db: AsyncSession) -> list[dict[str, Any]]:
    """List all registered Beesa Control Center users."""
    result = await db.execute(
        text(
            f"""
            SELECT {_USER_SELECT_COLUMNS}
            FROM app.users
            ORDER BY is_active DESC, role ASC, LOWER(email) ASC
            """
        )
    )
    return [dict(row) for row in result.mappings().all()]


async def _count_active_executives(db: AsyncSession) -> int:
    result = await db.execute(
        text(
            """
            SELECT COUNT(*) AS cnt
            FROM app.users
            WHERE role = 'executive' AND is_active = true
            """
        )
    )
    row = result.mappings().first()
    return int(row["cnt"]) if row else 0


async def create_user(
    db: AsyncSession,
    *,
    email: str,
    name: str = "",
    role: str,
    branch_id: str,
    created_by: str | None = None,
) -> dict[str, Any]:
    """Create a new allowlisted user in app.users."""
    norm_email = normalize_email(email)
    norm_role, norm_branch = validate_role_and_branch(role, branch_id)
    clean_name = (name or "").strip()

    existing = await get_user_by_email(db, norm_email)
    if existing:
        raise DuplicateUserError(f"Email '{norm_email}' sudah terdaftar.")

    try:
        result = await db.execute(
            text(
                f"""
                INSERT INTO app.users (email, name, role, branch_id, is_active, created_by)
                VALUES (:email, :name, :role, :branch_id, true, :created_by)
                RETURNING {_USER_SELECT_COLUMNS}
                """
            ),
            {
                "email": norm_email,
                "name": clean_name,
                "role": norm_role,
                "branch_id": norm_branch,
                "created_by": created_by,
            },
        )
        created = result.mappings().one()
        await db.commit()
        return dict(created)
    except IntegrityError as exc:
        await db.rollback()
        raise DuplicateUserError(f"Email '{norm_email}' sudah terdaftar.") from exc


async def update_user(
    db: AsyncSession,
    *,
    user_id: int,
    actor_user_id: int | None,
    name: str | None = None,
    role: str | None = None,
    branch_id: str | None = None,
    is_active: bool | None = None,
) -> dict[str, Any]:
    """Update a user's name, role, branch, or active state with anti-lockout guards."""
    existing = await get_user_by_id(db, user_id)
    if not existing:
        raise UserNotFoundError(f"Pengguna id {user_id} tidak ditemukan.")

    if actor_user_id is not None and actor_user_id == user_id and is_active is False:
        raise ValueError("Anda tidak dapat menonaktifkan akun sendiri.")

    target_role_raw = existing["role"] if role is None else role.strip().lower()
    if target_role_raw == "executive":
        target_branch_raw = "ALL"
    elif branch_id is not None:
        target_branch_raw = branch_id
    elif existing["role"] == "executive":
        raise ValueError("Peran non-eksekutif wajib memilih cabang konkret.")
    else:
        target_branch_raw = existing["branch_id"]

    final_role, final_branch = validate_role_and_branch(target_role_raw, target_branch_raw)
    final_active = bool(existing["is_active"]) if is_active is None else bool(is_active)
    final_name = str(existing.get("name") or "") if name is None else name.strip()

    was_active_exec = existing["role"] == "executive" and bool(existing["is_active"])
    will_be_active_exec = final_role == "executive" and final_active
    if was_active_exec and not will_be_active_exec:
        if await _count_active_executives(db) <= 1:
            raise ValueError(
                "Tidak dapat menonaktifkan atau mengubah peran Eksekutif aktif terakhir."
            )

    result = await db.execute(
        text(
            f"""
            UPDATE app.users
            SET name = :name,
                role = :role,
                branch_id = :branch_id,
                is_active = :is_active,
                updated_at = now()
            WHERE id = :id
            RETURNING {_USER_SELECT_COLUMNS}
            """
        ),
        {
            "id": user_id,
            "name": final_name,
            "role": final_role,
            "branch_id": final_branch,
            "is_active": final_active,
        },
    )
    updated = result.mappings().one()
    await db.commit()
    return dict(updated)


async def delete_user(
    db: AsyncSession,
    *,
    user_id: int,
    actor_user_id: int | None,
) -> None:
    """Delete a user from app.users with anti-lockout guards."""
    existing = await get_user_by_id(db, user_id)
    if not existing:
        raise UserNotFoundError(f"Pengguna id {user_id} tidak ditemukan.")

    if actor_user_id is not None and actor_user_id == user_id:
        raise ValueError("Anda tidak dapat menghapus akun sendiri.")

    if existing["role"] == "executive" and bool(existing["is_active"]):
        if await _count_active_executives(db) <= 1:
            raise ValueError("Tidak dapat menghapus Eksekutif aktif terakhir.")

    await db.execute(text("DELETE FROM app.users WHERE id = :id"), {"id": user_id})
    await db.commit()

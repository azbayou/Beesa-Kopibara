"""Google OAuth2 login, callback, session status, and logout endpoints."""

from __future__ import annotations

import logging
import secrets
from typing import Any

from fastapi import APIRouter, Depends, HTTPException, Query, Request, status
from fastapi.responses import RedirectResponse
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import settings
from app.core.database import get_db
from app.core.security import get_authenticated_session_user
from app.services import auth_service

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/api/v1/auth", tags=["Auth"])


def _google_auth_configured() -> bool:
    return bool(
        settings.GOOGLE_AUTH_ENABLED
        and settings.GOOGLE_CLIENT_ID.strip()
        and settings.GOOGLE_CLIENT_SECRET.strip()
        and settings.AUTH_SESSION_SECRET.strip()
    )


def _clear_state_cookie(response: RedirectResponse, request: Request) -> None:
    response.delete_cookie(
        key=settings.AUTH_STATE_COOKIE_NAME,
        path="/api/v1/auth",
        httponly=True,
        samesite="lax",
        secure=auth_service.is_https_request(request),
    )


@router.get("/google/login")
async def google_login(request: Request) -> RedirectResponse:
    """Initiate Google OAuth2 Authorization Code + PKCE flow."""
    if not _google_auth_configured():
        return RedirectResponse(
            url="/?auth_error=not_configured",
            status_code=status.HTTP_302_FOUND,
        )

    try:
        redirect_uri = auth_service.resolve_redirect_uri(request)
    except ValueError as exc:
        logger.warning("Rejected OAuth login host: %s", exc)
        return RedirectResponse(
            url="/?auth_error=oauth_failed",
            status_code=status.HTTP_302_FOUND,
        )

    state = secrets.token_urlsafe(32)
    code_verifier, code_challenge = auth_service.generate_pkce_pair()
    state_token = auth_service.build_oauth_state_token(
        state=state,
        code_verifier=code_verifier,
        secret=settings.AUTH_SESSION_SECRET,
    )
    authorize_url = auth_service.build_google_authorize_url(
        redirect_uri=redirect_uri,
        state=state,
        code_challenge=code_challenge,
    )

    response = RedirectResponse(url=authorize_url, status_code=status.HTTP_302_FOUND)
    response.set_cookie(
        key=settings.AUTH_STATE_COOKIE_NAME,
        value=state_token,
        httponly=True,
        samesite="lax",
        secure=auth_service.is_https_request(request),
        max_age=600,
        path="/api/v1/auth",
    )
    return response


@router.get("/google/callback")
async def google_callback(
    request: Request,
    code: str | None = Query(default=None),
    state: str | None = Query(default=None),
    error: str | None = Query(default=None),
    db: AsyncSession = Depends(get_db),
) -> RedirectResponse:
    """Validate OAuth state, exchange code with Google, enforce allowlist, set HttpOnly session."""

    def error_redirect(err_code: str) -> RedirectResponse:
        resp = RedirectResponse(
            url=f"/?auth_error={err_code}",
            status_code=status.HTTP_302_FOUND,
        )
        _clear_state_cookie(resp, request)
        return resp

    if not _google_auth_configured():
        return error_redirect("not_configured")

    if error:
        return error_redirect("cancelled")

    if not code or not state:
        return error_redirect("oauth_failed")

    state_cookie = request.cookies.get(settings.AUTH_STATE_COOKIE_NAME) or ""
    parsed_state = auth_service.verify_oauth_state_token(
        state_cookie,
        settings.AUTH_SESSION_SECRET,
    )
    if not parsed_state:
        return error_redirect("oauth_state")

    expected_state, code_verifier = parsed_state
    if not secrets.compare_digest(state, expected_state):
        return error_redirect("oauth_state")

    try:
        redirect_uri = auth_service.resolve_redirect_uri(request)
        userinfo = await auth_service.exchange_google_code_and_fetch_userinfo(
            code=code,
            code_verifier=code_verifier,
            redirect_uri=redirect_uri,
        )
    except Exception as exc:
        logger.warning("Google OAuth callback exchange failed: %s", exc)
        return error_redirect("oauth_failed")

    user, allowlist_err = await auth_service.complete_google_login(
        db,
        email=userinfo["email"],
        google_sub=userinfo["sub"],
        name=userinfo["name"],
        avatar_url=userinfo["picture"],
    )
    if allowlist_err or not user:
        return error_redirect(allowlist_err or "not_registered")

    session_token = auth_service.build_session_token(
        user_id=int(user["id"]),
        email=str(user["email"]),
        secret=settings.AUTH_SESSION_SECRET,
        ttl_hours=settings.AUTH_SESSION_TTL_HOURS,
    )
    response = RedirectResponse(url="/", status_code=status.HTTP_302_FOUND)
    _clear_state_cookie(response, request)
    response.set_cookie(
        key=settings.AUTH_COOKIE_NAME,
        value=session_token,
        httponly=True,
        samesite="lax",
        secure=auth_service.is_https_request(request),
        max_age=max(1, int(settings.AUTH_SESSION_TTL_HOURS)) * 3600,
        path="/",
    )
    return response


@router.get("/me")
async def auth_me(
    request: Request,
    db: AsyncSession = Depends(get_db),
) -> dict[str, Any]:
    """Return the authenticated user's profile and RBAC role/branch."""
    session_user = await get_authenticated_session_user(request, db)
    if session_user is not None:
        return {
            "authenticated": True,
            "auth_enabled": settings.GOOGLE_AUTH_ENABLED,
            "user": {
                "id": int(session_user["id"]),
                "email": session_user["email"],
                "name": session_user.get("name") or "",
                "avatar_url": session_user.get("avatar_url") or "",
                "role": session_user["role"],
                "branch_id": session_user["branch_id"],
                "last_login_at": session_user.get("last_login_at"),
            },
        }

    if not settings.GOOGLE_AUTH_ENABLED:
        return {
            "authenticated": True,
            "auth_enabled": False,
            "user": {
                "id": 0,
                "email": "dev@local",
                "name": "Mode Pengembangan",
                "avatar_url": "",
                "role": "executive",
                "branch_id": "ALL",
                "last_login_at": None,
            },
        }

    raise HTTPException(
        status_code=status.HTTP_401_UNAUTHORIZED,
        detail="Belum login.",
    )


@router.post("/logout")
async def logout(request: Request) -> dict[str, bool]:
    """Clear the HttpOnly session cookie."""
    from fastapi.responses import JSONResponse

    response = JSONResponse(content={"ok": True})
    response.delete_cookie(
        key=settings.AUTH_COOKIE_NAME,
        path="/",
        httponly=True,
        samesite="lax",
        secure=auth_service.is_https_request(request),
    )
    return response  # type: ignore[return-value]

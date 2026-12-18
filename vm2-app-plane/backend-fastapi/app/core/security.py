import secrets
from typing import Any, Literal

from fastapi import Depends, Header, HTTPException, Request, status
from pydantic import BaseModel
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import settings
from app.core.database import get_db

UserRole = Literal["executive", "supervisor", "regional", "operator"]

ALLOWED_SCOPES: frozenset[str] = frozenset(
    {"executive", "supervisor", "regional", "operator"}
)

CANONICAL_BRANCHES: dict[str, str] = {
    "all": "ALL",
    "jakarta": "Jakarta",
    "jkt": "Jakarta",
    "bandung": "Bandung",
    "bdg": "Bandung",
    "surabaya": "Surabaya",
    "sby": "Surabaya",
    "medan": "Medan",
    "makassar": "Makassar",
    "mks": "Makassar",
}


def normalize_city(value: str) -> str:
    """Normalize a city or alias string to its canonical branch name when known."""
    cleaned = value.strip()
    if not cleaned:
        return ""
    return CANONICAL_BRANCHES.get(cleaned.lower(), cleaned)


class UserScope(BaseModel):
    """Caller RBAC identity & branch scope resolved from Google session or server API key."""

    scope: UserRole = "executive"
    branch_id: str = "ALL"
    user_id: int | None = None
    email: str | None = None
    name: str | None = None
    avatar_url: str | None = None
    auth_source: Literal["session", "api_key", "dev_header"] = "dev_header"

    @property
    def is_executive(self) -> bool:
        return self.scope == "executive"

    @property
    def is_all_branches(self) -> bool:
        """Return True only if the caller is an executive (unrestricted across branches)."""
        return self.is_executive

    @property
    def effective_branch(self) -> str | None:
        """Return the branch filter to inject into SQL, or None for all branches."""
        if self.is_all_branches:
            return None
        return self.branch_id

    @property
    def can_ingest(self) -> bool:
        """Ingest allowed for operator, supervisor, and executive (denied for regional)."""
        return self.scope in {"operator", "supervisor", "executive"}

    @property
    def can_view_approvals(self) -> bool:
        """Approval queue read allowed for executive, supervisor, operator (denied for regional)."""
        return self.scope in {"executive", "supervisor", "operator"}

    @property
    def can_approve(self) -> bool:
        """Approve/Reject allowed ONLY for supervisor (branch-scoped) and executive."""
        return self.scope in {"executive", "supervisor"}

    def matches_branch(self, kota: str) -> bool:
        """Return True if the target city is allowed under this user's branch scope."""
        if self.effective_branch is None:
            return True
        return normalize_city(kota).lower() == normalize_city(self.effective_branch).lower()


async def verify_api_key(
    x_api_key: str | None = Header(default=None, alias="X-API-Key"),
) -> None:
    """Validate optional X-API-Key header when settings.API_KEY is configured."""
    configured_key = settings.API_KEY.strip()
    if not configured_key:
        return
    if not x_api_key or not secrets.compare_digest(x_api_key.strip(), configured_key):
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Missing or invalid X-API-Key header.",
        )


def _parse_header_scope(x_user_scope: str, x_branch_id: str) -> tuple[UserRole, str]:
    normalized_scope = x_user_scope.strip().lower()
    if normalized_scope not in ALLOWED_SCOPES:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=(
                f"Invalid X-User-Scope '{x_user_scope}'. "
                f"Must be one of: {', '.join(sorted(ALLOWED_SCOPES))}."
            ),
        )

    raw_branch = x_branch_id.strip()
    if normalized_scope == "executive":
        normalized_branch = "ALL"
    else:
        normalized_branch = normalize_city(raw_branch) if raw_branch else ""
        if not raw_branch or normalized_branch.upper() == "ALL":
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="Non-executive roles must specify a concrete X-Branch-Id (not ALL).",
            )

    return normalized_scope, normalized_branch  # type: ignore[return-value]


async def get_authenticated_session_user(
    request: Request,
    db: AsyncSession,
) -> dict[str, Any] | None:
    """Validate the signed HttpOnly session cookie against app.users if present."""
    cookie_token = request.cookies.get(settings.AUTH_COOKIE_NAME)
    if not cookie_token:
        return None

    from app.services import auth_service

    secret = settings.AUTH_SESSION_SECRET.strip()
    parsed = auth_service.verify_session_token(cookie_token, secret) if secret else None
    if not parsed:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Sesi login tidak valid atau telah berakhir.",
        )

    user_id, email = parsed
    user = await auth_service.get_user_by_id(db, user_id)
    if (
        not user
        or str(user.get("email") or "").strip().lower() != email
        or not bool(user.get("is_active"))
    ):
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Sesi login tidak valid atau akun dinonaktifkan.",
        )
    return user


async def get_current_user_scope(
    request: Request,
    db: AsyncSession = Depends(get_db),
    x_api_key: str | None = Header(default=None, alias="X-API-Key"),
    x_user_scope: str = Header(default="executive", alias="X-User-Scope"),
    x_branch_id: str = Header(default="ALL", alias="X-Branch-Id"),
) -> UserScope:
    """Resolve caller RBAC from signed Google session cookie, API key, or dev headers."""
    session_user = await get_authenticated_session_user(request, db)
    if session_user is not None:
        return UserScope(
            scope=session_user["role"],  # type: ignore[arg-type]
            branch_id=session_user["branch_id"],
            user_id=int(session_user["id"]),
            email=str(session_user["email"]),
            name=str(session_user.get("name") or ""),
            avatar_url=str(session_user.get("avatar_url") or ""),
            auth_source="session",
        )

    if settings.GOOGLE_AUTH_ENABLED:
        configured_key = settings.API_KEY.strip()
        if (
            configured_key
            and x_api_key
            and secrets.compare_digest(x_api_key.strip(), configured_key)
        ):
            scope, branch_id = _parse_header_scope(x_user_scope, x_branch_id)
            return UserScope(scope=scope, branch_id=branch_id, auth_source="api_key")
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Silakan login menggunakan akun Google terlebih dahulu.",
        )

    await verify_api_key(x_api_key)
    scope, branch_id = _parse_header_scope(x_user_scope, x_branch_id)
    return UserScope(scope=scope, branch_id=branch_id, auth_source="dev_header")

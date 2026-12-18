"""Executive-only user allowlist management endpoints (/api/v1/users/*)."""

from __future__ import annotations

from datetime import datetime
from typing import Any

from fastapi import APIRouter, Depends, HTTPException, status
from pydantic import BaseModel, Field
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.database import get_db
from app.core.security import UserRole, UserScope, get_current_user_scope
from app.services import auth_service
from app.services.auth_service import DuplicateUserError, UserNotFoundError

router = APIRouter(prefix="/api/v1/users", tags=["Users"])


class UserResponse(BaseModel):
    """Serialized app.users entry."""

    id: int
    email: str
    name: str
    avatar_url: str
    role: str
    branch_id: str
    is_active: bool
    created_by: str | None = None
    last_login_at: datetime | None = None
    created_at: datetime
    updated_at: datetime


class UserListResponse(BaseModel):
    """List wrapper for registered dashboard users."""

    items: list[UserResponse]
    total: int


class UserCreateRequest(BaseModel):
    """Payload to register a Google account email in app.users."""

    email: str = Field(..., min_length=3, max_length=254)
    name: str = Field(default="", max_length=120)
    role: UserRole
    branch_id: str = Field(default="ALL", max_length=50)


class UserUpdateRequest(BaseModel):
    """Payload to update a registered user's name, role, branch, or active flag."""

    name: str | None = Field(default=None, max_length=120)
    role: UserRole | None = None
    branch_id: str | None = Field(default=None, max_length=50)
    is_active: bool | None = None


async def require_executive(
    user_scope: UserScope = Depends(get_current_user_scope),
) -> UserScope:
    """Restrict /api/v1/users/* strictly to active executive accounts."""
    if not user_scope.is_executive:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Hanya peran 'executive' yang dapat mengelola daftar pengguna.",
        )
    return user_scope


def _to_user_response(row: dict[str, Any]) -> UserResponse:
    return UserResponse(
        id=int(row["id"]),
        email=str(row["email"]),
        name=str(row.get("name") or ""),
        avatar_url=str(row.get("avatar_url") or ""),
        role=str(row["role"]),
        branch_id=str(row["branch_id"]),
        is_active=bool(row["is_active"]),
        created_by=row.get("created_by"),
        last_login_at=row.get("last_login_at"),
        created_at=row["created_at"],
        updated_at=row["updated_at"],
    )


@router.get("", response_model=UserListResponse)
async def list_users(
    _: UserScope = Depends(require_executive),
    db: AsyncSession = Depends(get_db),
) -> UserListResponse:
    """List all registered users ordered by active state, role, and email."""
    rows = await auth_service.list_users(db)
    items = [_to_user_response(row) for row in rows]
    return UserListResponse(items=items, total=len(items))


@router.post("", response_model=UserResponse, status_code=status.HTTP_201_CREATED)
async def create_user(
    payload: UserCreateRequest,
    user_scope: UserScope = Depends(require_executive),
    db: AsyncSession = Depends(get_db),
) -> UserResponse:
    """Register a new Google email with an assigned RBAC role and branch."""
    try:
        created = await auth_service.create_user(
            db,
            email=payload.email,
            name=payload.name,
            role=payload.role,
            branch_id=payload.branch_id,
            created_by=user_scope.email or user_scope.auth_source,
        )
    except DuplicateUserError as exc:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=str(exc),
        ) from exc
    except ValueError as exc:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=str(exc),
        ) from exc
    return _to_user_response(created)


@router.patch("/{user_id}", response_model=UserResponse)
async def update_user(
    user_id: int,
    payload: UserUpdateRequest,
    user_scope: UserScope = Depends(require_executive),
    db: AsyncSession = Depends(get_db),
) -> UserResponse:
    """Update a user's name, role, branch, or active status."""
    try:
        updated = await auth_service.update_user(
            db,
            user_id=user_id,
            actor_user_id=user_scope.user_id,
            name=payload.name,
            role=payload.role,
            branch_id=payload.branch_id,
            is_active=payload.is_active,
        )
    except UserNotFoundError as exc:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=str(exc),
        ) from exc
    except ValueError as exc:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=str(exc),
        ) from exc
    return _to_user_response(updated)


@router.delete("/{user_id}")
async def delete_user(
    user_id: int,
    user_scope: UserScope = Depends(require_executive),
    db: AsyncSession = Depends(get_db),
) -> dict[str, Any]:
    """Remove a registered user from app.users."""
    try:
        await auth_service.delete_user(
            db,
            user_id=user_id,
            actor_user_id=user_scope.user_id,
        )
    except UserNotFoundError as exc:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=str(exc),
        ) from exc
    except ValueError as exc:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=str(exc),
        ) from exc
    return {"ok": True, "deleted_id": user_id}

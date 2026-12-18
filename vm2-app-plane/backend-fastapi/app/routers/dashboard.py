from datetime import date

from fastapi import APIRouter, Depends, HTTPException, Query, status
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.database import get_db
from app.core.security import ALLOWED_SCOPES, UserScope, get_current_user_scope
from app.models.schemas import DashboardResponse
from app.services import sales_service

router = APIRouter(prefix="/api/v1/dashboard", tags=["Dashboard"])

ALLOWED_DASHBOARD_KANAL = {"toko", "marketplace", "web"}


@router.get("/{scope}", response_model=DashboardResponse)
async def get_dashboard(
    scope: str,
    start_date: date | None = Query(default=None),
    end_date: date | None = Query(default=None),
    kota: str | None = Query(default=None),
    kanal: str | None = Query(default=None),
    user_scope: UserScope = Depends(get_current_user_scope),
    db: AsyncSession = Depends(get_db),
) -> DashboardResponse:
    """Return mart KPIs and regional/product/daily omzet scoped to the caller."""
    normalized_scope = scope.strip().lower()
    if normalized_scope not in ALLOWED_SCOPES:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=(
                f"Invalid scope '{scope}'. "
                f"Must be one of: {', '.join(sorted(ALLOWED_SCOPES))}."
            ),
        )

    normalized_kanal: str | None = None
    if kanal and kanal.strip() and kanal.strip().upper() != "ALL":
        normalized_kanal = kanal.strip().lower()
        if normalized_kanal not in ALLOWED_DASHBOARD_KANAL:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail=(
                    f"Invalid kanal '{kanal}'. "
                    f"Must be one of: {', '.join(sorted(ALLOWED_DASHBOARD_KANAL))}, ALL."
                ),
            )

    if normalized_scope == "executive" and not user_scope.is_executive:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail=(
                f"Privilege escalation denied: role '{user_scope.scope}' "
                "cannot access the 'executive' dashboard scope."
            ),
        )

    if (
        kota
        and kota.strip()
        and kota.strip().upper() != "ALL"
        and not user_scope.matches_branch(kota)
    ):
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail=(
                f"Cross-branch query denied: role '{user_scope.scope}' is restricted "
                f"to branch '{user_scope.effective_branch}', cannot query kota '{kota}'."
            ),
        )

    data = await sales_service.get_dashboard_data(
        db=db,
        scope_param=normalized_scope,
        user_scope=user_scope,
        start_date=start_date,
        end_date=end_date,
        kota=kota,
        kanal=normalized_kanal,
    )
    return DashboardResponse(**data)

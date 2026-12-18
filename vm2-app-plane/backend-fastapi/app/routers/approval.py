from typing import Literal

from fastapi import APIRouter, Depends, HTTPException, Query, status
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.database import get_db
from app.core.security import UserScope, get_current_user_scope
from app.models.schemas import (
    ApprovalItem,
    ApprovalListResponse,
    ApprovalUpdateRequest,
    ApprovalUpdateResponse,
    BulkApprovalRequest,
    BulkApprovalResponse,
)
from app.services import sales_service
from app.services.shop_service import send_division_notification

router = APIRouter(prefix="/api/v1/approvals", tags=["Approval"])


@router.get("", response_model=ApprovalListResponse)
async def get_approvals(
    approval_status: Literal["PENDING", "APPROVED", "REJECTED"] | None = Query(
        default=None, alias="status"
    ),
    limit: int = Query(default=50, ge=1, le=200),
    offset: int = Query(default=0, ge=0),
    user_scope: UserScope = Depends(get_current_user_scope),
    db: AsyncSession = Depends(get_db),
) -> ApprovalListResponse:
    """List sales submissions filtered by approval status and user branch scope."""
    if not user_scope.can_view_approvals:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail=f"Role '{user_scope.scope}' is not permitted to view the approval queue.",
        )

    rows, total = await sales_service.list_approvals(
        db=db,
        user_scope=user_scope,
        status_filter=approval_status,
        limit=limit,
        offset=offset,
    )
    items = [ApprovalItem(**row) for row in rows]
    return ApprovalListResponse(
        items=items,
        total=total,
        limit=limit,
        offset=offset,
    )


@router.patch("/bulk", response_model=BulkApprovalResponse)
async def bulk_update_approval(
    payload: BulkApprovalRequest,
    user_scope: UserScope = Depends(get_current_user_scope),
    db: AsyncSession = Depends(get_db),
) -> BulkApprovalResponse:
    """Bulk approve or reject PENDING submissions (supervisor/executive only)."""
    if not user_scope.can_approve:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail=(
                f"Role '{user_scope.scope}' is not permitted to bulk approve or reject "
                "transactions. Only 'supervisor' and 'executive' may perform this action."
            ),
        )

    has_ids = bool(payload.record_ids)
    has_batch = bool(payload.batch_id and payload.batch_id.strip())
    if not (has_ids or has_batch or payload.apply_to_all_pending):
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Provide at least one selector: record_ids, batch_id, or apply_to_all_pending=true.",
        )

    if user_scope.auth_source == "session" and user_scope.email:
        payload = payload.model_copy(update={"approved_by": user_scope.email})

    try:
        result = await sales_service.bulk_update_approval_status(
            db=db,
            user_scope=user_scope,
            payload=payload,
        )
    except ValueError as exc:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=str(exc),
        ) from exc

    if int(result.get("updated_count") or 0) > 0:
        await send_division_notification(
            "approval_updated",
            {
                "mode": "bulk",
                "approval_status": result["approval_status"],
                "updated_count": int(result["updated_count"]),
                "approved_by": payload.approved_by,
                "record_id": None,
                "trx_id": payload.batch_id or "",
                "kota": user_scope.effective_branch or "ALL",
            },
        )

    return BulkApprovalResponse(**result)


@router.patch("/{record_id}", response_model=ApprovalUpdateResponse)
async def update_approval(
    record_id: int,
    payload: ApprovalUpdateRequest,
    user_scope: UserScope = Depends(get_current_user_scope),
    db: AsyncSession = Depends(get_db),
) -> ApprovalUpdateResponse:
    """Approve or reject a sales submission (supervisor/executive only)."""
    if not user_scope.can_approve:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail=(
                f"Role '{user_scope.scope}' is not permitted to approve or reject "
                "transactions. Only 'supervisor' and 'executive' may perform this action."
            ),
        )

    existing = await sales_service.get_submission_branch(db, record_id)
    if not existing:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Transaction id {record_id} not found.",
        )

    tx_kota = str(existing.get("canonical_kota") or "")
    if not user_scope.matches_branch(tx_kota):
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail=(
                f"Cross-branch approval denied: role '{user_scope.scope}' is restricted "
                f"to branch '{user_scope.effective_branch}', cannot modify transaction "
                f"for '{tx_kota}'."
            ),
        )

    if user_scope.auth_source == "session" and user_scope.email:
        payload = payload.model_copy(update={"approved_by": user_scope.email})

    try:
        updated = await sales_service.update_approval_status(
            db=db,
            record_id=record_id,
            payload=payload,
        )
    except ValueError as exc:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=str(exc),
        ) from exc
    if not updated:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Transaction id {record_id} not found.",
        )

    await send_division_notification(
        "approval_updated",
        {
            "mode": "single",
            "approval_status": updated["approval_status"],
            "updated_count": 1,
            "approved_by": updated["approved_by"],
            "record_id": updated["id"],
            "trx_id": updated["trx_id"],
            "kota": tx_kota,
        },
    )

    return ApprovalUpdateResponse(
        id=updated["id"],
        trx_id=updated["trx_id"],
        approval_status=updated["approval_status"],
        approved_by=updated["approved_by"],
        message=f"Transaction {updated['id']} marked as {updated['approval_status']}.",
    )

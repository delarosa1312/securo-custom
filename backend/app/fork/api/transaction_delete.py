"""#33 (D-020) routes under `/api/transactions`: what deleting one transaction takes with it, what deleting a scope
of installments takes (#44), and cancelling the parcels still to come of an installment purchase (preview, then
apply). The deletes themselves stay upstream's `DELETE /api/transactions/{id}`. The MCP tools run the same code
(`app/fork/transaction_delete_actions.py`).
"""

from __future__ import annotations

import uuid
from typing import Literal, Optional

from fastapi import APIRouter, Depends, HTTPException, Query, status
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.database import get_async_session
from app.core.workspace_context import WorkspaceContext, current_workspace, current_writable_workspace
from app.fork import transaction_delete as deletion
from app.fork import transaction_delete_actions as actions
from app.fork.transaction_delete_schemas import CancelInstallments, DeletionRead

router = APIRouter(prefix="/api/transactions", tags=["transactions"])


def _http(exc: ValueError) -> HTTPException:
    code = status.HTTP_404_NOT_FOUND if str(exc) == deletion.NOT_FOUND else status.HTTP_400_BAD_REQUEST
    return HTTPException(status_code=code, detail=str(exc))


@router.get("/{transaction_id}/delete-impact", response_model=DeletionRead)
async def delete_impact(
    transaction_id: uuid.UUID,
    ctx: WorkspaceContext = Depends(current_workspace),
    session: AsyncSession = Depends(get_async_session),
):
    """What `DELETE /api/transactions/{id}` would remove and what follows from it. Reads only."""
    try:
        return await actions.preview_delete(session, ctx.workspace.id, transaction_id)
    except deletion.DeleteRefused as exc:
        raise _http(exc)


@router.get("/{transaction_id}/delete-scope", response_model=DeletionRead)
async def delete_scope(
    transaction_id: uuid.UUID,
    apply_to: Literal["future", "all"] = Query(...),
    ctx: WorkspaceContext = Depends(current_workspace),
    session: AsyncSession = Depends(get_async_session),
):
    """#44: what `DELETE /api/transactions/{id}?apply_to=future|all` removes (the installments still to come in the
    range) and which installments of the range stay, with why. Reads only."""
    try:
        return await actions.preview_scope(session, ctx.workspace.id, transaction_id, apply_to)
    except deletion.DeleteRefused as exc:
        raise _http(exc)


@router.post("/{transaction_id}/cancel-installments", response_model=DeletionRead)
async def cancel_installments(
    transaction_id: uuid.UUID,
    data: Optional[CancelInstallments] = None,
    ctx: WorkspaceContext = Depends(current_writable_workspace),
    session: AsyncSession = Depends(get_async_session),
):
    """Cancel parcels still to come (pending, dated after today, not marked paid) of the purchase this parcel
    belongs to; posted and past-dated parcels stay. With `preview` nothing is written."""
    data = data or CancelInstallments()
    try:
        if data.preview:
            return await actions.preview_cancel(session, ctx.workspace.id, transaction_id, data.transaction_ids)
        return await actions.apply_cancel(session, ctx.workspace.id, transaction_id, data.transaction_ids)
    except ValueError as exc:
        raise _http(exc)

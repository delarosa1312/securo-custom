"""#121 (D-042) routes: settle a recognized installment purchase, cancel its stale pending parcels on confirm, and stop
a detected payment from projecting. Same code as the MCP tool (`app/fork/installment_settlement.py`)."""

from __future__ import annotations

import uuid
from typing import Any

from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.database import get_async_session
from app.core.workspace_context import WorkspaceContext, current_workspace, current_writable_workspace
from app.fork import installment_settlement as settlement
from app.fork.installment_settlement_schemas import (
    CancelStaleRequest,
    SettleRequest,
    SettlementRead,
    SuppressedRead,
    SuppressRequest,
    UnsettleRequest,
)

router = APIRouter(prefix="/api/installments", tags=["transactions"])


def _http(exc: settlement.SettlementRefused) -> HTTPException:
    code = status.HTTP_404_NOT_FOUND if exc.code == "not_recognized" else status.HTTP_409_CONFLICT
    if exc.code == "invalid":
        code = status.HTTP_422_UNPROCESSABLE_ENTITY
    return HTTPException(status_code=code, detail={"code": exc.code, "message": str(exc)})


@router.get("/settlement", response_model=list[SettlementRead])
async def settlement_state(
    ctx: WorkspaceContext = Depends(current_workspace),
    session: AsyncSession = Depends(get_async_session),
):
    """Recognized purchases that are settled or paid up to their total, with their stale pending parcels."""
    return await settlement.settlement_state(session, ctx.workspace.id)


@router.post("/recognition/{series_id}/settle", response_model=SettlementRead)
async def settle(
    series_id: uuid.UUID,
    data: SettleRequest,
    ctx: WorkspaceContext = Depends(current_writable_workspace),
    session: AsyncSession = Depends(get_async_session),
):
    """Mark the purchase settled; only its recognition record changes, never a transaction."""
    try:
        return await settlement.settle(session, ctx.workspace.id, series_id, data.purchase_total)
    except settlement.SettlementRefused as exc:
        raise _http(exc)


@router.post("/recognition/{series_id}/unsettle", response_model=SettlementRead)
async def unsettle(
    series_id: uuid.UUID,
    data: UnsettleRequest | None = None,
    ctx: WorkspaceContext = Depends(current_writable_workspace),
    session: AsyncSession = Depends(get_async_session),
):
    try:
        return await settlement.unsettle(session, ctx.workspace.id, series_id, bool(data and data.clear_total))
    except settlement.SettlementRefused as exc:
        raise _http(exc)


@router.get("/recognition/{series_id}/stale", response_model=SettlementRead)
async def stale_preview(
    series_id: uuid.UUID,
    ctx: WorkspaceContext = Depends(current_workspace),
    session: AsyncSession = Depends(get_async_session),
):
    try:
        return await settlement.preview_stale(session, ctx.workspace.id, series_id)
    except settlement.SettlementRefused as exc:
        raise _http(exc)


@router.post("/recognition/{series_id}/cancel-stale")
async def cancel_stale(
    series_id: uuid.UUID,
    data: CancelStaleRequest,
    ctx: WorkspaceContext = Depends(current_writable_workspace),
    session: AsyncSession = Depends(get_async_session),
) -> dict[str, Any]:
    """Delete exactly the stale pending parcels listed; posted parcels are never touched."""
    try:
        return await settlement.cancel_stale(session, ctx.workspace.id, series_id, data.transaction_ids)
    except settlement.SettlementRefused as exc:
        raise _http(exc)


@router.get("/suppressed-patterns", response_model=list[SuppressedRead])
async def list_suppressed(
    ctx: WorkspaceContext = Depends(current_workspace),
    session: AsyncSession = Depends(get_async_session),
):
    return await settlement.list_suppressed(session, ctx.workspace.id)


@router.post("/suppressed-patterns")
async def suppress(
    data: SuppressRequest,
    ctx: WorkspaceContext = Depends(current_writable_workspace),
    session: AsyncSession = Depends(get_async_session),
) -> dict[str, Any]:
    try:
        return await settlement.suppress(session, ctx.workspace.id, data.normalized_key, data.direction)
    except settlement.SettlementRefused as exc:
        raise _http(exc)


@router.delete("/suppressed-patterns")
async def unsuppress(
    data: SuppressRequest,
    ctx: WorkspaceContext = Depends(current_writable_workspace),
    session: AsyncSession = Depends(get_async_session),
) -> dict[str, Any]:
    return await settlement.unsuppress(session, ctx.workspace.id, data.normalized_key, data.direction)

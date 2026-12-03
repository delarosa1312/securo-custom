"""#28 (D-026) routes: recognize installment purchases among imported rows. The preview reads only; each candidate
is applied on its own with the ids the preview listed, and a recognized series can be undone. The MCP tool runs the
same code (`app/fork/installment_recognition.py`).
"""

from __future__ import annotations

import uuid

from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.database import get_async_session
from app.core.workspace_context import WorkspaceContext, current_workspace, current_writable_workspace
from app.fork import installment_recognition as recognition
from app.fork.installment_recognition_schemas import AppliedRead, ApplyRecognition, RecognitionRead, UndoneRead

router = APIRouter(prefix="/api/installments/recognition", tags=["transactions"])


def _http(exc: recognition.RecognitionRefused) -> HTTPException:
    code = status.HTTP_404_NOT_FOUND if exc.code == "not_recognized" else status.HTTP_409_CONFLICT
    return HTTPException(status_code=code, detail={"code": exc.code, "message": str(exc)})


@router.get("", response_model=RecognitionRead)
async def preview(
    ctx: WorkspaceContext = Depends(current_workspace),
    session: AsyncSession = Depends(get_async_session),
):
    """Candidate installment purchases found in rows' parcel markers, and the series recognized so far."""
    return await recognition.preview(session, ctx.workspace.id)


@router.post("/apply", response_model=AppliedRead)
async def apply(
    data: ApplyRecognition,
    ctx: WorkspaceContext = Depends(current_writable_workspace),
    session: AsyncSession = Depends(get_async_session),
):
    """Make exactly these rows one installment series, or the next part of one recognized before; with `combine`,
    make two or more candidates of one purchase one series. Refused (409) when they no longer make one candidate (or
    cannot be combined), repeat a parcel already in Securo, or the total differs."""
    try:
        return await recognition.apply(
            session, ctx.workspace.id, data.transaction_ids, data.estimated_total, combine=data.combine,
            cross_account=data.cross_account, purchase_total=data.purchase_total,
        )
    except recognition.RecognitionRefused as exc:
        raise _http(exc)


@router.post("/{series_id}/undo", response_model=UndoneRead)
async def undo(
    series_id: uuid.UUID,
    ctx: WorkspaceContext = Depends(current_writable_workspace),
    session: AsyncSession = Depends(get_async_session),
):
    """Clear the installment fields recognition set on this series' rows."""
    try:
        return await recognition.undo(session, ctx.workspace.id, series_id)
    except recognition.RecognitionRefused as exc:
        raise _http(exc)

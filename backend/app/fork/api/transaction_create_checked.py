"""#53 (D-020): the in-app chat's "add transaction" card creates through this route, which refuses an exact repeat
as the MCP apply does (`app/fork/repeat_guard.py`) unless ``allow_duplicate``. Everything else is upstream's own
``POST /api/transactions`` handler, which the screens keep using unchanged.
"""

from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException, Query, status
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.api import transactions as upstream
from app.core.database import get_async_session
from app.core.workspace_context import WorkspaceContext, current_writable_workspace
from app.fork import repeat_guard
from app.models.account import Account
from app.schemas.transaction import TransactionCreate, TransactionRead

router = APIRouter(prefix="/api/transactions", tags=["transactions"])

ALREADY_RECORDED = "already_recorded"


@router.post("/create-checked", response_model=TransactionRead, status_code=status.HTTP_201_CREATED)
async def create_checked(
    data: TransactionCreate,
    allow_duplicate: bool = Query(False),
    ctx: WorkspaceContext = Depends(current_writable_workspace),
    session: AsyncSession = Depends(get_async_session),
):
    """``POST /api/transactions``, refused with 409 when the same row is already recorded (same account, direction,
    amount, currency, date and description). The detail carries the rows found, as the MCP preview lists them."""
    if not allow_duplicate:
        account = await session.scalar(
            select(Account).where(Account.id == data.account_id, Account.workspace_id == ctx.workspace.id)
        )
        # An account the workspace does not have is upstream's refusal to give.
        if account is not None:
            repeats = await repeat_guard.find_repeats(
                session, ctx.workspace.id, account_id=account.id, type_=data.type, amount=data.amount,
                currency=data.currency or account.currency, on=data.date, description=data.description,
            )
            refused = repeat_guard.refusal(repeats)
            if refused:
                raise HTTPException(
                    status_code=status.HTTP_409_CONFLICT,
                    detail={"code": ALREADY_RECORDED, "message": refused, **repeat_guard.preview_fields(repeats)},
                )
    return await upstream.create_transaction(data=data, ctx=ctx, session=session)

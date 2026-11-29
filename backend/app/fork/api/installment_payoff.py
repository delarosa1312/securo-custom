"""#27 route under `/api/transactions`: pay off the rest of an installment purchase from one pending parcel
(preview, then apply). The MCP tool runs the same code (`app/fork/installment_payoff.py`)."""

from __future__ import annotations

import uuid
from typing import Optional

from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.currency import UnsupportedCurrency
from app.core.database import get_async_session
from app.core.money import MoneyOutOfRange
from app.core.workspace_context import WorkspaceContext, current_writable_workspace
from app.fork import installment_payoff as payoff
from app.fork.installment_payoff_schemas import PayOffInstallments, PayOffRead

router = APIRouter(prefix="/api/transactions", tags=["transactions"])


@router.post("/{transaction_id}/pay-off", response_model=PayOffRead)
async def pay_off_installments(
    transaction_id: uuid.UUID,
    data: Optional[PayOffInstallments] = None,
    ctx: WorkspaceContext = Depends(current_writable_workspace),
    session: AsyncSession = Depends(get_async_session),
):
    """Post this pending parcel with the amount and date paid and remove the parcels still to come after it
    (pending, dated after today, not marked paid); posted parcels are never touched. With `preview` nothing is
    written."""
    data = data or PayOffInstallments()
    try:
        if data.preview:
            return await payoff.preview_payoff(
                session, ctx.workspace.id, transaction_id, paid_on=data.paid_on, amount=data.amount
            )
        if data.transaction_ids is None:
            # The parcel's own refusal (not found, not pending) first, as for every other request.
            await payoff.plan_payoff(session, ctx.workspace.id, transaction_id, paid_on=data.paid_on, amount=data.amount)
            raise payoff.PayoffRefused(payoff.IDS_REQUIRED)
        return await payoff.apply_payoff(
            session, ctx.workspace.id, ctx.user_id, transaction_id,
            paid_on=data.paid_on, amount=data.amount, transaction_ids=data.transaction_ids,
        )
    except (MoneyOutOfRange, UnsupportedCurrency) as exc:
        raise HTTPException(status_code=422, detail=str(exc))
    except PermissionError as exc:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail=str(exc))
    except ValueError as exc:
        code = status.HTTP_404_NOT_FOUND if str(exc) == payoff.NOT_FOUND else status.HTTP_400_BAD_REQUEST
        raise HTTPException(status_code=code, detail=str(exc))

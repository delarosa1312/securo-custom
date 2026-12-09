"""`GET /api/transactions/ledger` (#97): the Transactions ledger with opening and running balance.

Under `/api/transactions` so an access token with `transactions:read` reads it like the list. Mounted before
the upstream transactions router, whose `/{transaction_id}` would otherwise take the path.
"""
from __future__ import annotations

import uuid
from datetime import date
from decimal import Decimal
from typing import Literal, Optional

from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.database import get_async_session
from app.core.workspace_context import WorkspaceContext, current_workspace
from app.fork import ledger as service
from app.fork import ledger_calc as calc
from app.fork.ledger_schemas import (
    STATES,
    LedgerAccount,
    LedgerCounterpart,
    LedgerFigures,
    LedgerResponse,
    LedgerRow,
)

router = APIRouter(prefix="/api/transactions", tags=["transactions"])


def filters_from(
    *, q=None, category_ids=None, tags=None, payee_id=None, status=None, type=None, states=None,
    recurring=None, installments=None, transfers=None, min_amount=None, max_amount=None,
) -> calc.Filters:
    unknown = set(states or ()) - set(STATES)
    if unknown:
        raise ValueError(f"Unknown state: {', '.join(sorted(unknown))}")
    return calc.Filters(
        q=q or None,
        category_ids=frozenset(category_ids or ()),
        tags=frozenset(t if t.startswith("#") else f"#{t}" for t in (tags or ())),
        payee_id=payee_id, status=status, type=type, states=frozenset(states or ()),
        recurring=recurring, installments=installments, transfers=frozenset(transfers or ()),
        min_amount=Decimal(str(min_amount)) if min_amount is not None else None,
        max_amount=Decimal(str(max_amount)) if max_amount is not None else None,
    )


def row_out(entry: calc.Entry, transaction=None) -> LedgerRow:
    counterpart = (
        LedgerCounterpart(account_id=entry.counterpart_account_id, account_name=entry.counterpart_name or "")
        if entry.counterpart_account_id else None
    )
    return LedgerRow.model_validate(dict(
        key=entry.key_str, kind=entry.kind, state=entry.state, date=entry.day,
        due_date=entry.due_date, counts_from=entry.counts_from, description=entry.description,
        account_id=entry.account_id, account_name=entry.account_name,
        category_id=entry.category_id, category_name=entry.category_name,
        type=entry.type, amount=entry.amount, currency=entry.currency,
        effect=entry.effect, confirmed_effect=entry.confirmed_effect,
        running_projected=entry.running_projected, running_confirmed=entry.running_confirmed,
        direction=entry.direction, counterpart=counterpart,
        recurring_id=entry.recurring_id, nominal_date=entry.nominal_date, transaction_id=entry.transaction_id,
        installment_number=entry.installment_number, total_installments=entry.total_installments,
        invoice_id=entry.invoice_id, invoice_number=entry.invoice_number, is_ignored=entry.is_ignored,
        provision_used=entry.provision_used, transaction=transaction,
    ))


def response_out(ledger: service.Ledger, rows: list[LedgerRow]) -> LedgerResponse:
    return LedgerResponse.model_validate(dict(
        from_date=ledger.start, to_date=ledger.end, today=ledger.today, currency=ledger.currency,
        account_ids=ledger.account_ids,
        confirmed=LedgerFigures(**ledger.confirmed), projected=LedgerFigures(**ledger.projected),
        accounts=[LedgerAccount(**a) for a in ledger.accounts],
        unassigned_projected=ledger.unassigned_projected, rows=rows, total_rows=ledger.total_rows,
        hidden_rows=ledger.hidden_rows, next_cursor=ledger.next_cursor, order=ledger.order,
        unconverted_currencies=ledger.unconverted_currencies, fx_fallback=bool(ledger.unconverted_currencies),
    ))


@router.get("/ledger", response_model=LedgerResponse)
async def read_ledger(
    from_date: date = Query(..., alias="from"),
    to_date: date = Query(..., alias="to"),
    account_ids: Optional[list[uuid.UUID]] = Query(None, description="Selected accounts; omitted = every open account"),
    q: Optional[str] = Query(None),
    category_ids: Optional[list[uuid.UUID]] = Query(None),
    tags: Optional[list[str]] = Query(None),
    payee_id: Optional[uuid.UUID] = Query(None),
    status: Optional[Literal["posted", "pending", "projected"]] = Query(None),
    type: Optional[Literal["debit", "credit", "transfer"]] = Query(None),
    states: Optional[list[str]] = Query(None),
    recurring: Optional[bool] = Query(None),
    installments: Optional[bool] = Query(None),
    transfers: Optional[list[Literal["in", "out", "internal"]]] = Query(None),
    min_amount: Optional[float] = Query(None, ge=0),
    max_amount: Optional[float] = Query(None, ge=0),
    order: Literal["asc", "desc"] = Query("asc"),
    cursor: Optional[str] = Query(None),
    limit: int = Query(200, ge=1, le=service.MAX_LIMIT),
    ctx: WorkspaceContext = Depends(current_workspace),
    session: AsyncSession = Depends(get_async_session),
):
    from app.api.transactions import _attach_transfer_counterparts, _read_all_in_viewer_currency
    from app.services.fx_rate_service import stored_rates_only

    # D-036: viewing never writes; converting with stored rates keeps a rate fetch (and its commit) out.
    with stored_rates_only():
        try:
            filters = filters_from(
                q=q, category_ids=category_ids, tags=tags, payee_id=payee_id, status=status, type=type,
                states=states, recurring=recurring, installments=installments, transfers=transfers,
                min_amount=min_amount, max_amount=max_amount,
            )
            ledger = await service.build_ledger(
                session, ctx.workspace.id, ctx.user.primary_currency, start=from_date, end=to_date,
                account_ids=account_ids, filters=filters, order=order, cursor=cursor, limit=limit,
            )
        except ValueError as exc:
            raise HTTPException(status_code=422, detail=str(exc)) from exc
        real = [e.transaction for e in ledger.rows if e.transaction is not None]
        reads = await _read_all_in_viewer_currency(session, ctx.user.primary_currency, real)
        await _attach_transfer_counterparts(session, ctx.workspace.id, reads)
    by_id = {r.id: r for r in reads}
    rows = [row_out(e, by_id.get(e.transaction_id) if e.transaction_id else None) for e in ledger.rows]
    return response_out(ledger, rows)

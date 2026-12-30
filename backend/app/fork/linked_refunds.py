"""Refunds linked to what they pay back (ADR 0033), for the views this fork adds (#172, D-053).

A linked refund counts once, in the period of the purchase: the purchase's month spends less and the refund's own
month shows nothing of it, while the money still moves on its real dates. Upstream takes the links off its own
totals; the category breakdown, the ledger's summary and the month results read them here, from the same parts.
Like upstream, a view filtered to some accounts keeps both rows whole: the link may cross accounts it leaves out.
"""
from __future__ import annotations

import uuid
from collections.abc import Iterable
from dataclasses import dataclass
from datetime import date
from decimal import Decimal
from typing import Any, Optional

from sqlalchemy.ext.asyncio import AsyncSession

ZERO = Decimal("0")
INCOME, EXPENSE = "income", "expense"


@dataclass(frozen=True)
class Offset:
    """What comes off one side's total (negative: adds to it)."""

    category_id: Optional[uuid.UUID]
    side: str
    amount: Decimal
    on: Any = None
    transaction_id: Optional[uuid.UUID] = None


async def sided(session: AsyncSession, parts: Iterable[Any]) -> list[Offset]:
    """Upstream's netting parts by the side of the total they come off: what comes off a refund filed in a
    spending category adds to the expenses, since the refund was taken off them."""
    from app.services._query_filters import money_back_ids

    parts = list(parts)
    money_back = await money_back_ids(session, [p.category_id for p in parts if p.type == p.row_type == "credit"])
    found = []
    for part in parts:
        if part.type != "credit":
            found.append(Offset(part.category_id, EXPENSE, part.amount, part.label, part.transaction_id))
        elif part.row_type == "credit" and part.category_id in money_back:
            found.append(Offset(part.category_id, EXPENSE, -part.amount, part.label, part.transaction_id))
        else:
            found.append(Offset(part.category_id, INCOME, part.amount, part.label, part.transaction_id))
    return found


async def posted_by_bank_date(
    session: AsyncSession, workspace_id: uuid.UUID, primary: str, start: date, end: date,
) -> list[Offset]:
    """What the links take off posted rows dated in ``[start, end)``, each on its row's own date."""
    from app.models.transaction import Transaction
    from app.services.reimbursement_netting import reimbursement_offset_parts

    return await sided(session, await reimbursement_offset_parts(
        session, uuid.UUID(int=0), start, end,  # the user only narrows it when no workspace is given
        primary_currency=primary, workspace_id=workspace_id, date_expr=Transaction.date,
    ))


async def forecast_shares(session: AsyncSession, rows: Iterable[Any], primary: str) -> dict[uuid.UUID, Decimal]:
    """The share of each pending or future row its links leave to count; a row missing counts whole."""
    from app.services.reimbursement_netting import reimbursement_share_fractions

    return await reimbursement_share_fractions(session, rows, clamp=True, in_primary=True, primary_currency=primary)


async def counted_shares(
    session: AsyncSession, workspace_id: uuid.UUID, primary: Optional[str] = None,
) -> dict[uuid.UUID, Decimal]:
    """The share its links leave to count of every linked row of the workspace, posted or not, for a view that reads
    spending row by row (provisions, the spending estimate); a row missing counts whole."""
    from sqlalchemy import select

    from app.models.transaction import Transaction
    from app.services.reimbursement_netting import on_a_live_link, reimbursement_share_fractions

    rows = (await session.execute(
        select(Transaction).where(Transaction.workspace_id == workspace_id, on_a_live_link(workspace_id))
    )).scalars().all()
    return await reimbursement_share_fractions(session, rows, clamp=True, in_primary=True, primary_currency=primary)


def moved_apart(offsets: Iterable[Offset]) -> Decimal:
    """The signed money the offsets take out of income and expenses while it still moves the balance."""
    return sum((o.amount if o.side == INCOME else -o.amount for o in offsets), ZERO)

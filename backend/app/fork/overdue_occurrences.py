"""How much is overdue and not yet a row (issue #85, finding F; #95, D-034).

Since #95 (Q52) every projection counts these occurrences from tomorrow; this summary says how many
there are, their amount and the oldest due date, so the user and the assistant see what to record. ``recurring_lifecycle.overdue`` decides what is overdue; this only
totals it for one view.
"""
from __future__ import annotations

import uuid
from datetime import date
from decimal import Decimal
from typing import Iterable, Optional

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.fork.cash_flow_summary_schemas import OverdueOccurrencesSummary
from app.fork.fx_projection_hooks import TodayRates, code
from app.fork.recurring_lifecycle import Overdue, overdue
from app.fork.recurring_transfers import is_transfer_schedule
from app.models.account import Account
from app.models.category import Category

ZERO = Decimal("0")


async def summarize(
    session: AsyncSession,
    workspace_id: uuid.UUID,
    today: date,
    currency: str,
    account_ids: Optional[Iterable[uuid.UUID]] = None,
    rates: Optional[TodayRates] = None,
) -> Optional[OverdueOccurrencesSummary]:
    """The overdue occurrences touching the accounts in view, or None when there are none."""
    listed = await overdue(session, workspace_id, today)
    return await summarize_listed(session, workspace_id, listed, currency, account_ids, rates)


async def summarize_listed(
    session: AsyncSession,
    workspace_id: uuid.UUID,
    listed: list[Overdue],
    currency: str,
    account_ids: Optional[Iterable[uuid.UUID]] = None,
    rates: Optional[TodayRates] = None,
) -> Optional[OverdueOccurrencesSummary]:
    in_view = None if account_ids is None else set(account_ids)
    # A schedule in an ignored category moves no projection, so recording it would change nothing.
    ignored = set((await session.execute(select(Category.id).where(
        Category.workspace_id == workspace_id, Category.is_ignored.is_(True),
    ))).scalars().all())
    listed = [item for item in listed if item.schedule.category_id not in ignored]
    destinations = {
        item.schedule.destination_account_id for item in listed if is_transfer_schedule(item.schedule)
    }
    dest_currency: dict[uuid.UUID, str] = {}
    if destinations:
        rows = await session.execute(select(Account.id, Account.currency).where(
            Account.workspace_id == workspace_id, Account.id.in_(destinations),
        ))
        dest_currency = {account_id: ccy for account_id, ccy in rows.all()}

    rates = rates or TodayRates(session)
    unconverted: set[str] = set()
    totals = {"outflow": ZERO, "inflow": ZERO, "transfer": ZERO}
    count = 0
    oldest: Optional[date] = None

    async def add(bucket: str, amount: Decimal, ccy: str) -> None:
        if code(ccy) == code(currency):
            totals[bucket] += amount
            return
        rate = await rates.known(ccy, currency)
        if rate is None:
            unconverted.add(code(ccy))
            return
        totals[bucket] += (amount * rate).quantize(Decimal("0.01"))

    for item in listed:
        rec = item.schedule
        source_in = in_view is None or rec.account_id in in_view
        if is_transfer_schedule(rec):
            dest_in = in_view is None or rec.destination_account_id in in_view
            if not (source_in or dest_in):
                continue
            received = rec.destination_amount if rec.destination_amount is not None else rec.amount
            received_ccy = dest_currency.get(rec.destination_account_id, rec.currency)
            if source_in and dest_in:
                await add("transfer", rec.amount, rec.currency)
            elif source_in:
                await add("outflow", rec.amount, rec.currency)
            else:
                await add("inflow", received, received_ccy)
        else:
            if not source_in:
                continue
            await add("inflow" if rec.type == "credit" else "outflow", rec.amount, rec.currency)
        count += 1
        oldest = item.date if oldest is None or item.date < oldest else oldest

    if not count or oldest is None:
        return None
    return OverdueOccurrencesSummary(
        count=count,
        outflow=totals["outflow"],
        inflow=totals["inflow"],
        transfer=totals["transfer"],
        oldest_date=oldest.isoformat(),
        unconverted_currencies=sorted(unconverted),
    )

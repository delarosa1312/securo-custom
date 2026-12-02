"""A month's cash flow and results for the dashboard (issue #98, D-037), read from the calendar.

The calendar already walks a month for any account list: confirmed days to today, projected days
after, every movement listed per day. This turns it into the chart's series (lowest point, first
day below zero) and the month results: income, expenses and net (confirmed, and projected for the
whole month), transfers in and out of the selection (a transfer between two selected accounts is
internal and in neither), opening and closing balance. Two more figures make the parts add up:

    opening + income - expenses + transfers in - transfers out + other movements
        + exchange rate adjustment = closing

"Other movements" are rows kept out of income and expenses (excluded from P&L, opening balances).
"Exchange rate adjustment" is what is left: a row shown at today's rate while it moves its account by
a saved conversion, and the rate change of foreign money held (zero with one currency, tested).
Committed only: no estimate or budget is in the calendar. Viewing writes nothing.
"""
from __future__ import annotations

import uuid
from dataclasses import dataclass, field
from datetime import date, timedelta
from decimal import Decimal
from typing import Optional

from sqlalchemy.ext.asyncio import AsyncSession

from app.core.app_clock import app_today
from app.fork.account_projection import ZERO, money, month_bounds


@dataclass
class Movement:
    description: str
    amount: Decimal  # signed, viewer's currency
    kind: str  # actual or projected
    transfer: Optional[str] = None  # in, out, internal
    account_name: Optional[str] = None
    id: Optional[uuid.UUID] = None
    recurring_id: Optional[uuid.UUID] = None


@dataclass
class Day:
    date: date
    balance: Decimal
    projected: bool
    income: Decimal = ZERO
    expenses: Decimal = ZERO
    transfers_in: Decimal = ZERO
    transfers_out: Decimal = ZERO
    movements: list[Movement] = field(default_factory=list)


@dataclass
class Figures:
    income: Decimal = ZERO
    expenses: Decimal = ZERO
    transfers_in: Decimal = ZERO
    transfers_out: Decimal = ZERO
    internal_transfers: Decimal = ZERO
    other: Decimal = ZERO

    @property
    def net(self) -> Decimal:
        return self.income - self.expenses


@dataclass
class MonthFlow:
    month: date
    today: date
    currency: str
    opening: Decimal  # the balance at the end of the day before the month
    closing: Decimal  # the month's last day (projected when it is after today)
    confirmed_balance: Decimal  # today's, or the closing of a month that has passed
    confirmed_on: date
    confirmed: Figures  # movements on days up to today
    projected: Figures  # the whole month, confirmed plus still expected
    fx_adjustment: Decimal
    lowest: Optional[Day]
    first_negative: Optional[date]
    days: list[Day]


def _signed(item) -> Decimal:
    value = Decimal(str(item.amount_primary if item.amount_primary is not None else item.amount))
    return abs(value) if item.type == "credit" else -abs(value)


def _transfer_key(item):
    if item.transfer_pair_id:
        return ("pair", item.transfer_pair_id)
    if item.recurring_id:
        return ("rule", item.recurring_id, item.date)
    return None


def _classify(items) -> dict[int, str]:
    """in, out or internal for each counted transfer item (by position): internal when both legs are listed."""
    sides: dict = {}
    for i, item in enumerate(items):
        key = _transfer_key(item)
        if key is not None:
            sides.setdefault(key, set()).add(item.type)
    found = {}
    for i, item in enumerate(items):
        key = _transfer_key(item)
        if key is not None and sides[key] == {"credit", "debit"}:
            found[i] = "internal"
        else:
            found[i] = "in" if item.type == "credit" else "out"
    return found


async def _silent_placeholders(session, workspace_id, today: date, days) -> set:
    """Rows the calendar lists but no balance moves by (#39): a placeholder generated from a schedule on a connected
    account, pending and dated today or earlier (the bank's own row for it is usually in the provider's figure)."""
    from sqlalchemy import select

    from app.models.account import Account
    from app.models.transaction import Transaction

    ids = {
        item.id for day in days for item in day.items
        if item.id is not None and item.kind == "projected" and item.status == "pending" and item.date <= today
        and item.source == "recurring"
    }
    if not ids:
        return set()
    result = await session.execute(
        select(Transaction.id).join(Account, Transaction.account_id == Account.id).where(
            Transaction.workspace_id == workspace_id, Transaction.id.in_(ids), Account.connection_id.is_not(None),
        )
    )
    return set(result.scalars().all())


async def month_flow(
    session: AsyncSession,
    workspace_id: uuid.UUID,
    user_id: uuid.UUID,
    month: Optional[date] = None,
    account_ids: Optional[list[uuid.UUID]] = None,
) -> MonthFlow:
    from app.services.transaction_calendar_service import get_transaction_calendar

    today = app_today()
    month_start, month_end = month_bounds(month or today)
    # Movement dates ("bank" basis): a balance moves on a row's own date, so the results do too (a bill date or a
    # reporting date does not move money); the closing is the same on either basis.
    calendar = await get_transaction_calendar(
        session, workspace_id, user_id, month_start, account_ids, date_basis="bank",
    )
    silent = await _silent_placeholders(session, workspace_id, today, calendar.days)
    in_month = [d for d in calendar.days if d.in_month]
    before = [d for d in calendar.days if d.date == month_start - timedelta(days=1)]
    if before:
        opening = money(before[0].ending_balance)
    else:
        previous = await get_transaction_calendar(
            session, workspace_id, user_id, (month_start - timedelta(days=1)).replace(day=1), account_ids,
            date_basis="bank",
        )
        last = [d for d in previous.days if d.date == month_start - timedelta(days=1)]
        opening = money(last[0].ending_balance) if last else ZERO

    confirmed, projected = Figures(), Figures()
    days: list[Day] = []
    for cal_day in in_month:
        day = Day(date=cal_day.date, balance=money(cal_day.ending_balance), projected=cal_day.date > today)
        counted = [item for item in cal_day.items if not item.is_ignored and item.id not in silent]
        quiet_income = sum((abs(_signed(i)) for i in cal_day.items if i.id in silent and i.type == "credit"), ZERO)
        quiet_expense = sum((abs(_signed(i)) for i in cal_day.items if i.id in silent and i.type == "debit"), ZERO)
        sides = _classify(counted)
        for i, item in enumerate(counted):
            amount = _signed(item)
            transfer = sides[i] if item.is_transfer else None
            day.movements.append(Movement(
                description=item.description, amount=money(amount), kind=item.kind, transfer=transfer,
                account_name=item.account_name, id=item.id, recurring_id=item.recurring_id,
            ))
            buckets = [projected] + ([confirmed] if item.kind == "actual" else [])
            if transfer is not None:
                for figures in buckets:
                    if transfer == "internal":
                        if item.type == "debit":
                            figures.internal_transfers += abs(amount)
                    elif transfer == "in":
                        figures.transfers_in += abs(amount)
                    else:
                        figures.transfers_out += abs(amount)
                if transfer == "in":
                    day.transfers_in += abs(amount)
                elif transfer == "out":
                    day.transfers_out += abs(amount)
            elif item.exclude_from_pnl or item.source == "opening_balance":
                for figures in buckets:
                    figures.other += amount
        # Income and expenses as the calendar counts them (a split row part by part).
        day.income = money(cal_day.actual_income + cal_day.projected_income) - quiet_income
        day.expenses = money(cal_day.actual_expense + cal_day.projected_expense) - quiet_expense
        confirmed.income += money(cal_day.actual_income)
        confirmed.expenses += money(cal_day.actual_expense)
        projected.income += day.income
        projected.expenses += day.expenses
        days.append(day)

    closing = days[-1].balance if days else opening
    explained = (
        projected.income - projected.expenses + projected.transfers_in - projected.transfers_out + projected.other
    )
    confirmed_on = month_end - timedelta(days=1) if month_end <= today else today
    confirmed_balance = next((d.balance for d in days if d.date == confirmed_on), None)
    if confirmed_balance is None:
        from app.fork.account_projection import projected_balances_by_account

        balances = await projected_balances_by_account(session, workspace_id, user_id, today, account_ids)
        confirmed_balance = balances.totals.confirmed

    ahead = [d for d in days if d.date >= today] or days
    lowest = min(ahead, key=lambda d: (d.balance, d.date)) if ahead else None
    first_negative = next((d.date for d in ahead if d.balance < 0), None)
    return MonthFlow(
        month=month_start,
        today=today,
        currency=calendar.currency,
        opening=opening,
        closing=closing,
        confirmed_balance=confirmed_balance,
        confirmed_on=confirmed_on,
        confirmed=confirmed,
        projected=projected,
        fx_adjustment=closing - opening - explained,
        lowest=lowest,
        first_negative=first_negative,
        days=days,
    )

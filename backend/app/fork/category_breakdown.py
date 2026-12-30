"""Income and expenses by category for a month, confirmed and projected (issue #98, D7).

The refund rule is upstream's (ADR 0086, D-053): a credit filed in a category marked as income, or
in none, is income; a credit in any other category is money back and lowers that category's
spending, below zero when it gives back more than the month spent. A debit is always spending. So
every line adds up to the dashboard card's income and expenses. With no account filter, a refund
linked to its purchase counts in the purchase's month only, and a row shared with other people
counts at the user's share, as on the card.

Confirmed: posted rows up to today. Projected: plus pending and
future rows and recurring occurrences of the month, the same pieces as the dashboard card's
projected income and expenses. Transfers and transfer-like categories are neither. Viewing writes
nothing.
"""
from __future__ import annotations

import uuid
from dataclasses import dataclass, field
from datetime import date
from decimal import Decimal
from typing import Optional

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.app_clock import app_today
from app.core.config import get_settings
from app.fork.account_projection import ZERO, money, month_bounds
from app.fork.linked_refunds import EXPENSE, INCOME, Offset, sided
from app.models.category import Category
from app.models.transaction import Transaction
from app.models.user import User


@dataclass
class CategoryLine:
    category_id: Optional[uuid.UUID]
    name: Optional[str]
    icon: Optional[str]
    color: Optional[str]
    confirmed: Decimal
    projected: Decimal


@dataclass
class Breakdown:
    month: date
    currency: str
    income: list[CategoryLine]
    expenses: list[CategoryLine]
    # Currencies left out of the totals for want of a rate (D-049).
    unconverted_currencies: list[str] = field(default_factory=list)

    def total(self, side: str, figure: str) -> Decimal:
        return sum((getattr(line, figure) for line in getattr(self, side)), ZERO)


class _Sums:
    """Amounts by ``(category, side)``."""

    def __init__(self) -> None:
        self.confirmed: dict = {}
        self.projected: dict = {}

    def add(self, category_id, side: str, amount: Decimal, confirmed: bool) -> None:
        targets = [self.projected] + ([self.confirmed] if confirmed else [])
        for target in targets:
            target[(category_id, side)] = target.get((category_id, side), ZERO) + amount


def _side(tx_type: str, is_money_back: bool) -> tuple[str, int]:
    """The side an amount counts on, and its sign there."""
    if tx_type != "credit":
        return EXPENSE, 1
    return (EXPENSE, -1) if is_money_back else (INCOME, 1)


async def _posted_offsets(session, user_id, workspace_id, start, end, accrual: bool, primary: str) -> list[Offset]:
    """What the card takes off the posted rows, by category: links between a refund and its purchase, and the
    other people's part of shared rows (`owner_split_offset_pnl`)."""
    from app.services._query_filters import (
        _others_share_in_primary,
        _owner_split_rows,
        credit_lines,
        money_back_ids,
        share_by_line,
    )
    from app.services.reimbursement_netting import reimbursement_offset_parts

    found = await sided(session, await reimbursement_offset_parts(
        session, user_id, start, end, use_effective_date=accrual, primary_currency=primary, workspace_id=workspace_id,
    ))
    rows = await _owner_split_rows(
        session, user_id, start, end, accrual, workspace_id, primary_currency=primary, stamped_members_only=True,
    )
    lines = await credit_lines(session, [row.id for row in rows if row.type == "credit"])
    money_back = await money_back_ids(
        session,
        [row.category_id for row in rows if row.type == "credit"]
        + [category_id for parts in lines.values() for category_id, _amount, _counts in parts],
    )
    rates: dict = {}
    for row in rows:
        share = await _others_share_in_primary(session, row, primary, rates)
        if share is None:
            continue
        shares = share_by_line(row.category_id, share, lines.get(row.id)) if row.type == "credit" else [
            (row.category_id, share)
        ]
        for category_id, part in shares:
            side, sign = _side(row.type, category_id in money_back)
            found.append(Offset(category_id, side, sign * Decimal(str(part))))
    return found


async def category_breakdown(
    session: AsyncSession,
    workspace_id: uuid.UUID,
    user_id: uuid.UUID,
    month: Optional[date] = None,
    account_ids: Optional[list[uuid.UUID]] = None,
) -> Breakdown:
    from app.fork import fx_projection_hooks as fork_fx
    from app.services._query_filters import (
        category_counts_as_pnl,
        counts_as_user_pnl,
        forecast_owner_share_fractions,
        line_category_id,
        line_cents_after_share,
        line_primary_or_amount,
        money_back_ids,
        pnl_direction,
        reporting_date_col,
        unconverted_currencies_in,
        user_pnl_parts,
        with_category_lines,
    )
    from app.services.admin_service import get_credit_card_accounting_mode
    from app.services.dashboard_service import _get_forecast_transactions, _get_recurring_projections
    from app.services.fx_rate_service import convert_or_none
    from app.services.viewer_currency import viewer_currency

    today = app_today()
    month_start, month_end = month_bounds(month or today)
    user = await session.get(User, user_id)
    primary = user.primary_currency if user else get_settings().default_currency
    viewer = await viewer_currency(session, primary)
    accounting_mode = await get_credit_card_accounting_mode(session)
    report_date = reporting_date_col(accounting_mode)
    sums = _Sums()
    if account_ids is not None and not account_ids:
        return Breakdown(month_start, primary, [], [])
    acct_filter = [Transaction.account_id.in_(account_ids)] if account_ids is not None else []

    amount = line_primary_or_amount(viewer, strict=True)
    left_out: set[str] = set()

    def posted_rows(*columns):
        return with_category_lines(select(*columns).select_from(Transaction)).where(
            Transaction.workspace_id == workspace_id,
            report_date >= month_start,
            report_date < month_end,
            report_date <= today,
            Transaction.source != "opening_balance",
            Transaction.status == "posted",
            counts_as_user_pnl(line_category_id()),
            *acct_filter,
        )

    left_out.update(await unconverted_currencies_in(session, posted_rows, viewer=viewer))
    posted = (await session.execute(
        posted_rows(line_category_id(), Transaction.type, func.sum(func.abs(amount)))
        .group_by(line_category_id(), Transaction.type)
    )).all()
    money_back = await money_back_ids(session, [category_id for category_id, tx_type, _ in posted if tx_type == "credit"])
    for category_id, tx_type, total in posted:
        side, sign = _side(tx_type, category_id in money_back)
        sums.add(category_id, side, sign * money(total), confirmed=True)
    if account_ids is None:
        for offset in await _posted_offsets(
            session, user_id, workspace_id, month_start, month_end, accounting_mode == "accrual", primary,
        ):
            sums.add(offset.category_id, offset.side, -offset.amount, confirmed=True)

    fx_today = fork_fx.TodayRates(session)
    forecast = await _get_forecast_transactions(
        session, workspace_id, month_start, month_end, account_ids, range_date_col=report_date,
    )
    fractions = (
        await forecast_owner_share_fractions(session, user_id, forecast, primary_currency=primary)
        if account_ids is None else {}
    )
    for tx in forecast:
        parts = user_pnl_parts(tx)
        if not parts:
            continue
        stamped = await fork_fx.forecast_row(session, viewer, tx, fx_today)
        if stamped is None:
            stamped, _ = await convert_or_none(session, abs(Decimal(str(tx.amount))), tx.currency, primary)
            if stamped is None:
                left_out.add(tx.currency.upper())
                continue
        whole = abs(Decimal(str(stamped)))
        share = fractions.get(tx.id, Decimal("1"))
        if tx.has_category_lines and tx.category_lines:
            cents = line_cents_after_share(tx, whole, share, whole_row=bool(share != 1 and tx.splits))
            counted = [
                (line.category_id, line.category, part) for line, part in zip(tx.category_lines, cents)
                if category_counts_as_pnl(line.category)
            ]
        else:
            counted = [(tx.category_id, tx.category, money(whole * share))]
        for category_id, category, part in counted:
            side, sign = _side(tx.type, pnl_direction(tx.type, category) != "income")
            sums.add(category_id, side, sign * part, confirmed=False)

    projections = await _get_recurring_projections(
        session, workspace_id, month_start, month_end, account_ids, accounting_mode=accounting_mode,
    )
    money_back = await money_back_ids(session, [p["category_id"] for p in projections if p["type"] == "credit"])
    for proj in projections:
        converted, _ = await convert_or_none(session, Decimal(str(proj["amount"])), proj["currency"], primary)
        if converted is None:
            left_out.add(proj["currency"].upper())
            continue
        part = money(abs(Decimal(str(converted))))
        side, sign = _side(proj["type"], proj["category_id"] in money_back)
        sums.add(proj["category_id"], side, sign * part, confirmed=False)

    ids = {category_id for category_id, _ in sums.projected if category_id is not None}
    meta = {
        c.id: c for c in (await session.execute(select(Category).where(Category.id.in_(ids)))).scalars().all()
    } if ids else {}
    income: list[CategoryLine] = []
    expenses: list[CategoryLine] = []
    for (category_id, side), projected in sums.projected.items():
        confirmed = money(sums.confirmed.get((category_id, side), ZERO))
        projected = money(projected)
        if not confirmed and not projected:
            continue
        category = meta.get(category_id) if category_id else None
        (income if side == INCOME else expenses).append(CategoryLine(
            category_id=category_id,
            name=category.name if category else None,
            icon=category.icon if category else None,
            color=category.color if category else None,
            confirmed=confirmed,
            projected=projected,
        ))
    key = lambda line: (-line.projected, -line.confirmed, (line.name or "").lower())  # noqa: E731
    return Breakdown(month_start, primary, sorted(income, key=key), sorted(expenses, key=key), sorted(left_out))

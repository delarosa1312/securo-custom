"""Income and expenses by category for a month, confirmed and projected (issue #98, D7).

A credit in a category nets against that category's debits of the same month first (Q9, Q21:
a refund lowers spending, it is not income), so a category is income when its credits exceed its
debits and spending otherwise. Confirmed: posted rows up to today. Projected: plus pending and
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

from sqlalchemy import case, func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.app_clock import app_today
from app.core.config import get_settings
from app.fork.account_projection import ZERO, money, month_bounds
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


_UNCATEGORIZED_IN, _UNCATEGORIZED_OUT = "uncategorized-in", "uncategorized-out"


class _Net:
    def __init__(self) -> None:
        self.confirmed: dict = {}
        self.projected: dict = {}

    def add(self, category_id, signed: Decimal, confirmed: bool) -> None:
        if category_id is None:
            # No category is not one category: uncategorized money in and out are not netted against each other.
            category_id = _UNCATEGORIZED_IN if signed > 0 else _UNCATEGORIZED_OUT
        targets = [self.projected] + ([self.confirmed] if confirmed else [])
        for target in targets:
            target[category_id] = target.get(category_id, ZERO) + signed


async def category_breakdown(
    session: AsyncSession,
    workspace_id: uuid.UUID,
    user_id: uuid.UUID,
    month: Optional[date] = None,
    account_ids: Optional[list[uuid.UUID]] = None,
) -> Breakdown:
    from app.fork import fx_projection_hooks as fork_fx
    from app.services._query_filters import (
        counts_as_user_pnl,
        line_category_id,
        line_primary_or_amount,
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
    net = _Net()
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
    posted = await session.execute(
        posted_rows(
            line_category_id(),
            Transaction.type,
            func.sum(case((Transaction.type == "credit", amount), else_=-amount)),
        ).group_by(line_category_id(), Transaction.type)
    )
    for category_id, _type, signed in posted.all():
        net.add(category_id, money(signed), confirmed=True)

    fx_today = fork_fx.TodayRates(session)
    for tx in await _get_forecast_transactions(
        session, workspace_id, month_start, month_end, account_ids, range_date_col=report_date,
    ):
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
        for category_id, _category, ratio in parts:
            part = money(whole * Decimal(str(ratio)))
            net.add(category_id, part if tx.type == "credit" else -part, confirmed=False)

    for proj in await _get_recurring_projections(
        session, workspace_id, month_start, month_end, account_ids, accounting_mode=accounting_mode,
    ):
        converted, _ = await convert_or_none(session, Decimal(str(proj["amount"])), proj["currency"], primary)
        if converted is None:
            left_out.add(proj["currency"].upper())
            continue
        part = money(abs(Decimal(str(converted))))
        net.add(proj["category_id"], part if proj["type"] == "credit" else -part, confirmed=False)

    ids = {cid for cid in [*net.projected, *net.confirmed] if isinstance(cid, uuid.UUID)}
    meta = {
        c.id: c for c in (await session.execute(select(Category).where(Category.id.in_(ids)))).scalars().all()
    } if ids else {}
    income, expenses = [], []
    for key in set(net.projected) | set(net.confirmed):
        confirmed = net.confirmed.get(key, ZERO)
        projected = net.projected.get(key, ZERO)
        category_id = key if isinstance(key, uuid.UUID) else None
        category = meta.get(category_id) if category_id else None

        def line(confirmed_part: Decimal, projected_part: Decimal) -> CategoryLine:
            return CategoryLine(
                category_id=category_id,
                name=category.name if category else None,
                icon=category.icon if category else None,
                color=category.color if category else None,
                confirmed=max(confirmed_part, ZERO),
                projected=max(projected_part, ZERO),
            )

        # Each figure on its own side: a category can be income so far and spending by the month's end.
        if confirmed > 0 or projected > 0:
            income.append(line(confirmed, projected))
        if confirmed < 0 or projected < 0:
            expenses.append(line(-confirmed, -projected))
    key = lambda line: (-line.projected, -line.confirmed, (line.name or "").lower())  # noqa: E731
    return Breakdown(month_start, primary, sorted(income, key=key), sorted(expenses, key=key), sorted(left_out))

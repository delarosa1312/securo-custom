"""Spending provisions (#99, D-038): a schedule that counts only what is left of its month.

A provision ("Leisure 300 a month") is never written as a row. Each occurrence counts
``max(amount - used, 0)``, where ``used`` is the month's net spending in the schedule's category: posted and
pending expense rows less refunds (credits) in that category, floored at zero (Q9, Q21), on every account of
the workspace, by the row's own date. Every projection asks ``ProvisionLedger.count`` for the amount and the
day an occurrence counts on, so all views give the same figure.
"""
from __future__ import annotations

import uuid
from collections.abc import Collection, Iterable
from dataclasses import dataclass, field
from datetime import date, timedelta
from decimal import Decimal
from typing import Any, Optional

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.app_clock import app_today
from app.models.recurring_transaction import RecurringTransaction
from app.models.transaction import Transaction
from app.services._query_filters import counts_as_pnl, line_amount, line_category_id, with_category_lines

ZERO = Decimal("0")
CENT = Decimal("0.01")

NEEDS_ONE_EXPENSE_CATEGORY = (
    "A provision needs an expense schedule with one category (not split across categories, not a transfer)."
)


# More than one occurrence in a month would each subtract the same month's spending.
SEVERAL_A_MONTH = ("weekly", "biweekly")
NOT_SEVERAL_A_MONTH = "A provision counts what its month has left, so it cannot repeat weekly or every two weeks."


def check(
    is_provision: bool, type_: Optional[str], category_id: Any, has_lines: bool, destination: Any,
    frequency: Optional[str],
) -> None:
    """Refuse a provision the calculation cannot read: it nets one category's spending once a month."""
    if not is_provision:
        return
    if type_ != "debit" or category_id is None or has_lines or destination is not None:
        raise ValueError(NEEDS_ONE_EXPENSE_CATEGORY)
    if frequency in SEVERAL_A_MONTH:
        raise ValueError(NOT_SEVERAL_A_MONTH)


def month_start(day: date) -> date:
    return day.replace(day=1)


def remaining(amount: Decimal, used: Decimal) -> Decimal:
    """What a provision of ``amount`` still counts after ``used`` was spent in its month."""
    return max(abs(amount) - max(used, ZERO), ZERO).quantize(CENT)


def count_on(occurrence: date, today: date) -> Optional[date]:
    """The day an occurrence counts on: its own after today; tomorrow while its month is not over; else never.

    Nothing is recorded for a provision, so one dated today or earlier is never overdue: what its month has
    left counts from tomorrow, and a month that has ended has nothing left to spend.
    """
    if occurrence > today:
        return occurrence
    tomorrow = today + timedelta(days=1)
    if month_start(tomorrow) == month_start(occurrence):
        return tomorrow
    return None


@dataclass(frozen=True)
class ProvisionCount:
    on: Optional[date]  # None: counts nowhere
    amount: Decimal  # what is left, in the schedule's currency
    used: Decimal  # the month's net spending in the category, in the schedule's currency
    month: date

    @property
    def counts(self) -> bool:
        return self.on is not None and self.amount > ZERO

    @property
    def label(self) -> str:
        return f"Provision, {self.used:.2f} used"


@dataclass
class ProvisionLedger:
    """Each provision category's net spending per month and currency, read once per view."""

    today: date
    spent: dict[tuple[uuid.UUID, date, str], Decimal] = field(default_factory=dict)
    # Spending in a currency with no rate on its day: left out of ``used``, reported here.
    unconverted_currencies: set[str] = field(default_factory=set)

    def used(self, rule: RecurringTransaction, occurrence: date) -> Decimal:
        if rule.category_id is None:
            return ZERO
        return max(self.spent.get((rule.category_id, month_start(occurrence), rule.currency), ZERO), ZERO)

    def count(self, rule: Any, occurrence: date) -> Optional[ProvisionCount]:
        """None for a schedule that is not a provision (the caller counts it as before)."""
        if not getattr(rule, "is_provision", False):
            return None
        used = self.used(rule, occurrence)
        return ProvisionCount(
            on=count_on(occurrence, self.today),
            amount=remaining(Decimal(str(rule.amount)), used),
            used=used.quantize(CENT),
            month=month_start(occurrence),
        )


def _next_month(day: date) -> date:
    return (day.replace(day=28) + timedelta(days=4)).replace(day=1)


async def load(
    session: AsyncSession,
    workspace_id: uuid.UUID,
    rules: Iterable[Any],
    start: date,
    end: date,
    today: Optional[date] = None,
) -> ProvisionLedger:
    """The spending the provisions among ``rules`` read for occurrences in ``[start, end)``.

    The current month is always read, since an occurrence dated earlier in it counts from tomorrow.
    No provision among ``rules``, no query.
    """
    from app.services.fx_rate_service import convert_or_none

    today = today or app_today()
    ledger = ProvisionLedger(today=today)
    wanted: dict[uuid.UUID, set[str]] = {}
    for rule in rules:
        if getattr(rule, "is_provision", False) and rule.category_id is not None:
            wanted.setdefault(rule.category_id, set()).add(rule.currency)
    if not wanted:
        return ledger
    first = month_start(min(start, today))
    last = _next_month(max(end, today))
    category = line_category_id()
    rows = (await session.execute(
        with_category_lines(
            select(
                category,
                Transaction.date,
                Transaction.type,
                Transaction.currency,
                func.sum(func.abs(line_amount())),
            ).select_from(Transaction)
        ).where(
            Transaction.workspace_id == workspace_id,
            Transaction.status.in_(("posted", "pending")),
            Transaction.source != "opening_balance",
            Transaction.date >= first,
            Transaction.date < last,
            category.in_(list(wanted)),
            counts_as_pnl(category),
        # Grouped by day, not month: the same SQL on SQLite and PostgreSQL; months are formed below.
        ).group_by(category, Transaction.date, Transaction.type, Transaction.currency)
    )).all()
    for category_id, on, tx_type, currency, total in rows:
        amount = Decimal(str(total or 0))
        for rule_currency in wanted.get(category_id, ()):
            converted = amount
            if currency != rule_currency:
                converted, _ = await convert_or_none(
                    session, amount, currency, rule_currency, min(on, today), allow_fetch=False
                )
                if converted is None:
                    ledger.unconverted_currencies.add(currency)
                    continue
            key = (category_id, month_start(on), rule_currency)
            signed = -converted if tx_type == "credit" else converted
            ledger.spent[key] = ledger.spent.get(key, ZERO) + signed
    return ledger


@dataclass(frozen=True)
class ProvisionItem:
    occurrence: date  # the schedule's own date
    on: date  # the day it counts on (tomorrow for one dated today or earlier this month)
    amount: Decimal  # what its month has left, in the schedule's currency
    used: Decimal

    @property
    def label(self) -> str:
        return f"Provision, {self.used:.2f} used"


def dated(
    rule: Any,
    ledger: ProvisionLedger,
    range_start: date,
    range_end: date,
    skip: Collection[tuple[Any, date]] = (),
) -> list[ProvisionItem]:
    """A provision's occurrences that count on a day in ``[range_start, range_end)``, with what each has left.

    Expanded from the schedule itself, the current month included (one dated today or earlier counts from
    tomorrow), so a view whose window starts tomorrow still gets this month's rest. An occurrence already a row
    (generated before the switch, in ``skip`` as ``(rule id, date)``) counts as that row; nothing left, nothing.
    """
    from app.services.recurring_transaction_service import get_occurrences_in_range

    today = ledger.today
    first = min(range_start, month_start(today))
    items: list[ProvisionItem] = []
    for occurrence in get_occurrences_in_range(
        start=rule.next_occurrence,
        frequency=rule.frequency,
        end_date=rule.end_date,
        range_start=first,
        range_end=range_end,
        intended_day=rule.day_of_month or rule.start_date.day,
        weekend_adjustment=rule.weekend_adjustment,
    ):
        if (rule.id, occurrence) in skip:
            continue
        count = ledger.count(rule, occurrence)
        if count is None or not count.counts or count.on is None:
            continue
        if range_start <= count.on < range_end:
            items.append(ProvisionItem(occurrence, count.on, count.amount, count.used))
    return items

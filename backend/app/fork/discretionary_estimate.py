"""The discretionary spending estimate (F-003, issue #9): pure arithmetic, no database.

Plain inputs in, exact ``Decimal`` out. The caller reads the history (one line per
category part of a posted P&L row, in the view's currency) and says which lines
are left out and why; this module turns it into monthly totals, one monthly
estimate and the dated daily amounts a projection adds as spending.

Rules (docs/fork/guides/discretionary-estimate.md):
- the history window is the last ``lookback`` complete calendar months before the
  current one; months before the first spending in scope are not counted;
- refunds: a credit nets against spending of its own category in the month it
  posts, never below zero for that category and month; credits with no category
  never net (it could be income);
- methods: ``mean``, ``median`` (of the monthly totals; an even count takes the
  mean of the middle two), ``trimmed_mean`` (drops the highest and lowest
  ``TRIM_FRACTION`` of months, rounded down), ``fixed`` (an amount per month),
  ``budgets`` (no historical part); ``securo`` is upstream's calculation and is
  never computed here;
- a future month's estimate is spread evenly over its days, cents split as the
  budget layer does; the current month spreads what is left of the estimate
  after this month's spending so far, from tomorrow.
"""
from __future__ import annotations

from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass, field
from datetime import date, timedelta
from decimal import ROUND_HALF_UP, Decimal
from typing import Literal, Optional

from app.fork.budget_forecast import (
    CENT,
    ZERO,
    horizon_months,
    next_month,
    spread_days,
    spread_evenly,
)

Method = Literal["securo", "mean", "median", "trimmed_mean", "fixed", "budgets"]
METHODS: tuple[str, ...] = ("securo", "mean", "median", "trimmed_mean", "fixed", "budgets")
HISTORICAL_METHODS = frozenset({"mean", "median", "trimmed_mean"})
DEFAULT_METHOD: Method = "securo"
DEFAULT_LOOKBACK_MONTHS = 6
MIN_LOOKBACK_MONTHS = 1
MAX_LOOKBACK_MONTHS = 24
TRIM_FRACTION = Decimal("0.2")

# Why a line is not counted.
LeftOutReason = Literal["scheduled", "transaction", "category"]


def to_cents(amount: Decimal) -> Decimal:
    return Decimal(amount).quantize(CENT, rounding=ROUND_HALF_UP)


def previous_month(month_start: date) -> date:
    if month_start.month == 1:
        return date(month_start.year - 1, 12, 1)
    return date(month_start.year, month_start.month - 1, 1)


def window_months(today: date, lookback: int, first_spending: Optional[date]) -> list[date]:
    """First days of the complete months the estimate reads, oldest first.

    The last ``lookback`` months before today's, never before the month of the
    first spending in scope: a household with two months of history gets two.
    """
    if first_spending is None:
        return []
    earliest = first_spending.replace(day=1)
    months: list[date] = []
    cursor = previous_month(today.replace(day=1))
    while len(months) < lookback and cursor >= earliest:
        months.append(cursor)
        cursor = previous_month(cursor)
    return list(reversed(months))


@dataclass(frozen=True)
class HistoryLine:
    """One category part of a posted P&L row, in the view's currency.

    ``amount`` is positive. ``is_credit`` marks money coming back (a refund).
    """

    on: date
    amount: Decimal
    is_credit: bool
    category_id: Optional[str] = None
    transaction_id: Optional[str] = None
    left_out: Optional[LeftOutReason] = None


@dataclass
class CategoryMonth:
    spent: Decimal = ZERO
    refunded: Decimal = ZERO

    @property
    def counted(self) -> Decimal:
        return max(self.spent - self.refunded, ZERO)

    @property
    def refunds_netted(self) -> Decimal:
        return min(self.refunded, self.spent)


@dataclass
class MonthHistory:
    """What one history month holds: gross spending, what was left out, refunds netted, counted."""

    month: date
    left_out: dict[str, Decimal] = field(default_factory=dict)  # reason -> amount
    categories: dict[Optional[str], CategoryMonth] = field(default_factory=dict)

    @property
    def spending(self) -> Decimal:
        return self.in_scope + self.left_out_total

    @property
    def in_scope(self) -> Decimal:
        """Spending kept in scope, before refunds."""
        return sum((c.spent for c in self.categories.values()), ZERO)

    @property
    def left_out_total(self) -> Decimal:
        return sum(self.left_out.values(), ZERO)

    @property
    def refunds(self) -> Decimal:
        return sum((c.refunds_netted for c in self.categories.values()), ZERO)

    def counted(self, without: Iterable[str] = ()) -> Decimal:
        skip = set(without)
        return sum((c.counted for key, c in self.categories.items() if key not in skip), ZERO)


def month_history(lines: Iterable[HistoryLine], months: Sequence[date]) -> list[MonthHistory]:
    """Group the lines into the window's months (lines outside it are ignored)."""
    by_month = {m: MonthHistory(month=m) for m in months}
    for line in lines:
        bucket = by_month.get(line.on.replace(day=1))
        if bucket is None or line.amount <= 0:
            continue
        if line.left_out is not None:
            if not line.is_credit:
                bucket.left_out[line.left_out] = bucket.left_out.get(line.left_out, ZERO) + line.amount
            continue
        if line.is_credit:
            if line.category_id is None:
                continue
            bucket.categories.setdefault(line.category_id, CategoryMonth()).refunded += line.amount
        else:
            bucket.categories.setdefault(line.category_id, CategoryMonth()).spent += line.amount
    return [by_month[m] for m in months]


def spent_this_month(lines: Iterable[HistoryLine], month_start: date, without: Iterable[str] = ()) -> Decimal:
    """This month's counted spending so far, with the same refund rule as the history."""
    [current] = month_history(lines, [month_start])
    return current.counted(without)


def estimate(method: str, totals: Sequence[Decimal], fixed_amount: Optional[Decimal] = None) -> Decimal:
    """One monthly amount from the monthly totals."""
    if method == "fixed":
        return to_cents(fixed_amount or ZERO)
    if method == "budgets" or not totals:
        return ZERO
    ordered = sorted(totals)
    if method == "median":
        middle = len(ordered) // 2
        if len(ordered) % 2:
            return to_cents(ordered[middle])
        return to_cents((ordered[middle - 1] + ordered[middle]) / 2)
    if method == "trimmed_mean":
        cut = int(len(ordered) * TRIM_FRACTION)
        if cut:
            ordered = ordered[cut:-cut]
        return to_cents(sum(ordered, ZERO) / len(ordered))
    if method == "mean":
        return to_cents(sum(ordered, ZERO) / len(ordered))
    raise ValueError(f"not an estimate method: {method}")


@dataclass(frozen=True)
class MonthEstimate:
    month: date
    estimate: Decimal  # the method's monthly amount for this month
    spent_so_far: Decimal  # current month only
    forecast: Decimal  # the part spread over this month's days in the horizon
    days: list[date]
    budgeted_left_out: tuple[str, ...] = ()
    scheduled: Decimal = ZERO  # spending of the same kind already scheduled this month (pending, dated ahead)


@dataclass
class EstimatePlan:
    method: str
    window: list[date]
    history: list[MonthHistory]
    months: list[MonthEstimate]
    daily: dict[date, Decimal]

    @property
    def total(self) -> Decimal:
        return sum((m.forecast for m in self.months), ZERO)


def plan_estimate(
    method: str,
    lines: Sequence[HistoryLine],
    window: Sequence[date],
    today: date,
    horizon_end: date,
    *,
    fixed_amount: Optional[Decimal] = None,
    budgeted: Optional[Mapping[date, Iterable[str]]] = None,
    current_month_lines: Sequence[HistoryLine] = (),
    ahead_lines: Sequence[HistoryLine] = (),
) -> EstimatePlan:
    """Estimate every month of the horizon and date it per day.

    ``budgeted`` maps a horizon month to the categories the budget layer carries
    that month (when the view includes budgets); their history leaves that
    month's estimate. ``current_month_lines`` are this month's lines up to today. ``ahead_lines`` are
    rows of the same kind the projection already holds (pending, or dated after today), each dated in the
    month it counts in: they cover that much of their month's estimate (the layer rule), as posted
    spending does.
    """
    if method not in METHODS or method == "securo":
        raise ValueError(f"not a fork estimate method: {method}")
    history = month_history(lines, window)
    budgeted = budgeted or {}
    current = today.replace(day=1)
    months: list[MonthEstimate] = []
    daily: dict[date, Decimal] = {}
    for month_start in horizon_months(today, horizon_end):
        skip = tuple(sorted(budgeted.get(month_start, ())))
        amount = estimate(method, [m.counted(skip) for m in history], fixed_amount)
        spent = ZERO
        if month_start == current:
            spent = to_cents(spent_this_month(current_month_lines, current, skip))
        covered = to_cents(spent_this_month(ahead_lines, month_start, skip))
        remaining = max(amount - spent - covered, ZERO)
        days = spread_days(month_start, today, horizon_end)
        month_days = spread_days(month_start, today, _month_last_day(month_start))
        if days and len(days) < len(month_days):
            # The horizon ends inside this month: only its share of the days.
            remaining = to_cents(remaining * len(days) / len(month_days))
        parts = spread_evenly(remaining, days)
        for day, part in parts:
            daily[day] = daily.get(day, ZERO) + part
        months.append(MonthEstimate(
            month=month_start, estimate=amount, spent_so_far=spent, scheduled=covered,
            forecast=sum((p for _, p in parts), ZERO), days=days, budgeted_left_out=skip,
        ))
    return EstimatePlan(method=method, window=list(window), history=history, months=months, daily=daily)


def _month_last_day(month_start: date) -> date:
    return next_month(month_start) - timedelta(days=1)

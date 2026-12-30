"""Spending provisions (#99, D-038): a schedule that counts only what is left of its month.

A provision ("Leisure 300 a month") is never written as a row. Each occurrence counts
``max(amount - used, 0)``, where ``used`` is the month's net spending in the schedule's category: posted and
pending expense rows less refunds (credits) in that category, floored at zero (Q9, Q21), on every account of
the workspace, by the row's own date. Every projection asks ``ProvisionLedger.count`` for the amount and the
day an occurrence counts on, so all views give the same figure.

Scope (#121, f010): a provision counts its exact category by default. With ``provision_include_group`` true it counts
every category of its category's group (Leisure 300 with Entertainment 100 spent, Entertainment in the Leisure
group, leaves 200). A category without a group falls back to the exact category. A group provision and a provision
of one category inside that group never count the same money twice: the inner ones count what they have left, and the
group counts what the whole group has left less what the inner ones already count, so together they never exceed
the group's allowance less its spending (Leisure 300, Entertainment 100, 40 spent in Entertainment: 200 + 60).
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
from app.services._query_filters import (
    counts_as_pnl,
    line_amount,
    line_category_id,
    money_back_ids,
    with_category_lines,
)

ZERO = Decimal("0")
CENT = Decimal("0.01")

NEEDS_ONE_EXPENSE_CATEGORY = (
    "A provision needs an expense schedule with one category (not split across categories, not a transfer)."
)


# More than one occurrence in a month would each subtract the same month's spending.
SEVERAL_A_MONTH = ("weekly", "biweekly", "fourweekly")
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


async def check_category(session: AsyncSession, is_provision: bool, category_id: Any) -> None:
    """A category treated as a transfer or ignored has no spending to net (`counts_as_pnl` leaves it out), so a
    provision there would count its whole amount on top of what was moved: refused like a transfer schedule."""
    if not is_provision or category_id is None:
        return
    from app.models.category import Category

    flags = (await session.execute(
        select(Category.treat_as_transfer, Category.is_ignored).where(Category.id == category_id)
    )).first()
    if flags is not None and (flags[0] or flags[1]):
        raise ValueError(NEEDS_ONE_EXPENSE_CATEGORY)


def scope_of(rule: Any, group_of: dict[uuid.UUID, Optional[uuid.UUID]]) -> Optional[uuid.UUID]:
    if getattr(rule, "provision_include_group", None) and group_of.get(rule.category_id) is not None:
        return group_of[rule.category_id]
    return rule.category_id


def month_start(day: date) -> date:
    return day.replace(day=1)


def remaining(amount: Decimal, used: Decimal) -> Decimal:
    """What a provision of ``amount`` still counts after ``used`` was spent in its month."""
    return max(abs(amount) - max(used, ZERO), ZERO).quantize(CENT)


def count_on(nominal: date, effective: date, today: date) -> Optional[date]:
    """The day an occurrence counts on: its own (weekend-adjusted) day after today; tomorrow while its nominal
    month is not over; else never.

    Nothing is recorded for a provision, so one dated today or earlier is never overdue: what its month has
    left counts from tomorrow, and a month that has ended has nothing left to spend. The month is the nominal
    date's, so a weekend adjustment never moves an allowance into another month.
    """
    if effective > today:
        return effective
    tomorrow = today + timedelta(days=1)
    if month_start(tomorrow) == month_start(nominal):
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
    """Each provision category's net spending per month and currency, read once per view, and what every
    provision occurrence of the workspace in those months has left once the month's spending is shared out."""

    today: date
    spent: dict[tuple[Optional[uuid.UUID], date, str], Decimal] = field(default_factory=dict)
    # category id -> its group id (#121), for the categories the provisions and their groups read.
    group_of: dict[uuid.UUID, Optional[uuid.UUID]] = field(default_factory=dict)
    # Spending in a currency with no rate on its day: left out of ``used``, reported here.
    unconverted_currencies: set[str] = field(default_factory=set)
    # (rule id, nominal date) -> what is left, after the provisions of the same category, month and currency
    # that come first (by date, then id) took their share of the month's spending.
    pooled: dict[tuple[uuid.UUID, date], Decimal] = field(default_factory=dict)
    # (rule id, date) already a row, skipped or edited (F-005), read over the ledger's own months: every view
    # skips the same occurrences, whatever window it read its own set over.
    handled: set[tuple[Any, date]] = field(default_factory=set)

    def scope(self, rule: Any) -> Optional[uuid.UUID]:
        """What the provision reads spending from: its category, or its category's group when it asks for it and
        the category has one (#121)."""
        return scope_of(rule, self.group_of)

    def used(self, rule: Any, nominal: date) -> Decimal:
        if rule.category_id is None:
            return ZERO
        return max(self.spent.get((self.scope(rule), month_start(nominal), rule.currency), ZERO), ZERO)

    def count(self, rule: Any, nominal: date, effective: Optional[date] = None) -> Optional[ProvisionCount]:
        """None for a schedule that is not a provision (the caller counts it as before)."""
        if not getattr(rule, "is_provision", False):
            return None
        used = self.used(rule, nominal)
        left = self.pooled.get((rule.id, nominal))
        if left is None:
            left = remaining(Decimal(str(rule.amount)), used)
        return ProvisionCount(
            on=count_on(nominal, effective or nominal, self.today),
            amount=left,
            used=used.quantize(CENT),
            month=month_start(nominal),
        )


def _next_month(day: date) -> date:
    return (day.replace(day=28) + timedelta(days=4)).replace(day=1)


def _first_month(today: date) -> date:
    """The earliest month whose occurrence can still count: last month's, moved past today by a weekend
    adjustment. Every view walks from here, whatever its window, so all of them see the same occurrences."""
    return month_start(month_start(today) - timedelta(days=1))


def _share_out(
    ledger: ProvisionLedger, provisions: Iterable[Any], first: date, last: date,
    rates: Optional[dict[tuple[str, str], Optional[Decimal]]] = None,
) -> None:
    """Two provisions of one scope share its month's spending once: outings 300 and cinema 100 with 120 spent leave
    180 and 100, never 180 and 0 or 180 and 280 twice over. A group provision (#121) also leaves out what the
    provisions of single categories inside its group already count, converted to the group's currency at ``rates``
    (#136); an occurrence that is already a row or skipped counts nothing, so it leaves nothing out of the group."""
    from app.fork.recurring_lifecycle import effective, nominal_dates

    groups: dict[tuple[Optional[uuid.UUID], date, str], list[tuple[date, str, Any]]] = {}
    for rule in provisions:
        for nominal in nominal_dates(rule, first, last):
            groups.setdefault((ledger.scope(rule), month_start(nominal), rule.currency), []).append(
                (nominal, str(rule.id), rule)
            )
    # The currencies of the group provisions of each (group, month): an inner allowance leaves out of one of them
    # only (its own currency when there is one, else the first), so two group provisions never both take it out.
    wide_currencies: dict[tuple[Optional[uuid.UUID], date], set[str]] = {}
    for (scope, month, currency), occurrences in groups.items():
        if any(ledger.scope(rule) != rule.category_id for _, _, rule in occurrences):
            wide_currencies.setdefault((scope, month), set()).add(currency)
    # Single-category provisions first, so a group provision can see what they count.
    inner_left: dict[tuple[uuid.UUID, date, str], Decimal] = {}
    for key, occurrences in sorted(groups.items(), key=lambda item: ledger.scope(item[1][0][2]) != item[1][0][2].category_id):
        wide = any(ledger.scope(rule) != rule.category_id for _, _, rule in occurrences)
        left_to_take = max(ledger.spent.get(key, ZERO), ZERO)
        if wide:
            left_to_take += _inner(ledger, key, inner_left, rates or {}, wide_currencies)
        for nominal, _, rule in sorted(occurrences, key=lambda item: (item[0], item[1])):
            amount = abs(Decimal(str(rule.amount)))
            ledger.pooled[(rule.id, nominal)] = remaining(amount, left_to_take)
            left_to_take = max(left_to_take - amount, ZERO)
            handled = bool({(rule.id, nominal), (rule.id, effective(rule, nominal))} & ledger.handled)
            if not wide and not handled:
                inner_left[(rule.category_id, month_start(nominal), rule.currency)] = (
                    inner_left.get((rule.category_id, month_start(nominal), rule.currency), ZERO)
                    + ledger.pooled[(rule.id, nominal)]
                )


def _inner(
    ledger: ProvisionLedger, key: tuple[Optional[uuid.UUID], date, str], inner_left: dict,
    rates: dict[tuple[str, str], Optional[Decimal]],
    wide_currencies: dict[tuple[Optional[uuid.UUID], date], set[str]],
) -> Decimal:
    """What the single-category provisions inside the group ``key`` count that month, in its currency. One in
    another currency is converted at today's rate (the way the spending is); without a rate it cannot be taken out of
    the group, and the currency is reported as unconverted. An inner provision leaves out of one group provision
    only: the one in its own currency, else the first currency (so two group provisions in different currencies on
    one group do not both take it out)."""
    group, month, currency = key
    total = ZERO
    available = wide_currencies.get((group, month), {currency})
    for (category, when, cur), left in inner_left.items():
        if when != month or ledger.group_of.get(category) != group:
            continue
        if (cur if cur in available else min(available)) != currency:
            continue
        if cur == currency:
            total += left
        elif rates.get((cur, currency)) is not None:
            total += (left * rates[(cur, currency)]).quantize(CENT)
        else:
            ledger.unconverted_currencies.add(cur)
    return total


async def _groups(session: AsyncSession, categories: Collection[Any]) -> dict[uuid.UUID, Optional[uuid.UUID]]:
    """category id -> group id (None: no group) for these categories (#121)."""
    from app.models.category import Category

    if not categories:
        return {}
    found = await session.execute(select(Category.id, Category.group_id).where(Category.id.in_(list(categories))))
    return {category_id: group_id for category_id, group_id in found.all()}


async def load(
    session: AsyncSession,
    workspace_id: uuid.UUID,
    rules: Iterable[Any],
    start: date,
    end: date,
    today: Optional[date] = None,
) -> ProvisionLedger:
    """The spending the provisions among ``rules`` read for occurrences in ``[start, end)``.

    The current month is always read, since an occurrence dated earlier in it counts from tomorrow. Every
    active provision of the same categories is shared in, also one the view leaves out (another account), so
    each view gives the same figure. No provision among ``rules``, no query.
    """
    from app.services.fx_rate_service import convert_or_none

    today = today or app_today()
    ledger = ProvisionLedger(today=today)
    given = [rule for rule in rules if getattr(rule, "is_provision", False) and rule.category_id is not None]
    if not given or end <= today + timedelta(days=1):  # nothing counts before tomorrow (overdue walks)
        return ledger
    categories = {rule.category_id for rule in given}
    from app.fork.projection_consistency import on_open_account
    from app.models.category import Category

    # #121: the groups of these categories; a provision of any category of such a group shares the scope with them.
    group_of = await _groups(session, categories)
    in_groups = [gid for gid in set(group_of.values()) if gid is not None]
    scoped = RecurringTransaction.category_id.in_(list(categories))
    if in_groups:
        scoped = scoped | RecurringTransaction.category_id.in_(select(Category.id).where(Category.group_id.in_(in_groups)))

    # A provision on a closed account counts nowhere, so it takes no share of the category's spending.
    others = (await session.execute(on_open_account(
        select(RecurringTransaction).where(
            RecurringTransaction.workspace_id == workspace_id,
            RecurringTransaction.is_provision.is_(True),
            RecurringTransaction.is_active.is_(True),
            RecurringTransaction.deleted_at.is_(None),
            scoped,
        )
    ))).scalars().all()
    provisions = {rule.id: rule for rule in [*others, *given]}.values()
    ledger.group_of = await _groups(session, {rule.category_id for rule in provisions})
    wanted: dict[Any, set[str]] = {}  # scope (category or group id) -> currencies of its provisions
    for rule in provisions:
        wanted.setdefault(ledger.scope(rule), set()).add(rule.currency)
    # Spending is read in the categories of each scope: the category itself, or every category of its group.
    in_scope: dict[uuid.UUID, set[uuid.UUID]] = {}  # category id -> scopes it counts toward
    for scope in wanted:
        if scope in ledger.group_of:
            in_scope.setdefault(scope, set()).add(scope)
    group_scopes = {scope for scope in wanted if scope not in ledger.group_of}
    if group_scopes:
        for category_id, group_id in (await session.execute(
            select(Category.id, Category.group_id).where(Category.group_id.in_(list(group_scopes)))
        )).all():
            in_scope.setdefault(category_id, set()).add(group_id)

    first = _first_month(today)
    last = _next_month(_next_month(max(end, today)))  # dated() reads one month past the range
    category = line_category_id()
    from app.fork import linked_refunds

    # A refund linked to its purchase counts in the purchase's month (D-053), so linked rows are read one by one.
    shares = await linked_refunds.counted_shares(session, workspace_id)

    def spending(*keys):
        return with_category_lines(
            select(
                category,
                Transaction.date,
                Transaction.type,
                Transaction.currency,
                func.sum(func.abs(line_amount())),
                *keys,
            ).select_from(Transaction)
        ).where(
            Transaction.workspace_id == workspace_id,
            Transaction.status.in_(("posted", "pending")),
            Transaction.source != "opening_balance",
            Transaction.date >= first,
            Transaction.date < last,
            category.in_(list(in_scope)),
            counts_as_pnl(category),
        # Grouped by day, not month: the same SQL on SQLite and PostgreSQL; months are formed below.
        ).group_by(category, Transaction.date, Transaction.type, Transaction.currency, *keys)

    rows: list[tuple[Any, ...]] = [
        (*row, Decimal(1)) for row in (await session.execute(spending().where(Transaction.id.not_in(list(shares))))).all()
    ]
    if shares:
        rows += [
            (*row[:-1], shares[row[-1]])
            for row in (await session.execute(spending(Transaction.id).where(Transaction.id.in_(list(shares))))).all()
        ]
    money_back = await money_back_ids(session, [row[0] for row in rows if row[2] == "credit"])
    rates: dict[tuple[str, str, date], Optional[Decimal]] = {}
    for category_id, on, tx_type, currency, total, share in rows:
        if tx_type == "credit" and category_id not in money_back:
            continue  # income, not money back
        amount = Decimal(str(total or 0)) * share
        for scope, rule_currency in [(sc, cur) for sc in in_scope.get(category_id, ()) for cur in wanted.get(sc, ())]:
            converted: Decimal = amount
            if currency != rule_currency:
                day = min(on, today)
                if (currency, rule_currency, day) not in rates:
                    rates[(currency, rule_currency, day)] = (await convert_or_none(
                        session, Decimal("1"), currency, rule_currency, day, allow_fetch=False
                    ))[1]
                rate = rates[(currency, rule_currency, day)]
                if rate is None:
                    ledger.unconverted_currencies.add(currency)
                    continue
                converted = (amount * rate).quantize(CENT)
            key = (scope, month_start(on), rule_currency)
            signed = -converted if tx_type == "credit" else converted
            ledger.spent[key] = ledger.spent.get(key, ZERO) + signed
    from app.services.dashboard_service import _materialized_recurring_occurrences

    # Weekend adjustment can move a nominal date a few days either way.
    ledger.handled = await _materialized_recurring_occurrences(
        session, workspace_id, {rule.id for rule in provisions}, first - timedelta(days=3), last + timedelta(days=3),
    )
    # #136: a group provision takes out what inner provisions in another currency still count, at today's rate.
    currencies = {rule.currency for rule in provisions}
    pair_rates: dict[tuple[str, str], Optional[Decimal]] = {}
    for source in currencies:
        for target in currencies - {source}:
            pair_rates[(source, target)] = (await convert_or_none(
                session, Decimal("1"), source, target, today, allow_fetch=False
            ))[1]
    _share_out(ledger, provisions, first, last, pair_rates)
    return ledger


@dataclass(frozen=True)
class ProvisionItem:
    occurrence: date  # the schedule's nominal date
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

    Walked from the schedule's nominal dates (its pointer never moves), the current month included (one dated
    today or earlier counts from tomorrow), so a view whose window starts tomorrow still gets this month's rest.
    An occurrence already a row (generated before the switch, in ``skip`` as ``(rule id, date)``, nominal or
    weekend-adjusted) counts as that row; nothing left, nothing.
    """
    from app.fork.recurring_lifecycle import effective, nominal_dates

    first = _first_month(ledger.today)
    # One month further on: a weekend adjustment can move the next month's first occurrence into the range.
    items: list[ProvisionItem] = []
    for nominal in nominal_dates(rule, first, _next_month(range_end)):
        on_day = effective(rule, nominal)
        handled = ledger.handled
        if any(key in skip or key in handled for key in ((rule.id, nominal), (rule.id, on_day))):
            continue
        count = ledger.count(rule, nominal, on_day)
        if count is None or not count.counts or count.on is None:
            continue
        if range_start <= count.on < range_end:
            items.append(ProvisionItem(nominal, count.on, count.amount, count.used))
    return items


def nominal_counted_on(rule: Any, day: date, today: Optional[date] = None) -> Optional[date]:
    """The nominal date of the provision occurrence that counts on ``day`` (its own day, or tomorrow for this
    month's rest), for a view that lists it and offers series actions on that date."""
    from app.fork.recurring_lifecycle import effective, nominal_dates

    today = today or app_today()
    for nominal in nominal_dates(rule, _first_month(today), _next_month(_next_month(day))):
        if count_on(nominal, effective(rule, nominal), today) == day:
            return nominal
    return None


def projection_rows(rule: Any, ledger: ProvisionLedger, start: date, end: date, skip: Collection = ()) -> list[dict]:
    """`dated` as `_get_recurring_projections` rows: each on the day it counts, at what its month has left. Never
    dated today or earlier, so a balance view's overdue walk (#95) never moves it twice."""
    return [
        {
            "account_id": rule.account_id,
            "category_id": rule.category_id,
            "amount": float(item.amount),
            "type": rule.type,
            "currency": rule.currency,
            "date": item.on,
        }
        for item in dated(rule, ledger, start, end, skip)
    ]


def share_of(full: Optional[float], rule: Any, item: ProvisionItem) -> Optional[float]:
    """A converted full amount scaled to what is left, at the same rate the view used for the schedule."""
    amount = abs(Decimal(str(rule.amount)))
    if full is None or not amount:
        return full
    return float((Decimal(str(full)) * item.amount / amount).quantize(CENT))


def forecast_event(rule: Any, item: ProvisionItem, direction: Any, full: Decimal) -> tuple:
    """The predictive forecast's (name, direction, amount, source) for what is left, ``full`` being the schedule's
    amount in the forecast's currency."""
    from app.fork.predictive_commitments import rule_source

    amount = abs(Decimal(str(rule.amount)))
    left = (full * item.amount / amount).quantize(CENT) if amount else full
    return f"{rule.description or 'Scheduled Recurring'} ({item.label})", direction, left, rule_source(rule)


# ---------------------------------------------------------------------------
# Switching on and off
# ---------------------------------------------------------------------------

DATES_FROM_A_DATE = (
    "A provision counts once a month: change its day or frequency for the whole series, not from a date"
)
NOT_FROM_A_TRANSACTION = "A provision is never a row, so it cannot be made from a transaction or skip its first one"


def restart_after(rule: Any, today: date) -> None:
    """Switched off, a schedule generates from its first occurrence after today: its pointer stood still while it
    was a provision, and catching up from there would write a row for every month already lived."""
    from app.services.recurring_transaction_service import _first_occurrence_on_or_after

    rule.next_occurrence = _first_occurrence_on_or_after(
        rule.start_date, rule.frequency, rule.day_of_month or rule.start_date.day,
        max(today + timedelta(days=1), rule.next_occurrence),
        interval=getattr(rule, "interval", 1) or 1,  # #88
    )


async def follow(session: AsyncSession, rec: Any, changes: dict[str, Any], today: Optional[date] = None) -> None:
    """Hook in upstream's update, under its lock and before it writes: the switch reaches every part of a split
    series that still runs (as pause does, #70), each checked; switching off moves each pointer past today."""
    if "is_provision" not in changes or changes["is_provision"] is None:
        return
    from app.fork.recurring_series import chain

    today = today or app_today()
    value = bool(changes["is_provision"])
    if value == bool(rec.is_provision):
        return
    for part in await chain(session, rec, for_update=True):
        if part.id == rec.id or part.deleted_at is not None or bool(part.is_provision) == value:
            continue
        if part.end_date is not None and part.end_date < month_start(today):
            continue  # finished before this month: nothing of it counts or generates any more
        check(value, part.type, part.category_id, bool(part.has_category_lines), part.destination_account_id,
              part.frequency)
        await check_category(session, value, part.category_id)
        part.is_provision = value
        if not value:
            restart_after(part, today)


def after_update(rec: Any, was_provision: bool, today: Optional[date] = None) -> None:
    """After upstream's update wrote the fields: a schedule just switched off restarts after today."""
    if was_provision and not rec.is_provision:
        restart_after(rec, today or app_today())

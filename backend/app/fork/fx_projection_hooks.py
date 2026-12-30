"""Where the upstream views call the #20 exchange-rate rule (D-019, `docs/fork/PROJECTIONS.md`).

Each hook returns upstream's own answer when the rule changes nothing: a view with no foreign currency in it
reads exactly as upstream's (the regression test flips ``HOOKS_ON`` to compare them byte for byte).

Past days are rebuilt from each view's own native balances per currency, read through the view's own helpers
with ``primary_currency_hint`` set to that currency and a stand-in rate book that turns every other currency
into zero, so each view keeps its own dates (bill dates, pending rows, connected accounts) and only the rate
changes.
"""
from __future__ import annotations

import uuid
from dataclasses import dataclass, field
from datetime import date, timedelta
from decimal import Decimal
from typing import Callable, Optional

from sqlalchemy import case, select

from app.core.app_clock import app_today
from app.services.fx_rate_service import RateBook, _resolve_rate
from app.fork.fx_projection import BalancePoint, DayRates, balances_in_primary, code, load_day_rates, native_walk

HOOKS_ON = True


class _OnlyOwnCurrency(RateBook):
    """A `RateBook` stand-in: anything converted from another currency counts zero."""

    def __init__(self) -> None:
        pass

    async def rate(self, from_currency: str, to_currency: str) -> Decimal:
        return Decimal("0")

    async def convert(
        self, amount: Decimal, from_currency: str, to_currency: str, *, decimals: int = 2,
    ) -> tuple[Decimal, Decimal]:
        return Decimal("0"), Decimal("0")


ONLY_OWN = _OnlyOwnCurrency()


async def view_currencies(session, workspace_id: uuid.UUID, account_ids: Optional[list[uuid.UUID]]) -> list[str]:
    """The currency codes of the open accounts a view reads, as stored."""
    from app.models.account import Account

    stmt = select(Account.currency).distinct().where(Account.workspace_id == workspace_id, Account.is_closed == False)  # noqa: E712
    if account_ids is not None:
        stmt = stmt.where(Account.id.in_(account_ids))
    return sorted(c for c in (await session.execute(stmt)).scalars() if c)


def _foreign(currencies: list[str], primary: str) -> bool:
    return any(code(c) != code(primary) for c in currencies)


class TodayRates(RateBook):
    """Today's rates for one read, like upstream's book, but ``known`` answers None where no rate resolves
    (upstream's book answers 1, which would replace a conversion the user typed with a 1:1 one)."""

    def __init__(self, session) -> None:
        super().__init__(session)
        self._known: dict[tuple[str, str], Optional[Decimal]] = {}

    async def known(self, from_currency: str, to_currency: str) -> Optional[Decimal]:
        key = (code(from_currency), code(to_currency))
        if key not in self._known:
            self._known[key] = await _resolve_rate(self._session, key[0], key[1], None)
        return self._known[key]


async def _at_today(session, rates, amount, currency: str, primary: str) -> Optional[Decimal]:
    """``amount`` at today's rate; None when there is none (each hook then keeps upstream's answer)."""
    book = rates if isinstance(rates, TodayRates) else TodayRates(session)
    rate = await book.known(currency, primary)
    return None if rate is None else (Decimal(str(amount)) * rate).quantize(Decimal("0.01"))


async def forecast_row(session, viewer, tx, rates=None) -> Optional[Decimal]:
    """A pending or future-dated row in the viewer's currency: its own amount at today's rate.

    Upstream reads the conversion saved with the row, at the rate of the day it was saved.
    """
    if HOOKS_ON and code(tx.currency) != code(viewer.currency):
        converted = await _at_today(session, rates, tx.amount, tx.currency, viewer.currency)
        if converted is not None:
            return converted
    return await viewer.convert(
        session, tx.user_id, tx.amount_primary, tx.date, currency=tx.currency, amount=tx.amount,
    )


async def forecast_item(session, tx, primary: str, shown: float, rates=None) -> float:
    """A listed pending or future-dated row's amount: its own amount at today's rate (upstream: ``shown``)."""
    if not HOOKS_ON or code(tx.currency) == code(primary):
        return shown
    converted = await _at_today(session, rates, abs(Decimal(str(tx.amount))), tx.currency, primary)
    return shown if converted is None else float(converted)


async def posted_item(session, tx, primary: str, shown: float) -> float:
    """A listed posted row's amount: a row saved without a conversion reads at its own date (upstream: today)."""
    if tx.amount_primary is not None:
        return shown
    own_date = await unstamped_row(session, tx.amount, tx.currency, primary, tx.date)
    return shown if own_date is None else float(own_date)


async def balance_item(session, tx, primary: str, shown: float, rates=None) -> float:
    """A row the Cash Flow moves a balance by after today: its own amount at today's rate when it is in its
    account's currency. A row in another currency moves its account by the account amount, which the other views
    read; the saved conversion (``shown``) stands for it, as upstream."""
    account_currency = tx.account.currency if tx.account else tx.currency
    if code(tx.currency) != code(account_currency):
        return shown
    return await forecast_item(session, tx, primary, shown, rates)


async def posted_flow(
    session, amount, stamp, currency: str, account_currency: str, primary: str, moves_on: date, dated: date,
    to_primary,
) -> float:
    """A posted row's Cash Flow amount on ``moves_on`` (the bar's day, or the day it moves the balance: in
    accrual mode a card purchase's bill date). After today, its own amount at today's rate when it is in its
    account's currency (see ``balance_item``); otherwise the saved conversion, or the rate of its own date
    (``dated``) when none was saved. Upstream: the saved one, else ``to_primary``."""
    if not HOOKS_ON or code(currency) == code(primary):
        return float(stamp) if stamp is not None else await to_primary(Decimal(str(amount or 0)), currency)
    if moves_on > app_today() and code(currency) == code(account_currency):
        converted = await _at_today(session, None, abs(Decimal(str(amount or 0))), currency, primary)
        if converted is not None:
            return float(converted)
    if stamp is not None:
        return float(stamp)
    own_date = await unstamped_row(session, amount, currency, primary, dated)
    if own_date is not None:
        return float(own_date)
    return await to_primary(Decimal(str(amount or 0)), currency)


def predictive_rules(rules, accounts, view):
    """The schedules the predictive forecast walks, each through ``view`` (F-004's `predictive_view`).

    A transfer between two available accounts in different currencies moves their total by the difference of
    its two amounts, each at today's rate: both legs count. ``view`` drops it (the same money on both sides).
    """
    from app.fork.recurring_transfers import _AccountStub, counts_as_available, is_transfer_schedule, legs_of

    by_id = {str(account["id"]): account for account in accounts}
    for rule in rules:
        source = by_id.get(str(rule.account_id))
        destination = by_id.get(str(getattr(rule, "destination_account_id", None)))
        if (
            HOOKS_ON and is_transfer_schedule(rule) and source and destination
            and not source.get("is_closed") and not destination.get("is_closed")
            and counts_as_available(source) and counts_as_available(destination)
            and code(source.get("currency")) != code(destination.get("currency"))
        ):
            yield from legs_of(rule, _AccountStub(source), _AccountStub(destination))
            continue
        viewed = view(rule, accounts)
        if viewed is not None:
            yield viewed


async def opening_rate(session, currency: str, primary: str, date_from: Optional[date], today_rate: Decimal) -> Decimal:
    """The rate of an account summary's opening balance, its balance the day before the window: that day's
    stored rate when the day is past (upstream: today's, ``today_rate``)."""
    from app.services.fx_rate_service import _resolve_rate

    day = (date_from or app_today().replace(day=1)) - timedelta(days=1)
    if not HOOKS_ON or day >= app_today():
        return today_rate
    rate = await _resolve_rate(session, currency, primary, day, allow_fetch=False)
    return today_rate if rate is None else rate


async def fill_balances_primary(session, user_id: uuid.UUID, rows: list[dict]) -> None:
    """MCP ``list_accounts``: each account's balance in the user's currency, as the app's account list fills it.

    Upstream reads ``balance_primary`` from rows that never carry it.
    """
    if not HOOKS_ON:
        return
    from app.api.accounts import _convert_to_primary
    from app.models.user import User

    user = await session.get(User, user_id)
    if user is None:
        return
    for row in rows:
        await _convert_to_primary(session, row, user.primary_currency)
        if code(row.get("currency")) == code(user.primary_currency):
            row["balance_primary"] = row.get("current_balance")


async def rule_stamp(session, rule, primary: str, rates=None):
    """The conversion a schedule's occurrences show: its own amount at today's rate, or the saved one when
    there is no rate today.

    Upstream shows the one saved at the schedule's start, and a transfer leg inherits its schedule's.
    """
    if not HOOKS_ON or code(rule.currency) == code(primary):
        return rule.amount_primary
    converted = await _at_today(session, rates, abs(Decimal(str(rule.amount))), rule.currency, primary)
    return rule.amount_primary if converted is None else converted


async def unstamped_row(session, amount, currency: str, primary: str, on: date) -> Optional[Decimal]:
    """A posted row saved without a conversion, at its own date's stored rate (None: upstream's today)."""
    if not HOOKS_ON or code(currency) == code(primary) or on > app_today():
        return None
    from app.services.fx_rate_service import convert_or_none

    converted, _ = await convert_or_none(
        session, abs(Decimal(str(amount))), code(currency), code(primary), on, allow_fetch=False,
    )
    return converted


async def _native_moves(
    session, workspace_id, start: date, end: date, currency: str, account_ids, *, exclude_opening_balance: bool = False, date_col=None,
) -> dict[date, float]:
    """One currency's posted moves per day, with a connected card's installments on their purchase day (#2280),
    as `_balance_at` counts them."""
    from app.services.dashboard_service import _daily_balance_deltas_by_date, _installment_purchase_effects_by_date

    moves = dict(await _daily_balance_deltas_by_date(
        session, workspace_id, start, end, exclude_opening_balance=exclude_opening_balance, date_col=date_col,
        primary_currency_hint=currency, account_ids=account_ids, rates=ONLY_OWN,
    ))
    effects = await _installment_purchase_effects_by_date(
        session, workspace_id, start, end, date_col=date_col,
        primary_currency_hint=currency, account_ids=account_ids, rates=ONLY_OWN,
    )
    for day, effect in effects.items():
        moves[day] = moves.get(day, 0.0) + effect
    return moves


async def _held_by_providers(session, workspace_id, currency: str, account_ids) -> Decimal:
    """The installments dated after today that connected cards in ``currency`` already hold in their balance."""
    from app.models.account import Account
    from app.services.dashboard_service import _future_installments

    stmt = select(Account).where(
        Account.workspace_id == workspace_id, Account.is_closed == False, Account.currency == currency,  # noqa: E712
    )
    if account_ids is not None:
        stmt = stmt.where(Account.id.in_(account_ids))
    held = await _future_installments(session, list((await session.execute(stmt)).scalars().all()))
    return sum((Decimal(str(amount)) for rows in held.values() for _, amount in rows), Decimal("0"))


def _native_delta(currency: str):
    from app.services.dashboard_service import _signed_transaction_amount

    async def delta(tx) -> float:
        account_currency = tx.account.currency if tx.account else tx.currency
        return _signed_transaction_amount(tx) if account_currency == currency else 0.0

    return delta


def _days(start: date, end: date):
    day = start
    while day < end:
        yield day
        day += timedelta(days=1)


async def _in_primary(session, primary, native: dict[date, dict[str, Decimal]]) -> list[BalancePoint]:
    days = sorted(native)
    currencies = {c for holdings in native.values() for c in holdings}
    rates = await load_day_rates(session, primary, currencies, days[0], days[-1])
    return balances_in_primary(native, rates)


async def chart_past(
    session, workspace_id, primary: str, start: date, end: date, account_ids, accounting_mode: str, date_col,
    netting: Optional[Callable] = None,
) -> Optional[dict[date, float]]:
    """The Balance Evolution chart's days before today, from ``start - 1`` (its opening), at their own rate.

    ``end`` is exclusive. None when no foreign currency is in view or no day is past. ``netting`` is the chart's own
    ``netting_effects`` (ADR 0033), in the primary currency.
    """
    from app.services.dashboard_service import (
        _accrual_straddle_adjustment,
        _balance_at,
    )

    today = app_today()
    opening = start - timedelta(days=1)
    last = min(end, today)
    if not HOOKS_ON or opening >= today:
        return None
    currencies = await view_currencies(session, workspace_id, account_ids)
    if not _foreign(currencies, primary):
        return None
    native: dict[date, dict[str, Decimal]] = {}
    for currency in currencies:
        running = Decimal(str(await _balance_at(session, workspace_id, opening, primary_currency_hint=currency, account_ids=account_ids, rates=ONLY_OWN)))
        if accounting_mode == "accrual":
            running += Decimal(str(await _accrual_straddle_adjustment(session, workspace_id, opening, primary_currency_hint=currency, account_ids=account_ids, rates=ONLY_OWN)))
        deltas = await _native_moves(
            session, workspace_id, start, last, currency, account_ids, exclude_opening_balance=True, date_col=date_col,
        )
        native.setdefault(opening, {})[currency] = running
        for day in _days(start, last):
            running += Decimal(str(deltas.get(day, 0.0)))
            native.setdefault(day, {})[currency] = running
    balances = {p.day: float(p.balance) for p in await _in_primary(session, primary, native)}
    if netting is not None:
        moved = sum((await netting(date.min, start)).values())
        effects = await netting(start, last)
        for day in sorted(balances):
            moved += effects.get(day, 0.0) if day >= start else 0.0
            balances[day] += moved
    return balances


async def calendar_past(
    session, workspace_id, primary: str, grid_start: date, grid_end: date, account_ids,
) -> Optional[dict[date, float]]:
    """The calendar's ending balances on the grid days before today, at their own rate."""
    from app.fork.projection_consistency import calendar_row_moves
    from app.services.dashboard_service import _balance_at

    today = app_today()
    last = min(grid_end, today)
    if not HOOKS_ON or grid_start >= today:
        return None
    currencies = await view_currencies(session, workspace_id, account_ids)
    if not _foreign(currencies, primary):
        return None
    native: dict[date, dict[str, Decimal]] = {}
    for currency in currencies:
        running = Decimal(str(await _balance_at(
            session, workspace_id, grid_start - timedelta(days=1), include_pending=True, primary_currency_hint=currency, account_ids=account_ids, rates=ONLY_OWN,
        )))
        seed, moves = await calendar_row_moves(
            session, workspace_id, today, grid_start, grid_end, account_ids, _native_delta(currency),
        )
        running += Decimal(str(seed))
        deltas = await _native_moves(session, workspace_id, grid_start, grid_end, currency, account_ids)
        for day in _days(grid_start, last):
            running += Decimal(str(deltas.get(day, 0.0))) + Decimal(str(moves.get(day, 0.0)))
            native.setdefault(day, {})[currency] = running
    return {p.day: float(p.balance) for p in await _in_primary(session, primary, native)}


@dataclass
class CashFlowPast:
    """The Cash Flow's days from the window start to today: balances before today at their own rate, and the
    part of each day's move that comes from the rate changing on what was held (``fx_change``)."""

    balances: dict[date, float] = field(default_factory=dict)
    fx_change: dict[date, float] = field(default_factory=dict)


async def cash_flow_past(
    session, workspace_id, primary: str, chart_start: date, end: date, account_ids, accrual: bool, forecast_rows,
) -> Optional[CashFlowPast]:
    """The past window, walked back from today in native amounts on the Cash Flow's own dates.

    ``forecast_rows`` are the report's loaded forecast rows: in accrual mode a card purchase made by today and
    billed after it leaves today's balance, as the report's own add-back does.
    """
    from app.models.transaction import Transaction
    from app.services._query_filters import counts_as_pnl, user_pnl_ratio
    from app.services.dashboard_service import _balance_at, _daily_balance_deltas_by_date

    today = app_today()
    if not HOOKS_ON:
        return None
    currencies = await view_currencies(session, workspace_id, account_ids)
    if not _foreign(currencies, primary):
        return None
    date_col = (
        case((counts_as_pnl(Transaction.category_id), Transaction.effective_date), else_=Transaction.date)
        if accrual else Transaction.date
    )
    native: dict[date, dict[str, Decimal]] = {}
    for currency in currencies:
        now = Decimal(str(await _balance_at(session, workspace_id, today, primary_currency_hint=currency, account_ids=account_ids, rates=ONLY_OWN)))
        now -= await _held_by_providers(session, workspace_id, currency, account_ids)  # as the report's own start (#2280)
        if accrual:
            for tx in forecast_rows:
                ratio = user_pnl_ratio(tx)
                if (
                    tx.status != "posted" or not ratio or not tx.account or tx.account.type != "credit_card"
                    or tx.account.currency != currency or tx.date > today
                    or not (today < tx.effective_date <= end)
                ):
                    continue
                now -= Decimal(str(await _native_delta(currency)(tx))) * Decimal(str(ratio))
        flows = await _daily_balance_deltas_by_date(
            session, workspace_id, chart_start + timedelta(days=1), today + timedelta(days=1),
            exclude_opening_balance=True, date_col=date_col, primary_currency_hint=currency, account_ids=account_ids, rates=ONLY_OWN,
        )
        walk = native_walk(
            {currency: now}, {d: {currency: Decimal(str(v))} for d, v in flows.items()}, chart_start, today,
        )
        for day, holdings in walk.items():
            native.setdefault(day, {}).update(holdings)
    past = CashFlowPast()
    for point in await _in_primary(session, primary, native):
        if point.day < today:
            past.balances[point.day] = float(point.balance)
        past.fx_change[point.day] = float(point.fx_change)
    return past


def add_fx_change(trend, past: Optional[CashFlowPast], interval: str) -> None:
    """Each Cash Flow point's ``fx_change`` breakdown, summed over its days; only with a foreign currency."""
    if past is None:
        return
    from app.services.report_service import _format_date_label

    by_label: dict[str, float] = {}
    for day, change in past.fx_change.items():
        label = _format_date_label(day, interval)
        by_label[label] = by_label.get(label, 0.0) + change
    for point in trend:
        point.breakdowns["fx_change"] = round(by_label.get(point.date, 0.0), 2)


async def today_rates(session, workspace_id, primary: str, account_ids) -> tuple[date, list[tuple[str, Decimal]]]:
    """Today's rate of each foreign currency in view, the one every future item uses (the screen line).

    A currency with no rate is left out: its items keep their saved conversion, so there is no rule to state.
    """
    today = app_today()
    book = TodayRates(session)
    rates = []
    for currency in sorted({code(c) for c in await view_currencies(session, workspace_id, account_ids)}):
        if currency != code(primary):
            rate = await book.known(currency, primary)
            if rate is not None:
                rates.append((currency, rate))
    return today, rates


__all__ = [
    "HOOKS_ON", "ONLY_OWN", "CashFlowPast", "DayRates", "RateBook", "TodayRates", "balance_item", "posted_flow", "add_fx_change", "calendar_past", "cash_flow_past",
    "chart_past", "forecast_item", "forecast_row", "fill_balances_primary", "opening_rate", "posted_item", "predictive_rules", "rule_stamp", "today_rates", "unstamped_row", "view_currencies",
]

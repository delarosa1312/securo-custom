"""Confirmed and projected balance per account (issue #98, D-037).

The dashboard card projects one balance per currency for the whole scope (`get_summary`); nothing
gave it per account. This reads the same pieces in the same way (posted balance at the cutoff,
pending and future rows on their account, recurring occurrences with transfer legs on their own
account, open invoices only with no account filter) and keeps them per account, so the totals here
equal the card's projected balance for the same scope and month (tested). Assets are not accounts:
as on the card, their value joins the totals with no account filter only, as a figure of its own.
Viewing writes nothing.
"""
from __future__ import annotations

import uuid
from dataclasses import dataclass, field
from datetime import date, timedelta
from decimal import Decimal
from typing import Literal, Optional

from sqlalchemy.ext.asyncio import AsyncSession

from app.core.app_clock import app_today
from app.core.config import get_settings
from app.core.currency import same_currency
from app.fork.available_balance import AVAILABLE_ACCOUNT_TYPES
from app.models.account import Account
from app.models.user import User

ZERO = Decimal("0")
CENT = Decimal("0.01")


def money(value) -> Decimal:
    return Decimal(str(value or 0)).quantize(CENT)


def month_bounds(month: date) -> tuple[date, date]:
    start = month.replace(day=1)
    end = date(start.year + (start.month == 12), start.month % 12 + 1, 1)
    return start, end


def cutoff_for(month_end: date, today: date) -> date:
    """The card's cutoff: a month that has passed closes on its last day; otherwise today."""
    return month_end - timedelta(days=1) if month_end <= today else today


def group_of(account: Account) -> Literal["available", "reserved", "other"]:
    """available (F-001 on), reserved (checking, savings, wallet switched off), other (cards, investments, loans)."""
    if account.type in AVAILABLE_ACCOUNT_TYPES:
        return "available" if account.include_in_available is not False else "reserved"
    return "other"


@dataclass
class AccountRow:
    account: Account
    confirmed: Decimal = ZERO  # account currency
    pending: Decimal = ZERO  # pending and future-dated rows (installments, rows generated ahead, overdue pending)
    scheduled: Decimal = ZERO  # recurring occurrences, transfer legs included
    confirmed_primary: Decimal = ZERO
    projected_primary: Decimal = ZERO
    fx_fallback: bool = False

    @property
    def projected(self) -> Decimal:
        return self.confirmed + self.pending + self.scheduled


@dataclass
class Totals:
    confirmed: Decimal = ZERO
    projected: Decimal = ZERO
    by_group: dict[str, tuple[Decimal, Decimal]] = field(default_factory=dict)
    claims: Decimal = ZERO  # open invoices, all accounts only
    unassigned: Decimal = ZERO  # legacy rules without an account
    assets: Decimal = ZERO  # asset values at the cutoff, all accounts only (the card's rule)
    fx_fallback: bool = False


@dataclass
class AccountBalances:
    month: date
    cutoff: date
    projected_on: date
    has_projection: bool
    primary_currency: str
    rows: list[AccountRow]
    totals: Totals


async def _primary(session, amount: Decimal, currency: str, primary: str, on: date) -> tuple[Decimal, bool]:
    """Same conversion as the card's `_sum_to_primary`: the rate at the cutoff, native amount when none."""
    from app.services.fx_rate_service import _resolve_rate

    if same_currency(currency, primary) or not amount:
        return money(amount), False
    rate = await _resolve_rate(session, currency, primary, on)
    if rate is None:
        return money(amount), True
    return (amount * rate).quantize(CENT), False


async def _to_account_currency(session, amount: Decimal, currency: str, account: Account) -> Decimal:
    from app.services.fx_rate_service import convert

    if same_currency(currency, account.currency):
        return amount
    converted, _ = await convert(session, amount, currency, account.currency)
    return Decimal(str(converted))


async def projected_balances_by_account(
    session: AsyncSession,
    workspace_id: uuid.UUID,
    user_id: uuid.UUID,
    month: Optional[date] = None,
    account_ids: Optional[list[uuid.UUID]] = None,
) -> AccountBalances:
    from app.services import invoice_forecast_service
    from app.services.dashboard_service import (
        _get_forecast_transactions,
        _get_open_accounts,
        _get_recurring_projections,
        _open_on,
        _unbilled_installments_by_currency,
        _signed_transaction_amount,
        _sum_to_primary,
        _total_balance_by_currency,
    )

    today = app_today()
    month_start, month_end = month_bounds(month or today)
    cutoff = cutoff_for(month_end, today)
    user = await session.get(User, user_id)
    primary = user.primary_currency if user else get_settings().default_currency

    accounts = [
        a for a in await _get_open_accounts(session, workspace_id, account_ids, closed_after=cutoff)
        if _open_on(a, cutoff)
    ]
    rows = {a.id: AccountRow(a) for a in sorted(accounts, key=_order)}
    if accounts:
        from app.services.dashboard_service import _account_balances_at

        balances = await _account_balances_at(session, accounts, [cutoff])
        for account in accounts:
            rows[account.id].confirmed = money(balances.get((account.id, cutoff), 0.0))

    # Totals by currency exactly as the card builds them (shared credit lines counted once).
    confirmed_buckets = await _total_balance_by_currency(
        session, workspace_id, cutoff, account_ids, open_on_cutoff=True,
    )
    projected_buckets = dict(confirmed_buckets)
    totals = Totals()
    has_projection = month_end > cutoff and month_end > today
    if has_projection:
        start = cutoff + timedelta(days=1)
        from app.fork.projection_consistency import overdue_occurrences

        # As the card: installments a connected card already holds leave the start and count on their own month.
        for account in accounts:
            if account.is_closed:
                continue
            for currency, unbilled in (await _unbilled_installments_by_currency(session, [account], cutoff)).items():
                projected_buckets[currency] = projected_buckets.get(currency, 0.0) - unbilled
                rows[account.id].pending -= Decimal(str(unbilled))
        # As the card: the month's occurrences, plus those dated before ``start`` still overdue (#95, Q52).
        for proj in await _get_recurring_projections(
            session, workspace_id, start, month_end, account_ids, include_transfer_like=True,
        ) + await overdue_occurrences(session, workspace_id, today, account_ids, before=start):
            signed = proj["amount"] if proj["type"] == "credit" else -proj["amount"]
            projected_buckets[proj["currency"]] = projected_buckets.get(proj["currency"], 0.0) + signed
            row = rows.get(proj["account_id"])
            if row is None:
                converted, _ = await _primary(session, Decimal(str(signed)), proj["currency"], primary, cutoff)
                totals.unassigned += converted
                continue
            row.scheduled += await _to_account_currency(session, Decimal(str(signed)), proj["currency"], row.account)
        for tx in await _get_forecast_transactions(session, workspace_id, date.min, month_end, account_ids):
            if tx.is_ignored or (tx.category and tx.category.is_ignored):
                continue
            if tx.account and tx.account.connection_id and tx.status == "pending" and tx.date <= today:
                continue  # the provider's balance may hold it (the card's rule)
            account_currency = tx.account.currency if tx.account else tx.currency
            signed = _signed_transaction_amount(tx)
            projected_buckets[account_currency] = projected_buckets.get(account_currency, 0.0) + signed
            row = rows.get(tx.account_id)
            if row is not None:
                row.pending += Decimal(str(signed))
        if account_ids is None:
            for claim in await invoice_forecast_service.claims_in_range(session, workspace_id, start, month_end):
                projected_buckets[claim.currency] = projected_buckets.get(claim.currency, 0.0) + float(claim.signed)
                converted, _ = await _primary(session, Decimal(str(claim.signed)), claim.currency, primary, cutoff)
                totals.claims += converted

    if account_ids is None:
        from app.services.asset_service import get_asset_values_at

        assets_value, assets_primary = await get_asset_values_at(
            session, workspace_id, as_of_date=cutoff, primary_currency=primary, by_workspace=True,
        )
        for currency, amount in assets_value.items():
            confirmed_buckets[currency] = confirmed_buckets.get(currency, 0.0) + amount
            projected_buckets[currency] = projected_buckets.get(currency, 0.0) + amount
        totals.assets = money(assets_primary)

    confirmed_total, fallback_a = await _sum_to_primary(session, confirmed_buckets, primary, cutoff)
    projected_total, fallback_b = await _sum_to_primary(session, projected_buckets, primary, cutoff)
    totals.confirmed, totals.projected = money(confirmed_total), money(projected_total)
    totals.fx_fallback = fallback_a or fallback_b

    groups = {"available": [ZERO, ZERO], "reserved": [ZERO, ZERO]}
    for row in rows.values():
        row.confirmed_primary, fb1 = await _primary(session, row.confirmed, row.account.currency, primary, cutoff)
        row.projected_primary, fb2 = await _primary(session, row.projected, row.account.currency, primary, cutoff)
        row.fx_fallback = fb1 or fb2
        group = group_of(row.account)
        if group in groups:
            groups[group][0] += row.confirmed_primary
            groups[group][1] += row.projected_primary
    # "other" is what is left, so the three add up to the totals (a shared credit line counts once there).
    other = (
        totals.confirmed - groups["available"][0] - groups["reserved"][0] - totals.assets,
        totals.projected - groups["available"][1] - groups["reserved"][1] - totals.claims - totals.unassigned
        - totals.assets,
    )
    totals.by_group = {
        "available": (groups["available"][0], groups["available"][1]),
        "reserved": (groups["reserved"][0], groups["reserved"][1]),
        "other": other,
    }
    return AccountBalances(
        month=month_start,
        cutoff=cutoff,
        projected_on=month_end - timedelta(days=1),
        has_projection=has_projection,
        primary_currency=primary,
        rows=list(rows.values()),
        totals=totals,
    )


_TYPE_ORDER = {"checking": 0, "wallet": 1, "savings": 2, "credit_card": 3, "investment": 4, "loan": 5}


def _order(account: Account):
    return (_TYPE_ORDER.get(account.type, 9), (account.display_name or account.name or "").lower(), str(account.id))

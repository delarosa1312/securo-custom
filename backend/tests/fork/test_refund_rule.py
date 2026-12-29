"""The refund rule of upstream ADR 0086 with the fork's views (#172, D-053). Synthetic data only.

A credit counts as income in a category marked as income or in none; anywhere else it is money back and lowers that
category's spending, below zero when it gives back more than the period spent. A refund linked to its purchase counts
in the purchase's month; the money itself still moves on its own date.
"""
from __future__ import annotations

from datetime import date, timedelta
from decimal import Decimal

import pytest

from app.fork import category_breakdown, ledger as ledger_service, month_flow  # noqa: F401  (pin_today)
from app.fork.category_breakdown import category_breakdown as breakdown
from app.fork.month_flow import month_flow as flow
from app.schemas.reimbursement import ReimbursementAllocationInput
from app.services import dashboard_service
from app.services.reimbursement_service import replace_allocations
from tests.fork import _budget_data as data

D = Decimal
OCT, NOV, DEC = date(2026, 10, 1), date(2026, 11, 1), date(2026, 12, 1)

pytestmark = pytest.mark.asyncio


class World:
    def __init__(self, session, user, ws):
        self.session, self.user, self.ws = session, user, ws

    async def build(self) -> "World":
        self.checking = await data.account(self.session, self.user, self.ws, "Synthetic Checking")
        await self.txn("1000", date(2026, 9, 1), "credit", source="opening_balance")
        self.salary = await self.category("Synthetic Salary", is_income=True)
        self.food = await self.category("Synthetic Food")
        self.shop = await self.category("Synthetic Shop")
        return self

    async def category(self, name, **flags):
        return await data.category(self.session, self.user, self.ws, name, **flags)

    async def txn(self, amount, when, kind="debit", cat=None, **extra):
        return await data.txn(
            self.session, self.user, self.ws, self.checking, amount, when, kind, cat=cat, amount_primary=amount, **extra,
        )

    async def link(self, purchase, *refunds):
        """``refunds``: (credit row, the part of it that pays the purchase back)."""
        await replace_allocations(self.session, purchase, [
            ReimbursementAllocationInput(counterpart_id=row.id, amount=D(amount)) for row, amount in refunds
        ])
        await self.session.commit()


@pytest.fixture
async def world(session, test_user, test_workspace, monkeypatch):
    data.pin_today(monkeypatch)
    return await World(session, test_user, test_workspace).build()


async def _views(w: World, month: date) -> dict[str, tuple[Decimal, Decimal]]:
    """(income, expenses) of ``month`` in every view that shows them, projected where the view has both."""
    card = await dashboard_service.get_summary(w.session, w.ws.id, w.user.id, month=month)
    lines = await breakdown(w.session, w.ws.id, w.user.id, month)
    results = await flow(w.session, w.ws.id, w.user.id, month)
    end = (month + timedelta(days=32)).replace(day=1) - timedelta(days=1)
    ledger = await ledger_service.build_ledger(w.session, w.ws.id, "BRL", start=month, end=end, limit=500)
    cents = D("0.01")
    return {
        "card": (D(str(card.projected_income_primary)).quantize(cents), D(str(card.projected_expenses_primary)).quantize(cents)),
        "breakdown": (
            sum((line.projected for line in lines.income), D(0)), sum((line.projected for line in lines.expenses), D(0)),
        ),
        "month results": (results.projected.income, results.projected.expenses),
        "ledger": (ledger.projected["income"], ledger.projected["expense"]),
    }


async def _all_show(w: World, month: date, income: str, expenses: str) -> None:
    views = await _views(w, month)
    assert views == {name: (D(income), D(expenses)) for name in views}


async def _balances_kept(w: World, month: date, closing: str) -> None:
    results = await flow(w.session, w.ws.id, w.user.id, month)
    assert results.closing == D(closing)
    assert results.fx_adjustment == 0  # income, expenses, transfers and other explain the whole move


async def test_refund_lowers_its_category_and_salary_stays_income(world):
    await world.txn("900", date(2026, 11, 5), "credit", world.salary)
    await world.txn("100", date(2026, 11, 6), cat=world.food)
    await world.txn("30", date(2026, 11, 7), "credit", world.food)
    await world.txn("40", date(2026, 11, 8), "credit")  # no category: income
    await _all_show(world, NOV, "940", "70")
    await _balances_kept(world, NOV, "1870")


async def test_refund_above_the_months_spending_goes_below_zero(world):
    await world.txn("100", date(2026, 11, 6), cat=world.food)
    await world.txn("250", date(2026, 11, 7), "credit", world.food)
    await _all_show(world, NOV, "0", "-150")


async def test_debit_in_an_income_category_is_spending(world):
    await world.txn("900", date(2026, 11, 5), "credit", world.salary)
    await world.txn("50", date(2026, 11, 6), cat=world.salary)
    await _all_show(world, NOV, "900", "50")


async def test_refunds_only_category_follows_its_mark(world):
    """A category that holds only refunds is what the migration may mark as income: the mark alone decides."""
    refunds = await world.category("Synthetic Refunds", is_income=True)
    await world.txn("200", date(2026, 11, 5), cat=world.shop)
    await world.txn("80", date(2026, 11, 6), "credit", refunds)
    await _all_show(world, NOV, "80", "200")
    refunds.is_income = False
    await world.session.commit()
    await _all_show(world, NOV, "0", "120")


async def test_excluded_credit_never_returns(world):
    """Rows kept out of the reports stay out, with a category or without one."""
    for cat in (None, world.salary, world.food):
        row = await world.txn("300", date(2026, 11, 9), "credit", cat)
        row.exclude_from_pnl = True
    await world.session.commit()
    await world.txn("20", date(2026, 11, 10), cat=world.food)
    await _all_show(world, NOV, "0", "20")
    await _balances_kept(world, NOV, "1880")


async def test_two_installments_refunded_together_count_in_their_own_months(world):
    """Bought in October and November, both refunded in November: each month drops by its own part, once."""
    first = await world.txn("120", date(2026, 10, 10), cat=world.shop)
    second = await world.txn("120", date(2026, 11, 10), cat=world.shop)
    refund_one = await world.txn("120", date(2026, 11, 18), "credit", world.shop)
    refund_two = await world.txn("120", date(2026, 11, 18), "credit", world.shop)
    await _all_show(world, OCT, "0", "120")
    await _all_show(world, NOV, "0", "-120")

    await world.link(first, (refund_one, "120"))
    await world.link(second, (refund_two, "120"))
    await _all_show(world, OCT, "0", "0")
    await _all_show(world, NOV, "0", "0")
    await _balances_kept(world, OCT, "880")  # the money moved on its real dates
    await _balances_kept(world, NOV, "1000")


@pytest.mark.parametrize("refund_category", ["same", "other", "income", "none"])
async def test_partial_linked_refund_whatever_its_category(world, refund_category):
    """What a link pays back counts on the purchase; only the rest follows the refund's own category."""
    cat = {"same": world.shop, "other": world.food, "income": world.salary, "none": None}[refund_category]
    purchase = await world.txn("200", date(2026, 10, 10), cat=world.shop)
    refund = await world.txn("90", date(2026, 11, 4), "credit", cat)
    await world.link(purchase, (refund, "50"))
    await _all_show(world, OCT, "0", "150")
    await _all_show(world, NOV, *(("40", "0") if refund_category in ("income", "none") else ("0", "-40")))


async def test_several_refunds_of_one_purchase(world):
    purchase = await world.txn("200", date(2026, 10, 10), cat=world.shop)
    one = await world.txn("50", date(2026, 10, 20), "credit", world.shop)
    two = await world.txn("70", date(2026, 11, 4), "credit", world.shop)
    await world.link(purchase, (one, "50"), (two, "70"))
    await _all_show(world, OCT, "0", "80")
    await _all_show(world, NOV, "0", "0")


async def test_pending_linked_refund_counts_once(world):
    purchase = await world.txn("200", date(2026, 11, 10), cat=world.shop)
    refund = await world.txn("200", date(2026, 11, 26), "credit", world.shop, status="pending")
    await world.link(purchase, (refund, "200"))
    await _all_show(world, DEC, "0", "0")
    card = (await _views(world, NOV))["card"]
    await _all_show(world, NOV, *map(str, card))
    await _balances_kept(world, NOV, "1000")


async def test_filtered_to_accounts_keeps_both_rows_whole(world):
    """As the dashboard: the other row may sit in an account the filter leaves out."""
    purchase = await world.txn("200", date(2026, 11, 10), cat=world.shop)
    refund = await world.txn("50", date(2026, 11, 12), "credit")
    await world.link(purchase, (refund, "50"))
    ids = [world.checking.id]
    lines = await breakdown(world.session, world.ws.id, world.user.id, NOV, account_ids=ids)
    card = await dashboard_service.get_summary(world.session, world.ws.id, world.user.id, month=NOV, account_ids=ids)
    assert sum(line.projected for line in lines.expenses) == D(str(card.projected_expenses_primary)) == D("200")
    assert sum(line.projected for line in lines.income) == D(str(card.projected_income_primary)) == D("50")


async def test_scheduled_money_back_lowers_expenses(world):
    await data.recurring(world.session, world.user, world.ws, world.checking, "60", date(2026, 11, 27), world.food, "credit")
    await _all_show(world, NOV, "0", "-60")



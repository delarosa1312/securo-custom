"""#34: the budget-aware Cash Flow explanation splits scheduled spending into scheduled payments, recurring
occurrences and refunds posted, adding up to the scheduled figure. Synthetic data only; today is 2026-11-20."""
from datetime import date
from decimal import Decimal

import pytest

from app.fork import budget_parts
from app.fork.budget_forecast import scheduled_parts
from app.fork.budget_forecast_schemas import CashFlowBudgetResponse
from app.services import budget_service
from app.services.report_service import get_cash_flow_report

from tests.fork import _budget_data as data

D = date


@pytest.fixture
def today(monkeypatch):
    return data.pin_today(monkeypatch)


async def _explanation(session, ws, user, months=2):
    report = await get_cash_flow_report(session, ws.id, user.id, months=months, budget_forecast=True)
    assert isinstance(report, CashFlowBudgetResponse)
    return report.budget_forecast


def _category(explanation, month, name):
    m = next(m for m in explanation.months if m.month == month)
    return next(c for c in m.categories if c.name == name)


def _parts(row):
    return row.scheduled_payments, row.recurring, row.refunds_posted, row.scheduled


async def _account(session, user, ws):
    acct = await data.account(session, user, ws)
    await data.txn(session, user, ws, acct, "5000", D(2026, 10, 1), "credit", source="opening_balance")
    return acct


@pytest.mark.asyncio
async def test_the_issue_example(session, test_user, test_workspace, today):
    """Food 600 in December: a pending one-off order of 40 and a weekly box of 25 (four occurrences)."""
    ws, user = test_workspace, test_user
    acct = await _account(session, user, ws)
    food = await data.category(session, user, ws, "Food")
    await data.budget(session, user, ws, food, "600", month=D(2026, 12, 1), recurring=False)
    await data.txn(session, user, ws, acct, "40", D(2026, 12, 10), cat=food, status="pending")
    box = await data.recurring(session, user, ws, acct, "25", D(2026, 12, 7), cat=food)
    box.frequency = "weekly"
    await session.commit()

    december = _category(await _explanation(session, ws, user), "2026-12", "Food")
    assert _parts(december) == (Decimal("40.00"), Decimal("100.00"), Decimal("0.00"), Decimal("140.00"))
    assert december.remaining == Decimal("460.00")


@pytest.mark.asyncio
async def test_a_pending_row_a_rule_generated_counts_with_its_rule(session, test_user, test_workspace, today):
    ws, user = test_workspace, test_user
    acct = await _account(session, user, ws)
    food = await data.category(session, user, ws, "Food")
    await data.budget(session, user, ws, food, "600")
    box = await data.recurring(session, user, ws, acct, "25", D(2026, 12, 4), cat=food)
    box.frequency = "weekly"
    generated = await data.txn(session, user, ws, acct, "25", D(2026, 11, 27), cat=food, status="pending",
                               source="recurring")
    generated.recurring_transaction_id = box.id
    await session.commit()

    november = _category(await _explanation(session, ws, user, months=1), "2026-11", "Food")
    assert _parts(november) == (Decimal("0.00"), Decimal("25.00"), Decimal("0.00"), Decimal("25.00"))


@pytest.mark.asyncio
async def test_installments_are_scheduled_payments(session, test_user, test_workspace, today):
    ws, user = test_workspace, test_user
    acct = await _account(session, user, ws)
    gear = await data.category(session, user, ws, "Gear")
    await data.budget(session, user, ws, gear, "300")
    for number, when in ((2, D(2026, 11, 25)), (3, D(2026, 12, 25))):
        parcel = await data.txn(session, user, ws, acct, "50", when, cat=gear)
        parcel.installment_number, parcel.total_installments = number, 3
    await session.commit()

    explanation = await _explanation(session, ws, user)
    for month in ("2026-11", "2026-12"):
        assert _parts(_category(explanation, month, "Gear")) == (
            Decimal("50.00"), Decimal("0.00"), Decimal("0.00"), Decimal("50.00")
        )


@pytest.mark.asyncio
async def test_refunds_posted_above_the_months_spending(session, test_user, test_workspace, today):
    """Restaurants: a refund of 30 posted this month and nothing spent yet; a recurring 60 on the 28th."""
    ws, user = test_workspace, test_user
    acct = await _account(session, user, ws)
    restaurants = await data.category(session, user, ws, "Restaurants")
    await data.budget(session, user, ws, restaurants, "250")
    await data.txn(session, user, ws, acct, "30", D(2026, 11, 12), "credit", cat=restaurants)
    await data.recurring(session, user, ws, acct, "60", D(2026, 11, 28), cat=restaurants)

    november = _category(await _explanation(session, ws, user, months=1), "2026-11", "Restaurants")
    assert november.posted == Decimal("0.00")
    assert _parts(november) == (Decimal("0.00"), Decimal("60.00"), Decimal("-30.00"), Decimal("30.00"))
    assert november.remaining == Decimal("220.00")


@pytest.mark.asyncio
async def test_a_scheduled_refund_larger_than_the_months_spending(session, test_user, test_workspace, today):
    """Posted 50; a pending refund of 80. The month nets below zero and the service floors it: the refund nets
    only down to zero, and nothing reads as a refund posted."""
    ws, user = test_workspace, test_user
    acct = await _account(session, user, ws)
    restaurants = await data.category(session, user, ws, "Restaurants")
    await data.budget(session, user, ws, restaurants, "250")
    await data.txn(session, user, ws, acct, "50", D(2026, 11, 10), cat=restaurants)
    await data.txn(session, user, ws, acct, "80", D(2026, 11, 25), "credit", cat=restaurants, status="pending")

    november = _category(await _explanation(session, ws, user, months=1), "2026-11", "Restaurants")
    assert _parts(november) == (Decimal("-50.00"), Decimal("0.00"), Decimal("0.00"), Decimal("-50.00"))


@pytest.mark.asyncio
@pytest.mark.parametrize("pending_refund", ["10", "25"])
async def test_a_floored_month_takes_the_floor_off_scheduled_credits_before_refunds_posted(
    session, test_user, test_workspace, today, pending_refund
):
    """A refund of 30 posted with nothing spent, a recurring 20 and a pending refund: the month nets below zero.
    The pending refund nets down to zero; the posted refund still explains the recurring 20."""
    ws, user = test_workspace, test_user
    acct = await _account(session, user, ws)
    restaurants = await data.category(session, user, ws, "Restaurants")
    await data.budget(session, user, ws, restaurants, "250")
    await data.txn(session, user, ws, acct, "30", D(2026, 11, 12), "credit", cat=restaurants)
    await data.recurring(session, user, ws, acct, "20", D(2026, 11, 28), cat=restaurants)
    await data.txn(session, user, ws, acct, pending_refund, D(2026, 11, 25), "credit", cat=restaurants,
                   status="pending")

    november = _category(await _explanation(session, ws, user, months=1), "2026-11", "Restaurants")
    assert _parts(november) == (Decimal("0.00"), Decimal("20.00"), Decimal("-20.00"), Decimal("0.00"))


@pytest.mark.asyncio
async def test_a_split_pending_row_counts_in_each_category(session, test_user, test_workspace, today):
    ws, user = test_workspace, test_user
    acct = await _account(session, user, ws)
    restaurants = await data.category(session, user, ws, "Restaurants")
    groceries = await data.category(session, user, ws, "Groceries")
    for cat in (restaurants, groceries):
        await data.budget(session, user, ws, cat, "300")
    row = await data.split_txn(session, user, ws, acct, D(2026, 11, 26), [(restaurants, "60"), (groceries, "40")])
    row.status = "pending"
    await session.commit()
    session.expunge_all()  # the forecast query loads the row's category lines afresh

    explanation = await _explanation(session, ws, user, months=1)
    assert _category(explanation, "2026-11", "Restaurants").scheduled_payments == Decimal("60.00")
    assert _category(explanation, "2026-11", "Groceries").scheduled_payments == Decimal("40.00")


@pytest.mark.asyncio
async def test_parts_add_up_in_every_category_and_month(session, test_user, test_workspace, today):
    from tests.fork.test_budget_forecast_report import _worked_example

    await _worked_example(session, test_user, test_workspace)
    explanation = await _explanation(session, test_workspace, test_user, months=3)
    for month in explanation.months:
        assert month.scheduled_payments + month.recurring + month.refunds_posted == month.scheduled
        for c in month.categories:
            assert c.scheduled_payments + c.recurring + c.refunds_posted == c.scheduled, (month.month, c.name)
    november = explanation.months[0]
    assert _parts(_category(explanation, "2026-11", "Restaurants")) == (
        Decimal("40.00"), Decimal("0.00"), Decimal("0.00"), Decimal("40.00")
    )
    assert _parts(_category(explanation, "2026-11", "Streaming")) == (
        Decimal("0.00"), Decimal("30.00"), Decimal("0.00"), Decimal("30.00")
    )
    assert november.scheduled == Decimal("70.00")


@pytest.mark.asyncio
async def test_the_budgets_page_is_unchanged_and_records_nothing(session, test_user, test_workspace, today):
    from tests.fork.test_budget_forecast_report import _worked_example

    await _worked_example(session, test_user, test_workspace)
    rows = await budget_service.get_budget_vs_actual(session, test_workspace.id, test_user.id, D(2026, 11, 1))
    with budget_parts.collect() as parts:
        collected = await budget_service.get_budget_vs_actual(session, test_workspace.id, test_user.id, D(2026, 11, 1))
    assert [r.model_dump() for r in collected] == [r.model_dump() for r in rows]
    assert parts  # recorded only inside `collect`
    budget_parts.add("x", budget_parts.RECURRING, Decimal("1"))  # outside: a no-op


@pytest.mark.parametrize(
    ("projected", "posted", "posted_net", "payments", "recurring", "want"),
    [
        ("140.00", "0.00", "0", "40", "100", ("40.00", "100.00", "0.00")),
        # Unrounded parts: the cent of rounding goes to the larger part, never to refunds posted.
        ("33.33", "0.00", "0", "11.111", "22.224", ("11.11", "22.22", "0.00")),
        ("33.34", "0.00", "0", "11.111", "22.224", ("11.11", "22.23", "0.00")),
        ("0.01", "0.00", "-30", "20.005", "10.005", ("20.00", "10.01", "-30.00")),
        # A refund of 30 posted above the month's spending, a recurring 60.
        ("30.00", "0.00", "-30", "0", "60", ("0.00", "60.00", "-30.00")),
        # Floored at zero: the rest comes off the scheduled credits first, then off refunds posted.
        ("0.00", "50.00", "50", "-80", "0", ("-50.00", "0.00", "0.00")),
        ("0.00", "20.00", "20", "-15", "-40", ("0.00", "-20.00", "0.00")),
        ("0.00", "0.00", "-30", "0", "20", ("0.00", "20.00", "-20.00")),
        ("0.00", "0.00", "-30", "-25", "20", ("0.00", "20.00", "-20.00")),
        ("0.00", "0.00", "-30", "-10", "20", ("0.00", "20.00", "-20.00")),
    ],
)
def test_scheduled_parts_add_up_to_the_cent(projected, posted, posted_net, payments, recurring, want):
    got = scheduled_parts(Decimal(projected), Decimal(posted), Decimal(posted_net), Decimal(payments), Decimal(recurring))
    assert got == tuple(Decimal(v) for v in want)
    assert sum(got) == Decimal(projected) - Decimal(posted)

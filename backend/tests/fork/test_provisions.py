"""#99 spending provisions: what a provision counts, generation, REST and MCP, the estimate. Synthetic.

Today is pinned to 2026-11-20. "Leisure" provision 300 a month on the 1st, on Synthetic Checking (BRL).
"""
import uuid
from datetime import date
from decimal import Decimal

import pytest
import pytest_asyncio
from sqlalchemy import func, select

import mcp_server.tools  # noqa: F401
from app.fork import provisions
from app.models.recurring_transaction import RecurringTransaction
from app.models.transaction import Transaction
from app.services.recurring_transaction_service import generate_pending
from mcp_server.auth import CallContext
from mcp_server.registry import REGISTRY

from tests.fork import _budget_data as data
from tests.fork import _estimate_data as ex

D = Decimal
TODAY = data.TODAY  # 2026-11-20


@pytest.fixture
def today(monkeypatch):
    return data.pin_today(monkeypatch)


@pytest_asyncio.fixture
async def ext(test_user) -> CallContext:
    return CallContext(user_id=test_user.id, conversation_id=uuid.uuid4(), external=True)


async def _setup(session, user, ws, *, next_occurrence=date(2026, 11, 1), auto_generate=True):
    checking = await data.account(session, user, ws, "Synthetic Checking")
    card = await data.account(session, user, ws, "Synthetic Card", acct_type="credit_card")
    leisure = await data.category(session, user, ws, "Leisure")
    groceries = await data.category(session, user, ws, "Groceries")
    rule = await data.recurring(session, user, ws, checking, "300", next_occurrence, cat=leisure)
    rule.start_date = date(2026, 10, 1)
    rule.day_of_month = 1
    rule.description = "Leisure allowance"
    rule.is_provision = True
    rule.auto_generate = auto_generate
    await session.commit()
    return checking, card, leisure, groceries, rule


async def _count(session, rule, occurrence, today=TODAY):
    ledger = await provisions.load(session, rule.workspace_id, [rule], occurrence, occurrence, today)
    return ledger.count(rule, occurrence)


# ---------------------------------------------------------------------------
# The calculation
# ---------------------------------------------------------------------------


def test_remaining_is_amount_less_used_never_below_zero():
    assert provisions.remaining(D("300"), D("120")) == D("180.00")
    assert provisions.remaining(D("300"), D("350")) == D("0.00")
    assert provisions.remaining(D("300"), D("-50")) == D("300.00")  # net refunds never add to it


def test_the_day_an_occurrence_counts_on():
    assert provisions.count_on(date(2026, 12, 1), TODAY) == date(2026, 12, 1)
    assert provisions.count_on(date(2026, 11, 1), TODAY) == date(2026, 11, 21)  # rest of its month, from tomorrow
    assert provisions.count_on(TODAY, TODAY) == date(2026, 11, 21)
    assert provisions.count_on(date(2026, 10, 1), TODAY) is None  # a month that ended has nothing left
    assert provisions.count_on(date(2026, 11, 1), date(2026, 11, 30)) is None  # no day of November after today


@pytest.mark.parametrize("args", [
    ("credit", "cat", False, None, "monthly"),
    ("debit", None, False, None, "monthly"),
    ("debit", "cat", True, None, "monthly"),
    ("debit", "cat", False, "dest", "monthly"),
    ("debit", "cat", False, None, "weekly"),
    ("debit", "cat", False, None, "biweekly"),
])
def test_what_a_provision_cannot_be(args):
    with pytest.raises(ValueError):
        provisions.check(True, *args)
    provisions.check(False, *args)  # a plain schedule is never refused here


def test_what_a_provision_can_be():
    for frequency in ("monthly", "quarterly", "semiannual", "yearly"):
        provisions.check(True, "debit", "cat", False, None, frequency)


# ---------------------------------------------------------------------------
# What the month has used
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_spent_posted_comes_off(session, test_user, test_workspace, today):
    checking, _, leisure, _, rule = await _setup(session, test_user, test_workspace)
    await data.txn(session, test_user, test_workspace, checking, "120", date(2026, 11, 5), cat=leisure)
    count = await _count(session, rule, date(2026, 11, 1))
    assert (count.used, count.amount, count.on) == (D("120.00"), D("180.00"), date(2026, 11, 21))
    assert count.label == "Provision, 120.00 used"
    december = await _count(session, rule, date(2026, 12, 1))
    assert (december.used, december.amount, december.on) == (D("0.00"), D("300.00"), date(2026, 12, 1))


@pytest.mark.asyncio
async def test_overspent_counts_nothing_and_a_refund_nets(session, test_user, test_workspace, today):
    checking, card, leisure, _, rule = await _setup(session, test_user, test_workspace)
    await data.txn(session, test_user, test_workspace, card, "350", date(2026, 11, 8), cat=leisure)
    count = await _count(session, rule, date(2026, 11, 1))
    assert (count.used, count.amount, count.counts) == (D("350.00"), D("0.00"), False)
    await data.txn(session, test_user, test_workspace, card, "50", date(2026, 11, 12), "credit", cat=leisure)
    count = await _count(session, rule, date(2026, 11, 1))
    assert (count.used, count.amount) == (D("300.00"), D("0.00"))  # 300 net is still all of it
    await data.txn(session, test_user, test_workspace, card, "100", date(2026, 11, 13), "credit", cat=leisure)
    count = await _count(session, rule, date(2026, 11, 1))
    assert (count.used, count.amount) == (D("200.00"), D("100.00"))
    # A refund larger than the month's spending never adds to the provision (Q21: floored at zero).
    await data.txn(session, test_user, test_workspace, card, "500", date(2026, 11, 14), "credit", cat=leisure)
    count = await _count(session, rule, date(2026, 11, 1))
    assert (count.used, count.amount) == (D("0.00"), D("300.00"))


@pytest.mark.asyncio
async def test_pending_spending_counts_as_used(session, test_user, test_workspace, today):
    checking, _, leisure, _, rule = await _setup(session, test_user, test_workspace)
    await data.txn(session, test_user, test_workspace, checking, "120", date(2026, 11, 5), cat=leisure)
    await data.txn(session, test_user, test_workspace, checking, "80", date(2026, 11, 25), cat=leisure, status="pending")
    count = await _count(session, rule, date(2026, 11, 1))
    assert (count.used, count.amount) == (D("200.00"), D("100.00"))
    # A pending row dated in December uses December's provision, not November's.
    await data.txn(session, test_user, test_workspace, checking, "40", date(2026, 12, 3), cat=leisure, status="pending")
    assert (await _count(session, rule, date(2026, 12, 1))).amount == D("260.00")
    assert (await _count(session, rule, date(2026, 11, 1))).amount == D("100.00")


@pytest.mark.asyncio
async def test_only_the_category_its_month_and_its_workspace_count(
    session, test_user, test_workspace, today,
):
    checking, _, leisure, groceries, rule = await _setup(session, test_user, test_workspace)
    await data.txn(session, test_user, test_workspace, checking, "90", date(2026, 11, 5), cat=groceries)
    await data.txn(session, test_user, test_workspace, checking, "70", date(2026, 10, 28), cat=leisure)
    ignored = await data.txn(session, test_user, test_workspace, checking, "60", date(2026, 11, 6), cat=leisure)
    ignored.is_ignored = True
    paired = await data.txn(session, test_user, test_workspace, checking, "50", date(2026, 11, 7), cat=leisure)
    paired.transfer_pair_id = uuid.uuid4()
    await data.txn(session, test_user, test_workspace, checking, "30", date(2026, 11, 8), cat=leisure, source="opening_balance")
    await session.commit()
    assert (await _count(session, rule, date(2026, 11, 1))).used == D("0.00")
    # A split row counts only its Leisure part.
    await data.split_txn(session, test_user, test_workspace, checking, date(2026, 11, 9), [(groceries, "40"), (leisure, "25")])
    assert (await _count(session, rule, date(2026, 11, 1))).used == D("25.00")


@pytest.mark.asyncio
async def test_a_plain_schedule_is_not_a_provision(session, test_user, test_workspace, today):
    _, _, _, _, rule = await _setup(session, test_user, test_workspace)
    rule.is_provision = False
    ledger = await provisions.load(session, test_workspace.id, [rule], date(2026, 11, 1), date(2027, 1, 1), TODAY)
    assert ledger.count(rule, date(2026, 12, 1)) is None and ledger.spent == {}


@pytest.mark.asyncio
async def test_spending_in_another_currency_converts_at_its_days_rate(session, test_user, test_workspace, today):
    checking, _, leisure, _, rule = await _setup(session, test_user, test_workspace)
    usd = await data.account(session, test_user, test_workspace, "Synthetic USD", currency="USD")
    await data.usd_rate(session, rate="5", when=date(2026, 11, 1))
    await data.txn(session, test_user, test_workspace, usd, "10", date(2026, 11, 3), cat=leisure)
    assert (await _count(session, rule, date(2026, 11, 1))).used == D("50.00")
    eur = await data.account(session, test_user, test_workspace, "Synthetic EUR", currency="EUR")
    await data.txn(session, test_user, test_workspace, eur, "10", date(2026, 11, 4), cat=leisure)
    ledger = await provisions.load(session, test_workspace.id, [rule], date(2026, 11, 1), date(2026, 12, 1), TODAY)
    count = ledger.count(rule, date(2026, 11, 1))
    assert count is not None and count.used == D("50.00") and ledger.unconverted_currencies == {"EUR"}


# ---------------------------------------------------------------------------
# Generation
# ---------------------------------------------------------------------------


async def _rows(session, rule) -> int:
    return await session.scalar(
        select(func.count()).select_from(Transaction).where(Transaction.recurring_transaction_id == rule.id)
    )


@pytest.mark.asyncio
async def test_a_provision_is_never_generated_and_switching_off_restores_a_plain_rule(
    session, test_user, test_workspace, today,
):
    _, _, _, _, rule = await _setup(session, test_user, test_workspace)
    assert await generate_pending(session, test_user.id, up_to=TODAY) == 0
    assert await generate_pending(session, test_user.id, up_to=TODAY, include_manual=True) == 0
    await session.refresh(rule)
    assert (await _rows(session, rule), rule.next_occurrence) == (0, date(2026, 11, 1))

    rule.is_provision = False
    await session.commit()
    assert await generate_pending(session, test_user.id, up_to=TODAY) == 1
    assert await _rows(session, rule) == 1


@pytest.mark.asyncio
async def test_switching_on_keeps_the_rows_already_generated(client, auth_headers, session, test_user, test_workspace, today):
    _, _, _, _, rule = await _setup(session, test_user, test_workspace)
    rule.is_provision = False
    await session.commit()
    await generate_pending(session, test_user.id, up_to=TODAY)
    row = (await session.execute(select(Transaction).where(Transaction.recurring_transaction_id == rule.id))).scalar_one()
    before = (row.id, row.amount, row.date, row.status)

    switched = await client.patch(f"/api/recurring-transactions/{rule.id}", headers=auth_headers, json={"is_provision": True})
    assert switched.status_code == 200, switched.text
    assert switched.json()["is_provision"] is True
    await session.refresh(row)
    assert (row.id, row.amount, row.date, row.status) == before
    # The generated row is Leisure spending of its month, so November's provision counts what is left after it.
    await session.refresh(rule)
    assert (await _count(session, rule, date(2026, 11, 1))).amount == D("0.00")


@pytest.mark.asyncio
async def test_a_provision_is_not_overdue(session, test_user, test_workspace, today):
    from app.fork import recurring_lifecycle

    _, _, _, _, rule = await _setup(session, test_user, test_workspace)
    assert [item for item in await recurring_lifecycle.overdue(session, test_workspace.id, TODAY)
            if item.schedule.id == rule.id] == []
    rule.is_provision = False
    await session.commit()
    assert [item.date for item in await recurring_lifecycle.overdue(session, test_workspace.id, TODAY)
            if item.schedule.id == rule.id] == [date(2026, 11, 1)]


# ---------------------------------------------------------------------------
# REST and MCP
# ---------------------------------------------------------------------------


def _body(account, category, **extra):
    return {
        "description": "Synthetic leisure allowance", "amount": "300.00", "currency": "BRL", "type": "debit",
        "frequency": "monthly", "day_of_month": 1, "start_date": "2026-12-01", "account_id": str(account.id),
        "category_id": str(category.id) if category else None, **extra,
    }


@pytest.mark.asyncio
async def test_rest_create_update_and_read(client, auth_headers, session, test_user, test_workspace, today):
    checking = await data.account(session, test_user, test_workspace, "Synthetic Checking")
    leisure = await data.category(session, test_user, test_workspace, "Leisure")
    plain = await client.post("/api/recurring-transactions", headers=auth_headers, json=_body(checking, leisure))
    assert plain.status_code == 201 and plain.json()["is_provision"] is False

    created = await client.post("/api/recurring-transactions", headers=auth_headers, json=_body(
        checking, leisure, description="Synthetic leisure provision", is_provision=True,
    ))
    assert created.status_code == 201, created.text
    rule_id = created.json()["id"]
    listed = await client.get("/api/recurring-transactions", headers=auth_headers)
    assert {r["id"]: r["is_provision"] for r in listed.json()}[rule_id] is True

    off = await client.patch(f"/api/recurring-transactions/{rule_id}", headers=auth_headers, json={"is_provision": False})
    assert off.status_code == 200 and off.json()["is_provision"] is False
    null = await client.patch(f"/api/recurring-transactions/{rule_id}", headers=auth_headers, json={"is_provision": None})
    assert null.status_code == 422


@pytest.mark.asyncio
async def test_rest_refuses_what_a_provision_cannot_be(client, auth_headers, session, test_user, test_workspace, today):
    checking = await data.account(session, test_user, test_workspace, "Synthetic Checking")
    leisure = await data.category(session, test_user, test_workspace, "Leisure")
    for extra in ({"category_id": None}, {"type": "credit"}, {"frequency": "weekly"}):
        refused = await client.post("/api/recurring-transactions", headers=auth_headers, json={
            **_body(checking, leisure, is_provision=True), **extra,
        })
        assert refused.status_code == 400, (extra, refused.text)
    created = await client.post("/api/recurring-transactions", headers=auth_headers, json=_body(
        checking, leisure, is_provision=True,
    ))
    rule_id = created.json()["id"]
    for change in ({"type": "credit"}, {"frequency": "biweekly"}):
        refused = await client.patch(f"/api/recurring-transactions/{rule_id}", headers=auth_headers, json=change)
        assert refused.status_code == 400, (change, refused.text)
    rule = await session.get(RecurringTransaction, uuid.UUID(rule_id))
    await session.refresh(rule)
    assert (rule.type, rule.frequency, rule.is_provision) == ("debit", "monthly", True)


@pytest.mark.asyncio
async def test_mcp_create_and_update_preview_what_this_month_counts(session, test_user, test_workspace, today, ext):
    checking = await data.account(session, test_user, test_workspace, "Synthetic Checking")
    leisure = await data.category(session, test_user, test_workspace, "Leisure")
    await data.txn(session, test_user, test_workspace, checking, "120", date(2026, 11, 5), cat=leisure)
    create = REGISTRY["propose_create_recurring_transaction"].handler
    args = dict(description="Synthetic leisure allowance", amount=300.0, type="debit", frequency="monthly",
                day_of_month=1, account_id=str(checking.id), category_id=str(leisure.id), is_provision=True)
    preview = await create(session=session, ctx=ext, **args)
    assert preview["proposed"]["is_provision"] is True and "applied" not in preview
    assert preview["provision_this_month"] == {
        "month": "2026-11", "used": 120.0, "left": 180.0, "currency": "BRL", "label": "Provision, 120.00 used",
    }
    refused = await create(session=session, ctx=ext, **{**args, "frequency": "weekly"})
    assert "weekly" in refused["error"]

    created = await create(session=session, ctx=ext, apply=True, **args)
    rule = await session.get(RecurringTransaction, uuid.UUID(created["id"]))
    assert rule.is_provision is True

    update = REGISTRY["propose_update_recurring_transaction"].handler
    preview = await update(session=session, ctx=ext, recurring_id=created["id"], is_provision=False)
    assert preview["target"]["is_provision"] is True and preview["changes"] == {"is_provision": False}
    assert "provision_this_month" not in preview
    assert (await update(session=session, ctx=ext, recurring_id=created["id"], is_provision=False, apply=True))["applied"]
    await session.refresh(rule)
    assert rule.is_provision is False

    preview = await update(session=session, ctx=ext, recurring_id=created["id"], is_provision=True, amount=150.0)
    assert preview["provision_this_month"]["left"] == 30.0
    # Switching generation on for a provision writes nothing, so no catch-up is announced.
    await update(session=session, ctx=ext, recurring_id=created["id"], is_provision=True, apply=True)
    assert "generates_when_switched_on" not in await update(
        session=session, ctx=ext, recurring_id=created["id"], auto_generate=True,
    )


# ---------------------------------------------------------------------------
# The spending estimate (F-003)
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_a_chosen_estimate_leaves_the_provisions_category_out(session, test_user, test_workspace, today):
    from app.fork.discretionary_estimate_schemas import CashFlowEstimateResponse
    from app.services.report_service import get_cash_flow_report

    example = await ex.example(session, test_user, test_workspace)
    await ex.settings(session, test_workspace, method="mean")

    async def december():
        report = await get_cash_flow_report(session, test_workspace.id, test_user.id, months=1, baseline=True)
        assert isinstance(report, CashFlowEstimateResponse)
        return next(m for m in report.discretionary_estimate.months if m.month == "2026-12").estimate

    with_living = await december()
    living = await data.recurring(session, test_user, test_workspace, example.checking, "1200", date(2026, 12, 1),
                                  cat=example.living)
    living.is_provision = True
    await session.commit()
    # Living is the provision's now: only the August catering (5,200 over six months) is estimated.
    assert await december() == D("866.67") < with_living
    living.is_provision = False
    await session.commit()
    assert await december() == with_living


# ---------------------------------------------------------------------------
# The occurrences a view counts
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_dated_counts_this_months_rest_from_tomorrow_and_later_months_whole(
    session, test_user, test_workspace, today,
):
    checking, _, leisure, _, rule = await _setup(session, test_user, test_workspace)
    await data.txn(session, test_user, test_workspace, checking, "120", date(2026, 11, 5), cat=leisure)
    ledger = await provisions.load(session, test_workspace.id, [rule], date(2026, 11, 21), date(2027, 2, 1), TODAY)
    items = provisions.dated(rule, ledger, date(2026, 11, 21), date(2027, 2, 1))
    assert [(i.occurrence, i.on, i.amount) for i in items] == [
        (date(2026, 11, 1), date(2026, 11, 21), D("180.00")),
        (date(2026, 12, 1), date(2026, 12, 1), D("300.00")),
        (date(2027, 1, 1), date(2027, 1, 1), D("300.00")),
    ]
    assert items[0].label == "Provision, 120.00 used"
    # A window that ends before tomorrow (a past month) gets nothing; one that starts in December skips November.
    assert provisions.dated(rule, ledger, date(2026, 10, 1), date(2026, 11, 21)) == []
    assert [i.on for i in provisions.dated(rule, ledger, date(2026, 12, 1), date(2027, 1, 1))] == [date(2026, 12, 1)]
    # Overspent: November counts nothing; an occurrence that is already a row counts as that row.
    await data.txn(session, test_user, test_workspace, checking, "200", date(2026, 11, 6), cat=leisure)
    ledger = await provisions.load(session, test_workspace.id, [rule], date(2026, 11, 21), date(2027, 1, 1), TODAY)
    assert [i.on for i in provisions.dated(rule, ledger, date(2026, 11, 21), date(2027, 1, 1))] == [date(2026, 12, 1)]
    assert provisions.dated(rule, ledger, date(2026, 11, 21), date(2027, 1, 1), skip={(rule.id, date(2026, 12, 1))}) == []

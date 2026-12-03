"""#99 spending provisions: what a provision counts, generation, REST and MCP, the estimate. Synthetic.

Today is pinned to 2026-11-20. "Leisure" provision 300 a month on the 1st, on Synthetic Checking (BRL).
"""
import uuid
from datetime import date, timedelta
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
    ledger = await provisions.load(session, rule.workspace_id, [rule], occurrence, occurrence + timedelta(days=40), today)
    return ledger.count(rule, occurrence)


# ---------------------------------------------------------------------------
# The calculation
# ---------------------------------------------------------------------------


def test_remaining_is_amount_less_used_never_below_zero():
    assert provisions.remaining(D("300"), D("120")) == D("180.00")
    assert provisions.remaining(D("300"), D("350")) == D("0.00")
    assert provisions.remaining(D("300"), D("-50")) == D("300.00")  # net refunds never add to it


def test_the_day_an_occurrence_counts_on():
    def on(nominal, today=TODAY, effective=None):
        return provisions.count_on(nominal, effective or nominal, today)

    assert on(date(2026, 12, 1)) == date(2026, 12, 1)
    assert on(date(2026, 11, 1)) == date(2026, 11, 21)  # rest of its month, from tomorrow
    assert on(TODAY) == date(2026, 11, 21)
    assert on(date(2026, 10, 1)) is None  # a month that ended has nothing left
    assert on(date(2026, 11, 1), date(2026, 11, 30)) is None  # no day of November after today
    # Saturday 1 May 2027 moved to Friday 30 April: it counts on the 30th, and it is May's allowance.
    assert on(date(2027, 5, 1), date(2027, 4, 10), date(2027, 4, 30)) == date(2027, 4, 30)
    assert on(date(2027, 5, 1), date(2027, 4, 30), date(2027, 4, 30)) == date(2027, 5, 1)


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


@pytest.mark.asyncio
async def test_switching_off_generates_from_the_first_occurrence_after_today(
    client, auth_headers, session, test_user, test_workspace, today,
):
    """The pointer stood still since October: switched off, nothing is written for October and November."""
    _, _, _, _, rule = await _setup(session, test_user, test_workspace, next_occurrence=date(2026, 10, 1))
    off = await client.patch(f"/api/recurring-transactions/{rule.id}", headers=auth_headers, json={"is_provision": False})
    assert off.status_code == 200, off.text
    assert (off.json()["is_provision"], off.json()["next_occurrence"]) == (False, "2026-12-01")
    assert await generate_pending(session, test_user.id, up_to=TODAY) == 0
    assert await generate_pending(session, test_user.id, up_to=date(2026, 12, 1)) == 1
    await session.refresh(rule)
    assert (await _rows(session, rule), rule.next_occurrence) == (1, date(2027, 1, 1))


@pytest.mark.asyncio
async def test_a_run_that_selected_a_plain_rule_writes_nothing_once_it_is_a_provision(
    session, test_user, test_workspace, today,
):
    from app.fork.recurring_generation import lock_schedule

    _, _, _, _, rule = await _setup(session, test_user, test_workspace)
    assert await lock_schedule(session, rule) is False  # read again under the lock: a provision now
    rule.is_provision = False
    await session.commit()
    assert await lock_schedule(session, rule) is True
    await session.rollback()


@pytest.mark.asyncio
async def test_switching_on_keeps_the_rows_already_generated(client, auth_headers, session, test_user, test_workspace, today):
    _, _, _, _, rule = await _setup(session, test_user, test_workspace)
    rule.is_provision = False
    await session.commit()
    await generate_pending(session, test_user.id, up_to=TODAY)
    row = (await session.execute(select(Transaction).where(Transaction.recurring_transaction_id == rule.id))).scalar_one()
    await session.refresh(rule)
    pointer = rule.next_occurrence
    before = (row.id, row.amount, row.date, row.status)

    switched = await client.patch(f"/api/recurring-transactions/{rule.id}", headers=auth_headers, json={"is_provision": True})
    assert switched.status_code == 200, switched.text
    assert switched.json()["is_provision"] is True
    await session.refresh(row)
    assert (row.id, row.amount, row.date, row.status) == before
    await session.refresh(rule)
    assert rule.next_occurrence == pointer  # switching on moves nothing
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
                day_of_month=1, account_id=str(checking.id), category_id=str(leisure.id), is_provision=True,
                start_date="2026-11-01")
    preview = await create(session=session, ctx=ext, **args)
    assert preview["proposed"]["is_provision"] is True and "applied" not in preview
    assert preview["provision_this_month"] == {
        "month": "2026-11", "used": 120.0, "left": 180.0, "counts_from": "2026-11-21", "currency": "BRL",
        "label": "Provision, 120.00 used", "unconverted_currencies": [],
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
    living.is_provision, living.start_date = True, date(2026, 11, 1)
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


# ---------------------------------------------------------------------------
# Deep review findings (#99): weekend days, shared categories, series, lifecycle, estimate months
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_a_weekend_adjustment_never_moves_an_allowance_into_another_month(
    session, test_user, test_workspace, monkeypatch,
):
    today = data.pin_today(monkeypatch, date(2027, 4, 10))
    checking, _, leisure, _, rule = await _setup(session, test_user, test_workspace, next_occurrence=date(2027, 4, 1))
    rule.start_date = date(2027, 4, 1)
    rule.weekend_adjustment = "previous_friday"  # Sat 1 May 2027 moves to Fri 30 April
    await session.commit()
    await data.txn(session, test_user, test_workspace, checking, "120", date(2027, 4, 5), cat=leisure)
    ledger = await provisions.load(session, test_workspace.id, [rule], date(2027, 4, 11), date(2027, 6, 1), today)
    items = provisions.dated(rule, ledger, date(2027, 4, 11), date(2027, 6, 1))
    assert [(i.occurrence, i.on, i.amount) for i in items] == [
        (date(2027, 4, 1), date(2027, 4, 11), D("180.00")),
        (date(2027, 5, 1), date(2027, 4, 30), D("300.00")),  # May's allowance, leaving on the Friday before
    ]


@pytest.mark.asyncio
async def test_two_provisions_of_one_category_share_its_months_spending(session, test_user, test_workspace, today):
    checking, card, leisure, _, outings = await _setup(session, test_user, test_workspace)
    cinema = await data.recurring(session, test_user, test_workspace, card, "100", date(2026, 11, 15), cat=leisure)
    cinema.start_date, cinema.is_provision = date(2026, 11, 15), True
    await session.commit()
    await data.txn(session, test_user, test_workspace, checking, "120", date(2026, 11, 5), cat=leisure)
    # The view filtered to the card still shares November with the checking provision it does not show.
    ledger = await provisions.load(session, test_workspace.id, [cinema], date(2026, 11, 21), date(2026, 12, 1), TODAY)
    assert [i.amount for i in provisions.dated(cinema, ledger, date(2026, 11, 21), date(2026, 12, 1))] == [D("100.00")]
    ledger = await provisions.load(session, test_workspace.id, [outings, cinema], date(2026, 11, 21), date(2026, 12, 1), TODAY)
    left = [i.amount for rule in (outings, cinema) for i in provisions.dated(rule, ledger, date(2026, 11, 21), date(2026, 12, 1))]
    assert left == [D("180.00"), D("100.00")]  # 400 planned, 120 spent: 280 left
    await data.txn(session, test_user, test_workspace, checking, "250", date(2026, 11, 6), cat=leisure)
    ledger = await provisions.load(session, test_workspace.id, [outings, cinema], date(2026, 11, 21), date(2026, 12, 1), TODAY)
    left = [i.amount for rule in (outings, cinema) for i in provisions.dated(rule, ledger, date(2026, 11, 21), date(2026, 12, 1))]
    assert left == [D("30.00")]  # 370 spent: outings took 300, cinema 70 of its 100


@pytest.mark.asyncio
async def test_record_link_and_skip_are_refused_and_nothing_is_overdue(client, auth_headers, session, test_user, test_workspace, today):
    from app.fork import recurring_lifecycle

    checking, _, leisure, _, rule = await _setup(session, test_user, test_workspace)
    row = await data.txn(session, test_user, test_workspace, checking, "120", date(2026, 11, 5), cat=leisure)
    ws_id, rule_id, row_id = test_workspace.id, rule.id, row.id  # read before a rollback expires them
    calls = (
        lambda: recurring_lifecycle.record(session, ws_id, rule_id, date(2026, 11, 1)),
        lambda: recurring_lifecycle.skip(session, ws_id, rule_id, date(2026, 11, 1)),
        lambda: recurring_lifecycle.link(session, ws_id, rule_id, date(2026, 11, 1), row_id),
    )
    for call in calls:
        with pytest.raises(recurring_lifecycle.LifecycleConflict, match="never recorded"):
            await call()
        await session.rollback()
    await session.refresh(row)
    assert row.recurring_transaction_id is None
    await session.refresh(rule)
    listed = await recurring_lifecycle.list_occurrences(session, rule, date(2026, 10, 1), date(2027, 1, 1), TODAY)
    assert [(o.nominal_date, o.state) for o in listed] == [
        (date(2026, 10, 1), "past"), (date(2026, 11, 1), "past"), (date(2026, 12, 1), "scheduled"),
    ]


@pytest.mark.asyncio
async def test_made_from_a_transaction_is_refused(client, auth_headers, session, test_user, test_workspace, today):
    checking = await data.account(session, test_user, test_workspace, "Synthetic Checking")
    leisure = await data.category(session, test_user, test_workspace, "Leisure")
    row = await data.txn(session, test_user, test_workspace, checking, "120", date(2026, 11, 5), cat=leisure)
    for extra in ({"source_transaction_id": str(row.id)}, {"skip_first": True}):
        refused = await client.post("/api/recurring-transactions", headers=auth_headers, json={
            **_body(checking, leisure, is_provision=True), **extra,
        })
        assert refused.status_code == 400 and "made from a transaction" in refused.text


@pytest.mark.asyncio
async def test_change_from_a_date_carries_the_switch_and_refuses_a_new_day(client, auth_headers, session, test_user, test_workspace, today):
    _, _, _, _, rule = await _setup(session, test_user, test_workspace)
    new_day = await client.post(f"/api/recurring-transactions/{rule.id}/change-from", headers=auth_headers, json={
        "from_date": "2027-01-01", "changes": {"day_of_month": 25},
    })
    assert new_day.status_code == 400 and "for the whole series" in new_day.text
    # Switched off from January with a weekly rhythm: the new part is plain, the old one stays a provision.
    weekly = await client.post(f"/api/recurring-transactions/{rule.id}/change-from", headers=auth_headers, json={
        "from_date": "2027-01-01", "changes": {"is_provision": False, "frequency": "weekly"},
    })
    assert weekly.status_code in (200, 201), weekly.text
    parts = (await session.execute(
        select(RecurringTransaction).where(RecurringTransaction.workspace_id == test_workspace.id)
        .order_by(RecurringTransaction.start_date)
    )).scalars().all()
    for part in parts:
        await session.refresh(part)
    assert [(p.is_provision, p.frequency) for p in parts] == [(True, "monthly"), (False, "weekly")]


@pytest.mark.asyncio
async def test_the_switch_reaches_every_running_part_of_a_series(client, auth_headers, session, test_user, test_workspace, today):
    _, _, _, _, rule = await _setup(session, test_user, test_workspace)
    rule.is_provision = False
    rule.next_occurrence = date(2026, 12, 1)
    await session.commit()
    split = await client.post(f"/api/recurring-transactions/{rule.id}/change-from", headers=auth_headers, json={
        "from_date": "2027-01-01", "changes": {"amount": "350.00"},
    })
    assert split.status_code in (200, 201), split.text
    parts = (await session.execute(
        select(RecurringTransaction).where(RecurringTransaction.workspace_id == test_workspace.id)
        .order_by(RecurringTransaction.start_date)
    )).scalars().all()
    current = parts[-1]
    on = await client.patch(f"/api/recurring-transactions/{current.id}", headers=auth_headers, json={"is_provision": True})
    assert on.status_code == 200, on.text
    for part in parts:
        await session.refresh(part)
    assert [p.is_provision for p in parts] == [True, True]  # December's 300 no longer generates
    off = await client.patch(f"/api/recurring-transactions/{current.id}", headers=auth_headers, json={"is_provision": False})
    assert off.status_code == 200
    for part in parts:
        await session.refresh(part)
    assert [p.is_provision for p in parts] == [False, False]
    assert parts[0].next_occurrence == date(2026, 12, 1)


@pytest.mark.asyncio
async def test_the_estimate_leaves_out_only_a_monthly_provision_that_covers_this_month(session, test_user, test_workspace, today):
    from app.fork.discretionary_estimate_service import load_settings

    _, _, leisure, groceries, rule = await _setup(session, test_user, test_workspace)
    assert (await load_settings(session, test_workspace.id)).provision_category_ids == {leisure.id}
    rule.end_date = date(2026, 10, 31)  # ended (an End keeps a provision active: nothing advances it)
    await session.commit()
    assert (await load_settings(session, test_workspace.id)).provision_category_ids == set()
    rule.end_date, rule.frequency = None, "yearly"
    await session.commit()
    assert (await load_settings(session, test_workspace.id)).provision_category_ids == set()
    rule.frequency, rule.start_date = "monthly", date(2027, 3, 1)  # starts later
    await session.commit()
    assert (await load_settings(session, test_workspace.id)).provision_category_ids == set()


@pytest.mark.asyncio
async def test_mcp_lists_the_switch(session, test_user, test_workspace, today, ext):
    _, _, _, _, rule = await _setup(session, test_user, test_workspace)
    listed = await REGISTRY["list_recurring_transactions"].handler(session=session, ctx=ext)
    assert {item["id"]: item["is_provision"] for item in listed["items"]}[str(rule.id)] is True


# ---------------------------------------------------------------------------
# Every projection view (#95's gate, D-038): the same remaining amount, from tomorrow
# ---------------------------------------------------------------------------

NOV_21, NOV_30, DEC_31 = date(2026, 11, 21), date(2026, 11, 30), date(2026, 12, 31)


async def _with_balance(session, user, ws):
    """Checking opens at 1,000.00; the Leisure provision is 300 on the 1st, its November occurrence past."""
    checking, card, leisure, groceries, rule = await _setup(session, user, ws, auto_generate=False)
    await data.txn(session, user, ws, checking, "1000", date(2026, 1, 1), "credit", source="opening_balance")
    return checking, leisure, rule


async def _balances(session, ws, user, on):
    from tests.fork._projection_views import read_all

    return {name: value for name, value in (await read_all(session, ws, user, on)).items() if value is not None}


def _all(values: dict, expected: str) -> None:
    assert values and set(values.values()) == {D(expected)}, values


@pytest.mark.asyncio
async def test_every_view_counts_what_is_left_from_tomorrow(session, test_user, test_workspace, today):
    from app.fork.projection_consistency import overdue_occurrences
    from app.services import dashboard_service, transaction_calendar_service
    from app.services.cashflow_forecast_service import generate_cashflow_forecast

    checking, leisure, rule = await _with_balance(session, test_user, test_workspace)
    await data.txn(session, test_user, test_workspace, checking, "120", date(2026, 11, 5), cat=leisure)

    # 1,000 less 120 spent less the 180 left this month; December counts the whole 300.
    _all(await _balances(session, test_workspace, test_user, NOV_21), "700.00")
    _all(await _balances(session, test_workspace, test_user, NOV_30), "700.00")
    _all(await _balances(session, test_workspace, test_user, DEC_31), "400.00")

    # Month totals and budgets read these rows: November's rest on tomorrow, nothing on its past day.
    rows = await dashboard_service._get_recurring_projections(
        session, test_workspace.id, date(2026, 11, 1), date(2026, 12, 1),
    )
    assert [(r["amount"], r["date"]) for r in rows] == [(180.0, NOV_21)]
    assert await overdue_occurrences(session, test_workspace.id, TODAY, None) == []

    upcoming = await dashboard_service.get_projected_transactions(
        session, test_workspace.id, test_user.id, month=date(2026, 11, 1),
    )
    assert [(p.amount, p.date, p.provision_used) for p in upcoming] == [(180.0, "2026-11-21", 120.0)]

    cal = await transaction_calendar_service.get_transaction_calendar(
        session, test_workspace.id, test_user.id, month=date(2026, 11, 1),
    )
    listed = [(d.date, i.amount, i.provision_used, i.status) for d in cal.days for i in d.items
              if i.source == "recurring" and d.date.month == 11]
    assert listed == [(NOV_21, 180.0, 120.0, None)]  # not on 1 November, not overdue

    forecast = await generate_cashflow_forecast(
        session, test_workspace.id, horizon_days=41, include_discretionary_burn=False, explain=True,
    )
    tomorrow = next(p for p in forecast.daily_trajectory if p.date == NOV_21)
    assert tomorrow.events == ["-180.00 Leisure allowance (Provision, 120.00 used)"]
    assert next(p for p in forecast.daily_trajectory if p.date == date(2026, 12, 1)).recurring_outflow == D("300.00")


@pytest.mark.asyncio
async def test_every_view_counts_nothing_once_the_month_is_spent(session, test_user, test_workspace, today):
    checking, leisure, rule = await _with_balance(session, test_user, test_workspace)
    await data.txn(session, test_user, test_workspace, checking, "350", date(2026, 11, 8), cat=leisure)
    _all(await _balances(session, test_workspace, test_user, NOV_30), "650.00")
    _all(await _balances(session, test_workspace, test_user, DEC_31), "350.00")
    # A refund of 50 leaves 300 used: still nothing left.
    await data.txn(session, test_user, test_workspace, checking, "50", date(2026, 11, 12), "credit", cat=leisure)
    _all(await _balances(session, test_workspace, test_user, NOV_30), "700.00")
    _all(await _balances(session, test_workspace, test_user, DEC_31), "400.00")


@pytest.mark.asyncio
async def test_every_view_takes_pending_spending_as_used(session, test_user, test_workspace, today):
    checking, leisure, rule = await _with_balance(session, test_user, test_workspace)
    await data.txn(session, test_user, test_workspace, checking, "120", date(2026, 11, 5), cat=leisure)
    await data.txn(session, test_user, test_workspace, checking, "80", date(2026, 11, 18), cat=leisure, status="pending")
    # 1,000 less 120 posted, 80 pending and the 100 left.
    _all(await _balances(session, test_workspace, test_user, NOV_30), "700.00")


@pytest.mark.asyncio
async def test_switched_off_every_view_counts_a_plain_rule_again(
    client, auth_headers, session, test_user, test_workspace, today,
):
    checking, leisure, rule = await _with_balance(session, test_user, test_workspace)
    await data.txn(session, test_user, test_workspace, checking, "120", date(2026, 11, 5), cat=leisure)
    rule_id = rule.id
    response = await client.patch(
        f"/api/recurring-transactions/{rule_id}", json={"is_provision": False}, headers=auth_headers,
    )
    assert response.status_code == 200, response.text
    await session.refresh(rule)
    assert (rule.is_provision, rule.next_occurrence) == (False, date(2026, 12, 1))
    # A plain 300 from December (switching off restarts after today): November keeps only the 120 spent.
    _all(await _balances(session, test_workspace, test_user, NOV_30), "880.00")
    _all(await _balances(session, test_workspace, test_user, DEC_31), "580.00")


# ---------------------------------------------------------------------------
# Deep review 2
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_an_occurrence_skipped_before_the_switch_is_skipped_in_every_view(session, test_user, test_workspace, today):
    from app.fork import recurring_lifecycle
    from app.services import dashboard_service
    from app.services.cashflow_forecast_service import generate_cashflow_forecast

    checking, leisure, rule = await _with_balance(session, test_user, test_workspace)
    rule.is_provision = False
    await session.commit()
    await recurring_lifecycle.skip(session, test_workspace.id, rule.id, date(2026, 11, 1))
    await session.refresh(rule)
    rule.is_provision = True
    await session.commit()
    await data.txn(session, test_user, test_workspace, checking, "120", date(2026, 11, 5), cat=leisure)
    # November's occurrence was skipped: nothing of it counts, in any view, whatever window it reads.
    _all(await _balances(session, test_workspace, test_user, NOV_30), "880.00")
    _all(await _balances(session, test_workspace, test_user, DEC_31), "580.00")
    rows = await dashboard_service._get_recurring_projections(
        session, test_workspace.id, date(2026, 11, 1), date(2026, 12, 1),
    )
    assert rows == []
    forecast = await generate_cashflow_forecast(session, test_workspace.id, horizon_days=10, include_discretionary_burn=False)
    assert all(p.recurring_outflow == D("0.00") for p in forecast.daily_trajectory)


@pytest.mark.asyncio
async def test_a_transfer_like_or_ignored_category_cannot_be_a_provision(
    client, auth_headers, session, test_user, test_workspace, today,
):
    checking, _, leisure, _, rule = await _setup(session, test_user, test_workspace)
    investing = await data.category(session, test_user, test_workspace, "Investing")
    investing.treat_as_transfer = True
    await session.commit()
    rule_id, investing_id = rule.id, investing.id
    response = await client.patch(
        f"/api/recurring-transactions/{rule_id}", json={"category_id": str(investing_id)}, headers=auth_headers,
    )
    assert response.status_code == 400, response.text
    assert "not a transfer" in response.text
    with pytest.raises(ValueError):
        await provisions.check_category(session, True, investing_id)
    await provisions.check_category(session, False, investing_id)


@pytest.mark.asyncio
async def test_last_months_weekend_moved_occurrence_counts_in_a_view_of_this_month(session, test_user, test_workspace, monkeypatch):
    sunday = data.pin_today(monkeypatch, date(2026, 11, 1))
    checking, _, leisure, _, rule = await _setup(session, test_user, test_workspace, next_occurrence=date(2026, 10, 31))
    rule.start_date, rule.day_of_month = date(2026, 10, 31), 31
    rule.weekend_adjustment = "next_monday"  # Saturday 31 October moves to Monday 2 November
    await data.txn(session, test_user, test_workspace, checking, "100", date(2026, 10, 10), cat=leisure)
    ledger = await provisions.load(session, test_workspace.id, [rule], date(2026, 11, 2), date(2026, 12, 1), sunday)
    items = provisions.dated(rule, ledger, date(2026, 11, 2), date(2026, 12, 1))
    assert [(i.occurrence, i.on, i.amount) for i in items][:1] == [(date(2026, 10, 31), date(2026, 11, 2), D("200.00"))]


@pytest.mark.asyncio
async def test_a_provision_on_a_closed_account_takes_no_share(session, test_user, test_workspace, today):
    checking, card, leisure, _, outings = await _setup(session, test_user, test_workspace)
    cinema = await data.recurring(session, test_user, test_workspace, checking, "100", date(2026, 11, 15), cat=leisure)
    cinema.is_provision = True
    card.is_closed = True
    outings.account_id = card.id
    await session.commit()
    await data.txn(session, test_user, test_workspace, checking, "120", date(2026, 11, 5), cat=leisure)
    ledger = await provisions.load(session, test_workspace.id, [cinema], date(2026, 11, 21), date(2026, 12, 1), TODAY)
    count = ledger.count(cinema, date(2026, 11, 15))
    assert count is not None and count.amount == D("0.00")  # the 120 is Cinema's alone


# ---------------------------------------------------------------------------
# After #88: every N months; the predictive default burn
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_a_provision_every_two_months_leaves_its_category_to_the_estimate(session, test_user, test_workspace, today):
    from app.fork.discretionary_estimate_service import load_settings

    _, _, leisure, _, rule = await _setup(session, test_user, test_workspace)
    assert leisure.id in (await load_settings(session, test_workspace.id)).provision_category_ids
    rule.interval = 2
    await session.commit()
    assert leisure.id not in (await load_settings(session, test_workspace.id)).provision_category_ids


@pytest.mark.asyncio
async def test_the_predictive_default_burn_leaves_the_provisions_category_out(session, test_user, test_workspace, today):
    from app.services.cashflow_forecast_service import generate_cashflow_forecast

    checking, leisure, rule = await _with_balance(session, test_user, test_workspace)
    groceries = await data.category(session, test_user, test_workspace, "Synthetic Groceries")
    await data.txn(session, test_user, test_workspace, checking, "900", date(2026, 11, 5), cat=leisure)
    await data.txn(session, test_user, test_workspace, checking, "90", date(2026, 11, 6), cat=groceries)

    async def burn():
        forecast = await generate_cashflow_forecast(session, test_workspace.id, horizon_days=5)
        return next(p for p in forecast.daily_trajectory if p.date == NOV_21).discretionary_burn

    assert await burn() == D("1.00")  # 90 groceries over 90 days; Leisure is the provision's
    rule.is_provision = False
    await session.commit()
    assert await burn() == D("11.00")  # a plain schedule: upstream's burn, Leisure included


# ---------------------------------------------------------------------------
# The ledger (#97) and the dashboard views (#98) read the same remaining amount
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_the_ledger_and_the_dashboard_views_list_what_is_left(session, test_user, test_workspace, today):
    from app.fork.ledger import build_ledger
    from app.fork.month_flow import month_flow
    from app.fork.upcoming_items import upcoming_items

    checking, leisure, rule = await _with_balance(session, test_user, test_workspace)
    await data.txn(session, test_user, test_workspace, checking, "120", date(2026, 11, 5), cat=leisure)
    rule_id, primary = rule.id, test_user.primary_currency

    ledger = await build_ledger(session, test_workspace.id, primary, start=date(2026, 11, 1), end=DEC_31)
    rows = [r for r in ledger.rows if r.recurring_id == rule_id]
    assert [(r.day, r.amount, r.effect, r.provision_used, r.nominal_date, r.state) for r in rows] == [
        (NOV_21, D("180.00"), D("-180.00"), D("120.00"), date(2026, 11, 1), "projected_recurring"),
        (date(2026, 12, 1), D("300.00"), D("-300.00"), D("0.00"), date(2026, 12, 1), "projected_recurring"),
    ]
    assert rows[-1].running_projected == D("400.00")

    upcoming = await upcoming_items(session, test_workspace.id, test_user.id, month=date(2026, 11, 1))
    listed = [(i.kind, i.date, i.amount, i.provision_used) for i in upcoming.items if i.recurring_id == rule_id]
    assert listed == [("recurring", NOV_21, D("180.00"), D("120.00"))]  # never an overdue occurrence

    flow = await month_flow(session, test_workspace.id, test_user.id, month=date(2026, 11, 1))
    assert (flow.projected.expenses, flow.closing) == (D("300.00"), D("700.00"))

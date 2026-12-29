"""#98 dashboard views: per-account balances, bills to pay and receive, month flow, categories.

Scenario A (the owner's acceptance scenario, synthetic): today 2026-11-20, checking opened with
1,000.00; salary 2,500.00 pending on 11-25; installment 3/10 of 600.00 on 11-26 (posted ahead);
household rule 400.00 on 11-27; a transfer schedule of 200.00 to savings on 11-28; subscription rule
50.00 on 11-29. Checking alone closes November at 1,000 + 2,500 - 600 - 400 - 200 - 50 = 2,250.00;
with savings selected the transfer is internal and the two close at 2,450.00.
"""
from __future__ import annotations

import uuid
from datetime import date
from decimal import Decimal

import pytest
from sqlalchemy import func, select

import mcp_server.tools  # noqa: F401
from app.fork import account_projection, category_breakdown, month_flow, upcoming_items  # noqa: F401  (pin_today)
from app.fork.account_projection import projected_balances_by_account
from app.fork.category_breakdown import category_breakdown as breakdown
from app.fork.month_flow import month_flow as flow
from app.fork.upcoming_items import upcoming_items as upcoming
from app.models.transaction import Transaction
from app.services import dashboard_service
from mcp_server.auth import CallContext
from mcp_server.registry import REGISTRY
from tests.fork import _budget_data as data

NOV = date(2026, 11, 1)
D = Decimal


class Scenario:
    async def build(self, session, user, ws):
        self.checking = await data.account(session, user, ws, "Synthetic Checking")
        self.savings = await data.account(session, user, ws, "Synthetic Savings", acct_type="savings")
        self.salary_cat = await data.category(session, user, ws, "Synthetic Salary", is_income=True)
        self.home_cat = await data.category(session, user, ws, "Synthetic Household")
        await data.txn(session, user, ws, self.checking, "1000", date(2026, 9, 1), "credit", source="opening_balance")
        self.salary = await data.txn(
            session, user, ws, self.checking, "2500", date(2026, 11, 25), "credit", cat=self.salary_cat,
            status="pending",
        )
        self.installment = await data.txn(session, user, ws, self.checking, "600", date(2026, 11, 26))
        self.installment.installment_number, self.installment.total_installments = 3, 10
        self.household = await data.recurring(
            session, user, ws, self.checking, "400", date(2026, 11, 27), cat=self.home_cat,
        )
        self.transfer = await data.recurring(session, user, ws, self.checking, "200", date(2026, 11, 28))
        self.transfer.destination_account_id = self.savings.id
        self.subscription = await data.recurring(session, user, ws, self.checking, "50", date(2026, 11, 29))
        await session.commit()
        return self


@pytest.fixture
async def scenario(session, test_user, test_workspace, monkeypatch):
    data.pin_today(monkeypatch)
    return await Scenario().build(session, test_user, test_workspace)


def _call(name):
    return REGISTRY[name].handler


async def _summary_projected(session, ws, user, account_ids):
    summary = await dashboard_service.get_summary(session, ws.id, user.id, month=NOV, account_ids=account_ids)
    return D(str(summary.projected_balance_primary)).quantize(D("0.01"))


# --- account balances ----------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_scenario_a_account_balances(session, test_user, test_workspace, scenario):
    s = scenario
    only = await projected_balances_by_account(session, test_workspace.id, test_user.id, NOV, [s.checking.id])
    assert only.totals.confirmed == D("1000.00")
    assert only.totals.projected == D("2250.00")
    (row,) = only.rows
    assert (row.confirmed, row.pending, row.scheduled, row.projected) == (
        D("1000.00"), D("1900"), D("-650"), D("2250.00"),
    )
    both = await projected_balances_by_account(
        session, test_workspace.id, test_user.id, NOV, [s.checking.id, s.savings.id],
    )
    assert both.totals.projected == D("2450.00")
    assert {r.account.name: r.projected for r in both.rows} == {
        "Synthetic Checking": D("2250.00"), "Synthetic Savings": D("200"),
    }
    assert both.totals.by_group["available"] == (D("1000.00"), D("2450.00"))


@pytest.mark.asyncio
@pytest.mark.parametrize("scope", ["all", "checking", "both", "none"])
@pytest.mark.parametrize("month", [date(2026, 10, 1), NOV, date(2026, 12, 1), date(2027, 2, 1)])
async def test_totals_equal_the_dashboard_card(session, test_user, test_workspace, scenario, scope, month):
    s = scenario
    ids = {"all": None, "checking": [s.checking.id], "both": [s.checking.id, s.savings.id], "none": []}[scope]
    result = await projected_balances_by_account(session, test_workspace.id, test_user.id, month, ids)
    summary = await dashboard_service.get_summary(session, test_workspace.id, test_user.id, month=month, account_ids=ids)
    assert result.totals.projected == D(str(summary.projected_balance_primary)).quantize(D("0.01"))
    assert result.totals.confirmed == D(str(summary.total_balance_primary)).quantize(D("0.01"))
    parts = sum(result.totals.by_group[g][1] for g in ("available", "reserved", "other"))
    assert parts + result.totals.claims + result.totals.unassigned == result.totals.projected
    assert sum((r.projected_primary for r in result.rows), D("0")) + result.totals.claims == result.totals.projected


@pytest.mark.asyncio
async def test_reserved_and_other_groups(session, test_user, test_workspace, scenario):
    s = scenario
    s.savings.include_in_available = False
    card = await data.account(
        session, test_user, test_workspace, "Synthetic Card", acct_type="credit_card",
        statement_close_day=1, payment_due_day=10,
    )
    await data.txn(session, test_user, test_workspace, card, "90", date(2026, 11, 22), status="pending")
    await session.commit()
    result = await projected_balances_by_account(session, test_workspace.id, test_user.id, NOV, None)
    groups = result.totals.by_group
    assert groups["available"] == (D("1000.00"), D("2250.00"))
    assert groups["reserved"] == (D("0.00"), D("200.00"))
    assert groups["other"] == (D("0.00"), D("-90.00"))
    assert result.totals.projected == D("2360.00")


@pytest.mark.asyncio
async def test_past_month_is_closed_and_not_projected(session, test_user, test_workspace, scenario):
    result = await projected_balances_by_account(session, test_workspace.id, test_user.id, date(2026, 10, 1), None)
    assert not result.has_projection and result.cutoff == date(2026, 10, 31)
    assert result.totals.projected == result.totals.confirmed == D("1000.00")


# --- payables and receivables --------------------------------------------------------------------


@pytest.mark.asyncio
async def test_scenario_a_upcoming_checking(session, test_user, test_workspace, scenario):
    s = scenario
    result = await upcoming(session, test_workspace.id, test_user.id, NOV, [s.checking.id])
    assert result.payables.total == D("1250.00")
    assert result.receivables.total == D("2500.00")
    assert result.fx_adjustment == D("0.00")
    kinds = {(i.kind, i.description, i.transfer, i.direction) for i in result.items}
    assert ("pending", "Synthetic credit", None, "receivable") in kinds
    assert ("future", "Synthetic debit", None, "payable") in kinds
    assert ("recurring", "Synthetic recurring", "out", "payable") in kinds
    installment = next(i for i in result.items if i.kind == "future")
    assert (installment.installment_number, installment.total_installments) == (3, 10)
    # The parts add up: confirmed + receivables - payables = projected.
    balances = await projected_balances_by_account(session, test_workspace.id, test_user.id, NOV, [s.checking.id])
    assert balances.totals.confirmed + result.net + result.fx_adjustment == balances.totals.projected


@pytest.mark.asyncio
async def test_scenario_a_upcoming_with_savings_internal(session, test_user, test_workspace, scenario):
    s = scenario
    result = await upcoming(session, test_workspace.id, test_user.id, NOV, [s.checking.id, s.savings.id])
    assert result.payables.total == D("1050.00")
    assert result.receivables.total == D("2500.00")
    assert result.internal_transfers == D("200.00")
    internal = [i for i in result.items if i.transfer == "internal"]
    assert {i.direction for i in internal} == {"payable", "receivable"} and not any(i.counts for i in internal)
    balances = await projected_balances_by_account(
        session, test_workspace.id, test_user.id, NOV, [s.checking.id, s.savings.id],
    )
    assert balances.totals.confirmed + result.net == balances.totals.projected == D("2450.00")


@pytest.mark.asyncio
async def test_savings_only_sees_a_transfer_in(session, test_user, test_workspace, scenario):
    s = scenario
    result = await upcoming(session, test_workspace.id, test_user.id, NOV, [s.savings.id])
    (item,) = result.items
    assert (item.transfer, item.direction, item.counterpart_account_name) == ("in", "receivable", "Synthetic Checking")
    assert result.receivables.total == D("200.00") and result.payables.total == D("0")


@pytest.mark.asyncio
async def test_overdue_items_keep_their_due_date(session, test_user, test_workspace, scenario):
    """An overdue pending row and an overdue occurrence (Q52) are listed on their own date, counted once."""
    s = scenario
    await data.txn(session, test_user, test_workspace, s.checking, "30", date(2026, 11, 10), status="pending")
    rent = await data.recurring(session, test_user, test_workspace, s.checking, "120", date(2026, 11, 12))
    rent.auto_generate = False
    await session.commit()
    result = await upcoming(session, test_workspace.id, test_user.id, NOV, [s.checking.id])
    overdue = sorted(((i.kind, i.date, i.amount) for i in result.items if i.overdue), key=lambda x: x[1])
    assert overdue == [("overdue_pending", date(2026, 11, 10), D("30.00")),
                       ("overdue_occurrence", date(2026, 11, 12), D("120.00"))]
    assert all(i.bucket == "overdue" for i in result.items if i.overdue)
    assert result.payables.overdue == D("150.00")
    assert result.payables.total == D("1400.00")
    # December lists December's items only; the overdue ones belong to the current month.
    december = await upcoming(session, test_workspace.id, test_user.id, date(2026, 12, 1), [s.checking.id])
    assert not any(i.overdue for i in december.items)
    assert sum(1 for i in december.items if i.recurring_id == rent.id) == 1


@pytest.mark.asyncio
async def test_buckets_and_limit_keep_totals(session, test_user, test_workspace, scenario):
    s = scenario
    result = await upcoming(session, test_workspace.id, test_user.id, NOV, [s.checking.id])
    assert result.payables.by_bucket["next_7_days"] == D("1000.00")  # 11-26, 11-27
    assert result.payables.by_bucket["later"] == D("250.00")  # 11-28, 11-29
    assert result.receivables.by_bucket["next_7_days"] == D("2500.00")
    from app.fork.dashboard_views_schemas import upcoming_read

    trimmed = upcoming_read(result, "payable", limit=1)
    assert len(trimmed.items) == 1 and trimmed.item_count == 4
    assert trimmed.payables.total == 1250.0


@pytest.mark.asyncio
async def test_card_bill_is_informational(session, test_user, test_workspace, scenario):
    card = await data.account(
        session, test_user, test_workspace, "Synthetic Card", acct_type="credit_card",
        statement_close_day=1, payment_due_day=25,
    )
    await data.txn(session, test_user, test_workspace, card, "120", date(2026, 11, 10), effective_date=date(2026, 11, 25))
    result = await upcoming(session, test_workspace.id, test_user.id, NOV, [card.id])
    (bill,) = [i for i in result.items if i.kind == "card_bill"]
    assert (bill.date, bill.amount, bill.counts) == (date(2026, 11, 25), D("120.00"), False)
    assert result.payables.total == D("0")


@pytest.mark.asyncio
async def test_empty_selection_lists_nothing(session, test_user, test_workspace, scenario):
    result = await upcoming(session, test_workspace.id, test_user.id, NOV, [])
    assert result.items == [] and result.payables.total == D("0")


# --- month flow and results ----------------------------------------------------------------------


@pytest.mark.asyncio
async def test_scenario_a_month_flow(session, test_user, test_workspace, scenario):
    s = scenario
    result = await flow(session, test_workspace.id, test_user.id, NOV, [s.checking.id])
    assert result.opening == D("1000.00")
    assert result.closing == D("2250.00")
    assert result.confirmed_balance == D("1000.00") and result.confirmed_on == data.TODAY
    p = result.projected
    assert (p.income, p.expenses, p.transfers_in, p.transfers_out) == (D("2500.00"), D("1050.00"), D("0"), D("200.00"))
    assert result.fx_adjustment == D("0.00")
    assert result.confirmed.income == D("0") and result.confirmed.expenses == D("0")
    assert result.lowest is not None
    assert result.lowest.date == data.TODAY and result.lowest.balance == D("1000.00")
    assert result.first_negative is None
    assert [d.projected for d in result.days[:20]] == [False] * 20 and result.days[20].projected


@pytest.mark.asyncio
async def test_month_flow_with_savings_and_shortfall(session, test_user, test_workspace, scenario):
    s = scenario
    both = await flow(session, test_workspace.id, test_user.id, NOV, [s.checking.id, s.savings.id])
    assert both.closing == D("2450.00")
    assert both.projected.internal_transfers == D("200.00")
    assert both.projected.transfers_in == both.projected.transfers_out == D("0")
    # A big payment before the salary takes checking below zero: the first day and the lowest point show it.
    await data.txn(session, test_user, test_workspace, s.checking, "1500", date(2026, 11, 22), status="pending")
    short = await flow(session, test_workspace.id, test_user.id, NOV, [s.checking.id])
    assert short.first_negative == date(2026, 11, 22)
    assert short.lowest is not None
    assert (short.lowest.date, short.lowest.balance) == (date(2026, 11, 22), D("-500.00"))


@pytest.mark.asyncio
@pytest.mark.parametrize("scope", ["all", "checking"])
@pytest.mark.parametrize("month", [date(2026, 10, 1), NOV, date(2026, 12, 1)])
async def test_month_flow_adds_up_and_meets_the_balances(session, test_user, test_workspace, scenario, scope, month):
    s = scenario
    ids = None if scope == "all" else [s.checking.id]
    result = await flow(session, test_workspace.id, test_user.id, month, ids)
    balances = await projected_balances_by_account(session, test_workspace.id, test_user.id, month, ids)
    assert result.closing == balances.totals.projected
    p = result.projected
    assert result.opening + p.income - p.expenses + p.transfers_in - p.transfers_out + p.other + result.fx_adjustment == result.closing
    assert result.fx_adjustment == D("0.00")


# --- categories ----------------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_income_by_category_and_refund_nets_spending(session, test_user, test_workspace, scenario):
    s = scenario
    groceries = await data.category(session, test_user, test_workspace, "Synthetic Groceries")
    await data.txn(session, test_user, test_workspace, s.checking, "80", date(2026, 11, 5), cat=groceries)
    await data.txn(session, test_user, test_workspace, s.checking, "30", date(2026, 11, 6), "credit", cat=groceries)
    result = await breakdown(session, test_workspace.id, test_user.id, NOV, [s.checking.id])
    income = {line.name: (line.confirmed, line.projected) for line in result.income}
    expenses = {line.name: (line.confirmed, line.projected) for line in result.expenses}
    assert income == {"Synthetic Salary": (D("0"), D("2500.00"))}
    assert expenses["Synthetic Groceries"] == (D("50.00"), D("50.00"))
    assert expenses["Synthetic Household"] == (D("0"), D("400.00"))


# --- REST, MCP, nothing written ------------------------------------------------------------------


@pytest.mark.asyncio
async def test_rest_and_mcp_agree(session, test_user, test_workspace, scenario, client, auth_headers):
    s = scenario
    ctx = CallContext(user_id=test_user.id, conversation_id=uuid.uuid4())
    before = await session.scalar(select(func.count()).select_from(Transaction))
    params = {"month": "2026-11-01", "account_ids": [str(s.checking.id)]}

    rest = (await client.get("/api/dashboard/account-balances", params=params, headers=auth_headers)).json()
    mcp = await _call("get_account_balances")(session=session, ctx=ctx, **params)
    assert rest == mcp and rest["totals"]["projected"] == 2250.0 and rest["confirmed_kind"] == "today"

    rest = (await client.get("/api/dashboard/upcoming", params=params, headers=auth_headers)).json()
    mcp = await _call("get_upcoming")(session=session, ctx=ctx, **params)
    assert rest == mcp and rest["payables"]["total"] == 1250.0 and rest["receivables"]["total"] == 2500.0

    rest = (await client.get("/api/dashboard/month-flow", params=params, headers=auth_headers)).json()
    mcp = await _call("get_month_flow")(session=session, ctx=ctx, movements=True, **params)
    assert rest == mcp and rest["closing"] == 2250.0 and rest["projected"]["transfers_out"] == 200.0

    rest = (await client.get("/api/dashboard/categories", params=params, headers=auth_headers)).json()
    mcp = await _call("get_category_breakdown")(session=session, ctx=ctx, **params)
    assert rest == mcp and rest["income_total"]["projected"] == 2500.0

    none = (await client.get(
        "/api/dashboard/account-balances", params={"month": "2026-11-01", "none": "true"}, headers=auth_headers,
    )).json()
    assert none["accounts"] == [] and none["totals"]["projected"] == 0.0

    snapshot = await _call("get_dashboard_snapshot")(session=session, ctx=ctx, **params)
    assert snapshot["projected_balance_primary"] == 2250.0
    assert await session.scalar(select(func.count()).select_from(Transaction)) == before


@pytest.mark.asyncio
async def test_another_workspace_sees_nothing(session, test_user, test_workspace, scenario, client, auth_headers):
    """Another workspace's account ids name nothing here, rows and schedules included."""
    from app.models.account import Account
    from app.models.user import User
    from app.models.workspace import Workspace, WorkspaceMember

    stranger = User(
        id=uuid.uuid4(), email="stranger-98@example.com", hashed_password="x", is_active=True,
        is_superuser=False, is_verified=True,
    )
    session.add(stranger)
    await session.flush()
    foreign_ws = Workspace(
        id=uuid.uuid4(), name="Other", kind="personal", created_by_user_id=stranger.id,
        default_currency="BRL", locale="pt-BR",
    )
    session.add(foreign_ws)
    await session.flush()
    session.add(WorkspaceMember(id=uuid.uuid4(), workspace_id=foreign_ws.id, user_id=stranger.id, role="owner"))
    foreign = Account(
        id=uuid.uuid4(), user_id=stranger.id, workspace_id=foreign_ws.id, name="Foreign",
        type="checking", balance=Decimal("0"), currency="BRL",
    )
    session.add(foreign)
    await session.commit()
    await data.txn(session, stranger, foreign_ws, foreign, "70", date(2026, 11, 24), status="pending")
    await data.recurring(session, stranger, foreign_ws, foreign, "40", date(2026, 11, 26))
    params = {"month": "2026-11-01", "account_ids": [str(foreign.id)]}
    for path in ("account-balances", "upcoming", "month-flow", "categories"):
        body = (await client.get(f"/api/dashboard/{path}", params=params, headers=auth_headers)).json()
        assert "Foreign" not in str(body), path
    balances = (await client.get("/api/dashboard/account-balances", params=params, headers=auth_headers)).json()
    assert balances["accounts"] == [] and balances["totals"]["projected"] == 0.0
    items = (await client.get("/api/dashboard/upcoming", params=params, headers=auth_headers)).json()
    assert items["items"] == [] and items["payables"]["total"] == 0.0
    every = (await client.get("/api/dashboard/upcoming", params={"month": "2026-11-01"}, headers=auth_headers)).json()
    assert every["payables"]["total"] == 1050.0  # every account: the savings transfer is internal


# --- exchange rate adjustment (#85 F2) -------------------------------------------------------------


async def _foreign_row_on_checking(session, user, ws, checking):
    """10.00 USD pending on a BRL account, saved at 5.00 (50.00) while today's rate is 6.00."""
    await data.usd_rate(session, "BRL", "5", when=date(2026, 11, 1))
    await data.usd_rate(session, "BRL", "6", when=data.TODAY)
    row = await data.txn(
        session, user, ws, checking, "10", date(2026, 11, 24), status="pending", currency="USD", amount_primary="50",
    )
    row.amount_account = D("50")
    await session.commit()


@pytest.mark.asyncio
async def test_exchange_rate_adjustment_in_upcoming(session, test_user, test_workspace, scenario):
    s = scenario
    await _foreign_row_on_checking(session, test_user, test_workspace, s.checking)
    items = await upcoming(session, test_workspace.id, test_user.id, NOV, [s.checking.id])
    foreign = next(i for i in items.items if i.currency == "USD")
    assert foreign.amount_primary == D("60.00")
    assert items.fx_adjustment == D("10.00")
    balances = await projected_balances_by_account(session, test_workspace.id, test_user.id, NOV, [s.checking.id])
    assert balances.totals.projected == D("2200.00")  # the account moves by the saved 50.00
    assert balances.totals.confirmed + items.net + items.fx_adjustment == balances.totals.projected


@pytest.mark.asyncio
async def test_exchange_rate_adjustment_in_the_cash_flow_summary(session, test_user, test_workspace, monkeypatch):
    """Transfers have no figure in the Cash Flow (a documented exception), so this account has none."""
    from app.fork.cash_flow_summary import FX_ADJUSTMENT_KEY
    from app.services import report_service

    data.pin_today(monkeypatch)
    checking = await data.account(session, test_user, test_workspace, "Synthetic Checking")
    await data.txn(session, test_user, test_workspace, checking, "1000", date(2026, 9, 1), "credit", source="opening_balance")
    await data.recurring(session, test_user, test_workspace, checking, "40", date(2026, 11, 27))
    await _foreign_row_on_checking(session, test_user, test_workspace, checking)
    report = await report_service.get_cash_flow_report(
        session, test_workspace.id, test_user.id, months=1, interval="daily", account_ids=[checking.id],
    )
    f = {b.key: D(str(b.value)) for b in report.summary.breakdowns}
    assert f[FX_ADJUSTMENT_KEY] == D("10.00")
    parts = (
        f["startingBalance"] + f["projectedIncome"] - f["projectedExpenses"]
        + f.get("overdueIncome", D("0")) - f.get("overdueExpenses", D("0")) + f[FX_ADJUSTMENT_KEY]
    )
    assert parts == f["endingBalance"]


@pytest.mark.asyncio
async def test_no_adjustment_figure_with_one_currency(session, test_user, test_workspace, scenario):
    from app.fork.cash_flow_summary import FX_ADJUSTMENT_KEY
    from app.services import report_service

    report = await report_service.get_cash_flow_report(
        session, test_workspace.id, test_user.id, months=1, interval="daily", account_ids=[scenario.checking.id],
    )
    assert FX_ADJUSTMENT_KEY not in {b.key for b in report.summary.breakdowns}

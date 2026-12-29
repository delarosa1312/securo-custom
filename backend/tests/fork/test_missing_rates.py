"""A missing exchange rate never makes a valid-looking total (#152, D-049). Synthetic data only.

BRL workspace, income BRL 12,340.00 + EUR 1,800.00 in November 2026 (today is pinned to 11-20).
"""
from __future__ import annotations

import uuid
from datetime import date
from decimal import Decimal

import pytest

import mcp_server.tools  # noqa: F401
from app.fork.category_breakdown import category_breakdown
from app.fork.ledger import build_ledger
from app.fork.month_flow import month_flow
from app.services import report_service
from app.services.dashboard_service import get_summary
from mcp_server.auth import CallContext
from mcp_server.registry import REGISTRY
from tests.fork import _budget_data as data

DAY = date(2026, 11, 10)
MONTH = date(2026, 11, 1)
BRL_ONLY = Decimal("12340.00")
EUR_AT_5 = Decimal("9000.00")  # EUR 1,800.00 at 5 BRL


@pytest.fixture
def today(monkeypatch):
    return data.pin_today(monkeypatch)


async def _eur_rate(session):
    await data.usd_rate(session, quote="EUR", rate="1", when=MONTH)
    await data.usd_rate(session, quote="BRL", rate="5", when=MONTH)


async def _income(session, user, ws, *, rated: bool):
    """BRL 12,340.00 and EUR 1,800.00 of income; the EUR row is stamped only when a rate was stored."""
    brl = await data.account(session, user, ws, "Synthetic BRL")
    eur = await data.account(session, user, ws, "Synthetic EUR", currency="EUR")
    salary = await data.category(session, user, ws, "Synthetic Salary", is_income=True)
    await data.txn(session, user, ws, brl, "12340.00", DAY, "credit", cat=salary, amount_primary="12340.00")
    await data.txn(
        session, user, ws, eur, "1800.00", DAY, "credit", cat=salary, amount_primary=EUR_AT_5 if rated else None,
    )
    return brl, eur, salary


async def _excluded_rows(session, user, ws, eur):
    """Unstamped EUR rows that never count as income: a transfer category, an ignored row, a paired transfer."""
    moved = await data.category(session, user, ws, "Synthetic Investing", treat_as_transfer=True)
    await data.txn(session, user, ws, eur, "70.00", DAY, "credit", cat=moved)
    ignored = await data.txn(session, user, ws, eur, "80.00", DAY, "credit")
    ignored.is_ignored = True
    paired = await data.txn(session, user, ws, eur, "90.00", DAY, "credit")
    paired.transfer_pair_id = uuid.uuid4()
    await session.commit()


async def _everywhere(session, ws, user):
    summary = await get_summary(session, ws.id, user.id, month=MONTH)
    breakdown = await category_breakdown(session, ws.id, user.id, MONTH)
    income_expenses = await report_service.get_income_expenses_report(
        session, ws.id, user.id, months=1, interval="monthly", currency="BRL",
    )
    cash_flow = await report_service.get_cash_flow_report(session, ws.id, user.id, months=1, currency="BRL")
    return summary, breakdown, income_expenses, cash_flow


@pytest.mark.asyncio
async def test_no_rate_leaves_the_euro_out_and_names_it(session, test_user, test_workspace, today):
    _, eur, _ = await _income(session, test_user, test_workspace, rated=False)
    await _excluded_rows(session, test_user, test_workspace, eur)
    summary, breakdown, income_expenses, cash_flow = await _everywhere(session, test_workspace, test_user)

    assert summary.monthly_income_primary == float(BRL_ONLY)
    assert summary.unconverted_currencies == ["EUR"]
    assert summary.fx_fallback is True
    assert breakdown.total("income", "confirmed") == BRL_ONLY
    assert breakdown.unconverted_currencies == ["EUR"]
    income = next(b for b in income_expenses.summary.breakdowns if b.key == "income")
    assert income.value == float(BRL_ONLY)
    assert income_expenses.meta.unconverted_currencies == ["EUR"]
    assert income_expenses.meta.fx_fallback is True
    assert cash_flow.meta.unconverted_currencies == ["EUR"]
    assert Decimal("14140") not in {Decimal(str(b.value)) for b in income_expenses.summary.breakdowns}


@pytest.mark.asyncio
async def test_a_stored_rate_makes_every_report_agree(session, test_user, test_workspace, today):
    await _eur_rate(session)
    _, eur, _ = await _income(session, test_user, test_workspace, rated=True)
    await _excluded_rows(session, test_user, test_workspace, eur)
    summary, breakdown, income_expenses, cash_flow = await _everywhere(session, test_workspace, test_user)

    total = BRL_ONLY + EUR_AT_5
    assert summary.monthly_income_primary == float(total)
    assert breakdown.total("income", "confirmed") == total
    assert next(b for b in income_expenses.summary.breakdowns if b.key == "income").value == float(total)
    for unconverted in (
        summary.unconverted_currencies, breakdown.unconverted_currencies,
        income_expenses.meta.unconverted_currencies, cash_flow.meta.unconverted_currencies,
    ):
        assert unconverted == []


@pytest.mark.asyncio
async def test_single_currency_workspace_has_no_indicator(session, test_user, test_workspace, today):
    brl = await data.account(session, test_user, test_workspace)
    await data.txn(session, test_user, test_workspace, brl, "500.00", DAY, "credit")  # unstamped, in BRL
    summary, breakdown, income_expenses, _ = await _everywhere(session, test_workspace, test_user)

    assert breakdown.total("income", "confirmed") == Decimal("500.00")  # the row in the primary currency still counts
    assert summary.unconverted_currencies == breakdown.unconverted_currencies == []
    assert income_expenses.meta.unconverted_currencies == []
    assert income_expenses.meta.fx_fallback is False


@pytest.mark.asyncio
async def test_a_forecast_row_with_no_rate_is_named_not_counted(session, test_user, test_workspace, today):
    _, eur, _ = await _income(session, test_user, test_workspace, rated=False)
    await data.txn(session, test_user, test_workspace, eur, "400.00", date(2026, 11, 28), "credit", status="pending")
    breakdown = await category_breakdown(session, test_workspace.id, test_user.id, MONTH)

    assert breakdown.total("income", "projected") == BRL_ONLY
    assert breakdown.unconverted_currencies == ["EUR"]


@pytest.mark.asyncio
async def test_ledger_and_month_flow_name_the_currency(session, test_user, test_workspace, today):
    await _income(session, test_user, test_workspace, rated=False)
    ledger = await build_ledger(session, test_workspace.id, "BRL", start=MONTH, end=date(2026, 11, 30))
    flow = await month_flow(session, test_workspace.id, test_user.id, MONTH)

    assert ledger.unconverted_currencies == ["EUR"]
    assert flow.unconverted_currencies == ["EUR"]


@pytest.mark.asyncio
async def test_mcp_aggregate_and_report_tools_carry_the_indicator(session, test_user, test_workspace, today):
    _, eur, _ = await _income(session, test_user, test_workspace, rated=False)
    ctx = CallContext(user_id=test_user.id, workspace_id=test_workspace.id, conversation_id=uuid.uuid4(), agent_id=None)
    aggregate = await REGISTRY["aggregate"].handler(
        session=session, ctx=ctx, group_by="month", from_date="2026-11-01", to_date="2026-11-30", tx_type="income",
    )
    assert [item["value"] for item in aggregate["items"]] == [float(BRL_ONLY)]
    assert aggregate["unconverted_currencies"] == ["EUR"]
    assert aggregate["fx_fallback"] is True

    summary = await REGISTRY["get_dashboard_snapshot"].handler(session=session, ctx=ctx, month="2026-11-01")
    assert summary["unconverted_currencies"] == ["EUR"]
    income_expenses = await REGISTRY["get_income_expenses"].handler(session=session, ctx=ctx, months=1, interval="monthly")
    assert income_expenses["meta"]["unconverted_currencies"] == ["EUR"]
    breakdown = await REGISTRY["get_category_breakdown"].handler(session=session, ctx=ctx, month="2026-11-01")
    assert breakdown["unconverted_currencies"] == ["EUR"] and breakdown["fx_fallback"] is True


@pytest.mark.asyncio
async def test_an_ignored_row_is_not_named(session, test_user, test_workspace, today):
    brl = await data.account(session, test_user, test_workspace)
    await data.txn(session, test_user, test_workspace, brl, "100.00", DAY, "credit", amount_primary="100.00")
    ledger_rows = await build_ledger(session, test_workspace.id, "BRL", start=MONTH, end=date(2026, 11, 30))
    flow = await month_flow(session, test_workspace.id, test_user.id, MONTH)
    assert ledger_rows.unconverted_currencies == flow.unconverted_currencies == []


@pytest.mark.asyncio
async def test_a_foreign_account_with_no_rate_is_named_by_the_balance_reports(session, test_user, test_workspace, today):
    eur = await data.account(session, test_user, test_workspace, "Synthetic EUR", currency="EUR")
    await data.txn(session, test_user, test_workspace, eur, "10000.00", date(2026, 1, 1), "credit", source="opening_balance")
    cash_flow = await report_service.get_cash_flow_report(session, test_workspace.id, test_user.id, months=1, currency="BRL")
    flow = await month_flow(session, test_workspace.id, test_user.id, MONTH)
    assert cash_flow.meta.unconverted_currencies == flow.unconverted_currencies == ["EUR"]
    assert cash_flow.meta.fx_fallback is True


@pytest.mark.asyncio
async def test_mcp_aggregate_average_ignores_left_out_rows_and_count_has_no_flag(session, test_user, test_workspace, today):
    await _income(session, test_user, test_workspace, rated=False)
    ctx = CallContext(user_id=test_user.id, workspace_id=test_workspace.id, conversation_id=uuid.uuid4(), agent_id=None)
    period = {"group_by": "month", "from_date": "2026-11-01", "to_date": "2026-11-30", "tx_type": "income"}
    average = await REGISTRY["aggregate"].handler(session=session, ctx=ctx, metric="avg", **period)
    assert [item["value"] for item in average["items"]] == [float(BRL_ONLY)]
    count = await REGISTRY["aggregate"].handler(session=session, ctx=ctx, metric="count", **period)
    assert count["unconverted_currencies"] == [] and count["fx_fallback"] is False

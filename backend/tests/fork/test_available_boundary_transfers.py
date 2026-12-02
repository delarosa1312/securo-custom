"""Transfers across the available-balance boundary in the predictive forecast (Q3, Q6, Q7; #84 D). Synthetic.

Today 2026-11-20.
Checking (A, included) 1,000; Savings (B) 500, switched off unless a case says otherwise. Predictive horizon 45 days.
"""
from datetime import date
from decimal import Decimal

import pytest

from app.services import dashboard_service, recurring_transaction_service, report_service
from app.services.cashflow_forecast_service import generate_cashflow_forecast
from tests.fork import _budget_data as data
from tests.fork import _projection_data as pdata

DEC31 = date(2026, 12, 31)


@pytest.fixture
def today(monkeypatch):
    return data.pin_today(monkeypatch)


async def _base(session, user, ws, *, b_included=False):
    b = await pdata.Base(session, user, ws).build()
    b.savings.include_in_available = b_included
    await session.commit()
    return b


async def _forecast(session, ws):
    return await generate_cashflow_forecast(session, ws.id, horizon_days=45, include_discretionary_burn=False)


def _at(forecast, on):
    return next(p.ending_balance for p in forecast.daily_trajectory if p.date == on)


async def _totals(session, user, ws):
    """All-accounts projected total at Dec 31 and December income/expenses (dashboard card)."""
    s = await dashboard_service.get_summary(session, ws.id, user.id, month=date(2026, 12, 1))
    return round(sum(s.projected_balance.values()), 2), s.projected_income, s.projected_expenses


@pytest.mark.asyncio
@pytest.mark.parametrize("status", ["pending", "posted"])
async def test_standalone_scheduled_transfer_a_to_b_leaves_available_once(session, test_user, test_workspace, today,
                                                                         status):
    b = await _base(session, test_user, test_workspace)
    await b.transfer(b.checking, b.savings, "200", date(2026, 12, 3), status=status)
    f = await _forecast(session, test_workspace)
    assert f.summary.starting_liquid_balance == Decimal("1000.00")
    assert _at(f, date(2026, 12, 2)) == Decimal("1000.00")
    assert _at(f, DEC31) == Decimal("800.00")
    assert f.summary.total_projected_outflow == Decimal("200.00")
    assert f.summary.total_projected_inflow == Decimal("0.00")
    total, income, expenses = await _totals(session, test_user, test_workspace)
    assert total == 1500.0 and income == 0 and expenses == 0


@pytest.mark.asyncio
async def test_standalone_scheduled_transfer_b_to_a_arrives(session, test_user, test_workspace, today):
    b = await _base(session, test_user, test_workspace)
    await b.transfer(b.savings, b.checking, "200", date(2026, 12, 3), status="pending")
    f = await _forecast(session, test_workspace)
    assert _at(f, DEC31) == Decimal("1200.00")
    total, income, expenses = await _totals(session, test_user, test_workspace)
    assert total == 1500.0 and income == 0 and expenses == 0


@pytest.mark.asyncio
async def test_included_to_included_nets_zero(session, test_user, test_workspace, today):
    b = await _base(session, test_user, test_workspace, b_included=True)
    await b.transfer(b.checking, b.savings, "200", date(2026, 12, 3), status="pending")
    f = await _forecast(session, test_workspace)
    assert _at(f, DEC31) == Decimal("1500.00")
    # #84: nothing crosses the edge of available money, so no gross flow either, as for a rule between the two.
    assert f.summary.total_projected_outflow == Decimal("0.00")
    assert f.summary.total_projected_inflow == Decimal("0.00")
    assert all(not p.events for p in f.daily_trajectory)


@pytest.mark.asyncio
async def test_included_pair_on_different_days_keeps_both_legs(session, test_user, test_workspace, today):
    # An overdue pending leg counts tomorrow; its partner is dated later. Both stay so each day's balance is right.
    b = await _base(session, test_user, test_workspace, b_included=True)
    out_leg, in_leg = await b.transfer(b.checking, b.savings, "200", date(2026, 12, 3), status="pending")
    out_leg.date = date(2026, 11, 10)
    await session.commit()
    f = await _forecast(session, test_workspace)
    assert _at(f, date(2026, 11, 21)) == Decimal("1300.00")
    assert _at(f, DEC31) == Decimal("1500.00")
    assert f.summary.total_projected_outflow == Decimal("200.00")


@pytest.mark.asyncio
async def test_recurring_transfer_rule_a_to_b_leaves_once(session, test_user, test_workspace, today):
    b = await _base(session, test_user, test_workspace)
    await b.rule(b.checking, "200", date(2026, 12, 10), destination_account_id=b.savings.id)
    f = await _forecast(session, test_workspace)
    assert _at(f, DEC31) == Decimal("800.00")
    total, income, expenses = await _totals(session, test_user, test_workspace)
    assert total == 1500.0 and income == 0 and expenses == 0


@pytest.mark.asyncio
async def test_recurring_transfer_rule_b_to_a_arrives_once(session, test_user, test_workspace, today):
    b = await _base(session, test_user, test_workspace)
    await b.rule(b.savings, "200", date(2026, 12, 10), destination_account_id=b.checking.id)
    f = await _forecast(session, test_workspace)
    assert _at(f, DEC31) == Decimal("1200.00")


@pytest.mark.asyncio
async def test_rule_with_generated_linked_pending_pair_counts_once(session, test_user, test_workspace, today):
    b = await _base(session, test_user, test_workspace)
    rule = await b.rule(b.checking, "200", date(2026, 12, 10), destination_account_id=b.savings.id)
    out_leg, in_leg = await b.transfer(b.checking, b.savings, "200", date(2026, 12, 10), status="pending")
    out_leg.recurring_transaction_id = in_leg.recurring_transaction_id = rule.id
    await session.commit()
    f = await _forecast(session, test_workspace)
    assert _at(f, DEC31) == Decimal("800.00")


@pytest.mark.asyncio
async def test_rule_generated_through_generation_counts_once(session, test_user, test_workspace, today):
    """Generation writes the 20 Nov pair (posted, manual accounts) and moves the rule to 20 Dec."""
    b = await _base(session, test_user, test_workspace)
    await b.rule(b.checking, "200", date(2026, 11, 20), destination_account_id=b.savings.id)
    written = await recurring_transaction_service.generate_pending(session, test_user.id, up_to=today,
                                                                   workspace_id=test_workspace.id)
    assert written >= 1
    f = await _forecast(session, test_workspace)
    assert f.summary.starting_liquid_balance == Decimal("800.00")  # today's posted leg already in the balance
    assert _at(f, date(2026, 12, 19)) == Decimal("800.00")
    assert _at(f, DEC31) == Decimal("600.00")  # only the 20 Dec occurrence after it


@pytest.mark.asyncio
async def test_history_only_transfers_imply_nothing_future(session, test_user, test_workspace, today):
    b = await _base(session, test_user, test_workspace)
    for when in (date(2026, 9, 5), date(2026, 10, 5), date(2026, 11, 5)):
        await b.transfer(b.checking, b.savings, "200", when)
    f = await generate_cashflow_forecast(session, test_workspace.id, horizon_days=45)  # burn on
    assert f.summary.starting_liquid_balance == Decimal("400.00")
    assert f.summary.total_projected_outflow == Decimal("0.00")
    assert f.summary.total_projected_discretionary == Decimal("0.00")


@pytest.mark.asyncio
async def test_cross_currency_reserve(session, test_user, test_workspace, today):
    """B in USD, switched off: 200 BRL leaves available money, whatever B receives (40 USD)."""
    b = await _base(session, test_user, test_workspace)
    usd = await data.account(session, test_user, test_workspace, "USD reserve", currency="USD", acct_type="savings",
                             include_in_available=False)
    await data.usd_rate(session, "BRL", "5", date(2026, 11, 1))
    await b.rule(b.checking, "200", date(2026, 12, 10), destination_account_id=usd.id, destination_amount=Decimal("40"))
    pair_out, pair_in = await b.transfer(b.checking, usd, "200", date(2026, 12, 3), status="pending")
    pair_in.amount = Decimal("40")
    pair_in.currency = "USD"
    await session.commit()
    f = await _forecast(session, test_workspace)
    assert f.summary.unconverted_currencies == []
    assert _at(f, DEC31) == Decimal("600.00")


@pytest.mark.asyncio
async def test_cash_flow_report_account_filter_gives_available_only_view(session, test_user, test_workspace, today):
    """REST Cash Flow with account_ids=[A]: the transfer leg leaves A; no P&L bars. (MCP get_cash_flow has no filter.)"""
    b = await _base(session, test_user, test_workspace)
    await b.rule(b.checking, "200", date(2026, 12, 10), destination_account_id=b.savings.id)
    rep = await report_service.get_cash_flow_report(
        session, test_workspace.id, test_user.id, months=24, interval="monthly", currency="BRL",
        account_ids=[b.checking.id],
    )
    whole = await report_service.get_cash_flow_report(
        session, test_workspace.id, test_user.id, months=24, interval="monthly", currency="BRL",
    )
    filtered = {p.date[:7]: p.value for p in rep.trend}
    totals = {p.date[:7]: p.value for p in whole.trend}
    assert len(rep.trend) >= 24  # 24 months ahead reachable through REST with a filter
    assert round(filtered["2026-12"] - filtered["2026-11"], 2) == -200.0
    assert round(totals["2026-12"] - totals["2026-11"], 2) == 0.0
    assert round(filtered["2028-11"] - filtered["2026-11"], 2) == -200.0 * 24
    assert all(not p.breakdowns.get("inflow") and not p.breakdowns.get("outflow")
               for p in rep.trend if p.date[:7] > "2026-11")


@pytest.mark.asyncio
async def test_twenty_four_months(session, test_user, test_workspace, today):
    """#84 D3: a 730-day horizon carries a monthly rule into a reserve 24 times (REST and MCP: test_predictive_commitments)."""
    b = await _base(session, test_user, test_workspace)
    await b.rule(b.checking, "200", date(2026, 12, 10), destination_account_id=b.savings.id)
    f = await generate_cashflow_forecast(session, test_workspace.id, horizon_days=730, include_discretionary_burn=False)
    assert f.summary.end_date == date(2028, 11, 19)
    assert len(f.daily_trajectory) == 731
    assert f.summary.total_projected_outflow == Decimal("4800.00")
    assert f.summary.projected_ending_balance == Decimal("-3800.00")


@pytest.mark.asyncio
async def test_a_netted_pair_still_stands_for_its_detected_occurrence(session, test_user, test_workspace, today):
    """Four unlinked "Synthetic Reserve" debits form a pattern; December's move, a pending pair, is that occurrence."""
    b = await _base(session, test_user, test_workspace, b_included=True)
    for month in (8, 9, 10, 11):
        row = await b.txn(b.checking, "50", date(2026, month, 5))
        row.description = row.payee = "Synthetic Reserve"
    out_leg, in_leg = await b.transfer(b.checking, b.savings, "50", date(2026, 12, 5), status="pending")
    out_leg.description = out_leg.payee = in_leg.description = in_leg.payee = "Synthetic Reserve"
    await session.commit()
    f = await _forecast(session, test_workspace)
    # Start 1,300 (four posted 50s); December's occurrence is the pair, which moves nothing in or out.
    assert _at(f, DEC31) == Decimal("1300.00")
    assert f.summary.total_projected_outflow == Decimal("0.00")

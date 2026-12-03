"""#95 (Q52, D-034): an overdue occurrence that is not a row counts once, from tomorrow, in every projection.

The issue's example (synthetic): today 2026-11-20, checking 1,000.00, rent 120.00 monthly on the 10th with
automatic generation off, the 11-10 occurrence not recorded. The view-by-view agreement is the F-006 harness
(`test_projection_reconciliation.py`); here: the figures, labels and the actions that take it out.
"""
from __future__ import annotations

from datetime import date
from decimal import Decimal

import pytest

from app.fork import recurring_lifecycle
from app.fork.predictive_commitments_schemas import CashflowForecastExplainedResponse
from app.services import dashboard_service, transaction_calendar_service
from app.services.cashflow_forecast_service import generate_cashflow_forecast
from tests.fork import _budget_data as data

NOV_10, NOV_21, DEC_10 = date(2026, 11, 10), date(2026, 11, 21), date(2026, 12, 10)


@pytest.fixture
def today(monkeypatch):
    return data.pin_today(monkeypatch)


async def _rent(session, user, ws, acct, amount="120", when=NOV_10):
    rule = await data.recurring(session, user, ws, acct, amount, when)
    rule.description = "Rent"
    rule.auto_generate = False
    await session.commit()
    return rule


async def _checking(session, user, ws, name="Checking", acct_type="checking"):
    acct = await data.account(session, user, ws, name, acct_type=acct_type)
    await data.txn(session, user, ws, acct, "1000", date(2026, 1, 1), "credit", source="opening_balance")
    return acct


async def _card(session, user, ws):
    return await data.account(session, user, ws, "Card", acct_type="credit_card")


async def _summary(session, ws, user, month: date):
    return await dashboard_service.get_summary(session, ws.id, user.id, month=month)


async def _calendar_day(session, ws, user, on: date):
    cal = await transaction_calendar_service.get_transaction_calendar(session, ws.id, user.id, month=on.replace(day=1))
    return next(d for d in cal.days if d.date == on)


@pytest.mark.asyncio
async def test_dashboard_card_counts_it_once(session, test_user, test_workspace, today):
    acct = await _checking(session, test_user, test_workspace)
    rule = await _rent(session, test_user, test_workspace, acct)

    nov = await _summary(session, test_workspace, test_user, date(2026, 11, 1))
    dec = await _summary(session, test_workspace, test_user, date(2026, 12, 1))
    assert (nov.projected_balance_primary, dec.projected_balance_primary) == (880.0, 760.0)
    # Month totals: in its due month, like a pending row dated that day.
    assert (nov.projected_expenses_primary, dec.projected_expenses_primary) == (120.0, 120.0)

    await recurring_lifecycle.skip(session, test_workspace.id, rule.id, NOV_10)
    nov = await _summary(session, test_workspace, test_user, date(2026, 11, 1))
    assert (nov.projected_balance_primary, nov.projected_expenses_primary) == (1000.0, 0.0)


@pytest.mark.asyncio
async def test_recorded_it_counts_as_its_row_only(session, test_user, test_workspace, today):
    acct = await _checking(session, test_user, test_workspace)
    rule = await _rent(session, test_user, test_workspace, acct)
    await recurring_lifecycle.record(session, test_workspace.id, rule.id, NOV_10)

    nov = await _summary(session, test_workspace, test_user, date(2026, 11, 1))
    assert (nov.total_balance_primary, nov.projected_balance_primary) == (880.0, 880.0)
    assert (await _calendar_day(session, test_workspace, test_user, NOV_21)).ending_balance == 880.0
    assert await recurring_lifecycle.overdue(session, test_workspace.id, today) == []


@pytest.mark.asyncio
async def test_calendar_lists_it_on_its_due_date_and_moves_tomorrow(session, test_user, test_workspace, today):
    acct = await _checking(session, test_user, test_workspace)
    await _rent(session, test_user, test_workspace, acct)

    due = await _calendar_day(session, test_workspace, test_user, NOV_10)
    item = next(i for i in due.items if i.source == "recurring")
    assert (item.status, item.date, item.description, due.projected_expense) == ("overdue", NOV_10, "Rent", 120.0)
    assert due.ending_balance == 1000.0
    assert (await _calendar_day(session, test_workspace, test_user, today)).ending_balance == 1000.0
    assert (await _calendar_day(session, test_workspace, test_user, NOV_21)).ending_balance == 880.0
    december = await _calendar_day(session, test_workspace, test_user, DEC_10)
    assert december.ending_balance == 760.0
    assert next(i for i in december.items if i.source == "recurring").status is None


@pytest.mark.asyncio
async def test_calendar_of_an_earlier_month_lists_it_and_its_balance_waits(session, test_user, test_workspace, today):
    acct = await _checking(session, test_user, test_workspace)
    await _rent(session, test_user, test_workspace, acct, when=date(2026, 10, 10))

    october = await _calendar_day(session, test_workspace, test_user, date(2026, 10, 10))
    assert [i.status for i in october.items if i.source == "recurring"] == ["overdue"]
    assert october.ending_balance == 1000.0
    assert (await _calendar_day(session, test_workspace, test_user, NOV_21)).ending_balance == 760.0  # both


@pytest.mark.asyncio
async def test_predictive_counts_it_tomorrow_labelled(session, test_user, test_workspace, today):
    acct = await _checking(session, test_user, test_workspace)
    await _rent(session, test_user, test_workspace, acct)

    forecast = await generate_cashflow_forecast(
        session, test_workspace.id, horizon_days=41, include_discretionary_burn=False, explain=True,
    )
    assert isinstance(forecast, CashflowForecastExplainedResponse)
    tomorrow = next(p for p in forecast.daily_trajectory if p.date == NOV_21)
    assert tomorrow.recurring_outflow == Decimal("120.00")
    assert tomorrow.events == ["-120.00 Rent (overdue since 2026-11-10)"]
    assert tomorrow.event_sources == ["overdue_schedule"]
    assert forecast.daily_trajectory[-1].ending_balance == Decimal("760.00")
    by_source = {s.source: s for s in forecast.commitments.by_source}
    assert (by_source["overdue_schedule"].count, by_source["overdue_schedule"].outflow) == (1, Decimal("120.00"))
    assert (by_source["schedule"].count, by_source["schedule"].outflow) == (1, Decimal("120.00"))


@pytest.mark.asyncio
async def test_predictive_leaves_an_overdue_card_occurrence_out(session, test_user, test_workspace, today):
    """Card spending dated today or earlier is debt already owed, not money due (as card rows, F-006)."""
    await _checking(session, test_user, test_workspace)
    card = await _card(session, test_user, test_workspace)
    await _rent(session, test_user, test_workspace, card, amount="60")

    forecast = await generate_cashflow_forecast(
        session, test_workspace.id, horizon_days=41, include_discretionary_burn=False,
    )
    assert next(p for p in forecast.daily_trajectory if p.date == NOV_21).recurring_outflow == Decimal("0.00")
    assert next(p for p in forecast.daily_trajectory if p.date == DEC_10).recurring_outflow == Decimal("60.00")

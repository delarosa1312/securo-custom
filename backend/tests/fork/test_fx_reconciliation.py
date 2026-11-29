"""#20: every projection view converts foreign money by one rule (docs/fork/PROJECTIONS.md). Synthetic data only.

The F-006 harness readers at its seven dates, on `_fx_data`'s three currencies: each view gives the same balance
for the same day; items show what they move; a single-currency workspace answers as before, byte for byte.
"""
from __future__ import annotations

from datetime import date
from decimal import Decimal
from typing import Any

import pytest

from app.fork import fx_projection_hooks
from app.services import (
    admin_service,
    budget_service,
    dashboard_service,
    report_service,
    transaction_calendar_service,
)
from tests.fork import _budget_data as data
from tests.fork import _fx_data as fx
from tests.fork import _projection_views as views
from tests.fork.test_projection_reconciliation import DATES

D = date


@pytest.mark.parametrize("mode", ["cash", "accrual"])
@pytest.mark.parametrize("scope", ["all", "checking"])
@pytest.mark.asyncio
async def test_every_view_gives_the_same_balance_for_the_same_day(
    session, test_user, test_workspace, monkeypatch, scope, mode
):
    data.pin_today(monkeypatch)
    if mode == "accrual":
        await admin_service.set_app_setting(session, "credit_card_accounting_mode", "accrual")
    b = await fx.build(session, test_user, test_workspace)
    account_ids = None if scope == "all" else [b.checking.id]
    want = fx.EXPECTED_ALL if scope == "all" else fx.EXPECTED_CHECKING
    wrong = []
    for on in DATES:
        for view, value in (await views.read_all(session, test_workspace, test_user, on, account_ids)).items():
            if value is not None and value != want[on]:
                wrong.append(f"{on} {view}: {value} != {want[on]}")
    assert not wrong, "\n".join(wrong)


@pytest.mark.asyncio
async def test_items_and_totals_show_future_money_at_todays_rate(session, test_user, test_workspace, monkeypatch):
    data.pin_today(monkeypatch)
    b = await fx.build(session, test_user, test_workspace)
    ws, user = test_workspace, test_user

    summary = await dashboard_service.get_summary(session, ws.id, user.id, month=D(2026, 11, 1))
    # The forecast part, C 60 + B 60 (the actual part is upstream's, which reads G's unconverted 2 USD as 2).
    assert summary.projected_expenses_primary - summary.monthly_expenses_primary == 120.0

    calendar = await transaction_calendar_service.get_transaction_calendar(session, ws.id, user.id, month=D(2026, 11, 1))
    items = {(d.date, i.currency, i.amount): i.amount_primary for d in calendar.days for i in d.items}
    assert items[(D(2026, 11, 25), "USD", 10.0)] == 60.0  # C
    assert items[(D(2026, 11, 28), "USD", 10.0)] == 60.0  # B
    assert items[(D(2026, 11, 27), "USD", 20.0)] == 120.0  # D, out of Travel
    assert items[(D(2026, 11, 27), "BRL", 110.0)] == 110.0  # D, into Checking
    assert items[(D(2026, 11, 5), "USD", 2.0)] == 10.8  # G, at its own date's rate
    october = await transaction_calendar_service.get_transaction_calendar(session, ws.id, user.id, month=D(2026, 10, 1))
    saved = {(d.date, i.currency, i.amount): i.amount_primary for d in october.days for i in d.items}
    assert saved[(D(2026, 10, 10), "USD", 30.0)] == 156.0  # A keeps its saved conversion
    days = {d.date: d for d in calendar.days}
    assert days[D(2026, 11, 28)].expense == 60.0

    report = await report_service.get_cash_flow_report(session, ws.id, user.id, months=1)
    points = {p.date: p for p in report.trend}
    assert points["2026-11-28"].breakdowns["outflow"] == 60.0  # B
    assert points["2026-10-10"].breakdowns["outflow"] == 156.0  # A, saved
    assert points["2026-11-05"].breakdowns["outflow"] == 10.8  # G, at its own date's rate
    for day, change in fx.FX_CHANGE.items():
        assert points[day.isoformat()].breakdowns["fx_change"] == float(change), day

    budgets = await budget_service.get_budget_vs_actual(session, ws.id, user.id, D(2026, 11, 1))
    trips = next(row for row in budgets if row.category_id == b.trips.id)
    assert trips.projected_amount == Decimal("120.00")


async def _responses(session, ws, user):
    out = []
    for month in (D(2026, 10, 1), D(2026, 11, 1), D(2026, 12, 1)):
        out.append(await dashboard_service.get_summary(session, ws.id, user.id, month=month))
        out.append(await dashboard_service.get_balance_history(session, ws.id, user.id, month=month))
        out.append(await transaction_calendar_service.get_transaction_calendar(session, ws.id, user.id, month=month))
        out.append(await budget_service.get_budget_vs_actual(session, ws.id, user.id, month))
        out.append(await dashboard_service.get_spending_by_category(session, ws.id, user.id, month=month))
    out.append(await dashboard_service.get_monthly_trend(session, ws.id, user.id))
    out.append(await report_service.get_cash_flow_report(session, ws.id, user.id, months=2))
    out.append(await report_service.get_cash_flow_report(session, ws.id, user.id, months=2, budget_forecast=True))
    out.append(await report_service.get_cash_flow_report(session, ws.id, user.id, months=2, baseline=True))
    out.append(await report_service.get_income_expenses_report(session, ws.id, user.id))
    return [_dump(r) for r in out]


def _dump(response: Any):
    if isinstance(response, list):
        return [_dump(item) for item in response]
    return response.model_dump(mode="json")


@pytest.mark.asyncio
async def test_single_currency_workspace_answers_as_before(session, test_user, test_workspace, monkeypatch):
    data.pin_today(monkeypatch)
    await fx.build_single_currency(session, test_user, test_workspace)
    with_rule = await _responses(session, test_workspace, test_user)
    monkeypatch.setattr(fx_projection_hooks, "HOOKS_ON", False)
    assert await _responses(session, test_workspace, test_user) == with_rule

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
from tests.fork import _projection_data as pdata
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


@pytest.mark.asyncio
async def test_account_page_and_assistant_read_balances_by_the_rule(
    session, test_user, test_workspace, monkeypatch, client, auth_headers
):
    import uuid

    import mcp_server.tools  # noqa: F401
    from mcp_server.auth import CallContext
    from mcp_server.registry import REGISTRY

    data.pin_today(monkeypatch)
    b = await fx.build(session, test_user, test_workspace)
    summary = (await client.get(f"/api/accounts/{b.travel.id}/summary", headers=auth_headers)).json()
    assert summary["opening_balance_primary"] == 540.0  # 100 USD held on 31 Oct, at 31 Oct's 5.40
    assert summary["current_balance_primary"] == 588.0  # 98 USD at today's 6.00

    listed = await REGISTRY["list_accounts"].handler(
        session=session, ctx=CallContext(user_id=test_user.id, conversation_id=uuid.uuid4()),
    )
    by_currency = {item["currency"]: item["balance_primary"] for item in listed["items"]}
    assert by_currency["USD"] == 588.0
    assert by_currency["EUR"] == 800.0
    assert by_currency["BRL"] is not None


@pytest.mark.asyncio
async def test_screens_read_todays_rate_of_each_foreign_currency_in_view(
    session, test_user, test_workspace, monkeypatch, client, auth_headers
):
    data.pin_today(monkeypatch)
    b = await fx.build(session, test_user, test_workspace)
    body = (await client.get("/api/fx-rates/projection-rates", headers=auth_headers)).json()
    assert body == {
        "date": "2026-11-20", "primary_currency": "BRL",
        "rates": [{"currency": "EUR", "rate": 8.0}, {"currency": "USD", "rate": 6.0}],
    }
    only_checking = await client.get(
        "/api/fx-rates/projection-rates", params={"account_ids": str(b.checking.id)}, headers=auth_headers,
    )
    assert only_checking.json()["rates"] == []


@pytest.mark.asyncio
async def test_without_a_rate_today_future_items_keep_the_conversion_saved_with_them(
    session, clean_db, test_user, test_workspace, monkeypatch, client, auth_headers
):
    """No USD rate stored at all: today's rate is unknown, so a row keeps the conversion saved with it instead of
    1:1, and the totals answer as upstream (a recurring occurrence there is upstream's 1:1, a known limit)."""
    data.pin_today(monkeypatch)
    ws, user = test_workspace, test_user
    b = await pdata.Base(session, user, ws).build()
    travel = await data.account(session, user, ws, "Travel", currency="USD")
    trips = await b.category("Trips")
    await b.txn(travel, "10", D(2026, 11, 28), status="pending", amount_primary="50.00", cat=trips)
    await b.rule(travel, "10", D(2026, 11, 25), cat=trips, amount_primary=Decimal("50.00"))

    calendar = await transaction_calendar_service.get_transaction_calendar(session, ws.id, user.id, month=D(2026, 11, 1))
    items = {d.date: [i.amount_primary for i in d.items] for d in calendar.days}
    assert items[D(2026, 11, 28)] == [50.0]
    assert items[D(2026, 11, 25)] == [50.0]
    report = await report_service.get_cash_flow_report(session, ws.id, user.id, months=1)
    assert {p.date: p for p in report.trend}["2026-11-28"].breakdowns["outflow"] == 50.0
    rates = (await client.get("/api/fx-rates/projection-rates", headers=auth_headers)).json()
    assert rates["rates"] == []

    async def totals():
        summary = await dashboard_service.get_summary(session, ws.id, user.id, month=D(2026, 11, 1))
        budgets = await budget_service.get_budget_vs_actual(session, ws.id, user.id, D(2026, 11, 1))
        return summary.projected_expenses_primary, [_dump(row) for row in budgets]

    with_rule = await totals()
    monkeypatch.setattr(fx_projection_hooks, "HOOKS_ON", False)
    assert await totals() == with_rule


@pytest.mark.asyncio
async def test_accrual_card_purchase_billed_after_today_leaves_at_todays_rate(
    session, test_user, test_workspace, monkeypatch
):
    """A USD card purchase made on 15 Nov (saved at 5.40), billed on 10 Dec. The two bill-date views (the chart
    and the Cash Flow in accrual mode) take it out on 10 Dec, after today, so at today's 6.00, and today's balance
    carries no residue of the saved rate. The card, calendar and predictive date it at the purchase, as upstream."""
    data.pin_today(monkeypatch)
    await admin_service.set_app_setting(session, "credit_card_accounting_mode", "accrual")
    ws, user = test_workspace, test_user
    b = await pdata.Base(session, user, ws).build()
    await data.usd_rate(session, "BRL", "5.40", when=D(2026, 11, 1))
    await data.usd_rate(session, "BRL", "6.00", when=data.TODAY)
    card = await data.account(
        session, user, ws, "Card", currency="USD", acct_type="credit_card", statement_close_day=1, payment_due_day=10,
    )
    await b.txn(card, "100", D(2026, 11, 15), amount_primary="540.00", effective_date=D(2026, 12, 10))
    want = {D(2026, 11, 19): Decimal("1500.00"), D(2026, 11, 20): Decimal("1500.00"),
            D(2026, 11, 30): Decimal("1500.00"), D(2026, 12, 10): Decimal("900.00")}
    wrong = []
    for on, value in want.items():
        for view in ("balance_history", "cash_flow"):
            got = await views.READERS[view](session, ws, user, on, None)
            if got is not None and got != value:
                wrong.append(f"{on} {view}: {got} != {value}")
    assert not wrong, "\n".join(wrong)


async def _usd_purchase_on_brl(b, account, when, **extra):
    """100 USD on a BRL account whose amount was saved as R$ 540 (at 5.40): the account moves by R$ 540."""
    row = await b.txn(account, "100", when, currency="USD", amount_primary="540.00", **extra)
    row.amount_account = Decimal("540.00")
    row.amount_account_source = "bank"
    await b.session.commit()
    return row


async def _usd_rates(session):
    await data.usd_rate(session, "BRL", "5.40", when=D(2026, 11, 1))
    await data.usd_rate(session, "BRL", "6.00", when=data.TODAY)


@pytest.mark.parametrize("usd_account_in_view", [False, True])
@pytest.mark.asyncio
async def test_accrual_usd_purchase_on_a_brl_card_moves_the_cash_by_its_account_amount(
    session, test_user, test_workspace, monkeypatch, usd_account_in_view
):
    data.pin_today(monkeypatch)
    await admin_service.set_app_setting(session, "credit_card_accounting_mode", "accrual")
    ws, user = test_workspace, test_user
    b = await pdata.Base(session, user, ws).build()
    await _usd_rates(session)
    card = await data.account(
        session, user, ws, "Card", acct_type="credit_card", statement_close_day=1, payment_due_day=10,
    )
    if usd_account_in_view:
        await data.account(session, user, ws, "Travel", currency="USD")
    await _usd_purchase_on_brl(b, card, D(2026, 11, 15), effective_date=D(2026, 12, 10))
    want = {D(2026, 11, 14): Decimal("1500.00"), D(2026, 11, 19): Decimal("1500.00"),
            D(2026, 11, 20): Decimal("1500.00"), D(2026, 12, 9): Decimal("1500.00"), D(2026, 12, 10): Decimal("960.00")}
    wrong = []
    for on, value in want.items():
        for view in ("balance_history", "cash_flow"):
            got = await views.READERS[view](session, ws, user, on, None)
            if got is not None and got != value:
                wrong.append(f"{on} {view}: {got} != {value}")
    assert not wrong, "\n".join(wrong)


@pytest.mark.asyncio
async def test_overdue_pending_usd_row_on_a_brl_account_moves_it_by_its_account_amount(
    session, test_user, test_workspace, monkeypatch
):
    data.pin_today(monkeypatch)
    ws, user = test_workspace, test_user
    b = await pdata.Base(session, user, ws).build()
    await _usd_rates(session)
    await _usd_purchase_on_brl(b, b.checking, D(2026, 11, 10), status="pending")
    got = await views.read_all(session, ws, user, D(2026, 11, 25))
    assert {view: value for view, value in got.items() if value is not None} == {
        view: Decimal("960.00") for view, value in got.items() if value is not None
    }


@pytest.mark.asyncio
async def test_a_bar_on_or_before_today_keeps_the_saved_conversion_when_the_bill_is_after_today(
    session, test_user, test_workspace, monkeypatch
):
    data.pin_today(monkeypatch)
    await admin_service.set_app_setting(session, "credit_card_accounting_mode", "accrual")
    ws, user = test_workspace, test_user
    b = await pdata.Base(session, user, ws).build()
    await _usd_rates(session)
    card = await data.account(
        session, user, ws, "Card", currency="USD", acct_type="credit_card", statement_close_day=1, payment_due_day=10,
    )
    trips = await b.category("Trips")
    row = await b.txn(card, "100", D(2026, 11, 15), amount_primary="540.00", effective_date=D(2026, 12, 10), cat=trips)
    row.reporting_date_override = D(2026, 11, 15)
    await session.commit()
    report = await report_service.get_cash_flow_report(session, ws.id, user.id, months=1)
    points = {p.date: p for p in report.trend}
    assert points["2026-11-15"].breakdowns["outflow"] == 540.0
    assert points["2026-12-10"].value == 900.0  # the cash leaves on the bill date at today's 6.00

"""#98 views on the F-006 reconciliation harness: every component, both scopes. Synthetic data only.

Cash mode with every account and checking only; accrual mode with every account.

- Account balances: totals equal the dashboard card (confirmed and projected) for the same month and scope.
- Month flow: its closing equals the calendar on the month's last day, and its parts add up with no
  exchange rate adjustment unless a foreign currency is in view.
- Bills to pay and receive (current month): confirmed + receivables - payables + exchange rate adjustment
  = projected, except overdue occurrences while the projections do not count them yet (Q12, until #95).
"""
from __future__ import annotations

from datetime import date
from decimal import Decimal

import pytest

from app.fork import account_projection, month_flow, upcoming_items  # noqa: F401  (pin_today)
from app.fork.account_projection import projected_balances_by_account
from app.fork.month_flow import month_flow as flow
from app.fork.upcoming_items import upcoming_items as upcoming
from app.services import dashboard_service
from tests.fork import _budget_data as data
from tests.fork import _projection_data as pdata
from tests.fork import _projection_views as views

COMPONENTS = list(pdata.COMPONENTS)
MONTHS = (date(2026, 10, 1), date(2026, 11, 1), date(2026, 12, 1))
FOREIGN = {"foreign_pending", "foreign_rate_moved"}
# Q52 (#95): flip when the projections count overdue occurrences from tomorrow.
OVERDUE_OCCURRENCES_PROJECTED = False


def _cents(value) -> Decimal:
    return Decimal(str(value)).quantize(Decimal("0.01"))


async def _base(session, user, ws, monkeypatch, component, scope):
    data.pin_today(monkeypatch)
    if scope == "accrual":
        from app.services import admin_service

        await admin_service.set_app_setting(session, "credit_card_accounting_mode", "accrual")
    base = await pdata.build(session, user, ws, component)
    return None if scope in ("all", "accrual") else [base.checking.id]


@pytest.mark.parametrize("component", COMPONENTS)
@pytest.mark.parametrize("scope", ["all", "checking", "accrual"])
@pytest.mark.asyncio
async def test_account_balances_equal_the_card(session, test_user, test_workspace, monkeypatch, component, scope):
    ids = await _base(session, test_user, test_workspace, monkeypatch, component, scope)
    wrong = []
    for month in MONTHS:
        got = await projected_balances_by_account(session, test_workspace.id, test_user.id, month, ids)
        card = await dashboard_service.get_summary(session, test_workspace.id, test_user.id, month=month, account_ids=ids)
        if (got.totals.confirmed, got.totals.projected) != (
            _cents(card.total_balance_primary), _cents(card.projected_balance_primary),
        ):
            wrong.append(f"{month}: {got.totals.confirmed}/{got.totals.projected} != card "
                         f"{card.total_balance_primary}/{card.projected_balance_primary}")
    assert not wrong, "\n".join(wrong)


@pytest.mark.parametrize("component", COMPONENTS)
@pytest.mark.parametrize("scope", ["all", "checking", "accrual"])
@pytest.mark.asyncio
async def test_month_flow_meets_the_calendar(session, test_user, test_workspace, monkeypatch, component, scope):
    ids = await _base(session, test_user, test_workspace, monkeypatch, component, scope)
    wrong = []
    for month in MONTHS:
        got = await flow(session, test_workspace.id, test_user.id, month, ids)
        last = got.days[-1].date
        calendar = await views.calendar(session, test_workspace, test_user, last, ids)
        if got.closing != calendar:
            wrong.append(f"{month}: closing {got.closing} != calendar {calendar}")
        p = got.projected
        parts = got.opening + p.income - p.expenses + p.transfers_in - p.transfers_out + p.other + got.fx_adjustment
        if parts != got.closing:
            wrong.append(f"{month}: parts {parts} != closing {got.closing}")
        if component not in FOREIGN and got.fx_adjustment:
            wrong.append(f"{month}: exchange rate adjustment {got.fx_adjustment} with one currency")
    assert not wrong, "\n".join(wrong)


@pytest.mark.parametrize("component", COMPONENTS)
@pytest.mark.parametrize("scope", ["all", "checking", "accrual"])
@pytest.mark.asyncio
async def test_upcoming_adds_up_to_the_projection(session, test_user, test_workspace, monkeypatch, component, scope):
    ids = await _base(session, test_user, test_workspace, monkeypatch, component, scope)
    month = date(2026, 11, 1)
    items = await upcoming(session, test_workspace.id, test_user.id, month, ids)
    balances = await projected_balances_by_account(session, test_workspace.id, test_user.id, month, ids)
    not_projected = Decimal("0") if OVERDUE_OCCURRENCES_PROJECTED else sum(
        (i.balance_move_primary for i in items.items if i.kind == "overdue_occurrence" and i.counts), Decimal("0"),
    )
    assert balances.totals.confirmed + items.net + items.fx_adjustment - not_projected == balances.totals.projected

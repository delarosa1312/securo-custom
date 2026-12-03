"""#118: one account scope, one month, every view that shows a closing balance says the same number.

The ledger's projected closing (the Transactions context panel), the dashboard month flow, the calendar's last
day and the Cash Flow report's last day, on the F-006 harness for every component, with every account and with
checking only. Synthetic data only.
"""
from __future__ import annotations

from datetime import date

import pytest

from app.fork import ledger as ledger_service
from app.fork import month_flow as _month_flow  # noqa: F401  (pin_today)
from app.fork.month_flow import month_flow as flow
from tests.fork import _budget_data as data
from tests.fork import _projection_data as pdata
from tests.fork import _projection_views as views

MONTHS = (date(2026, 11, 1), date(2026, 12, 1))
# The Cash Flow is a bill-date cash view: a row with a manual bill date leaves on that date (PROJECTIONS.md).
CASH_FLOW_BILL_DATE = {"bill_date_and_override"}


@pytest.mark.parametrize("component", list(pdata.COMPONENTS))
@pytest.mark.parametrize("scope", ["all", "checking"])
@pytest.mark.asyncio
async def test_ledger_month_flow_calendar_and_cash_flow_agree(session, test_user, test_workspace, monkeypatch, component, scope):
    data.pin_today(monkeypatch)
    base = await pdata.build(session, test_user, test_workspace, component)
    ids = None if scope == "all" else [base.checking.id]
    wrong = []
    for month in MONTHS:
        got = await flow(session, test_workspace.id, test_user.id, month, ids)
        last = got.days[-1].date
        ledger = await ledger_service.build_ledger(
            session, test_workspace.id, test_user.primary_currency, start=month, end=last,
            account_ids=ids, limit=1,
        )
        closing = ledger.projected["closing"]
        calendar = await views.calendar(session, test_workspace, test_user, last, ids)
        cash_flow = await views.cash_flow(session, test_workspace, test_user, last, ids)
        seen = {"month_flow": got.closing, "calendar": calendar}
        if cash_flow is not None and component not in CASH_FLOW_BILL_DATE:
            seen["cash_flow"] = cash_flow
        wrong += [f"{month} {name}: {value} != ledger {closing}" for name, value in seen.items() if value != closing]
    assert not wrong, "\n".join(wrong)

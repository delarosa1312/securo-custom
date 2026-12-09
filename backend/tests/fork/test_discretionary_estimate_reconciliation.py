"""F-006's harness (#8) rerun with an F-003 estimate method chosen (#9). Synthetic data only.

1. A chosen method changes no view that does not include the estimate: every component still reconciles.
2. With the estimate included, the Cash Flow and the predictive forecast move by exactly the estimate their
   own explanation reports, on top of the scheduled rows: nothing scheduled is dropped or counted twice.
"""
from __future__ import annotations

from datetime import date
from decimal import Decimal

import pytest

from app.services import report_service
from app.services.cashflow_forecast_service import generate_cashflow_forecast
from tests.fork import _budget_data as data
from tests.fork import _estimate_data as ex
from tests.fork import _projection_data as pdata
from tests.fork import _projection_views as views
from tests.fork.test_projection_reconciliation import MOVES, _reconcile

METHODS = {"fixed": "900", "median": None}
# Month ends, where an explanation month's forecast is wholly inside the projection.
MONTH_ENDS = (date(2026, 11, 30), date(2026, 12, 31))


# CI hands a whole test file to one worker (`--dist loadfile`), so this sweep is cut into part files
# (`test_discretionary_estimate_reconciliation_part<n>.py`), each running a slice of the components (D-052).
PARTS = 2


def sweep(part: int, parts: int):
    """The reconcile sweep over slice `part` (1-based) of `parts`."""

    @pytest.mark.parametrize("component", list(MOVES)[part - 1 :: parts])
    @pytest.mark.parametrize("method", list(METHODS))
    @pytest.mark.asyncio
    async def test_views_without_the_estimate_still_reconcile(
        session, test_user, test_workspace, monkeypatch, component, method,
    ):
        await ex.settings(session, test_workspace, method=method, fixed=METHODS[method])
        await _reconcile(session, test_user, test_workspace, monkeypatch, component, "all")

    return test_views_without_the_estimate_still_reconcile


test_views_without_the_estimate_still_reconcile = sweep(1, PARTS)


def _added_through(explanation, on: date) -> Decimal:
    label = on.strftime("%Y-%m")
    return sum((m.forecast for m in explanation.months if m.month <= label), Decimal("0"))


@pytest.mark.parametrize("component", list(MOVES))
@pytest.mark.parametrize("method", list(METHODS))
@pytest.mark.asyncio
async def test_estimate_is_added_once_on_top_of_the_schedule(
    session, test_user, test_workspace, monkeypatch, component, method,
):
    data.pin_today(monkeypatch)
    await ex.settings(session, test_workspace, method=method, fixed=METHODS[method])
    await pdata.build(session, test_user, test_workspace, component)
    wrong = []
    for on in MONTH_ENDS:
        scheduled = await views.cash_flow(session, test_workspace, test_user, on)
        months = (on.year - data.TODAY.year) * 12 + on.month - data.TODAY.month or 1
        report = await report_service.get_cash_flow_report(
            session, test_workspace.id, test_user.id, months=months, interval="daily", baseline=True,
        )
        point = next(p for p in report.trend if p.date == on.isoformat())
        added = _added_through(ex.explanation(report), on)
        if scheduled is not None and views.cents(point.value) != scheduled - added:
            wrong.append(f"{on} cash_flow: {views.cents(point.value)} != {scheduled} - {added}")

        horizon = (on - data.TODAY).days
        plain = await generate_cashflow_forecast(
            session, test_workspace.id, horizon_days=horizon, include_discretionary_burn=False,
        )
        burned = await generate_cashflow_forecast(
            session, test_workspace.id, horizon_days=horizon, include_discretionary_burn=True, user_id=test_user.id,
        )
        added = _added_through(ex.explanation(burned), on)
        before = views.cents(plain.daily_trajectory[-1].ending_balance)
        after = views.cents(burned.daily_trajectory[-1].ending_balance)
        if before is None or after != before - added:
            wrong.append(f"{on} predictive: {after} != {before} - {added}")
    assert not wrong, "\n".join(wrong)

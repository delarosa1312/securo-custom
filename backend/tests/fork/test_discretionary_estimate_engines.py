"""F-003 through the two engines: the Cash Flow report and the predictive forecast (issue #9).

Synthetic data only (tests/fork/_estimate_data.py). Today is pinned to 2026-11-20.
"""
from datetime import date
from decimal import Decimal

import pytest

from app.fork import discretionary_estimate_hooks as hooks
from app.fork import discretionary_estimate_service as service
from app.fork.budget_forecast_schemas import CashFlowBudgetResponse
from app.fork.discretionary_estimate_schemas import (
    CashFlowBudgetEstimateResponse,
    CashFlowEstimateResponse,
    CashflowForecastEstimateResponse,
)
from app.schemas.forecast import CashflowForecastResponse
from app.fork.cash_flow_summary_schemas import CashFlowReportResponse  # #85: the plain Cash Flow body
from app.services.cashflow_forecast_service import generate_cashflow_forecast
from app.services.report_service import get_cash_flow_report

from tests.fork import _budget_data as data
from tests.fork import _estimate_data as ex

D = Decimal


@pytest.fixture
def today(monkeypatch):
    return data.pin_today(monkeypatch)


async def _report(session, ws, user, **kwargs):
    kwargs.setdefault("months", 1)
    kwargs.setdefault("baseline", True)
    return await get_cash_flow_report(session, ws.id, user.id, **kwargs)


def _point(report, day: date):
    return next(p for p in report.trend if p.date == day.isoformat())


def _composition(report, key):
    return next((c.value for c in report.composition if c.key == key), None)


def _month(explanation, label):
    return next(m for m in explanation.months if m.month == label)


def _history(explanation, label):
    return next(m for m in explanation.history if m.month == label)


async def _upstream_report(session, ws, user, monkeypatch, **kwargs):
    """The same report with every F-003 hook made inert: upstream's own result."""
    class Inert(hooks.CashFlowEstimate):
        @classmethod
        async def start(cls, session, workspace_id, baseline, user_id=None):
            return cls(settings=service.Settings(), baseline=baseline)

    monkeypatch.setattr(hooks, "CashFlowEstimate", Inert)
    monkeypatch.setattr("app.services.report_service.securo_exclusion_clauses", lambda workspace_id: [])
    report = await _report(session, ws, user, **kwargs)
    monkeypatch.undo()
    data.pin_today(monkeypatch)
    return report


# ---------------------------------------------------------------------------
# Default: upstream's numbers, byte for byte
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_default_settings_give_upstreams_report(session, test_user, test_workspace, today, monkeypatch):
    await ex.example(session, test_user, test_workspace)
    for baseline in (True, False):
        ours = await _report(session, test_workspace, test_user, baseline=baseline, months=3)
        upstream = await _upstream_report(session, test_workspace, test_user, monkeypatch, baseline=baseline, months=3)
        assert type(ours) is CashFlowReportResponse
        assert ours.model_dump() == upstream.model_dump()


@pytest.mark.asyncio
async def test_securo_row_with_nothing_excluded_is_still_upstream(session, test_user, test_workspace, today, monkeypatch):
    await ex.example(session, test_user, test_workspace)
    await ex.settings(session, test_workspace, method="securo")
    ours = await _report(session, test_workspace, test_user)
    upstream = await _upstream_report(session, test_workspace, test_user, monkeypatch)
    assert type(ours) is CashFlowReportResponse and ours.model_dump() == upstream.model_dump()


@pytest.mark.asyncio
async def test_default_settings_give_upstreams_predictive(session, test_user, test_workspace, today):
    await ex.example(session, test_user, test_workspace)
    forecast = await generate_cashflow_forecast(session, test_workspace.id, horizon_days=60, user_id=test_user.id)
    assert type(forecast) is CashflowForecastResponse
    # Upstream: debits of the 90 days before today / 90, without the active rule's rows.
    # Aug 22 .. Nov 19: Sep 1,150 + Oct 1,300 + Nov 900 = 3,350 / 90 = 37.22.
    assert forecast.daily_trajectory[1].discretionary_burn == D("37.22")


# ---------------------------------------------------------------------------
# Securo's mean with exclusions
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_marked_catering_leaves_securos_mean(session, test_user, test_workspace, today):
    example = await ex.example(session, test_user, test_workspace)
    before = await _report(session, test_workspace, test_user)
    await ex.exclude_transaction(session, test_workspace, example.catering)
    after = await _report(session, test_workspace, test_user)
    assert type(after) is CashFlowEstimateResponse
    day = date(2026, 12, 1)
    # Same window (from Jan 1, 323 days), 5,200 less spending: 16.10 a day less.
    drop = _point(before, day).breakdowns["outflow"] - _point(after, day).breakdowns["outflow"]
    assert round(drop, 2) == round(5200 / before.meta.baseline_lookback_days, 2)
    explanation = after.discretionary_estimate
    assert explanation.method == "securo" and explanation.lookback_days == before.meta.baseline_lookback_days
    assert [t.description for t in explanation.excluded_transactions] == ["Wedding catering"]


@pytest.mark.asyncio
async def test_excluded_category_leaves_securos_predictive_burn(session, test_user, test_workspace, today):
    example = await ex.example(session, test_user, test_workspace)
    await ex.named(session, await data.txn(
        session, test_user, test_workspace, example.checking, "450", date(2026, 10, 20), cat=example.events,
    ), "Party Theta")
    before = await generate_cashflow_forecast(session, test_workspace.id, horizon_days=30, user_id=test_user.id)
    await ex.exclude_category(session, test_workspace, example.events)
    after = await generate_cashflow_forecast(session, test_workspace.id, horizon_days=30, user_id=test_user.id)
    assert before.daily_trajectory[1].discretionary_burn == D("42.22")  # (3,350 + 450) / 90
    assert after.daily_trajectory[1].discretionary_burn == D("37.22")
    assert isinstance(after, CashflowForecastEstimateResponse)
    assert after.discretionary_estimate.method == "securo"
    assert after.discretionary_estimate.lookback_days == 90


# ---------------------------------------------------------------------------
# Chosen methods: the layer rule
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
@pytest.mark.parametrize(("method", "monthly"), [
    ("median", "1225.00"), ("trimmed_mean", "1232.50"), ("mean", "2080.00"),
])
async def test_methods_through_the_cash_flow(session, test_user, test_workspace, today, method, monthly):
    await ex.example(session, test_user, test_workspace)
    await ex.settings(session, test_workspace, method=method)
    report = await _report(session, test_workspace, test_user)
    assert type(report) is CashFlowEstimateResponse
    explanation = report.discretionary_estimate
    assert (explanation.window_from, explanation.window_to, explanation.months_used) == ("2026-05", "2026-10", 6)
    dec = _month(explanation, "2026-12")
    assert dec.estimate == D(monthly) and dec.forecast == D(monthly) and dec.days == 31
    nov = _month(explanation, "2026-11")
    assert nov.spent_so_far == D("900.00")
    assert nov.forecast == max(D(monthly) - D("900"), D("0"))
    assert _composition(report, "baseline") == float(nov.forecast + dec.forecast)


@pytest.mark.asyncio
async def test_hand_typed_payments_of_a_rule_are_not_estimated_again(session, test_user, test_workspace, today):
    """Rent typed by hand each month (not linked to the rule, as before the rule existed) is the rule's bill."""
    from sqlalchemy import update

    from app.models.transaction import Transaction

    example = await ex.example(session, test_user, test_workspace)
    await session.execute(
        update(Transaction).where(Transaction.recurring_transaction_id == example.rent_rule.id)
        .values(recurring_transaction_id=None, description="Landlord", payee="Landlord")
    )
    example.rent_rule.description = "Landlord"
    await session.commit()
    await ex.settings(session, test_workspace, method="median")
    explanation = (await _report(session, test_workspace, test_user)).discretionary_estimate
    assert _month(explanation, "2026-12").estimate == D("1225.00")
    assert _history(explanation, "2026-08").scheduled == D("1500")


@pytest.mark.asyncio
async def test_layered_estimate_keeps_rules_and_drops_unscheduled_income(session, test_user, test_workspace, today):
    await ex.example(session, test_user, test_workspace)
    await ex.settings(session, test_workspace, method="median")
    report = await _report(session, test_workspace, test_user)
    explanation = report.discretionary_estimate
    # Rent is the active rule's: projected by it on Dec 5, never estimated again.
    aug = _history(explanation, "2026-08")
    assert (aug.spending, aug.scheduled, aug.counted) == (D("7900"), D("1500"), D("6400"))
    assert _composition(report, "baseline") == 325.0 + 1225.0
    housing = next(c for c in report.composition if c.label == "Housing")
    assert housing.value == 1500.0
    # Salary has no rule, so a chosen method projects no income.
    assert next(b.value for b in report.summary.breakdowns if b.key == "projectedIncome") == 0
    # 32.50 a day for the rest of November (325 over 10 days), 39.52 on Dec 1.
    assert _point(report, date(2026, 11, 21)).breakdowns["outflow"] == 32.5
    assert _point(report, date(2026, 12, 1)).breakdowns["outflow"] == 39.52
    assert report.meta.baseline_active is True
    assert report.meta.baseline_lookback_days == (today - date(2026, 5, 1)).days


@pytest.mark.asyncio
async def test_marked_and_category_exclusions_in_a_chosen_method(session, test_user, test_workspace, today):
    example = await ex.example(session, test_user, test_workspace)
    await ex.settings(session, test_workspace, method="mean")
    await ex.exclude_transaction(session, test_workspace, example.catering)
    report = await _report(session, test_workspace, test_user)
    assert _month(report.discretionary_estimate, "2026-12").estimate == D("1213.33")
    aug = _history(report.discretionary_estimate, "2026-08")
    assert (aug.left_out_transactions, aug.counted) == (D("5200"), D("1200"))
    largest = report.discretionary_estimate.largest_expenses
    assert (largest[0].description, largest[0].left_out) == ("Wedding catering", True)
    # The transaction itself is untouched.
    await session.refresh(example.catering)
    assert (example.catering.category_id, example.catering.amount) == (example.events.id, D("5200"))

    await session.execute(service.delete(service.ForecastTransactionExclusion))
    await ex.exclude_category(session, test_workspace, example.events)
    report = await _report(session, test_workspace, test_user)
    assert _month(report.discretionary_estimate, "2026-12").estimate == D("1213.33")
    assert _history(report.discretionary_estimate, "2026-08").left_out_categories == D("5200")


@pytest.mark.asyncio
async def test_fixed_amount(session, test_user, test_workspace, today):
    await ex.example(session, test_user, test_workspace)
    await ex.settings(session, test_workspace, method="fixed", fixed="1300")
    report = await _report(session, test_workspace, test_user)
    nov, dec = report.discretionary_estimate.months
    assert (nov.estimate, nov.forecast, dec.forecast) == (D("1300.00"), D("400.00"), D("1300.00"))


@pytest.mark.asyncio
async def test_refund_nets_in_its_category_and_month(session, test_user, test_workspace, today):
    example = await ex.example(session, test_user, test_workspace)
    electronics = await data.category(session, test_user, test_workspace, "Electronics")
    await data.txn(session, test_user, test_workspace, example.checking, "250", date(2026, 10, 4), cat=electronics)
    await data.txn(session, test_user, test_workspace, example.checking, "250", date(2026, 10, 20), "credit", cat=electronics)
    await ex.settings(session, test_workspace, method="mean")
    report = await _report(session, test_workspace, test_user)
    october = _history(report.discretionary_estimate, "2026-10")
    assert (october.refunds, october.counted) == (D("250"), D("1300"))


@pytest.mark.asyncio
async def test_installments_running_out_finished_in(session, test_user, test_workspace, today):
    import uuid as _uuid

    example = await ex.example(session, test_user, test_workspace)
    running, finished = _uuid.uuid4(), _uuid.uuid4()
    for month, status in ((9, "posted"), (10, "posted"), (11, "posted"), (12, "pending")):
        row = await data.txn(session, test_user, test_workspace, example.checking, "100", date(2026, month, 15),
                             cat=example.living, status=status)
        row.installment_series_id, row.installment_number, row.total_installments = running, month - 8, 4
    for month in (6, 7, 8):
        row = await data.txn(session, test_user, test_workspace, example.checking, "60", date(2026, month, 15),
                             cat=example.living)
        row.installment_series_id, row.installment_number, row.total_installments = finished, month - 5, 3
    await session.commit()
    await ex.settings(session, test_workspace, method="mean")
    report = await _report(session, test_workspace, test_user)
    explanation = report.discretionary_estimate
    assert _history(explanation, "2026-09").scheduled == D("1600")  # rent 1,500 + the running parcel
    assert _history(explanation, "2026-07").counted == D("1270")
    # November's running parcel is scheduled too: spent so far stays 900.
    assert _month(explanation, "2026-11").spent_so_far == D("900.00")


@pytest.mark.asyncio
async def test_budgets_and_estimate_count_each_category_once(session, test_user, test_workspace, today):
    example = await ex.example(session, test_user, test_workspace)
    await data.budget(session, test_user, test_workspace, example.living, "1000")
    await ex.settings(session, test_workspace, method="mean")
    report = await _report(session, test_workspace, test_user, budget_forecast=True)
    assert type(report) is CashFlowBudgetEstimateResponse
    explanation = report.discretionary_estimate
    dec = _month(explanation, "2026-12")
    # Living is the budget's; only Events (5,200 in Aug) is left to estimate: 866.67 a month.
    assert dec.estimate == D("866.67")
    assert _history(explanation, "2026-08").budgeted == D("1200")
    assert explanation.budgets_in_view is True
    budget_dec = next(m for m in report.budget_forecast.months if m.month == "2026-12")
    assert budget_dec.forecast == D("1000.00")


@pytest.mark.asyncio
async def test_budgets_only_method_is_the_budget_layer(session, test_user, test_workspace, today):
    example = await ex.example(session, test_user, test_workspace)
    await data.budget(session, test_user, test_workspace, example.living, "1000")
    await ex.settings(session, test_workspace, method="budgets")
    report = await _report(session, test_workspace, test_user)
    assert type(report) is CashFlowBudgetEstimateResponse
    assert report.discretionary_estimate.method == "budgets"
    assert report.discretionary_estimate.total == D("0")
    assert _composition(report, "baseline") is None
    assert next(m for m in report.budget_forecast.months if m.month == "2026-12").forecast == D("1000.00")


@pytest.mark.asyncio
async def test_window_shorter_than_history_and_account_filter(session, test_user, test_workspace, today):
    example = await ex.example(session, test_user, test_workspace)
    other = await data.account(session, test_user, test_workspace, name="Card", acct_type="credit_card")
    await data.txn(session, test_user, test_workspace, other, "600", date(2026, 10, 2), cat=example.living)
    await ex.settings(session, test_workspace, method="mean", lookback=2)
    report = await _report(session, test_workspace, test_user)
    assert report.discretionary_estimate.months_used == 2
    assert _month(report.discretionary_estimate, "2026-12").estimate == D("1525.00")  # (1,150 + 1,900) / 2
    filtered = await _report(session, test_workspace, test_user, account_ids=[example.checking.id])
    assert _month(filtered.discretionary_estimate, "2026-12").estimate == D("1225.00")


@pytest.mark.asyncio
async def test_closed_account_leaves_the_cash_flow_estimate(session, test_user, test_workspace, today):
    example = await ex.example(session, test_user, test_workspace)
    old = await data.account(session, test_user, test_workspace, name="Old", is_closed=True)
    await data.txn(session, test_user, test_workspace, old, "3000", date(2026, 10, 2), cat=example.living)
    await ex.settings(session, test_workspace, method="mean")
    report = await _report(session, test_workspace, test_user)
    assert _history(report.discretionary_estimate, "2026-10").counted == D("1300")


@pytest.mark.asyncio
async def test_split_row_with_one_line_in_an_excluded_category(session, test_user, test_workspace, today):
    example = await ex.example(session, test_user, test_workspace)
    await data.split_txn(session, test_user, test_workspace, example.checking, date(2026, 10, 12),
                         [(example.living, "70"), (example.events, "430")])
    await ex.exclude_category(session, test_workspace, example.events)
    await ex.settings(session, test_workspace, method="mean")
    report = await _report(session, test_workspace, test_user)
    october = _history(report.discretionary_estimate, "2026-10")
    assert (october.left_out_categories, october.counted) == (D("430"), D("1370"))


# ---------------------------------------------------------------------------
# Predictive forecast
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_predictive_and_cash_flow_agree_on_the_same_scope(session, test_user, test_workspace, today):
    await ex.example(session, test_user, test_workspace)
    await ex.settings(session, test_workspace, method="median")
    forecast = await generate_cashflow_forecast(session, test_workspace.id, horizon_days=41, user_id=test_user.id)
    report = await _report(session, test_workspace, test_user)
    assert isinstance(forecast, CashflowForecastEstimateResponse)
    by_day = {p.date: p.discretionary_burn for p in forecast.daily_trajectory}
    assert by_day[date(2026, 11, 20)] == D("0.00")  # today
    assert by_day[date(2026, 11, 21)] == D("32.50")
    assert by_day[date(2026, 12, 1)] == D("39.52")
    assert by_day[date(2026, 12, 31)] == D("39.51")
    assert forecast.summary.total_projected_discretionary == D("1550.00")
    assert ex.explanation(forecast).total == report.discretionary_estimate.total


@pytest.mark.asyncio
async def test_predictive_leaves_switched_off_accounts_out(session, test_user, test_workspace, today):
    example = await ex.example(session, test_user, test_workspace)
    reserve = await data.account(session, test_user, test_workspace, name="Reserve", acct_type="savings",
                                 include_in_available=False)
    await data.txn(session, test_user, test_workspace, reserve, "3000", date(2026, 10, 2), cat=example.living)
    await ex.settings(session, test_workspace, method="mean", lookback=1)
    forecast = await generate_cashflow_forecast(session, test_workspace.id, horizon_days=41, user_id=test_user.id)
    assert _month(ex.explanation(forecast), "2026-12").estimate == D("1300.00")
    report = await _report(session, test_workspace, test_user)
    assert _month(report.discretionary_estimate, "2026-12").estimate == D("4300.00")


@pytest.mark.asyncio
async def test_predictive_budgets_method_uses_the_users_budgets(session, test_user, test_workspace, today):
    example = await ex.example(session, test_user, test_workspace)
    await data.budget(session, test_user, test_workspace, example.living, "1240")
    await ex.settings(session, test_workspace, method="budgets")
    forecast = await generate_cashflow_forecast(session, test_workspace.id, horizon_days=41, user_id=test_user.id)
    by_day = {p.date: p.discretionary_burn for p in forecast.daily_trajectory}
    assert by_day[date(2026, 12, 1)] == D("40.00")  # 1,240 over 31 days
    assert by_day[date(2026, 11, 21)] == D("34.00")  # (1,240 - 900) over 10 days
    # Without a user there are no budgets to read: nothing is projected.
    alone = await generate_cashflow_forecast(session, test_workspace.id, horizon_days=41)
    assert alone.summary.total_projected_discretionary == D("0.00")


@pytest.mark.asyncio
async def test_predictive_horizon_ending_inside_a_month(session, test_user, test_workspace, today):
    await ex.example(session, test_user, test_workspace)
    await ex.settings(session, test_workspace, method="fixed", fixed="310")
    forecast = await generate_cashflow_forecast(session, test_workspace.id, horizon_days=51, user_id=test_user.id)
    jan = _month(ex.explanation(forecast), "2027-01")
    assert (jan.days, jan.forecast) == (10, D("100.00"))


@pytest.mark.asyncio
async def test_predictive_missing_rate_is_reported_not_counted(session, test_user, test_workspace, today):
    example = await ex.example(session, test_user, test_workspace)
    euro = await data.account(session, test_user, test_workspace, name="Euro", currency="EUR")
    await data.txn(session, test_user, test_workspace, euro, "999", date(2026, 10, 2), cat=example.living)
    await ex.settings(session, test_workspace, method="mean", lookback=1)
    forecast = await generate_cashflow_forecast(session, test_workspace.id, horizon_days=41, user_id=test_user.id)
    assert "EUR" in forecast.summary.unconverted_currencies
    assert _month(ex.explanation(forecast), "2026-12").estimate == D("1300.00")


@pytest.mark.asyncio
async def test_settings_of_another_workspace_never_apply(session, test_user, test_workspace, today):
    from app.models.workspace import Workspace
    import uuid as _uuid

    await ex.example(session, test_user, test_workspace)
    other = await data.add(session, Workspace(
        id=_uuid.uuid4(), name="Other", kind="shared", created_by_user_id=test_user.id, default_currency="BRL",
    ))
    await ex.settings(session, other, method="median")
    report = await _report(session, test_workspace, test_user)
    assert type(report) is CashFlowReportResponse


@pytest.mark.asyncio
async def test_budget_mode_alone_is_unchanged(session, test_user, test_workspace, today):
    example = await ex.example(session, test_user, test_workspace)
    await data.budget(session, test_user, test_workspace, example.living, "1000")
    await ex.settings(session, test_workspace, method="median")
    report = await _report(session, test_workspace, test_user, baseline=False, budget_forecast=True)
    assert type(report) is CashFlowBudgetResponse


# ---------------------------------------------------------------------------
# Deep review fixes: what the projection already holds covers the estimate
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_pending_spending_of_the_same_kind_covers_this_month(session, test_user, test_workspace, today):
    example = await ex.example(session, test_user, test_workspace)
    await data.txn(session, test_user, test_workspace, example.checking, "200", date(2026, 11, 18),
                   cat=example.living, status="pending")
    await data.txn(session, test_user, test_workspace, example.checking, "300", date(2026, 12, 3),
                   cat=example.living, status="pending")
    await ex.settings(session, test_workspace, method="median")
    explanation = (await _report(session, test_workspace, test_user)).discretionary_estimate
    nov, dec = _month(explanation, "2026-11"), _month(explanation, "2026-12")
    assert (nov.spent_so_far, nov.scheduled, nov.forecast) == (D("900.00"), D("200.00"), D("125.00"))
    assert (dec.scheduled, dec.forecast) == (D("300.00"), D("925.00"))


@pytest.mark.asyncio
async def test_scheduled_rows_of_a_schedule_do_not_cover_the_estimate(session, test_user, test_workspace, today):
    """A pending rent row is the rule's kind of spending, which the estimate never held."""
    example = await ex.example(session, test_user, test_workspace)
    rent = await data.txn(session, test_user, test_workspace, example.checking, "1500", date(2026, 12, 5),
                          cat=example.housing, status="pending")
    rent.recurring_transaction_id = example.rent_rule.id
    await session.commit()
    await ex.settings(session, test_workspace, method="median")
    explanation = (await _report(session, test_workspace, test_user)).discretionary_estimate
    assert _month(explanation, "2026-12").scheduled == D("0")


@pytest.mark.asyncio
async def test_accrual_card_purchase_billed_next_month_covers_that_month(session, test_user, test_workspace, today):
    from app.services import admin_service

    example = await ex.example(session, test_user, test_workspace)
    card = await data.account(session, test_user, test_workspace, name="Card", acct_type="credit_card")
    await data.txn(session, test_user, test_workspace, card, "400", date(2026, 11, 12), cat=example.living,
                   effective_date=date(2026, 12, 10))
    await admin_service.set_app_setting(session, "credit_card_accounting_mode", "accrual")
    await ex.settings(session, test_workspace, method="median")
    explanation = (await _report(session, test_workspace, test_user)).discretionary_estimate
    dec = _month(explanation, "2026-12")
    assert (dec.scheduled, dec.forecast) == (D("400.00"), D("825.00"))
    assert _month(explanation, "2026-11").spent_so_far == D("900.00")


@pytest.mark.asyncio
async def test_rows_of_an_earlier_part_of_a_continuing_series_are_scheduled(session, test_user, test_workspace, today):
    """F-005 "change from a date": the old part is inactive, its rows stay linked to it."""
    example = await ex.example(session, test_user, test_workspace)
    old = example.rent_rule
    old.is_active = False
    successor = await data.recurring(session, test_user, test_workspace, example.checking, "1800",
                                     date(2026, 12, 5), cat=example.housing)
    successor.predecessor_id = old.id
    await session.commit()
    await ex.settings(session, test_workspace, method="median")
    explanation = (await _report(session, test_workspace, test_user)).discretionary_estimate
    assert _month(explanation, "2026-12").estimate == D("1225.00")
    assert _history(explanation, "2026-08").scheduled == D("1500")


@pytest.mark.asyncio
async def test_fixed_amount_is_shown_apart_under_an_account_filter(session, test_user, test_workspace, today):
    example = await ex.example(session, test_user, test_workspace)
    await ex.settings(session, test_workspace, method="fixed", fixed="1300")
    filtered = await _report(session, test_workspace, test_user, account_ids=[example.checking.id])
    plain = await _report(session, test_workspace, test_user, account_ids=[example.checking.id], baseline=False)
    assert filtered.discretionary_estimate.placement == "apart"
    assert [p.value for p in filtered.trend] == [p.value for p in plain.trend]
    everything = await _report(session, test_workspace, test_user)
    assert everything.discretionary_estimate.placement == "subtracted"


@pytest.mark.asyncio
async def test_securo_mark_outside_the_window_leaves_the_response_upstreams(session, test_user, test_workspace, today):
    example = await ex.example(session, test_user, test_workspace)
    old = await data.txn(session, test_user, test_workspace, example.checking, "50", date(2024, 1, 10),
                         cat=example.living)
    await ex.exclude_transaction(session, test_workspace, old)
    report = await _report(session, test_workspace, test_user, months=3)
    assert type(report) is CashFlowReportResponse
    await ex.exclude_transaction(session, test_workspace, example.catering)
    assert type(await _report(session, test_workspace, test_user, months=3)) is CashFlowEstimateResponse


@pytest.mark.asyncio
async def test_largest_expenses_leave_out_excluded_categories(session, test_user, test_workspace, today):
    example = await ex.example(session, test_user, test_workspace)
    await ex.settings(session, test_workspace, method="median")
    await ex.exclude_category(session, test_workspace, example.events)
    explanation = (await _report(session, test_workspace, test_user)).discretionary_estimate
    assert "Wedding catering" not in [e.description for e in explanation.largest_expenses]



@pytest.mark.asyncio
async def test_another_members_rows_read_in_the_viewers_currency(session, test_user, test_workspace, today):
    """A member who displays USD stamps rows in USD; the estimate converts them (upstream #1849)."""
    import uuid

    from app.models.user import User

    example = await ex.example(session, test_user, test_workspace)
    await ex.settings(session, test_workspace, method="mean")
    await data.usd_rate(session, when=date(2026, 1, 1))
    rows = [
        await data.txn(session, test_user, test_workspace, example.checking, "500", date(2026, month, 20),
                       cat=example.living, amount_primary="500")
        for month in (6, 8, 10)
    ]
    as_own = _month((await _report(session, test_workspace, test_user)).discretionary_estimate, "2026-12").estimate

    member = User(
        id=uuid.uuid4(), email="member@example.com", hashed_password="x", is_active=True,
        is_superuser=False, is_verified=True, preferences={"currency_display": "USD"},
    )
    session.add(member)
    await session.flush()
    for row in rows:
        row.user_id, row.amount_primary = member.id, D("100.00")
    await session.commit()
    as_members = _month((await _report(session, test_workspace, test_user)).discretionary_estimate, "2026-12").estimate

    assert as_members == as_own

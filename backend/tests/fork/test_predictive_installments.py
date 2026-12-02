"""#84 B1: installment parcels never form a detected pattern in the predictive forecast.

Synthetic data only; today is 2026-11-20, checking opened with 1,000.00, horizon 90 days (to 2027-02-18).
"""
import uuid
from datetime import date
from decimal import Decimal

import pytest

from app.services.cashflow_forecast_service import generate_cashflow_forecast
from app.services.recurring_detector_service import detect_recurring_patterns
from tests.fork import _budget_data as data


@pytest.fixture
def today(monkeypatch):
    return data.pin_today(monkeypatch)


async def _checking(session, user, ws, opening="1000"):
    acct = await data.account(session, user, ws, "Checking")
    await data.txn(session, user, ws, acct, opening, date(2026, 1, 1), "credit", source="opening_balance")
    return acct


async def _series(session, user, ws, acct, amount, dates, n_total, name, statuses=None, style="native"):
    """Parcels ``n_total - len(dates) + 1`` to ``n_total`` of one purchase.

    native: a series of ours; provider: count and number only (a bank sync, or #28 recognition without a
    series); imported: a note marker only, not recognized yet.
    """
    series = uuid.uuid4()
    for i, when in enumerate(dates, start=1):
        number = i + n_total - len(dates)
        row = await data.txn(session, user, ws, acct, amount, when, status=statuses[i - 1] if statuses else "posted")
        row.description = row.payee = name
        if style == "imported":
            row.notes = f"Parcela (Meu Dinheiro): {number}/{n_total}"
        else:
            row.installment_number, row.total_installments = number, n_total
            row.installment_total_amount = Decimal(amount) * n_total
            if style == "native":
                row.installment_series_id = series
    await session.commit()


async def _forecast(session, ws, burn=False, days=90):
    return await generate_cashflow_forecast(session, ws.id, horizon_days=days, include_discretionary_burn=burn)


def _events(forecast, word):
    return [(p.date.isoformat(), e) for p in forecast.daily_trajectory for e in p.events if word in e]


FOUR_PAID = [date(2026, 8, 15), date(2026, 9, 15), date(2026, 10, 15), date(2026, 11, 15)]


@pytest.mark.asyncio
@pytest.mark.parametrize("style", ["native", "provider"])
async def test_a_fully_paid_purchase_projects_nothing(session, test_user, test_workspace, today, style):
    acct = await _checking(session, test_user, test_workspace)
    await _series(session, test_user, test_workspace, acct, "100", FOUR_PAID, 4, "Synthetic Store A", style=style)
    await _series(session, test_user, test_workspace, acct, "50", [date(2026, m, 10) for m in range(2, 12)], 10,
                  "Synthetic Store B", style=style)
    forecast = await _forecast(session, test_workspace)

    assert _events(forecast, "Synthetic Store") == []
    assert forecast.summary.starting_liquid_balance == Decimal("100.00")
    assert forecast.summary.projected_ending_balance == Decimal("100.00")


@pytest.mark.asyncio
async def test_a_purchase_paid_off_fifty_days_ago_is_not_a_late_bill(session, test_user, test_workspace, today):
    acct = await _checking(session, test_user, test_workspace)
    await _series(session, test_user, test_workspace, acct, "100",
                  [date(2026, 7, 1), date(2026, 8, 1), date(2026, 9, 1), date(2026, 10, 1)], 4, "Synthetic Store P")
    forecast = await _forecast(session, test_workspace)

    assert _events(forecast, "Store P") == []


@pytest.mark.asyncio
async def test_a_pending_last_parcel_counts_once(session, test_user, test_workspace, today):
    acct = await _checking(session, test_user, test_workspace)
    await _series(session, test_user, test_workspace, acct, "100",
                  [date(2026, 9, 15), date(2026, 10, 15), date(2026, 11, 15), date(2026, 12, 15)], 4,
                  "Synthetic Store C", statuses=["posted", "posted", "posted", "pending"])
    forecast = await _forecast(session, test_workspace)

    assert _events(forecast, "Store C") == [("2026-12-15", "-100.00 Synthetic Store C")]
    # 1,000 less the three posted parcels, less the pending one.
    assert forecast.summary.projected_ending_balance == Decimal("600.00")


@pytest.mark.asyncio
async def test_an_unrecognized_imported_series_is_still_a_detected_pattern(session, test_user, test_workspace, today):
    # Only #28 recognition (an explicit action per purchase) turns note markers into parcels; until then the
    # default keeps upstream's inference, and include_detected=false leaves it out.
    acct = await _checking(session, test_user, test_workspace)
    await _series(session, test_user, test_workspace, acct, "100",
                  [date(2026, 8, 18), date(2026, 9, 18), date(2026, 10, 18), date(2026, 11, 18)], 4,
                  "Synthetic Store M", style="imported")
    forecast = await _forecast(session, test_workspace)

    assert [d for d, _ in _events(forecast, "Store M")] == ["2026-12-18", "2027-01-18", "2027-02-18"]


@pytest.mark.asyncio
async def test_an_active_rule_still_counts_monthly(session, test_user, test_workspace, today):
    acct = await _checking(session, test_user, test_workspace)
    rule = await data.recurring(session, test_user, test_workspace, acct, "80", date(2026, 11, 25))
    rule.description = "Synthetic Gym"
    for month in (8, 9, 10):
        row = await data.txn(session, test_user, test_workspace, acct, "80", date(2026, month, 25))
        row.description = row.payee = "Synthetic Gym"
        row.recurring_transaction_id = rule.id
    await session.commit()
    forecast = await _forecast(session, test_workspace)

    assert [d for d, _ in _events(forecast, "Gym")] == ["2026-11-25", "2026-12-25", "2027-01-25"]


@pytest.mark.asyncio
async def test_the_burn_leaves_out_a_running_series_and_reads_a_finished_one(session, test_user, test_workspace,
                                                                            today):
    acct = await _checking(session, test_user, test_workspace)
    # Running: parcels 1 to 3 paid, the 4th a future row. Its history must not count again beside that row.
    await _series(session, test_user, test_workspace, acct, "90",
                  [date(2026, 9, 5), date(2026, 10, 5), date(2026, 11, 5), date(2026, 12, 5)], 4,
                  "Synthetic Store R", statuses=["posted", "posted", "posted", "pending"])
    forecast = await _forecast(session, test_workspace, burn=True)
    assert forecast.daily_trajectory[1].discretionary_burn == Decimal("0.00")

    # A finished purchase is past spending like any other: 3 parcels in the 90-day window, 300 / 90.
    await _series(session, test_user, test_workspace, acct, "100", FOUR_PAID, 4, "Synthetic Store A")
    forecast = await _forecast(session, test_workspace, burn=True)
    assert forecast.daily_trajectory[1].discretionary_burn == Decimal("3.33")
    assert _events(forecast, "Store A") == []


@pytest.mark.asyncio
async def test_the_detector_default_is_upstream(session, test_user, test_workspace, today):
    # get_recurring_subscriptions and GET /api/forecast/recurring keep upstream's list.
    acct = await _checking(session, test_user, test_workspace)
    await _series(session, test_user, test_workspace, acct, "100", FOUR_PAID, 4, "Synthetic Store A")

    found = await detect_recurring_patterns(session, test_workspace.id, min_occurrences=2, lookback_days=180)
    assert [item.normalized_key for item in found.items] == ["synthetic store a"]
    left_out = await detect_recurring_patterns(
        session, test_workspace.id, min_occurrences=2, lookback_days=180, exclude_installments=True,
    )
    assert left_out.items == []

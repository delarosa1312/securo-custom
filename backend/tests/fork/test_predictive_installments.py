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


async def _series(session, user, ws, acct, amount, dates, n_total, name, statuses=None, style="native", first=None):
    """Parcels ``first`` (default: so the last date is the last parcel) onward of one purchase.

    native: a series of ours; provider: count and number only (a bank sync); imported: a note marker only, not
    recognized yet (#28).
    """
    series = uuid.uuid4()
    first = n_total - len(dates) + 1 if first is None else first
    for i, when in enumerate(dates):
        number = first + i
        row = await data.txn(session, user, ws, acct, amount, when, status=statuses[i] if statuses else "posted")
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
@pytest.mark.parametrize("style", ["native", "provider", "imported"])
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
@pytest.mark.parametrize("style", ["native", "imported"])
async def test_a_purchase_paid_off_fifty_days_ago_is_not_a_late_bill(session, test_user, test_workspace, today, style):
    acct = await _checking(session, test_user, test_workspace)
    await _series(session, test_user, test_workspace, acct, "100",
                  [date(2026, 7, 1), date(2026, 8, 1), date(2026, 9, 1), date(2026, 10, 1)], 4, "Synthetic Store P",
                  style=style)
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


THREE_OF_TEN = [date(2026, 9, 12), date(2026, 10, 12), date(2026, 11, 12)]


@pytest.mark.asyncio
async def test_a_bank_purchase_whose_parcels_are_not_rows_yet_projects_what_is_left(session, test_user,
                                                                                    test_workspace, today):
    # 3 of 10 synced, 7 left and not reported yet: one a month, never after the 10th.
    acct = await _checking(session, test_user, test_workspace)
    await _series(session, test_user, test_workspace, acct, "50", THREE_OF_TEN, 10, "Synthetic Card Store",
                  style="provider", first=1)
    forecast = await _forecast(session, test_workspace)
    assert [d for d, _ in _events(forecast, "Card Store")] == ["2026-12-12", "2027-01-12", "2027-02-12"]

    long = await _forecast(session, test_workspace, days=365)
    assert len(_events(long, "Card Store")) == 7
    assert _events(long, "Card Store")[-1][0] == "2027-06-12"


@pytest.mark.asyncio
async def test_a_running_bank_purchase_counts_once_with_the_burn(session, test_user, test_workspace, today):
    # Its parcels to come are pending rows: each counts once, as its row, and its history stays out of the burn.
    acct = await _checking(session, test_user, test_workspace)
    dates = THREE_OF_TEN + [date(2026, 12, 12), date(2027, 1, 12), date(2027, 2, 12), date(2027, 3, 12)]
    await _series(session, test_user, test_workspace, acct, "50", dates, 10, "Synthetic Card Store",
                  style="provider", first=1, statuses=["posted"] * 3 + ["pending"] * 4)
    forecast = await _forecast(session, test_workspace, burn=True)

    assert [d for d, _ in _events(forecast, "Card Store")] == ["2026-12-12", "2027-01-12", "2027-02-12"]
    assert forecast.daily_trajectory[1].discretionary_burn == Decimal("0.00")
    assert forecast.summary.projected_ending_balance == Decimal("700.00")


@pytest.mark.asyncio
async def test_a_one_off_charge_tagged_one_of_one_is_no_parcel(session, test_user, test_workspace, today):
    # Some connectors tag every card charge 1/1: a monthly subscription stays a detected bill.
    acct = await _checking(session, test_user, test_workspace)
    for month in (8, 9, 10, 11):
        row = await data.txn(session, test_user, test_workspace, acct, "39.90", date(2026, month, 5))
        row.description = row.payee = "Synthetic Stream"
        row.installment_number = row.total_installments = 1
    await session.commit()
    forecast = await _forecast(session, test_workspace)

    assert [d for d, _ in _events(forecast, "Stream")] == ["2026-12-05", "2027-01-05", "2027-02-05"]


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
async def test_the_burn_and_the_detector_stay_upstream(session, test_user, test_workspace, today):
    # A paid purchase is still a detected pattern (the subscriptions list is upstream's) and its history stays
    # out of the burn as before; it only projects nothing.
    acct = await _checking(session, test_user, test_workspace)
    await _series(session, test_user, test_workspace, acct, "100", FOUR_PAID, 4, "Synthetic Store A")
    found = await detect_recurring_patterns(session, test_workspace.id, min_occurrences=2, lookback_days=180)
    assert [item.normalized_key for item in found.items] == ["synthetic store a"]

    forecast = await _forecast(session, test_workspace, burn=True)
    assert forecast.daily_trajectory[1].discretionary_burn == Decimal("0.00")
    assert _events(forecast, "Store A") == []


@pytest.mark.asyncio
async def test_an_overdue_pending_parcel_is_one_of_the_parcels_left(session, test_user, test_workspace, today):
    # 5 x 100: 1 to 3 posted, 4 (15 Nov) still pending, 5 pending on 15 Dec. Two parcels, no third.
    acct = await _checking(session, test_user, test_workspace)
    await _series(session, test_user, test_workspace, acct, "100",
                  [date(2026, 8, 15), date(2026, 9, 15), date(2026, 10, 15), date(2026, 11, 15), date(2026, 12, 15)],
                  5, "Synthetic Store Q", statuses=["posted"] * 3 + ["pending"] * 2)
    forecast = await _forecast(session, test_workspace, days=365)

    assert _events(forecast, "Store Q") == [
        ("2026-11-21", "-100.00 Synthetic Store Q"),
        ("2026-12-15", "-100.00 Synthetic Store Q"),
    ]
    assert forecast.summary.projected_ending_balance == Decimal("500.00")


@pytest.mark.asyncio
async def test_two_purchases_under_one_name_keep_upstreams_pattern(session, test_user, test_workspace, today):
    # Bank purchases A 10 x 100 (2 to 7 synced) and B 3 x 50 (1 and 2 synced), one store: no single purchase to
    # cap, so the pattern is upstream's (the median, 100.00 a month), not cut short by B's last parcel.
    acct = await _checking(session, test_user, test_workspace, opening="2000")
    await _series(session, test_user, test_workspace, acct, "100",
                  [date(2026, m, 15) for m in range(6, 12)], 10, "Synthetic Twin Store", style="provider", first=2)
    await _series(session, test_user, test_workspace, acct, "50",
                  [date(2026, 10, 15), date(2026, 11, 16)], 3, "Synthetic Twin Store", style="provider", first=1)
    forecast = await _forecast(session, test_workspace)

    assert [e for _, e in _events(forecast, "Twin Store")] == ["-100.00 Synthetic Twin Store"] * 3


@pytest.mark.asyncio
async def test_a_bill_sharing_a_name_with_a_finished_purchase_still_counts(session, test_user, test_workspace,
                                                                          today):
    acct = await _checking(session, test_user, test_workspace, opening="2000")
    for month in range(6, 12):
        row = await data.txn(session, test_user, test_workspace, acct, "39.90", date(2026, month, 10))
        row.description = row.payee = "Synthetic Apple"
    await session.commit()
    await _series(session, test_user, test_workspace, acct, "100",
                  [date(2026, 8, 10), date(2026, 9, 10), date(2026, 10, 10), date(2026, 11, 11)], 4,
                  "Synthetic Apple", style="provider")
    forecast = await _forecast(session, test_workspace)

    # Upstream's single pattern at the median amount, the bill's own: never silenced by the purchase's last parcel.
    assert [e for _, e in _events(forecast, "Synthetic Apple")] == ["-39.90 Synthetic Apple"] * 3

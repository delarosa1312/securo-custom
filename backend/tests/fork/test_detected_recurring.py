"""Schedules Securo detects on its own start paused and stay out of the figures (#172, D-053). Synthetic data only."""
from __future__ import annotations

import uuid
from datetime import date, datetime, timedelta, timezone
from decimal import Decimal

import pytest
from sqlalchemy import select

from app.fork import installment_settlement, month_flow  # noqa: F401  (pin_today)
from app.models.recurring_transaction import RecurringTransaction
from app.models.transaction import Transaction
from app.schemas.recurring_transaction import RecurringTransactionUpdate
from app.services import dashboard_service, recurring_transaction_service
from app.services.recurring_detection_service import detect_and_create_recurring
from tests.fork import _budget_data as data

D = Decimal
pytestmark = pytest.mark.asyncio


@pytest.fixture
def today(monkeypatch):
    return data.pin_today(monkeypatch)


@pytest.fixture
async def checking(session, test_user, test_workspace, today):
    account = await data.account(session, test_user, test_workspace, "Synthetic Checking")
    await data.txn(session, test_user, test_workspace, account, "5000", date(2026, 1, 1), "credit", source="opening_balance")
    return account


async def _monthly(session, account, name, amount="80", count=5, last=date(2026, 11, 12), kind="debit", **extra):
    rows = []
    for back in reversed(range(count)):
        month = last.month - back
        when = date(last.year + (month - 1) // 12, (month - 1) % 12 + 1, last.day)
        row = Transaction(
            id=uuid.uuid4(), user_id=account.user_id, workspace_id=account.workspace_id, account_id=account.id,
            description=name, payee=name, amount=D(amount), amount_primary=D(amount), currency="BRL", date=when,
            effective_date=when, type=kind, status="posted", source="manual", created_at=datetime.now(timezone.utc),
        )
        for key, value in extra.items():
            setattr(row, key, value(count - back) if callable(value) else value)
        rows.append(row)
    await data.add(session, *rows)
    return rows


async def _detect(session, account):
    await detect_and_create_recurring(session, account.workspace_id, [account.id], "import")
    return (await session.scalars(
        select(RecurringTransaction).where(RecurringTransaction.workspace_id == account.workspace_id)
        .execution_options(populate_existing=True)
    )).all()


async def _card(session, account, month):
    s = await dashboard_service.get_summary(session, account.workspace_id, account.user_id, month=month)
    return s.projected_income_primary, s.projected_expenses_primary, s.projected_balance_primary


async def test_detected_schedule_starts_paused_and_moves_no_forecast(session, checking):
    await _monthly(session, checking, "Synthetic Streaming")
    months = [date(2026, 11, 1), date(2026, 12, 1), date(2027, 1, 1)]
    before = [await _card(session, checking, month) for month in months]
    (rec,) = await _detect(session, checking)
    assert (rec.source, rec.is_active, rec.auto_generate) == ("detected", False, False)
    assert [await _card(session, checking, month) for month in months] == before


async def test_resuming_starts_from_today_not_from_the_paused_months(session, checking):
    await _monthly(session, checking, "Synthetic Streaming")
    (rec,) = await _detect(session, checking)
    rec.next_occurrence = rec.start_date = date(2026, 8, 12)  # reviewed three months later
    await session.commit()
    rec = await recurring_transaction_service.update_recurring_transaction(
        session, rec.id, checking.workspace_id, RecurringTransactionUpdate(is_active=True),
    )
    assert rec is not None and rec.is_active and rec.next_occurrence == date(2026, 12, 12)
    assert (await _card(session, checking, date(2026, 11, 1)))[1] == 80  # November's charge only, once
    assert (await _card(session, checking, date(2026, 12, 1)))[1] == 80


async def test_active_schedule_and_its_real_payment_count_once(session, checking, test_user, test_workspace):
    await _monthly(session, checking, "Synthetic Streaming")
    (rec,) = await _detect(session, checking)
    await recurring_transaction_service.update_recurring_transaction(
        session, rec.id, checking.workspace_id, RecurringTransactionUpdate(is_active=True),
    )
    due = rec.next_occurrence
    row = await data.txn(session, test_user, test_workspace, checking, "80", due)
    row.recurring_transaction_id, row.recurring_occurrence_date = rec.id, due
    await session.commit()
    assert (await _card(session, checking, due.replace(day=1)))[1] == 80


@pytest.mark.parametrize("marked", ["fields", "description"])
async def test_installments_never_become_a_schedule(session, checking, marked):
    """Parcels 16 to 20 of 21, known from the bank's fields or only from the text."""
    if marked == "fields":
        rows = await _monthly(
            session, checking, "Synthetic Store", installment_number=lambda n: 15 + n, total_installments=21,
        )
    else:
        rows = await _monthly(session, checking, "Synthetic Store", description=lambda n: f"Synthetic Store Parc {15 + n}/21")
    assert len(rows) == 5
    assert await _detect(session, checking) == []


@pytest.mark.parametrize("spelled", ["synthetic gym", "syntheticgym"])
async def test_stopped_pattern_is_not_created(session, checking, spelled):
    """Also one stopped before the upgrade, under the detector's older spelling."""
    await _monthly(session, checking, "Synthetic Gym")
    await installment_settlement.suppress(session, checking.workspace_id, spelled, "outflow")
    assert await _detect(session, checking) == []


async def test_repeated_imports_create_one_schedule(session, checking):
    await _monthly(session, checking, "Synthetic Streaming")
    first = await _detect(session, checking)
    again = await _detect(session, checking)
    assert [r.id for r in first] == [r.id for r in again] and len(first) == 1


@pytest.mark.parametrize("frequency,interval", [("monthly", 1), ("weekly", 4), ("quarterly", 1)])
async def test_an_existing_schedule_and_the_same_bill(session, checking, test_user, test_workspace, frequency, interval):
    """Only a schedule of the same cadence stands for the pattern; the paused extra moves nothing either way."""
    await _monthly(session, checking, "Synthetic Internet")
    mine = await data.recurring(session, test_user, test_workspace, checking, "80", date(2026, 12, 12))
    mine.description, mine.frequency, mine.interval = "Synthetic Internet", frequency, interval
    await session.commit()
    before = await _card(session, checking, date(2026, 12, 1))
    found = [r for r in await _detect(session, checking) if r.id != mine.id]
    # Every four weeks reads as monthly, as upstream's own "fourweekly" does.
    assert len(found) == (1 if frequency == "quarterly" else 0)
    assert not any(r.is_active for r in found)
    assert await _card(session, checking, date(2026, 12, 1)) == before


async def test_permanently_deleted_schedule_does_not_come_back(session, checking):
    from app.fork import recurring_series

    await _monthly(session, checking, "Synthetic Streaming")
    (rec,) = await _detect(session, checking)
    rec.deleted_at = datetime.now(timezone.utc)
    await session.commit()
    assert len(await _detect(session, checking)) == 1  # in the deleted list, it still stands for the pattern
    await recurring_series.purge(session, checking.workspace_id, rec.id, preview=False)
    assert await _detect(session, checking) == []


async def test_too_few_or_uneven_charges_are_not_detected(session, checking, today):
    await _monthly(session, checking, "Synthetic Twice", count=2)
    for days, amount in ((93, "50"), (63, "300"), (33, "95"), (3, "220")):
        row = await _monthly(session, checking, "Synthetic Market", amount, count=1, last=today - timedelta(days=days))
        assert row
    assert await _detect(session, checking) == []

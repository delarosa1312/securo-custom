"""F-007: two deletes in one installment series at the same moment both land, and the parcels left read the count
and total of what both left (Q26).

Real PostgreSQL, two real sessions. Both requests hold the parcel they delete (upstream's row lock) and meet at a
barrier before deleting it. The count and total are then written in their own transaction, after each delete is
committed, with the parcels locked in parcel order: neither delete touches the other's row, so no deadlock, and the
second recompute reads what the first committed. Synthetic data.
"""

import asyncio
from datetime import timedelta
from decimal import Decimal

import pytest
import pytest_asyncio
from sqlalchemy import select

from app.core.app_clock import app_today
from app.fork import installment_lifecycle
from app.models.transaction import Transaction
from app.schemas.transaction import InstallmentSeriesCreate
from app.services.transaction_service import bulk_delete_transactions, create_installment_series, delete_transaction
from tests.fork._transfer_data import account

pytestmark = pytest.mark.asyncio


@pytest_asyncio.fixture
async def session(postgres_sessions):
    async with postgres_sessions() as session:
        yield session
        await session.rollback()


@pytest.fixture
def clean_db(postgres_sessions):
    """Each test starts in a fresh per-test PostgreSQL schema."""


async def _laptop(session, user, ws) -> list[Transaction]:
    card = await account(session, user, ws, "Synthetic Card", type_="credit_card", opening="0")
    await session.commit()
    payload = InstallmentSeriesCreate(
        base={
            "description": "Synthetic Laptop", "amount": Decimal("150.00"), "date": app_today() + timedelta(days=1),
            "type": "debit", "account_id": card.id,
        },
        installments=10,
    )
    return await create_installment_series(session, ws.id, user.id, payload)


def _gate(monkeypatch, real):
    barrier = asyncio.Barrier(2)

    async def gated(*args, **kwargs):
        found = await real(*args, **kwargs)
        await barrier.wait()
        return found

    monkeypatch.setattr(installment_lifecycle, "series_to_resync", gated)


async def _left(session, series_id):
    result = await session.execute(
        select(Transaction)
        .where(Transaction.installment_series_id == series_id)
        .order_by(Transaction.installment_number)
        .execution_options(populate_existing=True)
    )
    rows = list(result.scalars().all())
    return (
        [r.installment_number for r in rows],
        {r.total_installments for r in rows},
        {r.installment_total_amount for r in rows},
    )


async def test_two_single_deletes_at_once_both_land(session, postgres_sessions, test_user, test_workspace, monkeypatch):
    series = await _laptop(session, test_user, test_workspace)
    _gate(monkeypatch, installment_lifecycle.series_to_resync)

    async def remove(tx_id):
        async with postgres_sessions() as run_session:
            return await delete_transaction(run_session, tx_id, test_workspace.id)

    done = await asyncio.wait_for(asyncio.gather(remove(series[8].id), remove(series[9].id)), timeout=30)

    assert done == [True, True]
    assert await _left(session, series[0].installment_series_id) == (
        [1, 2, 3, 4, 5, 6, 7, 8], {8}, {Decimal("1200.00")},
    )


async def test_a_scoped_and_a_bulk_delete_at_once_both_land(
    session, postgres_sessions, test_user, test_workspace, monkeypatch
):
    series = await _laptop(session, test_user, test_workspace)
    _gate(monkeypatch, installment_lifecycle.series_to_resync)

    async def cancel_from_eight():
        async with postgres_sessions() as run_session:
            return await delete_transaction(run_session, series[7].id, test_workspace.id, apply_to="future")

    async def bulk_second():
        async with postgres_sessions() as run_session:
            return await bulk_delete_transactions(run_session, test_workspace.id, [series[1].id])

    await asyncio.wait_for(asyncio.gather(cancel_from_eight(), bulk_second()), timeout=30)

    assert await _left(session, series[0].installment_series_id) == (
        [1, 3, 4, 5, 6, 7], {7}, {Decimal("900.00")},
    )


async def test_a_parcel_marked_paid_while_a_scope_delete_waits_is_kept(session, postgres_sessions, test_user, test_workspace):
    """#44: the scope delete reads the parcels under upstream's row lock, so a parcel another request marked paid
    while the delete waited for that lock is kept."""
    series = await _laptop(session, test_user, test_workspace)
    marked = series[8].id

    async with postgres_sessions() as marking:
        row = (await marking.execute(select(Transaction).where(Transaction.id == marked).with_for_update())).scalar_one()
        row.is_paid = True
        await marking.flush()

        async def scope_delete():
            async with postgres_sessions() as run_session:
                return await delete_transaction(run_session, series[7].id, test_workspace.id, apply_to="future")

        waiting = asyncio.create_task(scope_delete())
        await asyncio.sleep(0.5)
        assert not waiting.done()
        await marking.commit()
        assert await asyncio.wait_for(waiting, timeout=30) is True

    assert await _left(session, series[0].installment_series_id) == (
        [1, 2, 3, 4, 5, 6, 7, 9], {9}, {Decimal("1200.00")},
    )

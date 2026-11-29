"""F-003 on PostgreSQL, where foreign keys and unique keys are enforced (#9). Synthetic data.

Two requests marking the same transaction at once keep one exclusion row; deleting a transaction
or a category takes its exclusion with it; a second settings row for a workspace is refused.
"""

import asyncio
import uuid
from datetime import date

import pytest
import pytest_asyncio
from sqlalchemy import delete, func, select
from sqlalchemy.exc import IntegrityError

from app.fork import discretionary_estimate_service as service
from app.fork.discretionary_estimate_schemas import ForecastSettingsUpdate
from app.fork.models import ForecastCategoryExclusion, ForecastSettings, ForecastTransactionExclusion
from app.models.category import Category
from app.models.transaction import Transaction
from tests.fork import _budget_data as data
from tests.fork import _estimate_data as ex

pytestmark = pytest.mark.asyncio


@pytest_asyncio.fixture
async def session(postgres_sessions):
    async with postgres_sessions() as session:
        yield session
        await session.rollback()


@pytest.fixture
def clean_db(postgres_sessions):
    """Each test starts in a fresh per-test PostgreSQL schema."""


async def _count(session, model):
    return await session.scalar(select(func.count()).select_from(model))


async def test_concurrent_marks_keep_one_row(session, postgres_sessions, test_user, test_workspace, monkeypatch):
    account = await data.account(session, test_user, test_workspace)
    tx = await data.txn(session, test_user, test_workspace, account, "5200", date(2026, 8, 14))
    barrier = asyncio.Barrier(2)
    real_check = service._workspace_transaction

    async def gated(run_session, workspace_id, transaction_id):
        # Both requests pass the "already marked?" read before either inserts.
        found = await real_check(run_session, workspace_id, transaction_id)
        await barrier.wait()
        return found

    async def mark():
        async with postgres_sessions() as run_session:
            return await service.set_transaction_exclusion(run_session, test_workspace.id, tx.id, True)

    monkeypatch.setattr(service, "_workspace_transaction", gated)
    results = await asyncio.wait_for(asyncio.gather(mark(), mark()), timeout=30)
    assert results == [True, True]
    assert await _count(session, ForecastTransactionExclusion) == 1


async def test_two_first_saves_at_once_both_apply(session, postgres_sessions, test_user, test_workspace, monkeypatch):
    """Neither save finds a settings row; the loser of the insert retries under the winner's row lock."""
    events = await data.category(session, test_user, test_workspace, "Events")
    travel = await data.category(session, test_user, test_workspace, "Travel")
    barrier = asyncio.Barrier(2)
    calls = 0
    real_write = service._write_settings

    async def gated(*args):
        nonlocal calls
        calls += 1
        if calls <= 2:
            await barrier.wait()
        await real_write(*args)

    async def save(update):
        async with postgres_sessions() as run_session:
            return await service.update_settings(run_session, test_workspace.id, update, "BRL")

    monkeypatch.setattr(service, "_write_settings", gated)
    await asyncio.wait_for(asyncio.gather(
        save(ForecastSettingsUpdate(method="median", excluded_category_ids=[events.id])),
        save(ForecastSettingsUpdate(lookback_months=12, excluded_category_ids=[events.id, travel.id])),
    ), timeout=30)
    assert calls == 3
    assert await _count(session, ForecastSettings) == 1
    row = await session.scalar(select(ForecastSettings))
    assert (row.method, row.lookback_months) == ("median", 12)
    assert await _count(session, ForecastCategoryExclusion) in (1, 2)


async def test_unique_keys_refuse_duplicates(session, test_user, test_workspace):
    ws_id = test_workspace.id  # a rollback below expires the fixture objects
    category = await data.category(session, test_user, test_workspace, "Events")
    category_id = category.id
    await ex.settings(session, test_workspace)
    session.add(ForecastSettings(id=uuid.uuid4(), workspace_id=ws_id, method="mean", lookback_months=6))
    with pytest.raises(IntegrityError):
        await session.flush()
    await session.rollback()
    for _ in range(2):
        session.add(ForecastCategoryExclusion(id=uuid.uuid4(), workspace_id=ws_id, category_id=category_id))
    with pytest.raises(IntegrityError):
        await session.flush()


async def test_settings_checks_refuse_bad_values(session, test_workspace):
    ws_id = test_workspace.id
    session.add(ForecastSettings(id=uuid.uuid4(), workspace_id=ws_id, method="mode", lookback_months=6))
    with pytest.raises(IntegrityError):
        await session.flush()
    await session.rollback()
    session.add(ForecastSettings(id=uuid.uuid4(), workspace_id=ws_id, method="mean", lookback_months=25))
    with pytest.raises(IntegrityError):
        await session.flush()


async def test_deleting_a_transaction_or_category_takes_its_exclusion(session, test_user, test_workspace):
    example = await ex.example(session, test_user, test_workspace)
    await ex.exclude_transaction(session, test_workspace, example.catering)
    await ex.exclude_category(session, test_workspace, example.events)
    catering_id, events_id = example.catering.id, example.events.id

    await session.execute(delete(Transaction).where(Transaction.id == catering_id))
    await session.commit()
    assert await _count(session, ForecastTransactionExclusion) == 0

    await session.execute(delete(Category).where(Category.id == events_id))
    await session.commit()
    assert await _count(session, ForecastCategoryExclusion) == 0
    settings = await service.load_settings(session, test_workspace.id)
    assert settings.excluded_category_ids == set()

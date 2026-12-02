"""#28 on real PostgreSQL: two applies of the same purchase at once make one series, and a row changed while an
apply waits on it refuses the apply with nothing written. Two real sessions each; synthetic data."""

import asyncio
import uuid
from datetime import date
from decimal import Decimal

import pytest
import pytest_asyncio
from sqlalchemy import func, select

import mcp_server.tools  # noqa: F401
from app.fork import installment_recognition as recognition
from app.fork.models import RecognizedInstallmentSeries
from app.models.transaction import Transaction
from tests.fork._delete_data import card

pytestmark = pytest.mark.asyncio


@pytest_asyncio.fixture
async def session(postgres_sessions):
    async with postgres_sessions() as session:
        yield session
        await session.rollback()


@pytest.fixture
def clean_db(postgres_sessions):
    """Each test starts in a fresh per-test PostgreSQL schema."""


async def _store(session, user, ws) -> list[uuid.UUID]:
    acc = await card(session, user, ws)
    rows = [
        Transaction(
            id=uuid.uuid4(), user_id=user.id, workspace_id=ws.id, account_id=acc.id,
            description=f"Synthetic Store PARC 0{n}/10", amount=Decimal("45.00"), currency="BRL",
            date=date(2025, 2 + n, 8), type="debit", source="ofx", status="posted",
        )
        for n in (3, 4, 5)
    ]
    session.add_all(rows)
    await session.commit()
    return [row.id for row in rows]


async def _state(session, ids):
    result = await session.execute(
        select(Transaction.installment_number, Transaction.total_installments, Transaction.installment_series_id)
        .where(Transaction.id.in_(ids))
        .order_by(Transaction.date)
        .execution_options(populate_existing=True)
    )
    return [tuple(row) for row in result.all()]


async def test_two_applies_at_once_make_one_series(session, postgres_sessions, test_user, test_workspace):
    ids = await _store(session, test_user, test_workspace)
    ws_id = test_workspace.id

    async def apply():
        async with postgres_sessions() as run:
            try:
                return await recognition.apply(run, ws_id, ids)
            except ValueError as exc:
                return {"error": str(exc)}

    outs = await asyncio.wait_for(asyncio.gather(apply(), apply()), timeout=30)

    applied = [out for out in outs if out.get("applied")]
    assert len(applied) == 1 and [out.get("error") for out in outs if "error" in out] == [recognition.CHANGED]
    series = uuid.UUID(applied[0]["series_id"])
    assert await _state(session, ids) == [(3, 10, series), (4, 10, series), (5, 10, series)]
    assert await session.scalar(select(func.count()).select_from(RecognizedInstallmentSeries)) == 1


async def test_a_row_changed_while_the_apply_waits_refuses_it(session, postgres_sessions, test_user, test_workspace):
    ids = await _store(session, test_user, test_workspace)
    ws_id = test_workspace.id
    locked = asyncio.Event()

    async def renumber_one():
        async with postgres_sessions() as run:
            row = (await run.execute(select(Transaction).where(Transaction.id == ids[1]).with_for_update())).scalar_one()
            row.description = "Synthetic Store PARC 04/12"
            await run.flush()
            locked.set()
            await asyncio.sleep(0.5)  # the apply is now waiting on this row
            await run.commit()

    async def apply():
        await locked.wait()
        async with postgres_sessions() as run:
            try:
                return await recognition.apply(run, ws_id, ids)
            except ValueError as exc:
                return {"error": str(exc)}

    _, out = await asyncio.wait_for(asyncio.gather(renumber_one(), apply()), timeout=30)

    assert out == {"error": recognition.CHANGED}
    assert await _state(session, ids) == [(None, None, None)] * 3
    assert await session.scalar(select(func.count()).select_from(RecognizedInstallmentSeries)) == 0

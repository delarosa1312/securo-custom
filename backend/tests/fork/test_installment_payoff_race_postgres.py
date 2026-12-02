"""#27 on real PostgreSQL: two payoffs of one purchase from two parcels at once record the rest once, and a group
split follows the amount paid. Two real sessions; synthetic data."""

import asyncio
import uuid
from datetime import timedelta
from decimal import Decimal

import pytest
import pytest_asyncio
from sqlalchemy import func, select

from app.core.app_clock import app_today
from app.fork import installment_payoff as payoff
from app.models.group import Group, GroupMember
from app.models.transaction import Transaction
from app.models.transaction_split import TransactionSplit
from app.schemas.transaction_split import TransactionSplitInput, TransactionSplitsInput
from app.services import split_service
from tests.fork._delete_data import card, purchase

pytestmark = pytest.mark.asyncio
DESK = (("100.00", "posted"),) + (("100.00", "pending"),) * 4


@pytest_asyncio.fixture
async def session(postgres_sessions):
    async with postgres_sessions() as session:
        yield session
        await session.rollback()


@pytest.fixture
def clean_db(postgres_sessions):
    """Each test starts in a fresh per-test PostgreSQL schema."""


async def _desk(session, user, ws):
    acc = await card(session, user, ws)
    return await purchase(session, user, ws, acc, DESK, description="Synthetic Desk", start=app_today() - timedelta(days=20))


async def _left(session, series_id):
    found = await session.execute(
        select(Transaction)
        .where(Transaction.installment_series_id == series_id)
        .order_by(Transaction.installment_number)
        .execution_options(populate_existing=True)
    )
    rows = list(found.scalars().all())
    return [(r.installment_number, r.amount, r.status) for r in rows], {
        (r.total_installments, r.installment_total_amount) for r in rows
    }


async def test_two_payoffs_from_two_parcels_at_once(session, postgres_sessions, test_user, test_workspace, monkeypatch):
    rows = await _desk(session, test_user, test_workspace)
    async with postgres_sessions() as run:
        b_preview = await payoff.preview_payoff(run, test_workspace.id, rows[2].id)
    b_ids = [uuid.UUID(value) for value in b_preview["apply_body"]["transaction_ids"]]

    a_locked = asyncio.Event()
    real_describe = payoff.describe

    async def describe_then_wait(session_, plan):
        out = await real_describe(session_, plan)
        if plan.anchor.id == rows[1].id and not a_locked.is_set():
            a_locked.set()  # A holds the series lock
            await asyncio.sleep(0.5)  # B queues on it
        return out

    monkeypatch.setattr(payoff, "describe", describe_then_wait)

    async def a():
        async with postgres_sessions() as run:
            return await payoff.apply_payoff(
                run, test_workspace.id, test_user.id, rows[1].id,
                paid_on=None, amount=None, transaction_ids=[r.id for r in rows[2:]],
            )

    async def b():
        await a_locked.wait()
        async with postgres_sessions() as run:
            return await payoff.apply_payoff(
                run, test_workspace.id, test_user.id, rows[2].id, paid_on=None, amount=None, transaction_ids=b_ids
            )

    first, second = await asyncio.wait_for(asyncio.gather(a(), b(), return_exceptions=True), timeout=60)
    assert isinstance(first, dict) and first["applied"] is True
    assert first["series_after"]["reads"] == "2 charges totaling 500.00"
    # B waited for A's lock, then found its parcel gone.
    assert isinstance(second, payoff.PayoffRefused) and str(second) == "Transaction not found"
    assert await _left(session, rows[0].installment_series_id) == (
        [(1, Decimal("100.00"), "posted"), (2, Decimal("400.00"), "posted")], {(2, Decimal("500.00"))},
    )


async def test_a_group_split_follows_the_amount_paid(session, test_user, test_workspace):
    rows = await _desk(session, test_user, test_workspace)
    group = Group(id=uuid.uuid4(), user_id=test_user.id, workspace_id=test_workspace.id, name="Synthetic Roomies",
                  kind="expense", default_currency="BRL")
    me = GroupMember(id=uuid.uuid4(), group_id=group.id, workspace_id=test_workspace.id, name="Me", is_self=True)
    alex = GroupMember(id=uuid.uuid4(), group_id=group.id, workspace_id=test_workspace.id, name="Synthetic Alex")
    session.add_all([group, me, alex])
    await session.commit()
    equal = TransactionSplitsInput(share_type="equal", splits=[
        TransactionSplitInput(group_member_id=me.id), TransactionSplitInput(group_member_id=alex.id),
    ])
    for row in rows:
        await split_service.replace_splits(session, row, equal, test_user.id)
    await session.commit()

    await payoff.apply_payoff(
        session, test_workspace.id, test_user.id, rows[1].id, paid_on=None, amount=None,
        transaction_ids=[r.id for r in rows[2:]],
    )
    owed = await session.scalar(
        select(func.sum(TransactionSplit.share_amount)).where(TransactionSplit.group_member_id == alex.id)
    )
    assert owed == Decimal("250.00")

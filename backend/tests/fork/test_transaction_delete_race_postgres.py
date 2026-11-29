"""#33 on real PostgreSQL: a cancellation never deletes a parcel posted while it runs, and two cancellations of the
same purchase at once leave the purchase as one would. Two real sessions each; synthetic data.
"""

import asyncio
import uuid
from datetime import date
from decimal import Decimal

import pytest
import pytest_asyncio
from sqlalchemy import select

import mcp_server.tools  # noqa: F401
from app.fork import transaction_delete
from app.models.transaction import Transaction
from mcp_server.auth import CallContext
from mcp_server.registry import REGISTRY
from tests.fork._delete_data import card, purchase
from tests.fork._transfer_data import account

pytestmark = pytest.mark.asyncio
CANCEL = REGISTRY["propose_cancel_installments"].handler
DELETE = REGISTRY["propose_delete_transaction"].handler


@pytest_asyncio.fixture
async def session(postgres_sessions):
    async with postgres_sessions() as session:
        yield session
        await session.rollback()


@pytest.fixture
def clean_db(postgres_sessions):
    """Each test starts in a fresh per-test PostgreSQL schema."""


def _ext(user) -> CallContext:
    return CallContext(user_id=user.id, conversation_id=uuid.uuid4(), external=True)


async def _left(session, series_id):
    result = await session.execute(
        select(Transaction)
        .where(Transaction.installment_series_id == series_id)
        .order_by(Transaction.installment_number)
        .execution_options(populate_existing=True)
    )
    rows = list(result.scalars().all())
    return (
        [(r.installment_number, r.status) for r in rows],
        {r.total_installments for r in rows},
        {r.installment_total_amount for r in rows},
    )


async def test_a_parcel_posted_during_the_cancellation_is_kept(session, postgres_sessions, test_user, test_workspace):
    acc = await card(session, test_user, test_workspace)
    rows = await purchase(session, test_user, test_workspace, acc)
    locked = asyncio.Event()

    async def post_parcel_three():
        async with postgres_sessions() as run:
            row = (
                await run.execute(select(Transaction).where(Transaction.id == rows[2].id).with_for_update())
            ).scalar_one()
            row.status = "posted"
            await run.flush()
            locked.set()
            await asyncio.sleep(0.5)  # the cancellation is now waiting on this row
            await run.commit()

    async def cancel_from_three():
        await locked.wait()
        async with postgres_sessions() as run:
            return await CANCEL(session=run, ctx=_ext(test_user), transaction_id=str(rows[2].id), apply=True)

    _, out = await asyncio.wait_for(asyncio.gather(post_parcel_three(), cancel_from_three()), timeout=30)

    assert out["applied"] is True
    assert out["deleted_ids"] == [str(rows[3].id)]
    # The response is what was done, not what the preview in the same call expected.
    assert out["amount_cancelled"] == 74.90
    assert [item["parcel"] for item in out["deleted"]] == ["4/4"]
    assert out["series_after"] == [{"parcels": 3, "total": 224.97, "reads": "3 charges totaling 224.97", "numbers": [1, 2, 3]}]
    assert await _left(session, rows[0].installment_series_id) == (
        [(1, "posted"), (2, "posted"), (3, "posted")], {3}, {Decimal("224.97")},
    )


async def test_two_cancellations_at_once(session, postgres_sessions, test_user, test_workspace):
    acc = await card(session, test_user, test_workspace)
    rows = await purchase(session, test_user, test_workspace, acc)

    async def cancel():
        async with postgres_sessions() as run:
            return await CANCEL(session=run, ctx=_ext(test_user), transaction_id=str(rows[2].id), apply=True)

    outs = await asyncio.wait_for(asyncio.gather(cancel(), cancel()), timeout=30)

    applied = [out for out in outs if out.get("applied")]
    refused = [out for out in outs if "error" in out]
    assert len(applied) == 1 and len(refused) == 1
    assert applied[0]["deleted_ids"] == sorted([str(rows[2].id), str(rows[3].id)])
    assert refused[0]["error"] == "Transaction not found" or refused[0]["error"].startswith("No parcel still to come")
    assert await _left(session, rows[0].installment_series_id) == (
        [(1, "posted"), (2, "posted")], {2}, {Decimal("150.07")},
    )


async def test_a_transfer_linked_after_the_preview_loses_both_legs(
    session, postgres_sessions, test_user, test_workspace, monkeypatch
):
    """Upstream's delete must see the pair id another request wrote after the preview read the row."""
    checking = await account(session, test_user, test_workspace, "Checking")
    savings = await account(session, test_user, test_workspace, "Savings")
    legs = [
        Transaction(
            id=uuid.uuid4(), user_id=test_user.id, workspace_id=test_workspace.id, account_id=acc.id,
            description="Synthetic move", amount=Decimal("80.00"), currency="BRL", date=date.today(),
            type=kind, source="manual", status="posted",
        )
        for acc, kind in ((checking, "debit"), (savings, "credit"))
    ]
    session.add_all(legs)
    await session.commit()
    real = transaction_delete.plan_delete

    async def plan_then_link(*args, **kwargs):
        plan = await real(*args, **kwargs)
        async with postgres_sessions() as other:
            pair = uuid.uuid4()
            for leg in legs:
                row = await other.get(Transaction, leg.id)
                row.transfer_pair_id = pair
            await other.commit()
        return plan

    monkeypatch.setattr(transaction_delete, "plan_delete", plan_then_link)
    async with postgres_sessions() as run:
        out = await DELETE(session=run, ctx=_ext(test_user), transaction_id=str(legs[0].id), apply=True)
    assert out["applied"] is True
    left = await session.execute(
        select(Transaction.id).where(Transaction.id.in_([leg.id for leg in legs]))
    )
    assert list(left.scalars().all()) == []

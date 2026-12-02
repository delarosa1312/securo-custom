"""#87 (review H): MCP creates a pending future row in one call, as REST does; left out, it is posted. Synthetic."""

import uuid
from datetime import timedelta
from decimal import Decimal

import pytest
import pytest_asyncio
from sqlalchemy import func, select

import mcp_server.tools  # noqa: F401
from app.core.app_clock import app_today
from app.models.transaction import Transaction
from mcp_server.auth import CallContext
from mcp_server.registry import REGISTRY
from tests.fork._transfer_data import account

CREATE = REGISTRY["propose_create_transaction"].handler


@pytest_asyncio.fixture
async def ext(test_user) -> CallContext:
    return CallContext(user_id=test_user.id, conversation_id=uuid.uuid4(), external=True)


async def _available(client, headers) -> Decimal:
    got = await client.get("/api/accounts/available-balance", headers=headers)
    assert got.status_code == 200, got.text
    return Decimal(str(got.json()["total_primary"]))


async def _count(session, acc) -> int:
    return await session.scalar(select(func.count()).select_from(Transaction).where(Transaction.account_id == acc.id))


@pytest.mark.asyncio
async def test_pending_future_row_in_one_call_matches_rest(client, auth_headers, session, test_user, test_workspace, ext):
    acc = await account(session, test_user, test_workspace, "Synthetic Checking", opening="1000.00")
    await session.commit()
    when = (app_today() + timedelta(days=30)).isoformat()
    args = dict(description="Synthetic future bill", amount=80.0, type="debit", account_id=str(acc.id), date=when,
                status="pending")
    rows_before = await _count(session, acc)

    preview = await CREATE(session=session, ctx=ext, **args)
    assert "applied" not in preview and "error" not in preview
    assert (preview["proposed"]["status"], preview["proposed"]["is_paid"]) == ("pending", False)
    assert await _count(session, acc) == rows_before  # a preview writes nothing

    applied = await CREATE(session=session, ctx=ext, apply=True, **args)
    assert applied["applied"] is True, applied
    row = await session.get(Transaction, uuid.UUID(applied["id"]))
    await session.refresh(row)
    assert (row.status, row.is_paid, row.amount, row.date.isoformat()) == ("pending", False, Decimal("80.00"), when)
    assert await _available(client, auth_headers) == Decimal("1000.00")

    # Dated today, a pending row stays out of the available balance; posted, it counts (review finding 5).
    today = dict(args, date=app_today().isoformat(), description="Synthetic bill due today")
    assert (await CREATE(session=session, ctx=ext, apply=True, **today))["applied"] is True
    assert await _available(client, auth_headers) == Decimal("1000.00")
    posted = dict(today, status="posted", description="Synthetic bill paid today")
    assert (await CREATE(session=session, ctx=ext, apply=True, **posted))["applied"] is True
    assert await _available(client, auth_headers) == Decimal("920.00")

    # REST parity: the same body over POST /api/transactions stores the same row.
    rest = await client.post("/api/transactions", headers=auth_headers, json={
        "description": "Synthetic future bill REST", "amount": "80.00", "type": "debit", "account_id": str(acc.id),
        "date": when, "status": "pending",
    })
    assert rest.status_code == 201, rest.text
    assert (rest.json()["status"], rest.json()["is_paid"]) == (row.status, row.is_paid)


@pytest.mark.asyncio
async def test_left_out_is_posted_and_is_paid_is_passed(client, auth_headers, session, test_user, test_workspace, ext):
    acc = await account(session, test_user, test_workspace, "Synthetic Checking", opening="1000.00")
    await session.commit()
    plain = await CREATE(session=session, ctx=ext, apply=True, description="Synthetic lunch", amount=25.0,
                         type="debit", account_id=str(acc.id))
    assert (plain["proposed"]["status"], plain["proposed"]["is_paid"]) == ("posted", False)
    row = await session.get(Transaction, uuid.UUID(plain["id"]))
    await session.refresh(row)
    assert (row.status, row.is_paid) == ("posted", False)
    assert await _available(client, auth_headers) == Decimal("975.00")

    paid = await CREATE(session=session, ctx=ext, apply=True, description="Synthetic paid bill", amount=10.0,
                        type="debit", account_id=str(acc.id), status="pending", is_paid=True)
    assert paid["proposed"]["is_paid"] is True
    row = await session.get(Transaction, uuid.UUID(paid["id"]))
    await session.refresh(row)
    assert (row.status, row.is_paid) == ("pending", True)


@pytest.mark.asyncio
async def test_refusals_and_no_write_without_a_writer(session, test_user, test_workspace, ext):
    acc = await account(session, test_user, test_workspace, "Synthetic Checking", opening="1000.00")
    await session.commit()
    args = dict(description="Synthetic bill", amount=80.0, type="debit", account_id=str(acc.id), status="pending")
    assert "status" in (await CREATE(session=session, ctx=ext, **{**args, "status": "scheduled"}))["error"]
    before = await _count(session, acc)
    internal = CallContext(user_id=test_user.id, conversation_id=uuid.uuid4())
    viewer = CallContext(user_id=test_user.id, conversation_id=uuid.uuid4(), external=True, role="viewer")
    for ctx in (internal, viewer):
        assert "applied" not in await CREATE(session=session, ctx=ctx, apply=True, **args)
    assert await _count(session, acc) == before

    # A stale preview: the same row recorded after the preview is refused on apply.
    preview = await CREATE(session=session, ctx=ext, **args)
    assert "already_recorded" not in preview
    assert (await CREATE(session=session, ctx=ext, apply=True, **args))["applied"] is True
    again = await CREATE(session=session, ctx=ext, apply=True, **args)
    assert "Already recorded" in again["error"] and len(again["already_recorded"]) == 1
    assert await _count(session, acc) == before + 1

"""#87 (review I): `auto_generate` on the MCP recurring tools, plain and transfer, as REST has it; REST create refuses
an unknown frequency instead of running it monthly. Synthetic."""

import uuid

import pytest
import pytest_asyncio
from sqlalchemy import func, select

import mcp_server.tools  # noqa: F401
from app.models.recurring_transaction import RecurringTransaction
from mcp_server.auth import CallContext
from mcp_server.registry import REGISTRY
from tests.fork._transfer_data import account, next_month_day, transfer_schedule


def _call(name):
    return REGISTRY[name].handler


@pytest_asyncio.fixture
async def ext(test_user) -> CallContext:
    return CallContext(user_id=test_user.id, conversation_id=uuid.uuid4(), external=True)


async def _count(session, ws) -> int:
    return await session.scalar(
        select(func.count()).select_from(RecurringTransaction).where(RecurringTransaction.workspace_id == ws.id)
    )


async def _stored(session, rec_id) -> RecurringTransaction:
    rec = await session.get(RecurringTransaction, uuid.UUID(rec_id))
    await session.refresh(rec)
    return rec


@pytest.mark.asyncio
async def test_plain_schedule_auto_generate_create_and_update_match_rest(
    client, auth_headers, session, test_user, test_workspace, ext,
):
    acc = await account(session, test_user, test_workspace, "Synthetic Checking")
    await session.commit()
    args = dict(description="Synthetic power bill", amount=120.0, type="debit", frequency="monthly", day_of_month=10,
                account_id=str(acc.id), start_date=next_month_day(10).isoformat(), auto_generate=False)
    preview = await _call("propose_create_recurring_transaction")(session=session, ctx=ext, **args)
    assert preview["proposed"]["auto_generate"] is False and "applied" not in preview
    assert await _count(session, test_workspace) == 0

    created = await _call("propose_create_recurring_transaction")(session=session, ctx=ext, apply=True, **args)
    assert (await _stored(session, created["id"])).auto_generate is False
    rest = await client.post("/api/recurring-transactions", headers=auth_headers, json={
        "description": "Synthetic power bill REST", "amount": "120.00", "currency": "BRL", "type": "debit",
        "frequency": "monthly", "day_of_month": 10, "start_date": args["start_date"], "account_id": str(acc.id),
        "auto_generate": False,
    })
    assert rest.status_code == 201 and rest.json()["auto_generate"] is False

    default = await _call("propose_create_recurring_transaction")(
        session=session, ctx=ext, apply=True, **{**args, "description": "Synthetic water bill", "auto_generate": True}
    )
    assert (await _stored(session, default["id"])).auto_generate is True

    update = _call("propose_update_recurring_transaction")
    preview = await update(session=session, ctx=ext, recurring_id=created["id"], auto_generate=True)
    assert preview["target"]["auto_generate"] is False and preview["changes"] == {"auto_generate": True}
    assert (await _stored(session, created["id"])).auto_generate is False  # a preview writes nothing
    assert (await update(session=session, ctx=ext, recurring_id=created["id"], auto_generate=True, apply=True))["applied"]
    assert (await _stored(session, created["id"])).auto_generate is True


@pytest.mark.asyncio
async def test_transfer_schedule_auto_generate_create_and_update(session, test_user, test_workspace, ext):
    checking = await account(session, test_user, test_workspace, "Synthetic Checking")
    savings = await account(session, test_user, test_workspace, "Synthetic Savings", type_="savings")
    await session.commit()
    args = dict(description="Synthetic savings plan", amount=200.0, from_account_id=str(checking.id),
                to_account_id=str(savings.id), frequency="monthly", day_of_month=10,
                start_date=next_month_day(10).isoformat(), auto_generate=False)
    preview = await _call("propose_create_recurring_transfer")(session=session, ctx=ext, **args)
    assert preview["proposed"]["auto_generate"] is False and await _count(session, test_workspace) == 0
    created = await _call("propose_create_recurring_transfer")(session=session, ctx=ext, apply=True, **args)
    assert (await _stored(session, created["id"])).auto_generate is False

    update = _call("propose_update_recurring_transfer")
    preview = await update(session=session, ctx=ext, recurring_id=created["id"], auto_generate=True)
    assert preview["target"]["auto_generate"] is False and preview["changes"] == {"auto_generate": True}
    assert (await update(session=session, ctx=ext, recurring_id=created["id"], auto_generate=True, apply=True))["applied"]
    assert (await _stored(session, created["id"])).auto_generate is True


@pytest.mark.asyncio
async def test_unknown_frequency_is_refused_over_rest_and_mcp(client, auth_headers, session, test_user, test_workspace, ext):
    acc = await account(session, test_user, test_workspace, "Synthetic Checking")
    await session.commit()
    created = await client.post("/api/recurring-transactions", headers=auth_headers, json={
        "description": "Synthetic biennial licence", "amount": "100.00", "currency": "BRL", "type": "debit",
        "frequency": "every_other_year", "start_date": "2027-03-15", "account_id": str(acc.id),
    })
    assert created.status_code == 422
    mcp = await _call("propose_create_recurring_transaction")(
        session=session, ctx=ext, apply=True, description="Synthetic biennial licence", amount=100.0, type="debit",
        frequency="every_other_year", account_id=str(acc.id),
    )
    assert "unknown frequency" in mcp["error"]
    assert await _count(session, test_workspace) == 0
    yearly = await client.post("/api/recurring-transactions", headers=auth_headers, json={
        "description": "Synthetic yearly licence", "amount": "100.00", "currency": "BRL", "type": "debit",
        "frequency": "yearly", "start_date": "2027-03-15", "account_id": str(acc.id),
    })
    assert yearly.status_code == 201, yearly.text


@pytest.mark.asyncio
async def test_a_stored_unknown_frequency_is_not_copied_into_a_new_part(
    client, auth_headers, session, test_user, test_workspace,
):
    """A row stored before the Literal keeps running; changing it from a date refuses instead of copying the value."""
    checking = await account(session, test_user, test_workspace, "Synthetic Checking")
    savings = await account(session, test_user, test_workspace, "Synthetic Savings", type_="savings")
    legacy = await transfer_schedule(session, test_user, test_workspace, checking, savings, frequency="every_other_year")
    await session.commit()
    start = legacy.start_date
    changed = await client.post(f"/api/recurring-transactions/{legacy.id}/change-from", headers=auth_headers, json={
        "from_date": start.replace(year=start.year + 1).isoformat(), "changes": {"amount": "250.00"},
    })
    assert changed.status_code in (400, 422), changed.text
    assert await _count(session, test_workspace) == 1


@pytest.mark.asyncio
async def test_switching_generation_on_previews_the_catch_up(session, test_user, test_workspace, ext):
    """The hourly run writes every occurrence already due once generation is on; the preview says so (finding 4)."""
    from datetime import timedelta

    from app.core.app_clock import app_today

    acc = await account(session, test_user, test_workspace, "Synthetic Checking")
    start = app_today() - timedelta(days=21)
    rec = RecurringTransaction(
        id=uuid.uuid4(), user_id=test_user.id, workspace_id=test_workspace.id, account_id=acc.id,
        description="Synthetic weekly class", amount=30, currency="BRL", type="debit", frequency="weekly",
        start_date=start, next_occurrence=start, is_active=True, auto_generate=False,
    )
    session.add(rec)
    await session.commit()
    preview = await _call("propose_update_recurring_transaction")(
        session=session, ctx=ext, recurring_id=str(rec.id), auto_generate=True,
    )
    catch_up = preview["generates_when_switched_on"]
    assert (catch_up["count"], catch_up["total"]) == (4, 120.0)
    assert catch_up["due_dates"][0] == start.isoformat()
    off = await _call("propose_update_recurring_transaction")(
        session=session, ctx=ext, recurring_id=str(rec.id), auto_generate=False,
    )
    assert "generates_when_switched_on" not in off

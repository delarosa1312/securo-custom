"""#36: the MCP update tools can remove a recurring schedule's end date, and leaving the field out keeps it.

Both update tools (upstream's plain schedules, F-004's transfers): set, change, clear, leave unchanged, the
refused combination, and the applied clear matching the screen's PATCH with ``end_date: null``. Synthetic data.
"""

import uuid
from datetime import date
from decimal import Decimal

import pytest
import pytest_asyncio

import mcp_server.tools  # noqa: F401
from app.models.recurring_transaction import RecurringTransaction
from mcp_server.auth import CallContext
from mcp_server.registry import REGISTRY
from tests.fork._transfer_data import account, next_month_day, transfer_schedule

ENDS = date(2027, 6, 30)
LATER = date(2027, 12, 31)
PLAIN = "propose_update_recurring_transaction"
TRANSFER = "propose_update_recurring_transfer"


@pytest_asyncio.fixture
async def ctx(test_user) -> CallContext:
    return CallContext(user_id=test_user.id, conversation_id=uuid.uuid4())


@pytest_asyncio.fixture
async def ext_ctx(test_user) -> CallContext:
    return CallContext(user_id=test_user.id, conversation_id=uuid.uuid4(), external=True)


async def _gym(session, user, ws, *, end=ENDS, description="Synthetic Gym") -> RecurringTransaction:
    checking = await account(session, user, ws, f"Checking {uuid.uuid4().hex[:6]}")
    start = next_month_day(5)
    rec = RecurringTransaction(
        id=uuid.uuid4(), user_id=user.id, workspace_id=ws.id, account_id=checking.id,
        description=description, amount=Decimal("30.00"), currency="BRL", type="debit",
        frequency="monthly", day_of_month=5, start_date=start, next_occurrence=start, end_date=end,
        is_active=True,
    )
    session.add(rec)
    await session.commit()
    return rec


async def _plan(session, user, ws, *, end=ENDS, description="Savings plan") -> RecurringTransaction:
    checking = await account(session, user, ws, f"Checking {uuid.uuid4().hex[:6]}")
    savings = await account(session, user, ws, f"Savings {uuid.uuid4().hex[:6]}", type_="savings")
    rec = await transfer_schedule(session, user, ws, checking, savings, end=end, description=description)
    await session.commit()
    return rec


SCHEDULES = {PLAIN: _gym, TRANSFER: _plan}


async def _stored_end(session, rec_id) -> date | None:
    session.expire_all()
    return (await session.get(RecurringTransaction, rec_id)).end_date


def test_both_tools_advertise_the_flag():
    for name in (PLAIN, TRANSFER):
        field = REGISTRY[name].parameters["properties"]["clear_end_date"]
        assert field["type"] == "boolean" and field["default"] is False


@pytest.mark.asyncio
@pytest.mark.parametrize("tool", [PLAIN, TRANSFER])
@pytest.mark.parametrize(
    ("start_end", "args", "expected_changes", "stored"),
    [
        pytest.param(None, {"end_date": ENDS.isoformat()}, {"end_date": ENDS.isoformat()}, ENDS, id="set"),
        pytest.param(ENDS, {"end_date": LATER.isoformat()}, {"end_date": LATER.isoformat()}, LATER, id="change"),
        pytest.param(ENDS, {"clear_end_date": True}, {"end_date": None}, None, id="clear"),
        pytest.param(ENDS, {"amount": 35}, {"amount": 35.0}, ENDS, id="leave-unchanged"),
        pytest.param(ENDS, {"amount": 35, "clear_end_date": False}, {"amount": 35.0}, ENDS, id="flag-false"),
    ],
)
async def test_end_date_edits(
    session, ctx, ext_ctx, test_user, test_workspace, tool, start_end, args, expected_changes, stored
):
    rec = await SCHEDULES[tool](session, test_user, test_workspace, end=start_end)
    handler = REGISTRY[tool].handler

    preview = await handler(session=session, ctx=ctx, recurring_id=str(rec.id), **args)
    assert "error" not in preview, preview
    assert preview["changes"] == expected_changes
    # The preview shows the end date it replaces, so "2027-06-30 -> none" reads as a removal.
    assert preview["target"]["end_date"] == (start_end.isoformat() if start_end else None)
    assert "applied" not in preview
    assert await _stored_end(session, rec.id) == start_end

    applied = await handler(session=session, ctx=ext_ctx, recurring_id=str(rec.id), apply=True, **args)
    assert applied.get("applied") is True, applied
    assert await _stored_end(session, rec.id) == stored


@pytest.mark.asyncio
@pytest.mark.parametrize("tool", [PLAIN, TRANSFER])
async def test_end_date_and_clear_together_are_refused(session, ext_ctx, test_user, test_workspace, tool):
    rec = await SCHEDULES[tool](session, test_user, test_workspace)
    result = await REGISTRY[tool].handler(
        session=session, ctx=ext_ctx, recurring_id=str(rec.id),
        end_date=LATER.isoformat(), clear_end_date=True, apply=True,
    )
    assert result == {"error": "clear_end_date cannot be combined with end_date"}
    assert await _stored_end(session, rec.id) == ENDS


@pytest.mark.asyncio
@pytest.mark.parametrize("tool", [PLAIN, TRANSFER])
async def test_clear_alone_is_a_change(session, ctx, test_user, test_workspace, tool):
    """Without other fields the flag still counts: no "no changes provided" refusal."""
    rec = await SCHEDULES[tool](session, test_user, test_workspace)
    result = await REGISTRY[tool].handler(session=session, ctx=ctx, recurring_id=str(rec.id), clear_end_date=True)
    assert result["changes"] == {"end_date": None}


@pytest.mark.asyncio
@pytest.mark.parametrize("tool", [PLAIN, TRANSFER])
async def test_clear_without_an_end_date_is_no_change(session, ctx, test_user, test_workspace, tool):
    rec = await SCHEDULES[tool](session, test_user, test_workspace, end=None)
    result = await REGISTRY[tool].handler(session=session, ctx=ctx, recurring_id=str(rec.id), clear_end_date=True)
    assert result == {"error": "no changes provided"}


@pytest.mark.asyncio
@pytest.mark.parametrize("tool", [PLAIN, TRANSFER])
async def test_applied_clear_matches_the_screen(
    client, auth_headers, session, ext_ctx, test_user, test_workspace, tool
):
    """The Recurring edit dialog saves an emptied end date as PATCH end_date: null; MCP lands the same row."""
    by_mcp = await SCHEDULES[tool](session, test_user, test_workspace, description="Through MCP")
    by_screen = await SCHEDULES[tool](session, test_user, test_workspace, description="Through the screen")
    mcp_id, screen_id = by_mcp.id, by_screen.id

    applied = await REGISTRY[tool].handler(
        session=session, ctx=ext_ctx, recurring_id=str(mcp_id), clear_end_date=True, apply=True
    )
    assert applied["applied"] is True
    response = await client.patch(
        f"/api/recurring-transactions/{screen_id}", json={"end_date": None}, headers=auth_headers
    )
    assert response.status_code == 200, response.text

    session.expire_all()
    fields = ("end_date", "next_occurrence", "is_active", "amount", "frequency", "day_of_month")
    mcp_row = await session.get(RecurringTransaction, mcp_id)
    screen_row = await session.get(RecurringTransaction, screen_id)
    assert {f: getattr(mcp_row, f) for f in fields} == {f: getattr(screen_row, f) for f in fields}
    assert mcp_row.end_date is None


@pytest.mark.asyncio
async def test_other_workspace_schedule_is_not_found(session, ext_ctx, test_user, test_workspace):
    from app.models.workspace import Workspace

    other_ws = Workspace(id=uuid.uuid4(), name="Other synthetic", created_by_user_id=test_user.id)
    session.add(other_ws)
    await session.flush()
    rec = await _gym(session, test_user, other_ws)
    result = await REGISTRY[PLAIN].handler(
        session=session, ctx=ext_ctx, recurring_id=str(rec.id), clear_end_date=True, apply=True
    )
    assert result == {"error": "recurring transaction not found"}
    assert await _stored_end(session, rec.id) == ENDS

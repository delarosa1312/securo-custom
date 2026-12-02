"""#23: the occurrences of a split series list every part, each with its own part's id and amount, and Skip,
Undo skip and Edit act on that part, through REST and MCP. A series never split lists exactly as before.
Synthetic data; dates relative to today (the issue's Rent example)."""

import uuid
from datetime import timedelta
from decimal import Decimal

import pytest
import pytest_asyncio

import mcp_server.tools  # noqa: F401
from app.core.app_clock import app_today
from app.fork import recurring_lifecycle as lifecycle
from app.fork import recurring_series as series
from app.schemas.recurring_transaction import RecurringTransactionUpdate
from mcp_server.auth import CallContext
from mcp_server.registry import REGISTRY
from tests.fork._lifecycle_data import ledger, month_day, other_workspace, schedule
from tests.fork._transfer_data import account


@pytest_asyncio.fixture
async def ext_ctx(test_user) -> CallContext:
    return CallContext(user_id=test_user.id, conversation_id=uuid.uuid4(), external=True)


async def _split_rent(session, user, ws):
    """Rent 1,500.00 monthly on the 10th; the first one skipped by mistake; 1,600.00 from the second one on."""
    checking = await account(session, user, ws, "Checking")
    first = month_day(1, 10)
    rent = await schedule(session, user, ws, checking, start=first, description="Synthetic Rent")
    await session.commit()
    await lifecycle.skip(session, ws.id, rent.id, first)
    await session.commit()
    result = await series.change_from(
        session, ws.id, rent.id, month_day(2, 10),
        RecurringTransactionUpdate.model_validate({"amount": "1600.00"}), preview=False,
    )
    await session.commit()
    assert result.schedule is not None
    return rent.id, result.schedule.id, first


def _by_date(items):
    return {item["nominal_date"]: item for item in items}


@pytest.mark.asyncio
async def test_rest_lists_every_part_from_either_part(client, auth_headers, session, test_user, test_workspace):
    earlier, current, first = await _split_rent(session, test_user, test_workspace)
    from_current = (await client.get(f"/api/recurring-transactions/{current}/occurrences", headers=auth_headers)).json()
    from_earlier = (await client.get(f"/api/recurring-transactions/{earlier}/occurrences", headers=auth_headers)).json()
    assert from_current == from_earlier

    items = _by_date(from_current)
    skipped = items[first.isoformat()]
    assert (skipped["recurring_id"], skipped["state"], Decimal(skipped["amount"])) == (str(earlier), "skipped", Decimal("1500.00"))
    later = items[month_day(2, 10).isoformat()]
    assert (later["recurring_id"], later["state"], Decimal(later["amount"])) == (str(current), "scheduled", Decimal("1600.00"))
    dates = [item["nominal_date"] for item in from_current]
    assert dates == sorted(dates) and len(dates) == len(set(dates))


@pytest.mark.asyncio
async def test_rest_undo_skip_and_edit_on_the_earlier_part(client, auth_headers, session, test_user, test_workspace):
    earlier, current, first = await _split_rent(session, test_user, test_workspace)
    undo = await client.delete(f"/api/recurring-transactions/{earlier}/occurrences/{first}/skip", headers=auth_headers)
    assert undo.status_code == 204, undo.text
    assert await ledger(session, earlier) == {}
    items = _by_date((await client.get(f"/api/recurring-transactions/{current}/occurrences", headers=auth_headers)).json())
    assert items[first.isoformat()]["state"] == "scheduled"

    edited = await client.post(
        f"/api/recurring-transactions/{earlier}/occurrences/{first}/record", headers=auth_headers,
        json={"amount": "1520.00"},
    )
    assert edited.status_code == 201, edited.text
    items = _by_date((await client.get(f"/api/recurring-transactions/{current}/occurrences", headers=auth_headers)).json())
    assert (items[first.isoformat()]["state"], Decimal(items[first.isoformat()]["amount"])) == ("edited", Decimal("1520.00"))


@pytest.mark.asyncio
async def test_never_split_lists_as_before(client, auth_headers, session, test_user, test_workspace):
    checking = await account(session, test_user, test_workspace, "Checking")
    rent = await schedule(session, test_user, test_workspace, checking, start=month_day(1, 10), description="Synthetic Rent")
    await session.commit()
    listed = (await client.get(f"/api/recurring-transactions/{rent.id}/occurrences", headers=auth_headers)).json()
    today = app_today()
    direct = await lifecycle.list_occurrences(
        session, rent, today - timedelta(days=92), today + timedelta(days=367), today
    )
    assert [(i["recurring_id"], i["nominal_date"], i["state"]) for i in listed] == [
        (str(o.recurring_id), o.nominal_date.isoformat(), o.state) for o in direct
    ]
    mcp = await REGISTRY["list_recurring_occurrences"].handler(
        session=session, ctx=CallContext(user_id=test_user.id, conversation_id=uuid.uuid4()), recurring_id=str(rent.id)
    )
    assert "parts" not in mcp and len(mcp["items"]) == len(listed)


@pytest.mark.asyncio
async def test_mcp_lists_parts_and_acts_on_the_earlier_one(session, ext_ctx, test_user, test_workspace):
    earlier, current, first = await _split_rent(session, test_user, test_workspace)
    listed = await REGISTRY["list_recurring_occurrences"].handler(session=session, ctx=ext_ctx, recurring_id=str(current))
    assert [part["id"] for part in listed["parts"]] == [str(earlier), str(current)]
    assert [part["start_date"] for part in listed["parts"]] == [first.isoformat(), month_day(2, 10).isoformat()]
    item = _by_date(listed["items"])[first.isoformat()]
    assert (item["recurring_id"], item["state"], item["amount"]) == (str(earlier), "skipped", 1500.0)

    undo = await REGISTRY["propose_skip_occurrence"].handler(
        session=session, ctx=ext_ctx, recurring_id=item["recurring_id"], nominal_date=item["nominal_date"],
        undo=True, apply=True,
    )
    assert undo.get("applied") is True, undo
    after = await REGISTRY["list_recurring_occurrences"].handler(session=session, ctx=ext_ctx, recurring_id=str(current))
    assert _by_date(after["items"])[first.isoformat()]["state"] == "scheduled"


@pytest.mark.asyncio
async def test_other_workspace_series_is_not_found(client, auth_headers, session, test_user, test_workspace, ext_ctx):
    other = await other_workspace(session, test_user)
    _, current, _ = await _split_rent(session, test_user, other)
    rest = await client.get(f"/api/recurring-transactions/{current}/occurrences", headers=auth_headers)
    assert rest.status_code == 404
    mcp = await REGISTRY["list_recurring_occurrences"].handler(session=session, ctx=ext_ctx, recurring_id=str(current))
    assert mcp == {"error": lifecycle.NOT_FOUND}


# --- edges (review) -------------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_three_parts_list_in_date_order_from_any_part(client, auth_headers, session, test_user, test_workspace):
    first, second, _ = await _split_rent(session, test_user, test_workspace)
    third = await series.change_from(
        session, test_workspace.id, second, month_day(4, 10),
        RecurringTransactionUpdate.model_validate({"amount": "1700.00"}), preview=False,
    )
    assert third.schedule is not None
    third_id = third.schedule.id
    await session.commit()
    listings = [
        (await client.get(f"/api/recurring-transactions/{rec_id}/occurrences", headers=auth_headers)).json()
        for rec_id in (first, second, third_id)
    ]
    assert listings[0] == listings[1] == listings[2]
    by_date = _by_date(listings[0])
    assert by_date[month_day(3, 10).isoformat()]["recurring_id"] == str(second)
    assert (by_date[month_day(4, 10).isoformat()]["recurring_id"], Decimal(by_date[month_day(4, 10).isoformat()]["amount"])) == (
        str(third_id), Decimal("1700.00")
    )
    dates = [item["nominal_date"] for item in listings[0]]
    assert dates == sorted(dates) and len(dates) == len(set(dates))


@pytest.mark.asyncio
async def test_the_cap_keeps_the_earliest_across_parts(client, auth_headers, session, test_user, test_workspace):
    checking = await account(session, test_user, test_workspace, "Checking")
    start = month_day(1, 1)
    gym = await schedule(
        session, test_user, test_workspace, checking, start=start, frequency="weekly", amount="30.00",
        description="Synthetic Gym",
    )
    gym_id, ws_id = gym.id, test_workspace.id
    await session.commit()
    result = await series.change_from(
        session, ws_id, gym_id, start + timedelta(weeks=8),
        RecurringTransactionUpdate.model_validate({"amount": "35.00"}), preview=False,
    )
    assert result.schedule is not None
    await session.commit()
    listed = (await client.get(
        f"/api/recurring-transactions/{gym_id}/occurrences",
        params={"from": start.isoformat(), "to": (start + timedelta(weeks=100)).isoformat()}, headers=auth_headers,
    )).json()
    assert len(listed) == lifecycle.MAX_LISTED
    assert [item["nominal_date"] for item in listed] == [
        (start + timedelta(weeks=week)).isoformat() for week in range(lifecycle.MAX_LISTED)
    ]
    assert {item["recurring_id"] for item in listed[:8]} == {str(gym_id)}
    assert {item["recurring_id"] for item in listed[8:]} == {str(result.schedule.id)}


@pytest.mark.asyncio
async def test_a_window_after_the_split_lists_only_the_later_part(client, auth_headers, session, test_user, test_workspace):
    earlier, current, _ = await _split_rent(session, test_user, test_workspace)
    listed = (await client.get(
        f"/api/recurring-transactions/{earlier}/occurrences",
        params={"from": month_day(2, 10).isoformat(), "to": month_day(5, 1).isoformat()}, headers=auth_headers,
    )).json()
    assert {item["recurring_id"] for item in listed} == {str(current)}


@pytest.mark.asyncio
async def test_a_deleted_series_still_lists_every_part(client, auth_headers, session, test_user, test_workspace):
    earlier, current, first = await _split_rent(session, test_user, test_workspace)
    trashed = await client.post(f"/api/recurring-transactions/{current}/trash", json={}, headers=auth_headers)
    assert trashed.status_code == 200, trashed.text
    listed = (await client.get(f"/api/recurring-transactions/{current}/occurrences", headers=auth_headers)).json()
    assert {item["recurring_id"] for item in listed} == {str(earlier), str(current)}
    assert _by_date(listed)[first.isoformat()]["state"] == "skipped"

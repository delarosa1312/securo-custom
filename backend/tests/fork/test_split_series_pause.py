"""#70: pause, resume and end act on the whole series changed from a date.

"Synthetic Rent" 1,500.00 monthly on the 10th from next month (M+1); 1,600.00 from M+3 on. Parts: earlier
(1,500, M+1 to M+3 day 9) and later (1,600 from M+3 day 10). Synthetic data; dates relative to today.
"""

import uuid
from datetime import timedelta
from decimal import Decimal

import pytest
import pytest_asyncio

import mcp_server.tools  # noqa: F401
from app.core.app_clock import app_today
from app.fork import recurring_series as series
from app.models.recurring_transaction import RecurringTransaction
from app.schemas.recurring_transaction import RecurringTransactionUpdate
from app.services import recurring_transaction_service
from app.services.cashflow_forecast_service import generate_cashflow_forecast
from mcp_server.auth import CallContext
from mcp_server.registry import REGISTRY
from tests.fork._lifecycle_data import linked_rows, month_day, schedule
from tests.fork._transfer_data import account, transfer_schedule


@pytest_asyncio.fixture
async def ext_ctx(test_user) -> CallContext:
    return CallContext(user_id=test_user.id, conversation_id=uuid.uuid4(), external=True)


async def _split(session, user, ws, *, start=None, transfer=False):
    checking = await account(session, user, ws, f"Checking {uuid.uuid4().hex[:6]}", opening="10000.00")
    start = start or month_day(1, 10)
    if transfer:
        savings = await account(session, user, ws, f"Savings {uuid.uuid4().hex[:6]}", type_="savings")
        rec = await transfer_schedule(
            session, user, ws, checking, savings, amount="1500.00", start=start, description="Synthetic Rent"
        )
    else:
        rec = await schedule(session, user, ws, checking, start=start, description="Synthetic Rent")
    await session.commit()
    result = await series.change_from(
        session, ws.id, rec.id, month_day(3, 10),
        RecurringTransactionUpdate.model_validate({"amount": "1600.00"}), preview=False,
    )
    await session.commit()
    assert result.schedule is not None
    return rec.id, result.schedule.id


async def _rent_events(session, ws, until):
    """Rent outflows of the predictive forecast from today through ``until``, as (amount) strings."""
    session.expunge_all()
    f = await generate_cashflow_forecast(
        session, ws.id, horizon_days=(until - app_today()).days, include_discretionary_burn=False
    )
    return [e.split()[0] for p in f.daily_trajectory for e in p.events if "Synthetic Rent" in e]


async def _flags(session, *ids):
    session.expunge_all()
    rows = [await session.get(RecurringTransaction, i) for i in ids]
    return [(r.is_active, r.end_date) for r in rows]


async def _patch(client, headers, rec_id, active):
    r = await client.patch(f"/api/recurring-transactions/{rec_id}", json={"is_active": active}, headers=headers)
    assert r.status_code == 200, r.text
    return r


@pytest.mark.asyncio
async def test_pause_from_the_row_menu_stops_every_part(client, auth_headers, session, test_user, test_workspace):
    earlier, later = await _split(session, test_user, test_workspace)
    assert await _rent_events(session, test_workspace, month_day(3, 9)) == ["-1500.00", "-1500.00"]

    await _patch(client, auth_headers, later, False)  # the row menu's Pause
    assert [a for a, _ in await _flags(session, earlier, later)] == [False, False]
    assert await _rent_events(session, test_workspace, month_day(5, 20)) == []
    written = await recurring_transaction_service.generate_pending(
        session, test_user.id, up_to=month_day(4, 10), workspace_id=test_workspace.id
    )
    assert written == 0 and await linked_rows(session, [earlier, later]) == []
    # The earlier part alone is still refused (#58).
    r = await client.patch(f"/api/recurring-transactions/{earlier}", json={"is_active": True}, headers=auth_headers)
    assert r.status_code == 422

    await _patch(client, auth_headers, later, True)  # Resume
    assert [a for a, _ in await _flags(session, earlier, later)] == [True, True]
    assert await _rent_events(session, test_workspace, month_day(3, 10)) == ["-1500.00", "-1500.00", "-1600.00"]


@pytest.mark.asyncio
async def test_an_unchanged_activity_moves_no_part(client, auth_headers, session, test_user, test_workspace):
    """The edit form sends is_active back with every save: only a change pauses or resumes."""
    earlier, later = await _split(session, test_user, test_workspace)
    row = await session.get(RecurringTransaction, earlier)
    row.is_active = False  # an earlier part paused before #70, while the current part runs
    await session.commit()
    r = await client.patch(
        f"/api/recurring-transactions/{later}", json={"description": "Synthetic Rent", "is_active": True},
        headers=auth_headers,
    )
    assert r.status_code == 200, r.text
    assert [a for a, _ in await _flags(session, earlier, later)] == [False, True]


@pytest.mark.asyncio
async def test_resume_leaves_a_finished_earlier_part_finished(client, auth_headers, session, test_user, test_workspace):
    earlier, later = await _split(session, test_user, test_workspace)
    row = await session.get(RecurringTransaction, earlier)
    row.next_occurrence = month_day(3, 10)  # every occurrence of the earlier part was generated
    row.is_active = False
    await session.commit()
    await _patch(client, auth_headers, later, False)
    await _patch(client, auth_headers, later, True)
    assert [a for a, _ in await _flags(session, earlier, later)] == [False, True]


@pytest.mark.asyncio
async def test_pause_keeps_posted_history(client, auth_headers, session, test_user, test_workspace):
    earlier, later = await _split(session, test_user, test_workspace, start=month_day(-2, 10))
    await recurring_transaction_service.generate_pending(
        session, test_user.id, up_to=app_today(), workspace_id=test_workspace.id
    )
    before = [(row.id, row.date, row.amount, row.status) for row in await linked_rows(session, [earlier, later])]
    assert before
    await _patch(client, auth_headers, later, False)
    await _patch(client, auth_headers, later, True)
    session.expunge_all()
    after = [(row.id, row.date, row.amount, row.status) for row in await linked_rows(session, [earlier, later])]
    assert after == before


@pytest.mark.asyncio
@pytest.mark.parametrize("transfer", [False, True], ids=["plain", "transfer"])
async def test_mcp_preview_lists_the_parts_and_apply_pauses_them(
    session, ext_ctx, test_user, test_workspace, transfer
):
    earlier, later = await _split(session, test_user, test_workspace, transfer=transfer)
    tool = REGISTRY["propose_update_recurring_transfer" if transfer else "propose_update_recurring_transaction"]
    preview = await tool.handler(session=session, ctx=ext_ctx, recurring_id=str(later), is_active=False)
    assert [(p["id"], p["is_active"], p["becomes_active"]) for p in preview["series_parts"]] == [
        (str(later), True, False), (str(earlier), True, False),
    ]
    assert [a for a, _ in await _flags(session, earlier, later)] == [True, True]  # a preview writes nothing
    applied = await tool.handler(session=session, ctx=ext_ctx, recurring_id=str(later), is_active=False, apply=True)
    assert applied.get("applied") is True, applied
    assert [a for a, _ in await _flags(session, earlier, later)] == [False, False]
    resumed = await tool.handler(session=session, ctx=ext_ctx, recurring_id=str(later), is_active=True, apply=True)
    assert [p["becomes_active"] for p in resumed["series_parts"]] == [True, True]
    assert [a for a, _ in await _flags(session, earlier, later)] == [True, True]


@pytest.mark.asyncio
async def test_mcp_cancel_deactivate_pauses_the_whole_series(session, ext_ctx, test_user, test_workspace):
    earlier, later = await _split(session, test_user, test_workspace)
    cancel = REGISTRY["propose_cancel_recurring_transaction"].handler
    preview = await cancel(session=session, ctx=ext_ctx, recurring_id=str(later), mode="deactivate")
    assert len(preview["series_parts"]) == 2
    applied = await cancel(session=session, ctx=ext_ctx, recurring_id=str(later), mode="deactivate", apply=True)
    assert applied.get("applied") is True
    assert [a for a, _ in await _flags(session, earlier, later)] == [False, False]


@pytest.mark.asyncio
async def test_a_series_never_split_pauses_as_before(client, auth_headers, session, ext_ctx, test_user, test_workspace):
    checking = await account(session, test_user, test_workspace, "Checking")
    rec = await schedule(session, test_user, test_workspace, checking, description="Synthetic Gym")
    await session.commit()
    preview = await REGISTRY["propose_update_recurring_transaction"].handler(
        session=session, ctx=ext_ctx, recurring_id=str(rec.id), is_active=False
    )
    assert "series_parts" not in preview
    await _patch(client, auth_headers, rec.id, False)
    assert [a for a, _ in await _flags(session, rec.id)] == [False]


@pytest.mark.asyncio
async def test_pause_delete_restore_stays_paused(client, auth_headers, session, test_user, test_workspace):
    earlier, later = await _split(session, test_user, test_workspace)
    await _patch(client, auth_headers, later, False)
    await series.trash(session, test_workspace.id, later, delete_scheduled=True, preview=False)
    await series.restore(session, test_workspace.id, later, preview=False)
    assert [a for a, _ in await _flags(session, earlier, later)] == [False, False]
    assert await _rent_events(session, test_workspace, month_day(4, 20)) == []


@pytest.mark.asyncio
async def test_end_before_the_change_date_cancels_the_later_values(
    client, auth_headers, session, test_user, test_workspace
):
    earlier, later = await _split(session, test_user, test_workspace)
    await recurring_transaction_service.generate_pending(
        session, test_user.id, up_to=month_day(4, 10), workspace_id=test_workspace.id
    )  # rows recorded ahead: M+1 and M+2 at 1,500, M+3 and M+4 at 1,600
    body = {"last_date": month_day(1, 20).isoformat(), "delete_scheduled": True, "preview": True}
    r = await client.post(f"/api/recurring-transactions/{later}/end", json=body, headers=auth_headers)
    assert r.status_code == 200, r.text
    removed = r.json()["impact"]["removed"]
    assert [(row["date"], row["amount"]) for row in removed] == [
        (month_day(2, 10).isoformat(), "1500.00"), (month_day(3, 10).isoformat(), "1600.00"),
        (month_day(4, 10).isoformat(), "1600.00"),
    ]
    assert len(await linked_rows(session, [earlier, later])) == 4  # a preview writes nothing

    r = await client.post(
        f"/api/recurring-transactions/{later}/end", json={**body, "preview": False}, headers=auth_headers
    )
    assert r.status_code == 200, r.text
    assert r.json()["schedule"]["id"] == str(later)
    (e_active, e_end), (l_active, l_end) = await _flags(session, earlier, later)
    # The earlier part's pointer is past the new end (M+2 was recorded ahead), so it is finished too.
    assert (e_active, e_end, l_active, l_end) == (False, month_day(1, 20), False, month_day(1, 20))
    rows = await linked_rows(session, [earlier, later])
    assert [(row.date, row.amount) for row in rows] == [(month_day(1, 10), Decimal("1500.00"))]
    assert await _rent_events(session, test_workspace, month_day(6, 20)) == ["-1500.00"]
    # Resume of the current part generates nothing after the end.
    await _patch(client, auth_headers, later, True)
    assert await recurring_transaction_service.generate_pending(
        session, test_user.id, up_to=month_day(6, 10), workspace_id=test_workspace.id
    ) == 0


@pytest.mark.asyncio
async def test_end_before_the_change_through_mcp_and_before_the_start(session, ext_ctx, test_user, test_workspace):
    earlier, later = await _split(session, test_user, test_workspace)
    end = REGISTRY["propose_end_recurring"].handler
    refused = await end(session=session, ctx=ext_ctx, recurring_id=str(later), last_date=month_day(1, 9).isoformat())
    assert refused == {"error": series.END_BEFORE_START}
    applied = await end(
        session=session, ctx=ext_ctx, recurring_id=str(later), last_date=month_day(2, 10).isoformat(), apply=True
    )
    assert applied.get("applied") is True, applied
    assert await _flags(session, earlier, later) == [(True, month_day(2, 10)), (False, month_day(2, 10))]
    assert await _rent_events(session, test_workspace, month_day(5, 20)) == ["-1500.00", "-1500.00"]


@pytest.mark.asyncio
async def test_end_inside_the_current_part_is_unchanged(session, test_user, test_workspace):
    earlier, later = await _split(session, test_user, test_workspace)
    await series.end_series(session, test_workspace.id, later, month_day(4, 20), delete_scheduled=True, preview=False)
    (e_active, e_end), (l_active, l_end) = await _flags(session, earlier, later)
    assert e_active and e_end == month_day(3, 9) and l_active and l_end == month_day(4, 20)
    assert month_day(3, 10) > app_today() + timedelta(days=1)


@pytest.mark.asyncio
async def test_end_in_the_gap_before_a_later_start_never_reopens_the_earlier_part(session, test_user, test_workspace):
    """Review #70: 1,500 on the 5th changed from M+2 day 1 to the 20th at 1,600 (earlier part ends M+1 last day,
    later starts M+2 day 20). End on M+2 day 15 keeps the earlier end: no extra 1,500 on M+2 day 5."""
    checking = await account(session, test_user, test_workspace, "Checking", opening="10000.00")
    rec = await schedule(session, test_user, test_workspace, checking, start=month_day(1, 5), description="Synthetic Rent")
    await session.commit()
    split = await series.change_from(
        session, test_workspace.id, rec.id, month_day(2, 1),
        RecurringTransactionUpdate.model_validate({"amount": "1600.00", "day_of_month": 20}), preview=False,
    )
    assert split.schedule is not None and split.schedule.start_date == month_day(2, 20)
    earlier_end = month_day(2, 1) - timedelta(days=1)
    await series.end_series(
        session, test_workspace.id, split.schedule.id, month_day(2, 15), delete_scheduled=True, preview=False
    )
    assert await _flags(session, rec.id, split.schedule.id) == [(True, earlier_end), (False, month_day(2, 15))]
    assert await _rent_events(session, test_workspace, month_day(5, 20)) == ["-1500.00"]


@pytest.mark.asyncio
async def test_pause_after_an_end_before_the_change_stops_the_running_part(
    client, auth_headers, session, test_user, test_workspace
):
    """Review #70: the current part never starts, the earlier one runs; Pause and Resume still act on it,
    and Resume never wakes the cancelled part (bank matching reads an active schedule's pointer)."""
    earlier, later = await _split(session, test_user, test_workspace)
    await series.end_series(session, test_workspace.id, later, month_day(2, 20), delete_scheduled=True, preview=False)
    assert [a for a, _ in await _flags(session, earlier, later)] == [True, False]
    r = await client.patch(f"/api/recurring-transactions/{later}", json={"is_active": False}, headers=auth_headers)
    assert r.status_code == 200, r.text
    assert [a for a, _ in await _flags(session, earlier, later)] == [False, False]
    assert await recurring_transaction_service.generate_pending(
        session, test_user.id, up_to=month_day(4, 10), workspace_id=test_workspace.id
    ) == 0
    r = await client.patch(f"/api/recurring-transactions/{later}", json={"is_active": True}, headers=auth_headers)
    assert r.status_code == 200 and r.json()["is_active"] is False
    assert [a for a, _ in await _flags(session, earlier, later)] == [True, False]
    assert await _rent_events(session, test_workspace, month_day(5, 20)) == ["-1500.00", "-1500.00"]


@pytest.mark.asyncio
async def test_three_parts_end_inside_the_middle_one(session, ext_ctx, test_user, test_workspace):
    earlier, middle = await _split(session, test_user, test_workspace)
    third = await series.change_from(
        session, test_workspace.id, middle, month_day(5, 10),
        RecurringTransactionUpdate.model_validate({"amount": "1700.00"}), preview=False,
    )
    assert third.schedule is not None
    last = third.schedule.id
    end = REGISTRY["propose_end_recurring"].handler
    preview = await end(session=session, ctx=ext_ctx, recurring_id=str(last), last_date=month_day(3, 20).isoformat())
    assert [(p["id"], p["new_end_date"], p["cancelled"]) for p in preview["series_parts"]] == [
        (str(middle), month_day(3, 20).isoformat(), False), (str(last), month_day(3, 20).isoformat(), True),
    ]
    assert (await end(
        session=session, ctx=ext_ctx, recurring_id=str(last), last_date=month_day(3, 20).isoformat(), apply=True
    )).get("applied") is True
    assert await _flags(session, earlier, middle, last) == [
        (True, month_day(3, 9)), (True, month_day(3, 20)), (False, month_day(3, 20)),
    ]
    assert await _rent_events(session, test_workspace, month_day(6, 20)) == ["-1500.00", "-1500.00", "-1600.00"]


@pytest.mark.asyncio
async def test_end_before_the_change_on_a_transfer_schedule(session, test_user, test_workspace):
    earlier, later = await _split(session, test_user, test_workspace, transfer=True)
    await recurring_transaction_service.generate_pending(
        session, test_user.id, up_to=month_day(3, 10), workspace_id=test_workspace.id
    )
    assert len(await linked_rows(session, [earlier, later])) == 6  # three pairs
    await series.end_series(session, test_workspace.id, later, month_day(1, 20), delete_scheduled=True, preview=False)
    rows = await linked_rows(session, [earlier, later])
    assert [(row.date, row.type) for row in rows] == [(month_day(1, 10), "debit"), (month_day(1, 10), "credit")]


@pytest.mark.asyncio
async def test_the_edit_form_sending_the_series_activity_back_changes_nothing(
    client, auth_headers, session, test_user, test_workspace
):
    """Re-check #70: after an End before the change the form sends is_active true (the row's) with any edit."""
    earlier, later = await _split(session, test_user, test_workspace)
    await series.end_series(session, test_workspace.id, later, month_day(2, 20), delete_scheduled=True, preview=False)
    r = await client.patch(
        f"/api/recurring-transactions/{later}", json={"description": "Synthetic Rent", "is_active": True},
        headers=auth_headers,
    )
    assert r.status_code == 200, r.text
    assert [a for a, _ in await _flags(session, earlier, later)] == [True, False]


@pytest.mark.asyncio
async def test_clearing_the_end_and_resuming_in_one_save(client, auth_headers, ext_ctx, session, test_user, test_workspace):
    """Re-check #70: an ended current part resumes when the same save clears its end, as a plain series does."""
    earlier, later = await _split(session, test_user, test_workspace)
    await recurring_transaction_service.generate_pending(
        session, test_user.id, up_to=month_day(4, 10), workspace_id=test_workspace.id
    )
    await series.end_series(session, test_workspace.id, later, month_day(4, 20), delete_scheduled=True, preview=False)
    assert await _flags(session, later) == [(False, month_day(4, 20))]
    tool = REGISTRY["propose_update_recurring_transaction"].handler
    preview = await tool(session=session, ctx=ext_ctx, recurring_id=str(later), clear_end_date=True, is_active=True)
    assert [(p["id"], p["becomes_active"]) for p in preview["series_parts"]] == [(str(later), True)]
    r = await client.patch(
        f"/api/recurring-transactions/{later}", json={"end_date": None, "is_active": True}, headers=auth_headers
    )
    assert r.status_code == 200 and r.json()["is_active"] is True, r.text
    assert await _flags(session, earlier, later) == [(False, month_day(3, 9)), (True, None)]

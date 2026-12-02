"""#58: an edit never runs two parts of one split series at the same time. The earlier part's end date
and activity are refused (REST 422, the same MCP error, nothing written); the later part cannot start
on or before the earlier part's end. Other edits still work, and a series never split edits as before.
Synthetic data; dates relative to today (the issue's Rent example)."""

import uuid
from datetime import date, timedelta
from decimal import Decimal

import pytest
import pytest_asyncio

import mcp_server.tools  # noqa: F401
from app.fork import recurring_series as series
from app.fork.recurring_part_guard import CONTINUED, ENDS_AFTER, STARTS_TOO_EARLY, _day
from app.models.recurring_transaction import RecurringTransaction
from app.schemas.recurring_transaction import RecurringTransactionUpdate
from mcp_server.auth import CallContext
from mcp_server.registry import REGISTRY
from tests.fork._lifecycle_data import month_day, schedule
from tests.fork._transfer_data import account, transfer_schedule

FIELDS = ("end_date", "is_active", "start_date", "amount", "description", "next_occurrence")


@pytest_asyncio.fixture
async def ext_ctx(test_user) -> CallContext:
    return CallContext(user_id=test_user.id, conversation_id=uuid.uuid4(), external=True)


async def _split(session, user, ws, *, transfer=False):
    """Rent 1,500.00 monthly on the 10th; 1,600.00 from the third one on. Ids and the refusal texts."""
    checking = await account(session, user, ws, f"Checking {uuid.uuid4().hex[:6]}")
    if transfer:
        savings = await account(session, user, ws, f"Savings {uuid.uuid4().hex[:6]}", type_="savings")
        rec = await transfer_schedule(
            session, user, ws, checking, savings, amount="1500.00", start=month_day(1, 10), description="Synthetic Rent"
        )
    else:
        rec = await schedule(session, user, ws, checking, start=month_day(1, 10), description="Synthetic Rent")
    await session.commit()
    result = await series.change_from(
        session, ws.id, rec.id, month_day(3, 10),
        RecurringTransactionUpdate.model_validate({"amount": "1600.00"}), preview=False,
    )
    assert result.schedule is not None
    later = result.schedule.id
    await session.commit()
    ends, continues = month_day(3, 9), month_day(3, 10)
    continued = CONTINUED.format(name="Synthetic Rent", end=_day(ends), start=_day(continues))
    too_early = STARTS_TOO_EARLY.format(name="Synthetic Rent", end=_day(ends), start=_day(continues))
    return rec.id, later, continued, too_early


async def _stored(session, *ids):
    session.expire_all()
    rows = [await session.get(RecurringTransaction, rec_id) for rec_id in ids]
    return [{field: getattr(row, field) for field in FIELDS} for row in rows]


def test_dates_read_as_in_the_issue():
    assert _day(date(2027, 2, 9)) == "Feb 9, 2027"
    assert _day(date(2027, 12, 31)) == "Dec 31, 2027"


# --- REST ---------------------------------------------------------------------------------------


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "body",
    [
        pytest.param({"end_date": None}, id="clear-end"),
        pytest.param({"end_date": "later"}, id="later-end"),
        pytest.param({"end_date": "earlier"}, id="earlier-end"),
        pytest.param({"is_active": False}, id="pause"),
        pytest.param({"end_date": None, "amount": "1550.00"}, id="with-another-edit"),
    ],
)
async def test_rest_refuses_the_earlier_parts_end_and_activity(
    client, auth_headers, session, test_user, test_workspace, body
):
    earlier, later, continued, _ = await _split(session, test_user, test_workspace)
    if body.get("end_date") == "later":
        body = {"end_date": month_day(6, 9).isoformat()}
    elif body.get("end_date") == "earlier":
        body = {"end_date": month_day(2, 9).isoformat()}
    before = await _stored(session, earlier, later)
    response = await client.patch(f"/api/recurring-transactions/{earlier}", json=body, headers=auth_headers)
    assert response.status_code == 422, response.text
    assert response.json()["detail"] == continued
    assert await _stored(session, earlier, later) == before


@pytest.mark.asyncio
async def test_rest_resuming_a_finished_earlier_part_is_refused(
    client, auth_headers, session, test_user, test_workspace
):
    earlier, later, continued, _ = await _split(session, test_user, test_workspace)
    row = await session.get(RecurringTransaction, earlier)
    row.is_active = False  # its last occurrence before the split was generated
    await session.commit()
    before = await _stored(session, earlier, later)
    response = await client.patch(
        f"/api/recurring-transactions/{earlier}", json={"is_active": True}, headers=auth_headers
    )
    assert response.status_code == 422, response.text
    assert response.json()["detail"] == continued
    assert await _stored(session, earlier, later) == before


@pytest.mark.asyncio
async def test_rest_other_edits_of_the_earlier_part_still_work(
    client, auth_headers, session, test_user, test_workspace
):
    """The edit form sends every field back: an unchanged end date and activity are not changes."""
    earlier, _, _, _ = await _split(session, test_user, test_workspace)
    [stored] = await _stored(session, earlier)
    response = await client.patch(
        f"/api/recurring-transactions/{earlier}",
        json={
            "description": "Synthetic Rent (flat 2)", "amount": "1510.00",
            "end_date": stored["end_date"].isoformat(), "is_active": stored["is_active"],
        },
        headers=auth_headers,
    )
    assert response.status_code == 200, response.text
    [after] = await _stored(session, earlier)
    assert (after["description"], after["amount"], after["end_date"]) == (
        "Synthetic Rent (flat 2)", Decimal("1510.00"), stored["end_date"]
    )


@pytest.mark.asyncio
@pytest.mark.parametrize("day", [9, 1], ids=["on-the-earlier-end", "before-it"])
async def test_rest_refuses_the_later_part_starting_too_early(
    client, auth_headers, session, test_user, test_workspace, day
):
    earlier, later, _, too_early = await _split(session, test_user, test_workspace)
    before = await _stored(session, earlier, later)
    response = await client.patch(
        f"/api/recurring-transactions/{later}", json={"start_date": month_day(3, day).isoformat()},
        headers=auth_headers,
    )
    assert response.status_code == 422, response.text
    assert response.json()["detail"] == too_early
    assert await _stored(session, earlier, later) == before


@pytest.mark.asyncio
async def test_rest_the_current_part_keeps_every_edit(client, auth_headers, session, test_user, test_workspace):
    earlier, later, _, _ = await _split(session, test_user, test_workspace)
    for body in (
        {"end_date": month_day(8, 10).isoformat()},
        {"end_date": None},
        {"is_active": False},
        {"is_active": True},
        {"start_date": month_day(4, 10).isoformat()},
    ):
        response = await client.patch(f"/api/recurring-transactions/{later}", json=body, headers=auth_headers)
        assert response.status_code == 200, (body, response.text)
    [after] = await _stored(session, later)
    assert after["start_date"] == month_day(4, 10)


@pytest.mark.asyncio
async def test_rest_never_split_edits_as_before(client, auth_headers, session, test_user, test_workspace):
    checking = await account(session, test_user, test_workspace, "Checking")
    rec = await schedule(
        session, test_user, test_workspace, checking, start=month_day(1, 10), end=month_day(6, 10),
        description="Synthetic Gym",
    )
    rec_id = rec.id
    await session.commit()
    for body in ({"end_date": None}, {"is_active": False}, {"start_date": month_day(1, 12).isoformat()}):
        response = await client.patch(f"/api/recurring-transactions/{rec_id}", json=body, headers=auth_headers)
        assert response.status_code == 200, (body, response.text)


@pytest.mark.asyncio
async def test_rest_correct_whole_series_refuses_too(client, auth_headers, session, test_user, test_workspace):
    earlier, later, continued, _ = await _split(session, test_user, test_workspace)
    before = await _stored(session, earlier, later)
    for preview in (True, False):
        response = await client.post(
            f"/api/recurring-transactions/{earlier}/change-from",
            json={"from_date": None, "changes": {"end_date": None}, "preview": preview},
            headers=auth_headers,
        )
        assert response.status_code == 422, (preview, response.text)
        assert response.json()["detail"] == continued
    assert await _stored(session, earlier, later) == before


# --- MCP ----------------------------------------------------------------------------------------


@pytest.mark.asyncio
@pytest.mark.parametrize("transfer", [False, True], ids=["plain", "transfer"])
@pytest.mark.parametrize(
    "args",
    [
        pytest.param({"end_date": "later"}, id="later-end"),
        pytest.param({"is_active": False}, id="pause"),
        pytest.param({"end_date": "later", "amount": 1550}, id="with-another-edit"),
    ],
)
async def test_mcp_update_tools_refuse_before_anything_is_written(
    session, ext_ctx, test_user, test_workspace, transfer, args
):
    earlier, later, continued, _ = await _split(session, test_user, test_workspace, transfer=transfer)
    if args.get("end_date") == "later":
        args = {**args, "end_date": month_day(6, 9).isoformat()}
    tool = REGISTRY["propose_update_recurring_transfer" if transfer else "propose_update_recurring_transaction"]
    before = await _stored(session, earlier, later)
    for apply in (False, True):
        result = await tool.handler(session=session, ctx=ext_ctx, recurring_id=str(earlier), apply=apply, **args)
        assert result == {"error": continued}, (apply, result)
    assert await _stored(session, earlier, later) == before


@pytest.mark.asyncio
@pytest.mark.parametrize("transfer", [False, True], ids=["plain", "transfer"])
async def test_mcp_other_edits_and_the_current_part_still_work(session, ext_ctx, test_user, test_workspace, transfer):
    earlier, later, _, _ = await _split(session, test_user, test_workspace, transfer=transfer)
    tool = REGISTRY["propose_update_recurring_transfer" if transfer else "propose_update_recurring_transaction"]
    amount = await tool.handler(session=session, ctx=ext_ctx, recurring_id=str(earlier), amount=1510, apply=True)
    assert amount.get("applied") is True, amount
    ended = await tool.handler(
        session=session, ctx=ext_ctx, recurring_id=str(later), end_date=month_day(8, 10).isoformat(), apply=True
    )
    assert ended.get("applied") is True, ended
    earlier_row, later_row = await _stored(session, earlier, later)
    assert earlier_row["amount"] == Decimal("1510.00") and later_row["end_date"] == month_day(8, 10)


@pytest.mark.asyncio
async def test_mcp_cancel_deactivate_refuses_the_earlier_part(session, ext_ctx, test_user, test_workspace):
    earlier, later, continued, _ = await _split(session, test_user, test_workspace)
    cancel = REGISTRY["propose_cancel_recurring_transaction"].handler
    before = await _stored(session, earlier, later)
    for apply in (False, True):
        result = await cancel(session=session, ctx=ext_ctx, recurring_id=str(earlier), mode="deactivate", apply=apply)
        assert result == {"error": continued}, result
    assert await _stored(session, earlier, later) == before
    current = await cancel(session=session, ctx=ext_ctx, recurring_id=str(later), mode="deactivate", apply=True)
    assert current.get("applied") is True, current


@pytest.mark.asyncio
async def test_mcp_correct_whole_series_refuses(session, ext_ctx, test_user, test_workspace):
    earlier, later, continued, _ = await _split(session, test_user, test_workspace)
    before = await _stored(session, earlier, later)
    result = await REGISTRY["propose_change_recurring_from"].handler(
        session=session, ctx=ext_ctx, recurring_id=str(earlier), changes={"end_date": None}, apply=True
    )
    assert result == {"error": continued}, result
    assert await _stored(session, earlier, later) == before


@pytest.mark.asyncio
async def test_service_refuses_under_the_lock(session, test_user, test_workspace):
    """Callers that skip the previews (the service itself) still refuse, before any write."""
    from app.fork.recurring_part_guard import PartOverlap
    from app.services import recurring_transaction_service

    ws_id = test_workspace.id
    earlier, later, continued, _ = await _split(session, test_user, test_workspace)
    before = await _stored(session, earlier, later)
    with pytest.raises(PartOverlap, match="series continues from"):
        await recurring_transaction_service.update_recurring_transaction(
            session, earlier, ws_id,
            RecurringTransactionUpdate(end_date=month_day(3, 9) + timedelta(days=30)),
        )
    await session.rollback()
    assert await _stored(session, earlier, later) == before


# --- edges (review) -------------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_a_deleted_series_answers_deleted_in_preview_and_apply(client, auth_headers, session, test_user, test_workspace):
    earlier, _, _, _ = await _split(session, test_user, test_workspace)
    trashed = await client.post(f"/api/recurring-transactions/{earlier}/trash", json={}, headers=auth_headers)
    assert trashed.status_code == 200, trashed.text
    for preview in (True, False):
        response = await client.post(
            f"/api/recurring-transactions/{earlier}/change-from",
            json={"from_date": None, "changes": {"end_date": None}, "preview": preview},
            headers=auth_headers,
        )
        assert response.status_code == 409, (preview, response.text)
        assert "restore it first" in response.json()["detail"]


@pytest.mark.asyncio
async def test_an_earlier_part_whose_successor_was_deleted_permanently_is_editable(
    client, auth_headers, session, test_user, test_workspace
):
    earlier, later, _, _ = await _split(session, test_user, test_workspace)
    purged = await client.delete(f"/api/recurring-transactions/{later}", headers=auth_headers)
    assert purged.status_code == 204, purged.text
    response = await client.patch(f"/api/recurring-transactions/{earlier}", json={"end_date": None}, headers=auth_headers)
    assert response.status_code == 200, response.text


@pytest.mark.asyncio
async def test_the_middle_of_three_parts_is_guarded_both_ways(client, auth_headers, session, test_user, test_workspace):
    first, middle, _, _ = await _split(session, test_user, test_workspace)
    ws_id = test_workspace.id
    third = await series.change_from(
        session, ws_id, middle, month_day(5, 10),
        RecurringTransactionUpdate.model_validate({"amount": "1700.00"}), preview=False,
    )
    assert third.schedule is not None
    third_id = third.schedule.id
    await session.commit()
    before = await _stored(session, first, middle, third_id)
    ends = await client.patch(f"/api/recurring-transactions/{middle}", json={"end_date": None}, headers=auth_headers)
    assert ends.status_code == 422, ends.text
    assert ends.json()["detail"] == CONTINUED.format(
        name="Synthetic Rent", end=_day(month_day(5, 9)), start=_day(month_day(5, 10))
    )
    starts = await client.patch(
        f"/api/recurring-transactions/{middle}", json={"start_date": month_day(2, 10).isoformat()}, headers=auth_headers
    )
    assert starts.status_code == 422, starts.text
    assert "cannot start before" in starts.json()["detail"]
    assert await _stored(session, first, middle, third_id) == before


@pytest.mark.asyncio
async def test_correct_whole_series_refuses_an_early_start(client, auth_headers, session, test_user, test_workspace):
    earlier, later, _, too_early = await _split(session, test_user, test_workspace)
    before = await _stored(session, earlier, later)
    for preview in (True, False):
        response = await client.post(
            f"/api/recurring-transactions/{later}/change-from",
            json={"from_date": None, "changes": {"start_date": month_day(3, 9).isoformat()}, "preview": preview},
            headers=auth_headers,
        )
        assert response.status_code == 422, (preview, response.text)
        assert response.json()["detail"] == too_early
    assert await _stored(session, earlier, later) == before


@pytest.mark.asyncio
async def test_the_day_after_the_earlier_end_is_allowed(client, auth_headers, session, test_user, test_workspace):
    """Split from the 5th: the earlier part ends on the 4th, the later one starts on its first 10th."""
    checking = await account(session, test_user, test_workspace, "Checking")
    rec = await schedule(session, test_user, test_workspace, checking, start=month_day(1, 10), description="Synthetic Rent")
    rec_id, ws_id = rec.id, test_workspace.id
    await session.commit()
    result = await series.change_from(
        session, ws_id, rec_id, month_day(3, 5),
        RecurringTransactionUpdate.model_validate({"amount": "1600.00"}), preview=False,
    )
    assert result.schedule is not None
    later = result.schedule.id
    await session.commit()
    on_end = await client.patch(
        f"/api/recurring-transactions/{later}", json={"start_date": month_day(3, 4).isoformat()}, headers=auth_headers
    )
    assert on_end.status_code == 422, on_end.text
    day_after = await client.patch(
        f"/api/recurring-transactions/{later}", json={"start_date": month_day(3, 5).isoformat()}, headers=auth_headers
    )
    assert day_after.status_code == 200, day_after.text


@pytest.mark.asyncio
async def test_a_finished_earlier_part_keeps_other_edits(client, auth_headers, session, test_user, test_workspace):
    earlier, _, _, _ = await _split(session, test_user, test_workspace)
    row = await session.get(RecurringTransaction, earlier)
    row.is_active = False
    await session.commit()
    response = await client.patch(
        f"/api/recurring-transactions/{earlier}",
        json={"amount": "1510.00", "is_active": False, "end_date": month_day(3, 9).isoformat()},
        headers=auth_headers,
    )
    assert response.status_code == 200, response.text


@pytest.mark.asyncio
async def test_rest_refuses_on_a_split_transfer(client, auth_headers, session, test_user, test_workspace):
    earlier, later, continued, _ = await _split(session, test_user, test_workspace, transfer=True)
    before = await _stored(session, earlier, later)
    response = await client.patch(f"/api/recurring-transactions/{earlier}", json={"end_date": None}, headers=auth_headers)
    assert response.status_code == 422, response.text
    assert response.json()["detail"] == continued
    assert await _stored(session, earlier, later) == before


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("tool", "args"),
    [
        ("propose_update_recurring_transaction", {"end_date": "later"}),
        ("propose_cancel_recurring_transaction", {"mode": "deactivate"}),
    ],
)
async def test_mcp_apply_returns_a_refusal_raised_under_the_lock(
    monkeypatch, session, ext_ctx, test_user, test_workspace, tool, args
):
    """A split landing between the preview's read and the lock: the apply answers with the refusal."""
    from app.fork import recurring_part_guard

    earlier, later, continued, _ = await _split(session, test_user, test_workspace)
    if args.get("end_date") == "later":
        args = {"end_date": month_day(6, 9).isoformat()}

    async def allowed(*_args, **_kwargs):
        return None

    monkeypatch.setattr(recurring_part_guard, "refusal", allowed)
    before = await _stored(session, earlier, later)
    result = await REGISTRY[tool].handler(session=session, ctx=ext_ctx, recurring_id=str(earlier), apply=True, **args)
    assert result.get("error") == continued and "applied" not in result, result
    assert await _stored(session, earlier, later) == before


# --- repairing a part that already overlaps (decision 1) ------------------------------------------


async def _reopened(session, earlier, end):
    """The earlier part as an edit before this guard left it: no end, or an end past the split."""
    row = await session.get(RecurringTransaction, earlier)
    row.end_date = end
    await session.commit()


@pytest.mark.asyncio
async def test_a_part_reopened_with_no_end_can_be_ended_before_the_split(
    client, auth_headers, session, test_user, test_workspace
):
    earlier, later, _, _ = await _split(session, test_user, test_workspace)
    await _reopened(session, earlier, None)
    no_end = (
        'This part of "Synthetic Rent" has no end date; the series continues from '
        f"{_day(month_day(3, 10))}. End it on {_day(month_day(3, 9))} or earlier."
    )
    for body in ({"end_date": month_day(3, 10).isoformat()}, {"is_active": False}, {"end_date": month_day(5, 9).isoformat()}):
        refused = await client.patch(f"/api/recurring-transactions/{earlier}", json=body, headers=auth_headers)
        assert refused.status_code == 422, (body, refused.text)
        assert refused.json()["detail"] == no_end
    repaired = await client.patch(
        f"/api/recurring-transactions/{earlier}", json={"end_date": month_day(3, 9).isoformat()}, headers=auth_headers
    )
    assert repaired.status_code == 200, repaired.text
    [row] = await _stored(session, earlier)
    assert row["end_date"] == month_day(3, 9)
    # Repaired, it is an ordinary continued part again: its end no longer moves.
    again = await client.patch(
        f"/api/recurring-transactions/{earlier}", json={"end_date": month_day(2, 9).isoformat()}, headers=auth_headers
    )
    assert again.status_code == 422, again.text


@pytest.mark.asyncio
async def test_a_part_ending_after_the_split_can_be_pulled_back(client, auth_headers, session, test_user, test_workspace):
    earlier, _, _, _ = await _split(session, test_user, test_workspace)
    await _reopened(session, earlier, month_day(5, 9))
    still = await client.patch(
        f"/api/recurring-transactions/{earlier}", json={"end_date": month_day(4, 9).isoformat()}, headers=auth_headers
    )
    assert still.status_code == 422, still.text
    assert still.json()["detail"] == ENDS_AFTER.format(
        name="Synthetic Rent", end=_day(month_day(5, 9)), start=_day(month_day(3, 10)), last=_day(month_day(3, 9))
    )
    repaired = await client.patch(
        f"/api/recurring-transactions/{earlier}", json={"end_date": month_day(2, 20).isoformat()}, headers=auth_headers
    )
    assert repaired.status_code == 200, repaired.text
    locked = await client.patch(
        f"/api/recurring-transactions/{earlier}", json={"end_date": month_day(2, 10).isoformat()}, headers=auth_headers
    )
    assert locked.status_code == 422, locked.text


@pytest.mark.asyncio
@pytest.mark.parametrize("transfer", [False, True], ids=["plain", "transfer"])
async def test_mcp_repairs_a_reopened_part(session, ext_ctx, test_user, test_workspace, transfer):
    earlier, _, _, _ = await _split(session, test_user, test_workspace, transfer=transfer)
    await _reopened(session, earlier, None)
    tool = REGISTRY["propose_update_recurring_transfer" if transfer else "propose_update_recurring_transaction"]
    result = await tool.handler(
        session=session, ctx=ext_ctx, recurring_id=str(earlier), end_date=month_day(3, 9).isoformat(), apply=True
    )
    assert result.get("applied") is True, result
    [row] = await _stored(session, earlier)
    assert row["end_date"] == month_day(3, 9)


@pytest.mark.asyncio
async def test_a_repair_with_a_pause_is_refused_and_the_form_body_passes(
    client, auth_headers, session, test_user, test_workspace
):
    earlier, _, _, _ = await _split(session, test_user, test_workspace)
    await _reopened(session, earlier, None)
    [stored] = await _stored(session, earlier)
    paused = await client.patch(
        f"/api/recurring-transactions/{earlier}",
        json={"end_date": month_day(3, 9).isoformat(), "is_active": not stored["is_active"]}, headers=auth_headers,
    )
    assert paused.status_code == 422, paused.text
    form = await client.patch(
        f"/api/recurring-transactions/{earlier}",
        json={
            "description": "Synthetic Rent", "amount": "1500.00", "start_date": stored["start_date"].isoformat(),
            "end_date": month_day(3, 9).isoformat(), "is_active": stored["is_active"],
        },
        headers=auth_headers,
    )
    assert form.status_code == 200, form.text


@pytest.mark.asyncio
async def test_correct_whole_series_repairs_a_reopened_part(client, auth_headers, session, test_user, test_workspace):
    earlier, _, _, _ = await _split(session, test_user, test_workspace)
    await _reopened(session, earlier, None)
    for preview in (True, False):
        response = await client.post(
            f"/api/recurring-transactions/{earlier}/change-from",
            json={"from_date": None, "changes": {"end_date": month_day(3, 9).isoformat(), "amount": "1520.00"}, "preview": preview},
            headers=auth_headers,
        )
        assert response.status_code == 200, (preview, response.text)
    [row] = await _stored(session, earlier)
    assert (row["end_date"], row["amount"]) == (month_day(3, 9), Decimal("1520.00"))

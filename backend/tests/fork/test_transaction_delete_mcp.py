"""#33 over MCP: deleting one transaction and cancelling pending parcels, through upstream's delete services.
Previews write nothing, writes need an external caller with a write role, posted parcels stay. Synthetic data."""

import uuid
from datetime import timedelta
from decimal import Decimal

import pytest
import pytest_asyncio

import mcp_server.tools  # noqa: F401
from app.core.app_clock import app_today
from app.models.mortgage_payment_allocation import MORTGAGE_PRINCIPAL_SOURCE
from app.models.transaction import Transaction
from mcp_server.auth import CallContext
from mcp_server.protocol import tool_annotations
from mcp_server.registry import REGISTRY
from tests.fork._delete_data import card, ids, new_id, purchase, series_rows, snapshot
from tests.fork._lifecycle_data import other_workspace, schedule
from tests.fork._transfer_data import account

DELETE, CANCEL = "propose_delete_transaction", "propose_cancel_installments"


@pytest_asyncio.fixture
async def ext(test_user) -> CallContext:
    return CallContext(user_id=test_user.id, conversation_id=uuid.uuid4(), external=True)


def _call(name):
    return REGISTRY[name].handler


def test_tools_are_destructive_proposals():
    for name in (DELETE, CANCEL):
        assert REGISTRY[name].is_proposal
        assert "destructiveHint" not in tool_annotations(name, is_proposal=True)  # spec default: destructive


@pytest.mark.asyncio
async def test_cancel_from_a_parcel_previews_then_deletes_the_pending_ones(session, test_user, test_workspace, ext):
    acc = await card(session, test_user, test_workspace)
    rows = await purchase(session, test_user, test_workspace, acc)
    before = await snapshot(session, test_workspace)

    preview = await _call(CANCEL)(session=session, ctx=ext, transaction_id=str(rows[2].id))
    assert "error" not in preview and "applied" not in preview
    assert [(item["parcel"], item["amount"], item["status"]) for item in preview["deleted"]] == [
        ("3/4", 74.90, "pending"), ("4/4", 74.90, "pending"),
    ]
    assert [(item["parcel"], item["status"]) for item in preview["kept"]] == [("1/4", "posted"), ("2/4", "posted")]
    assert preview["amount_cancelled"] == 149.80
    assert preview["series_after"] == [{"parcels": 2, "total": 150.07, "reads": "2 charges totaling 150.07", "numbers": [1, 2]}]
    assert preview["apply_body"] == {"transaction_ids": ids(rows[2:])}
    assert await snapshot(session, test_workspace) == before

    applied = await _call(CANCEL)(session=session, ctx=ext, transaction_id=str(rows[2].id), apply=True)
    assert applied["applied"] is True and applied["deleted_ids"] == sorted(ids(rows[2:]))
    left = await series_rows(session, test_workspace, rows[0].installment_series_id)
    assert [(r.installment_number, r.amount, r.status) for r in left] == [
        (1, Decimal("75.04"), "posted"), (2, Decimal("75.03"), "posted"),
    ]
    assert {(r.total_installments, r.installment_total_amount) for r in left} == {(2, Decimal("150.07"))}

    again = await _call(CANCEL)(session=session, ctx=ext, transaction_id=str(rows[2].id), apply=True)
    assert again == {"error": "Transaction not found"}


@pytest.mark.asyncio
async def test_cancel_exact_parcels_and_refusals(session, test_user, test_workspace, ext):
    acc = await card(session, test_user, test_workspace)
    rows = await purchase(session, test_user, test_workspace, acc)
    other = await purchase(session, test_user, test_workspace, acc, description="Synthetic Phone")
    plain = Transaction(
        id=uuid.uuid4(), user_id=test_user.id, workspace_id=test_workspace.id, account_id=acc.id,
        description="Synthetic lunch", amount=Decimal("20.00"), currency="BRL", date=app_today(),
        type="debit", source="manual", status="pending",
    )
    session.add(plain)
    await session.commit()
    before = await snapshot(session, test_workspace)
    cancel = _call(CANCEL)

    posted = await cancel(session=session, ctx=ext, transaction_id=str(rows[0].id), transaction_ids=ids(rows[1:3]), apply=True)
    assert "Parcel 2 is posted" in posted["error"]
    foreign = await cancel(session=session, ctx=ext, transaction_id=str(rows[0].id), transaction_ids=[str(other[3].id)], apply=True)
    assert "is not a parcel of this purchase" in foreign["error"]
    lone = await cancel(session=session, ctx=ext, transaction_id=str(plain.id), apply=True)
    assert "Not a parcel" in lone["error"]
    unknown = await cancel(session=session, ctx=ext, transaction_id=new_id(), apply=True)
    assert unknown == {"error": "Transaction not found"}
    bad = await cancel(session=session, ctx=ext, transaction_id=str(rows[0].id), transaction_ids=["nope"], apply=True)
    assert bad == {"error": "Transaction not found"}
    assert await snapshot(session, test_workspace) == before

    only_four = await cancel(session=session, ctx=ext, transaction_id=str(rows[0].id), transaction_ids=[str(rows[3].id)], apply=True)
    assert only_four["applied"] is True and only_four["deleted_ids"] == [str(rows[3].id)]
    left = await series_rows(session, test_workspace, rows[0].installment_series_id)
    assert [r.installment_number for r in left] == [1, 2, 3]
    assert {(r.total_installments, r.installment_total_amount) for r in left} == {(3, Decimal("224.97"))}
    untouched = await series_rows(session, test_workspace, other[0].installment_series_id)
    assert len(untouched) == 4


@pytest.mark.asyncio
async def test_nothing_pending_from_the_parcel_on(session, test_user, test_workspace, ext):
    acc = await card(session, test_user, test_workspace)
    rows = await purchase(session, test_user, test_workspace, acc, parcels=(("50.00", "posted"), ("50.00", "posted")))
    out = await _call(CANCEL)(session=session, ctx=ext, transaction_id=str(rows[0].id), apply=True)
    assert out["error"].startswith("No parcel still to come")


@pytest.mark.asyncio
async def test_a_later_parcel_paid_ahead_stays(session, test_user, test_workspace, ext):
    acc = await card(session, test_user, test_workspace)
    parcels = (("100.00", "posted"), ("100.00", "pending"), ("100.00", "pending"), ("100.00", "posted"))
    rows = await purchase(
        session, test_user, test_workspace, acc, parcels=parcels, start=app_today() + timedelta(days=5)
    )

    out = await _call(CANCEL)(session=session, ctx=ext, transaction_id=str(rows[1].id), apply=True)
    assert out["applied"] is True and out["deleted_ids"] == sorted(ids(rows[1:3]))
    assert out["series_after"] == [{"parcels": 4, "total": 200.0, "reads": "4 charges totaling 200.00", "numbers": [1, 4]}]
    left = await series_rows(session, test_workspace, rows[0].installment_series_id)
    assert [(r.installment_number, r.status) for r in left] == [(1, "posted"), (4, "posted")]


@pytest.mark.asyncio
async def test_cancel_keeps_out_parcels_whose_delete_reaches_further(session, test_user, test_workspace, ext):
    acc = await card(session, test_user, test_workspace)
    rows = await purchase(session, test_user, test_workspace, acc)
    rows[3].source = "sync"
    await session.commit()
    before = await snapshot(session, test_workspace)

    out = await _call(CANCEL)(session=session, ctx=ext, transaction_id=str(rows[2].id), apply=True)
    assert out["error"].startswith("Parcel 4: From a bank connection")
    rows[3].source = "manual"
    rows[2].transfer_pair_id = uuid.uuid4()
    await session.commit()
    out = await _call(CANCEL)(session=session, ctx=ext, transaction_id=str(rows[2].id), apply=True)
    assert out["error"].startswith("Parcel 3: The other leg of the transfer")
    assert [(a, b, c) for a, b, c, *_ in await snapshot(session, test_workspace)] == [
        (a, b, c) for a, b, c, *_ in before
    ]


@pytest.mark.asyncio
async def test_writes_need_an_external_caller_with_a_write_role(session, test_user, test_workspace):
    acc = await card(session, test_user, test_workspace)
    rows = await purchase(session, test_user, test_workspace, acc)
    before = await snapshot(session, test_workspace)
    internal = CallContext(user_id=test_user.id, conversation_id=uuid.uuid4())
    viewer = CallContext(user_id=test_user.id, conversation_id=uuid.uuid4(), external=True, role="viewer")

    for ctx in (internal, viewer):
        cancelled = await _call(CANCEL)(session=session, ctx=ctx, transaction_id=str(rows[2].id), apply=True)
        deleted = await _call(DELETE)(session=session, ctx=ctx, transaction_id=str(rows[0].id), apply=True)
        assert "applied" not in cancelled and "applied" not in deleted
        assert cancelled["deleted"] and deleted["deleted"]
    assert await snapshot(session, test_workspace) == before


@pytest.mark.asyncio
async def test_another_workspace_reads_not_found(session, test_user, test_workspace, ext):
    stranger = await other_workspace(session, test_user)
    acc = await card(session, test_user, stranger)
    rows = await purchase(session, test_user, stranger, acc)
    before = await snapshot(session, stranger)
    assert await _call(CANCEL)(session=session, ctx=ext, transaction_id=str(rows[2].id), apply=True) == {
        "error": "Transaction not found"
    }
    assert await _call(DELETE)(session=session, ctx=ext, transaction_id=str(rows[2].id), apply=True) == {
        "error": "Transaction not found"
    }
    assert await snapshot(session, stranger) == before


@pytest.mark.asyncio
async def test_delete_one_parcel_previews_the_series_after(session, test_user, test_workspace, ext):
    acc = await card(session, test_user, test_workspace)
    rows = await purchase(session, test_user, test_workspace, acc)
    before = await snapshot(session, test_workspace)

    preview = await _call(DELETE)(session=session, ctx=ext, transaction_id=str(rows[1].id))
    assert [item["parcel"] for item in preview["deleted"]] == ["2/4"]
    assert preview["series_after"] == [{"parcels": 4, "total": 224.84, "reads": "4 charges totaling 224.84", "numbers": [1, 3, 4]}]
    assert preview["apply_endpoint"] == f"DELETE /api/transactions/{rows[1].id}"
    assert await snapshot(session, test_workspace) == before

    applied = await _call(DELETE)(session=session, ctx=ext, transaction_id=str(rows[1].id), apply=True)
    assert applied["applied"] is True
    left = await series_rows(session, test_workspace, rows[0].installment_series_id)
    assert [r.installment_number for r in left] == [1, 3, 4]
    assert {(r.total_installments, r.installment_total_amount) for r in left} == {(4, Decimal("224.84"))}


@pytest.mark.asyncio
async def test_delete_a_transfer_takes_both_legs(session, test_user, test_workspace, ext):
    checking = await account(session, test_user, test_workspace, "Checking")
    savings = await account(session, test_user, test_workspace, "Savings")
    pair = uuid.uuid4()
    legs = [
        Transaction(
            id=uuid.uuid4(), user_id=test_user.id, workspace_id=test_workspace.id, account_id=acc.id,
            description="Synthetic move", amount=Decimal("200.00"), currency="BRL", date=app_today(),
            type=kind, source="manual", status="posted", transfer_pair_id=pair,
        )
        for acc, kind in ((checking, "debit"), (savings, "credit"))
    ]
    session.add_all(legs)
    await session.commit()

    preview = await _call(DELETE)(session=session, ctx=ext, transaction_id=str(legs[0].id))
    assert [item["account"] for item in preview["deleted"]] == ["Checking", "Savings"]
    assert "The other leg of the transfer is deleted too." in preview["deleted"][0]["warnings"]
    assert (await _call(DELETE)(session=session, ctx=ext, transaction_id=str(legs[0].id), apply=True))["applied"]
    remaining = {row[0] for row in await snapshot(session, test_workspace)}
    assert not remaining & {legs[0].id, legs[1].id}


@pytest.mark.asyncio
async def test_delete_names_side_effects_and_refuses_a_mortgage_principal(session, test_user, test_workspace, ext):
    checking = await account(session, test_user, test_workspace, "Checking")
    rec = await schedule(session, test_user, test_workspace, checking, start=app_today() + timedelta(days=5))
    synced = Transaction(
        id=uuid.uuid4(), user_id=test_user.id, workspace_id=test_workspace.id, account_id=checking.id,
        description="Synthetic bank row", amount=Decimal("10.00"), currency="BRL", date=app_today(),
        type="debit", source="sync", status="posted", recurring_transaction_id=rec.id,
    )
    principal = Transaction(
        id=uuid.uuid4(), user_id=test_user.id, workspace_id=test_workspace.id, account_id=checking.id,
        description="Synthetic principal", amount=Decimal("300.00"), currency="BRL", date=app_today(),
        type="credit", source=MORTGAGE_PRINCIPAL_SOURCE, status="posted",
    )
    session.add_all([synced, principal])
    await session.commit()

    preview = await _call(DELETE)(session=session, ctx=ext, transaction_id=str(synced.id))
    assert preview["deleted"][0]["warnings"] == [
        "From a bank connection: the bank may send it again on the next sync.",
        "An occurrence of a recurring transaction: it reads as removed and is not recorded again.",
    ]
    assert preview["deleted"][0]["warning_codes"] == ["bank_connection", "recurring_occurrence"]
    refused = await _call(DELETE)(session=session, ctx=ext, transaction_id=str(principal.id), apply=True)
    assert refused == {"error": "Remove the mortgage breakdown on its bank payment instead"}
    assert principal.id in {row[0] for row in await snapshot(session, test_workspace)}


@pytest.mark.asyncio
async def test_pending_parcels_dated_today_or_earlier_or_marked_paid_stay(session, test_user, test_workspace, ext):
    acc = await card(session, test_user, test_workspace)
    parcels = (("50.00", "posted"), ("50.00", "pending"), ("50.00", "pending"), ("50.00", "pending"))
    # Monthly from 75 days ago: parcels 2 and 3 are pending but dated in the past, as Securo leaves them.
    rows = await purchase(session, test_user, test_workspace, acc, parcels=parcels, start=app_today() - timedelta(days=75))
    rows[3].is_paid = True
    await session.commit()
    before = await snapshot(session, test_workspace)

    out = await _call(CANCEL)(session=session, ctx=ext, transaction_id=str(rows[0].id), apply=True)
    assert out["error"].startswith("No parcel still to come")
    rows[3].is_paid = False
    await session.commit()
    preview = await _call(CANCEL)(session=session, ctx=ext, transaction_id=str(rows[0].id))
    assert [item["parcel"] for item in preview["deleted"]] == ["4/4"]
    notes = {item["parcel"]: item.get("note", "") for item in preview["kept"]}
    assert "today or earlier" in notes["2/4"] and "today or earlier" in notes["3/4"] and notes["1/4"] == ""
    codes = {item["parcel"]: item.get("note_code") for item in preview["kept"]}
    assert codes == {"1/4": None, "2/4": "past_dated", "3/4": "past_dated"}
    named = await _call(CANCEL)(
        session=session, ctx=ext, transaction_id=str(rows[0].id), transaction_ids=[str(rows[2].id)], apply=True
    )
    assert named["error"].startswith(f"Parcel 3 is dated {rows[2].date.isoformat()}, today or earlier")
    rows[3].is_paid = True
    await session.commit()
    paid = await _call(CANCEL)(
        session=session, ctx=ext, transaction_id=str(rows[0].id), transaction_ids=[str(rows[3].id)], apply=True
    )
    assert paid["error"].startswith("Parcel 4 is marked paid")
    assert [row[:3] for row in await snapshot(session, test_workspace)] == [row[:3] for row in before]


@pytest.mark.asyncio
async def test_a_parcel_matched_to_a_recurring_bill_is_kept_out(session, test_user, test_workspace, ext):
    acc = await card(session, test_user, test_workspace)
    rows = await purchase(session, test_user, test_workspace, acc)
    rec = await schedule(session, test_user, test_workspace, acc, start=app_today() + timedelta(days=5))
    rows[3].recurring_transaction_id = rec.id
    await session.commit()
    out = await _call(CANCEL)(session=session, ctx=ext, transaction_id=str(rows[2].id), apply=True)
    assert out["error"].startswith("Parcel 4: An occurrence of a recurring transaction")
    assert len(await series_rows(session, test_workspace, rows[0].installment_series_id)) == 4


@pytest.mark.asyncio
async def test_a_transfer_leg_in_another_workspace_is_refused(session, test_user, test_workspace, ext):
    mine = await account(session, test_user, test_workspace, "Checking")
    stranger = await other_workspace(session, test_user)
    theirs = await account(session, test_user, stranger, "Elsewhere")
    pair = uuid.uuid4()
    legs = [
        Transaction(
            id=uuid.uuid4(), user_id=test_user.id, workspace_id=ws.id, account_id=acc.id,
            description="Synthetic move", amount=Decimal("80.00"), currency="BRL", date=app_today(),
            type=kind, source="manual", status="posted", transfer_pair_id=pair,
        )
        for ws, acc, kind in ((test_workspace, mine, "debit"), (stranger, theirs, "credit"))
    ]
    session.add_all(legs)
    await session.commit()
    out = await _call(DELETE)(session=session, ctx=ext, transaction_id=str(legs[0].id), apply=True)
    assert out == {"error": "The other leg of this transfer is in another workspace; it cannot be deleted from here"}
    assert legs[0].id in {row[0] for row in await snapshot(session, test_workspace)}


@pytest.mark.asyncio
async def test_apply_must_be_true_not_merely_truthy(session, test_user, test_workspace, ext):
    acc = await card(session, test_user, test_workspace)
    rows = await purchase(session, test_user, test_workspace, acc)
    before = await snapshot(session, test_workspace)
    for value in ("false", "true", 1):
        assert "applied" not in await _call(CANCEL)(session=session, ctx=ext, transaction_id=str(rows[2].id), apply=value)
        assert "applied" not in await _call(DELETE)(session=session, ctx=ext, transaction_id=str(rows[0].id), apply=value)
    assert await snapshot(session, test_workspace) == before

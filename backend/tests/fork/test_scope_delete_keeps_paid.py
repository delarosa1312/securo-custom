"""#44: the screen's "This and future" and "All installments" delete take the parcels still to come only (pending,
dated after today, not marked paid; Q34), as the MCP cancellation of #33 does; "This one" is unchanged. Synthetic."""

import uuid
from datetime import timedelta
from decimal import Decimal

import pytest

import mcp_server.tools  # noqa: F401
from app.core.app_clock import app_today
from app.fork import installment_lifecycle as installments
from app.models.transaction import Transaction
from app.services.transaction_service import delete_transaction
from mcp_server.auth import CallContext
from mcp_server.registry import REGISTRY
from tests.fork._delete_data import card, ids, purchase, series_rows, snapshot

pytestmark = pytest.mark.asyncio

# The issue's example: 5 x 100.00 from 45 days ago, the first two posted, parcel 4 paid early.
CHAIR = (("100.00", "posted"), ("100.00", "posted"), ("100.00", "pending"), ("100.00", "pending"), ("100.00", "pending"))


async def _chair(session, user, ws, parcels=CHAIR):
    acc = await card(session, user, ws)
    rows = await purchase(session, user, ws, acc, parcels, description="Synthetic Chair")
    return acc, rows


def _left(rows):
    return (
        [row.installment_number for row in rows],
        {row.total_installments for row in rows},
        {Decimal(str(row.installment_total_amount)) for row in rows},
    )


async def test_this_and_future_keeps_a_parcel_paid_early(client, auth_headers, session, test_user, test_workspace):
    _, rows = await _chair(session, test_user, test_workspace)
    rows[3].is_paid = True
    await session.commit()
    before = await snapshot(session, test_workspace)

    preview = await client.get(
        f"/api/transactions/{rows[2].id}/delete-scope", headers=auth_headers, params={"apply_to": "future"},
    )
    assert preview.status_code == 200, preview.text
    body = preview.json()
    assert [row["parcel"] for row in body["deleted"]] == ["3/5", "5/5"]
    assert [(row["parcel"], row.get("note_code")) for row in body["kept"]] == [("4/5", "paid")]
    assert body["series_after"] == [{"parcels": 4, "total": "300.00", "reads": "4 charges totaling 300.00"}]
    assert body["apply_endpoint"] == f"DELETE /api/transactions/{rows[2].id}?apply_to=future"
    assert await snapshot(session, test_workspace) == before

    response = await client.delete(
        f"/api/transactions/{rows[2].id}", headers=auth_headers, params={"apply_to": "future"},
    )
    assert response.status_code == 204, response.text
    left = await series_rows(session, test_workspace, rows[0].installment_series_id)
    assert _left(left) == ([1, 2, 4], {4}, {Decimal("300.00")})


async def test_all_keeps_posted_and_due_parcels(client, auth_headers, session, test_user, test_workspace):
    parcels = (("100.00", "posted"), *(("100.00", "pending"),) * 4)
    _, rows = await _chair(session, test_user, test_workspace, parcels)
    assert rows[1].date <= app_today() < rows[2].date

    preview = (await client.get(
        f"/api/transactions/{rows[3].id}/delete-scope", headers=auth_headers, params={"apply_to": "all"},
    )).json()
    assert [row["parcel"] for row in preview["deleted"]] == ["3/5", "4/5", "5/5"]
    assert [(row["parcel"], row["status"], row.get("note_code")) for row in preview["kept"]] == [
        ("1/5", "posted", None), ("2/5", "pending", "past_dated"),
    ]
    assert await delete_transaction(session, rows[3].id, test_workspace.id, apply_to="all") is True
    left = await series_rows(session, test_workspace, rows[0].installment_series_id)
    assert _left(left) == ([1, 2], {2}, {Decimal("200.00")})


async def test_the_parcel_clicked_follows_the_rule_too(session, test_user, test_workspace):
    """Dated today or earlier, the parcel clicked stays with "This and future"; "This one" still deletes it."""
    parcels = (("100.00", "posted"), *(("100.00", "pending"),) * 4)
    _, rows = await _chair(session, test_user, test_workspace, parcels)
    assert await delete_transaction(session, rows[1].id, test_workspace.id, apply_to="future") is True
    left = await series_rows(session, test_workspace, rows[0].installment_series_id)
    assert [row.installment_number for row in left] == [1, 2]
    assert await delete_transaction(session, rows[1].id, test_workspace.id, apply_to="this") is True
    left = await series_rows(session, test_workspace, rows[0].installment_series_id)
    assert _left(left) == ([1], {1}, {Decimal("100.00")})


async def test_nothing_still_to_come_is_refused_and_nothing_changes(
    client, auth_headers, session, test_user, test_workspace
):
    _, rows = await _chair(session, test_user, test_workspace)
    for row in rows[2:]:
        row.is_paid = True
    await session.commit()
    before = await snapshot(session, test_workspace)

    for scope in ("future", "all"):
        preview = await client.get(
            f"/api/transactions/{rows[2].id}/delete-scope", headers=auth_headers, params={"apply_to": scope},
        )
        assert (preview.status_code, preview.json()["detail"]) == (400, installments.NOTHING_STILL_TO_COME)
        response = await client.delete(
            f"/api/transactions/{rows[2].id}", headers=auth_headers, params={"apply_to": scope},
        )
        assert (response.status_code, response.json()["detail"]) == (400, installments.NOTHING_STILL_TO_COME)
    assert await snapshot(session, test_workspace) == before


async def test_this_one_deletes_a_posted_parcel_as_before(session, test_user, test_workspace):
    _, rows = await _chair(session, test_user, test_workspace)
    assert await delete_transaction(session, rows[0].id, test_workspace.id, apply_to="this") is True
    left = await series_rows(session, test_workspace, rows[0].installment_series_id)
    assert _left(left) == ([2, 3, 4, 5], {5}, {Decimal("400.00")})


async def test_the_screen_and_mcp_take_the_same_parcels(client, auth_headers, session, test_user, test_workspace):
    _, rows = await _chair(session, test_user, test_workspace)
    rows[3].is_paid = True
    await session.commit()
    screen = (await client.get(
        f"/api/transactions/{rows[2].id}/delete-scope", headers=auth_headers, params={"apply_to": "future"},
    )).json()
    mcp = await REGISTRY["propose_cancel_installments"].handler(
        session=session, ctx=CallContext(user_id=test_user.id, conversation_id=uuid.uuid4()),
        transaction_id=str(rows[2].id),
    )
    assert [row["id"] for row in screen["deleted"]] == [row["id"] for row in mcp["deleted"]] == ids([rows[2], rows[4]])


async def test_a_bank_synced_series_is_left_to_the_bank(session, test_user, test_workspace):
    """No series id (matched by account, purchase date and count), so no scope dialog on screen; over REST its
    parcels count as settled (upstream marks a synced row paid on arrival), so a scope deletes none of them."""
    acc = await card(session, test_user, test_workspace, name="Synthetic Bank Card")
    start = app_today() - timedelta(days=45)
    rows = [
        Transaction(
            id=uuid.uuid4(), user_id=test_user.id, workspace_id=test_workspace.id, account_id=acc.id,
            description="Synthetic Bank Purchase", amount=Decimal("50.00"), currency="BRL",
            date=start + timedelta(days=30 * (n - 1)), type="debit", source="sync",
            status="posted" if n < 3 else "pending", installment_number=n, total_installments=4,
            installment_total_amount=Decimal("200.00"), installment_purchase_date=start,
        )
        for n in (1, 2, 3, 4)
    ]
    session.add_all(rows)
    await session.commit()
    before = await snapshot(session, test_workspace)
    session.expunge_all()  # as a new request reads them: is_paid comes from the insert's default
    with pytest.raises(ValueError, match="No installment still to come"):
        await delete_transaction(session, rows[0].id, test_workspace.id, apply_to="future")
    await session.rollback()
    assert await snapshot(session, test_workspace) == before

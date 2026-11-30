"""#26: every parcel of one installment purchase, with no date limit, on GET /api/transactions and in MCP's
list_transactions. The issue's example: "Synthetic Laptop", 10 x 150.00 on a card, 3 posted, 7 pending. Synthetic."""

import uuid
from datetime import date, timedelta
from decimal import Decimal

import pytest
import pytest_asyncio

import mcp_server.tools  # noqa: F401
from app.core.app_clock import app_today
from app.models.transaction import Transaction
from mcp_server.auth import CallContext
from mcp_server.registry import REGISTRY
from tests.fork._delete_data import card, purchase
from tests.fork._lifecycle_data import other_workspace

pytestmark = pytest.mark.asyncio

LAPTOP = tuple([("150.00", "posted")] * 3 + [("150.00", "pending")] * 7)


@pytest_asyncio.fixture
async def ext(test_user) -> CallContext:
    return CallContext(user_id=test_user.id, conversation_id=uuid.uuid4(), external=True)


async def _laptop(session, user, ws, acc):
    return await purchase(
        session, user, ws, acc, LAPTOP, description="Synthetic Laptop", start=app_today() - timedelta(days=78)
    )


def _synced(user, ws, acc, number: int, purchased: date) -> Transaction:
    """A bank parcel: no series id, found by the purchase date, count and account."""
    return Transaction(
        id=uuid.uuid4(), user_id=user.id, workspace_id=ws.id, account_id=acc.id, description="Synthetic Phone",
        amount=Decimal("80.00"), currency="BRL", date=purchased + timedelta(days=30 * (number - 1)), type="debit",
        source="sync", status="posted" if number == 1 else "pending", installment_number=number, total_installments=3,
        installment_total_amount=Decimal("240.00"), installment_purchase_date=purchased,
    )


async def _listed(client, headers, of, **params) -> list[dict]:
    response = await client.get("/api/transactions", headers=headers, params={"installments_of": str(of), **params})
    assert response.status_code == 200, response.text
    return response.json()["items"]


async def test_every_parcel_whatever_the_dates(client, auth_headers, session, test_user, test_workspace):
    acc = await card(session, test_user, test_workspace)
    rows = await _laptop(session, test_user, test_workspace, acc)
    other = await purchase(session, test_user, test_workspace, acc, description="Synthetic Chair")

    items = await _listed(client, auth_headers, rows[2].id, limit=500, sort_by="date", sort_dir="asc")
    assert [item["id"] for item in items] == [str(row.id) for row in rows]
    assert [item["installment_number"] for item in items] == list(range(1, 11))
    assert [item["status"] for item in items] == ["posted"] * 3 + ["pending"] * 7
    assert not {str(row.id) for row in other} & {item["id"] for item in items}

    # Other filters still apply on top, so the screen can ask for one month as before.
    pending = await _listed(client, auth_headers, rows[0].id, status="pending")
    assert len(pending) == 7


async def test_synced_parcels_are_found_by_the_banks_fingerprint(client, auth_headers, session, test_user, test_workspace):
    acc = await card(session, test_user, test_workspace)
    purchased = app_today() - timedelta(days=40)
    phone = [_synced(test_user, test_workspace, acc, n, purchased) for n in (1, 2, 3)]
    another = _synced(test_user, test_workspace, acc, 1, purchased - timedelta(days=1))
    session.add_all([*phone, another])
    await session.commit()

    items = await _listed(client, auth_headers, phone[1].id)
    assert {item["id"] for item in items} == {str(row.id) for row in phone}


async def test_two_bank_purchases_the_same_day_are_told_apart(client, auth_headers, session, test_user, test_workspace):
    acc = await card(session, test_user, test_workspace)
    purchased = app_today() - timedelta(days=40)
    phone = [_synced(test_user, test_workspace, acc, n, purchased) for n in (1, 2, 3)]
    headset = [_synced(test_user, test_workspace, acc, n, purchased) for n in (1, 2, 3)]
    for row in headset:
        row.description, row.amount, row.installment_total_amount = "Synthetic Headset", Decimal("50.00"), Decimal("150.00")
    refund = _synced(test_user, test_workspace, acc, 1, purchased)
    refund.type = "credit"
    session.add_all([*phone, *headset, refund])
    await session.commit()

    assert {item["id"] for item in await _listed(client, auth_headers, phone[1].id)} == {str(r.id) for r in phone}
    assert {item["id"] for item in await _listed(client, auth_headers, headset[0].id)} == {str(r.id) for r in headset}


async def test_a_plain_row_is_its_own_only_parcel_and_an_unknown_id_lists_nothing(
    client, auth_headers, session, test_user, test_workspace
):
    acc = await card(session, test_user, test_workspace)
    await _laptop(session, test_user, test_workspace, acc)
    plain = Transaction(
        id=uuid.uuid4(), user_id=test_user.id, workspace_id=test_workspace.id, account_id=acc.id,
        description="Synthetic Coffee", amount=Decimal("9.50"), currency="BRL", date=app_today(), type="debit",
        source="manual", status="posted",
    )
    session.add(plain)
    await session.commit()

    assert [item["id"] for item in await _listed(client, auth_headers, plain.id)] == [str(plain.id)]
    assert await _listed(client, auth_headers, uuid.uuid4()) == []
    # Without the filter the list is upstream's.
    response = await client.get("/api/transactions", headers=auth_headers, params={"limit": 500})
    assert response.json()["total"] == 11


async def test_another_workspaces_purchase_is_not_listed(client, auth_headers, session, test_user, test_workspace):
    stranger = await other_workspace(session, test_user)
    elsewhere = await card(session, test_user, stranger, name="Synthetic Other Card")
    rows = await _laptop(session, test_user, stranger, elsewhere)
    assert await _listed(client, auth_headers, rows[0].id) == []


async def test_mcp_lists_the_series_with_its_installment_fields(session, test_user, test_workspace, ext):
    acc = await card(session, test_user, test_workspace)
    rows = await _laptop(session, test_user, test_workspace, acc)
    listed = await REGISTRY["list_transactions"].handler(
        session=session, ctx=ext, installments_of=str(rows[5].id), limit=50, sort_by="date", sort_dir="asc"
    )
    assert listed["total"] == 10
    first = listed["items"][0]
    assert {key: first[key] for key in (
        "installment_number", "total_installments", "installment_total_amount", "installment_purchase_date",
        "installment_series_id",
    )} == {
        "installment_number": 1, "total_installments": 10, "installment_total_amount": 1500.0,
        "installment_purchase_date": rows[0].installment_purchase_date.isoformat(),
        "installment_series_id": str(rows[0].installment_series_id),
    }

    # A row that is not a parcel carries the fields as null.
    plain = await REGISTRY["list_transactions"].handler(session=session, ctx=ext, limit=50)
    assert all(item["installment_number"] is not None for item in plain["items"])
    session.add(Transaction(
        id=uuid.uuid4(), user_id=test_user.id, workspace_id=test_workspace.id, account_id=acc.id,
        description="Synthetic Coffee", amount=Decimal("9.50"), currency="BRL", date=app_today(), type="debit",
        source="manual", status="posted",
    ))
    await session.commit()
    coffee = await REGISTRY["list_transactions"].handler(session=session, ctx=ext, search="Synthetic Coffee")
    assert coffee["items"][0]["installment_series_id"] is None
    assert coffee["items"][0]["total_installments"] is None

"""#53: the in-app card's create refuses an exact repeat as the MCP apply does, unless the user confirms it; the
screens' POST /api/transactions is unchanged. The issue's example: "Refund Synthetic Appliance 1/4", credit 75.04 on
the card, same date. Synthetic."""

import uuid
from datetime import timedelta

import pytest
from sqlalchemy import func, select

from app.core.app_clock import app_today
from app.models.transaction import Transaction
from tests.fork._delete_data import card
from tests.fork._lifecycle_data import other_workspace
from tests.fork._transfer_data import account

pytestmark = pytest.mark.asyncio

CHECKED = "/api/transactions/create-checked"
REFUND = "Refund Synthetic Appliance 1/4"


def _refund(acc, **changes) -> dict:
    return {
        "account_id": str(acc.id), "description": REFUND, "amount": "75.04", "type": "credit",
        "date": app_today().isoformat(), "status": "posted", **changes,
    }


async def _count(session, description=REFUND) -> int:
    return await session.scalar(select(func.count()).select_from(Transaction).where(Transaction.description == description))


async def test_an_exact_repeat_is_refused_with_the_row_found(client, auth_headers, session, test_user, test_workspace):
    acc = await card(session, test_user, test_workspace)
    first = await client.post(CHECKED, headers=auth_headers, json=_refund(acc))
    assert first.status_code == 201, first.text

    again = await client.post(CHECKED, headers=auth_headers, json=_refund(acc, description=f"  {REFUND.lower()} "))
    assert again.status_code == 409, again.text
    detail = again.json()["detail"]
    assert detail["code"] == "already_recorded"
    assert detail["message"].startswith("Already recorded:")
    assert [row["id"] for row in detail["already_recorded"]] == [first.json()["id"]]
    assert await _count(session) == 1


async def test_confirmed_the_second_one_is_recorded(client, auth_headers, session, test_user, test_workspace):
    acc = await card(session, test_user, test_workspace)
    assert (await client.post(CHECKED, headers=auth_headers, json=_refund(acc))).status_code == 201
    second = await client.post(CHECKED, headers=auth_headers, json=_refund(acc), params={"allow_duplicate": "true"})
    assert second.status_code == 201, second.text
    assert await _count(session) == 2


async def test_add_anyway_lets_through_only_the_rows_the_card_showed(
    client, auth_headers, session, test_user, test_workspace
):
    acc = await card(session, test_user, test_workspace)
    shown = (await client.post(CHECKED, headers=auth_headers, json=_refund(acc))).json()
    second = await client.post(CHECKED, headers=auth_headers, json=_refund(acc), params={"acknowledged": [shown["id"]]})
    assert second.status_code == 201, second.text
    # The same card clicked again (remounted after the stream, another browser): the copy it made is not acknowledged.
    third = await client.post(CHECKED, headers=auth_headers, json=_refund(acc), params={"acknowledged": [shown["id"]]})
    assert third.status_code == 409
    assert {row["id"] for row in third.json()["detail"]["already_recorded"]} == {shown["id"], second.json()["id"]}
    assert await _count(session) == 2


async def test_another_workspaces_account_is_upstreams_refusal(client, auth_headers, session, test_user, test_workspace):
    stranger = await other_workspace(session, test_user)
    elsewhere = await account(session, test_user, stranger, "Synthetic Other Card", type_="credit_card", opening="0")
    session.add(Transaction(
        id=uuid.uuid4(), user_id=test_user.id, workspace_id=stranger.id, account_id=elsewhere.id, description=REFUND,
        amount="75.04", currency="BRL", date=app_today(), type="credit", source="manual", status="posted",
    ))
    await session.commit()
    checked = await client.post(CHECKED, headers=auth_headers, json=_refund(elsewhere))
    plain = await client.post("/api/transactions", headers=auth_headers, json=_refund(elsewhere))
    assert checked.status_code != 409
    assert (checked.status_code, checked.json()) == (plain.status_code, plain.json())
    assert await _count(session) == 1


async def test_alike_rows_do_not_refuse(client, auth_headers, session, test_user, test_workspace):
    acc = await card(session, test_user, test_workspace)
    session.add_all([
        Transaction(
            id=uuid.uuid4(), user_id=test_user.id, workspace_id=ws.id, account_id=a.id, description=text,
            amount=amount, currency="BRL", date=app_today() + timedelta(days=days), type="credit", source="manual",
            status="posted",
        )
        for ws, a, text, amount, days in (
            (test_workspace, acc, REFUND, "75.04", -1),  # a day earlier: similar, not the same
            (test_workspace, acc, "Synthetic store credit", "75.04", 0),
            (test_workspace, acc, REFUND, "75.03", 0),
        )
    ])
    await session.commit()
    created = await client.post(CHECKED, headers=auth_headers, json=_refund(acc))
    assert created.status_code == 201, created.text


async def test_answers_as_upstreams_create(client, auth_headers, viewer_auth_headers, session, test_user, test_workspace):
    acc = await card(session, test_user, test_workspace)
    checked = (await client.post(CHECKED, headers=auth_headers, json=_refund(acc, description="Synthetic A"))).json()
    plain = (await client.post("/api/transactions", headers=auth_headers, json=_refund(acc, description="Synthetic B"))).json()
    assert set(checked) == set(plain)
    assert (checked["amount"], checked["currency"], checked["type"]) == (plain["amount"], plain["currency"], plain["type"])

    viewer = await client.post(CHECKED, headers=viewer_auth_headers, json=_refund(acc, description="Synthetic C"))
    assert viewer.status_code == 403
    unknown = await client.post(CHECKED, headers=auth_headers, json=_refund(acc, account_id=str(uuid.uuid4())))
    upstream_unknown = await client.post("/api/transactions", headers=auth_headers, json=_refund(acc, account_id=str(uuid.uuid4())))
    assert (unknown.status_code, unknown.json()) == (upstream_unknown.status_code, upstream_unknown.json())
    assert await _count(session, "Synthetic C") == 0


async def test_the_screens_create_still_takes_an_identical_row(client, auth_headers, session, test_user, test_workspace):
    acc = await card(session, test_user, test_workspace)
    for _ in range(2):
        response = await client.post("/api/transactions", headers=auth_headers, json=_refund(acc))
        assert response.status_code == 201, response.text
    assert await _count(session) == 2

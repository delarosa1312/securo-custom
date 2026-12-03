"""#119: an account's optional icon and colour over REST and MCP. Synthetic data only."""
import uuid
from decimal import Decimal

import pytest
import pytest_asyncio
from httpx import AsyncClient
from sqlalchemy import select

import mcp_server.tools  # noqa: F401
from app.models.account import Account
from app.models.transaction import Transaction
from mcp_server.auth import CallContext
from mcp_server.registry import REGISTRY

pytestmark = pytest.mark.asyncio


def _in(workspace, headers):
    return {**headers, "X-Workspace-Id": str(workspace.id)}


async def _create(client, headers, **extra):
    body = {"name": "Synthetic checking", "type": "checking", "balance": "250.00", "currency": "USD", **extra}
    response = await client.post("/api/accounts", json=body, headers=headers)
    assert response.status_code == 201, response.text
    return response.json()


async def test_old_accounts_read_null_and_balances_stay(client: AsyncClient, auth_headers, test_workspace):
    headers = _in(test_workspace, auth_headers)
    made = await _create(client, headers)
    assert made["icon"] is None and made["color"] is None
    listed = (await client.get("/api/accounts", headers=headers)).json()
    assert [(a["icon"], a["color"]) for a in listed] == [(None, None)]


async def test_create_set_clear_and_balances_unchanged(client: AsyncClient, auth_headers, test_workspace):
    headers = _in(test_workspace, auth_headers)
    made = await _create(client, headers, icon="piggy-bank", color="#0f766e")
    assert (made["icon"], made["color"]) == ("piggy-bank", "#0F766E")
    before = (await client.get(f"/api/accounts/{made['id']}", headers=headers)).json()["current_balance"]
    assert before == 250.0
    patched = await client.patch(f"/api/accounts/{made['id']}", json={"icon": "🐷", "color": "#112233"}, headers=headers)
    assert patched.status_code == 200
    assert (patched.json()["icon"], patched.json()["color"], patched.json()["current_balance"]) == ("🐷", "#112233", before)
    only_color = await client.patch(f"/api/accounts/{made['id']}", json={"color": ""}, headers=headers)
    assert (only_color.json()["icon"], only_color.json()["color"]) == ("🐷", None)
    cleared = await client.patch(f"/api/accounts/{made['id']}", json={"icon": None}, headers=headers)
    assert (cleared.json()["icon"], cleared.json()["color"]) == (None, None)


@pytest.mark.parametrize("body", [{"color": "teal"}, {"color": "#12345"}, {"icon": "Not An Icon!"}, {"icon": "x" * 51}])
async def test_bad_values_are_refused(client: AsyncClient, auth_headers, test_workspace, body):
    headers = _in(test_workspace, auth_headers)
    made = await _create(client, headers)
    assert (await client.patch(f"/api/accounts/{made['id']}", json=body, headers=headers)).status_code == 422
    assert (await client.post("/api/accounts", json={"name": "Bad", "type": "checking", **body}, headers=headers)).status_code == 422


async def test_a_bank_connected_account_can_be_decorated(client: AsyncClient, auth_headers, session, test_workspace, test_user):
    from app.models.bank_connection import BankConnection

    connection = BankConnection(
        id=uuid.uuid4(), user_id=test_user.id, workspace_id=test_workspace.id, provider="pluggy",
        external_id="synthetic", institution_name="Synthetic Bank", status="active",
    )
    session.add(connection)
    await session.flush()
    account = Account(
        id=uuid.uuid4(), user_id=test_user.id, workspace_id=test_workspace.id, connection_id=connection.id,
        name="Synthetic synced", type="checking", balance=Decimal("10"), currency="USD",
    )
    session.add(account)
    await session.commit()
    headers = _in(test_workspace, auth_headers)
    ok = await client.patch(f"/api/accounts/{account.id}", json={"icon": "landmark", "color": "#445566"}, headers=headers)
    assert ok.status_code == 200 and ok.json()["icon"] == "landmark"
    # Provider data stays locked.
    assert (await client.patch(f"/api/accounts/{account.id}", json={"name": "Renamed"}, headers=headers)).status_code == 400


@pytest_asyncio.fixture
async def ctx(test_user) -> CallContext:
    return CallContext(user_id=test_user.id, conversation_id=uuid.uuid4())


@pytest_asyncio.fixture
async def ext_ctx(test_user) -> CallContext:
    return CallContext(user_id=test_user.id, conversation_id=uuid.uuid4(), external=True)


async def _manual(session, user, ws):
    account = Account(
        id=uuid.uuid4(), user_id=user.id, workspace_id=ws.id, name="Synthetic wallet", type="wallet",
        balance=Decimal("40"), currency="USD",
    )
    session.add(account)
    await session.commit()
    return account


async def test_mcp_list_shows_and_proposal_previews_then_applies(session, ctx, ext_ctx, test_user, test_workspace):
    account = await _manual(session, test_user, test_workspace)
    propose = REGISTRY["propose_set_account_appearance"].handler
    assert REGISTRY["propose_set_account_appearance"].is_proposal is True

    preview = await propose(session=session, ctx=ctx, account_id=str(account.id), icon="wallet", color="#abcdef")
    assert preview["kind"] == "set_account_appearance"
    assert preview["changes"] == {"icon": "wallet", "color": "#ABCDEF"}
    assert "applied" not in preview
    await session.refresh(account)
    assert (account.icon, account.color) == (None, None)

    internal = await propose(session=session, ctx=ctx, account_id=str(account.id), icon="wallet", apply=True)
    assert "applied" not in internal

    applied = await propose(session=session, ctx=ext_ctx, account_id=str(account.id), icon="wallet", color="#abcdef", apply=True)
    assert applied["applied"] is True
    await session.refresh(account)
    assert (account.icon, account.color) == ("wallet", "#ABCDEF")
    listed = await REGISTRY["list_accounts"].handler(session=session, ctx=ctx)
    assert [(i["icon"], i["color"]) for i in listed["items"]] == [("wallet", "#ABCDEF")]

    assert (await propose(session=session, ctx=ctx, account_id=str(account.id), icon="wallet"))["error"] == "nothing to change"
    assert "color must look like" in (await propose(session=session, ctx=ctx, account_id=str(account.id), color="red"))["error"]
    cleared = await propose(session=session, ctx=ext_ctx, account_id=str(account.id), icon="", color="", apply=True)
    assert cleared["applied"] is True
    await session.refresh(account)
    assert (account.icon, account.color) == (None, None)
    assert (await session.scalar(select(Transaction.id).where(Transaction.account_id == account.id))) is None

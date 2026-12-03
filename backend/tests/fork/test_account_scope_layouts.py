"""Fork #96: each view's account selection, kept with the layouts."""
import uuid

import pytest
from httpx import AsyncClient
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.account import Account
from app.models.ui_layout import UiLayout
from app.models.workspace import Workspace

pytestmark = pytest.mark.asyncio

URL = "/api/ui/layouts/account_scopes"


def _in(workspace: Workspace, headers: dict) -> dict:
    return {**headers, "X-Workspace-Id": str(workspace.id)}


async def test_nothing_saved_reads_like_upstream(client: AsyncClient, auth_headers, test_workspace):
    response = await client.get("/api/ui/layouts", headers=_in(test_workspace, auth_headers))
    assert response.json() == {"dashboard": None, "reports": None}


async def test_saves_reads_and_resets_each_view(client: AsyncClient, auth_headers, test_workspace):
    headers = _in(test_workspace, auth_headers)
    a, b = str(uuid.uuid4()), str(uuid.uuid4())
    items = [
        {"id": "dashboard:balance-flow", "scope": {"mode": "custom", "account_ids": [a, b, a]}},
        {"id": "transactions", "scope": {"mode": "custom", "account_ids": []}},
        {"id": "ledger", "scope": {"mode": "available"}},
        {"id": "dashboard:spending-by-category", "scope": {"mode": "all"}},
    ]
    saved = await client.put(URL, json={"items": items}, headers=headers)
    assert saved.status_code == 200
    expected = [
        {"id": "dashboard:balance-flow", "scope": {"mode": "custom", "account_ids": [a, b]}},
        {"id": "transactions", "scope": {"mode": "custom", "account_ids": []}},
        {"id": "ledger", "scope": {"mode": "available"}},
        {"id": "dashboard:spending-by-category", "scope": {"mode": "all"}},
    ]
    assert saved.json() == expected
    layouts = (await client.get("/api/ui/layouts", headers=headers)).json()
    assert layouts == {"dashboard": None, "reports": None, "account_scopes": expected}

    assert (await client.delete(URL, headers=headers)).status_code == 204
    assert "account_scopes" not in (await client.get("/api/ui/layouts", headers=headers)).json()


async def test_the_dashboard_arrangement_is_untouched(client: AsyncClient, auth_headers, test_workspace):
    headers = _in(test_workspace, auth_headers)
    await client.put(URL, json={"items": [{"id": "dashboard:balance-flow", "scope": {"mode": "all"}}]}, headers=headers)
    layouts = (await client.get("/api/ui/layouts", headers=headers)).json()
    assert layouts["dashboard"] is None
    # Resetting the dashboard keeps the selections.
    await client.put("/api/ui/layouts/dashboard", json={"items": [{"id": "goals"}]}, headers=headers)
    await client.delete("/api/ui/layouts/dashboard", headers=headers)
    assert (await client.get("/api/ui/layouts", headers=headers)).json()["account_scopes"] == [
        {"id": "dashboard:balance-flow", "scope": {"mode": "all"}}
    ]


async def test_stored_as_plain_json(client: AsyncClient, session: AsyncSession, auth_headers, test_workspace):
    account_id = str(uuid.uuid4())
    await client.put(
        URL,
        json={"items": [{"id": "ledger", "scope": {"mode": "custom", "account_ids": [account_id]}}]},
        headers=_in(test_workspace, auth_headers),
    )
    row = (await session.execute(select(UiLayout).where(UiLayout.surface == "account_scopes"))).scalar_one()
    assert row.items == [{"id": "ledger", "scope": {"mode": "custom", "account_ids": [account_id]}}]


@pytest.mark.parametrize(
    "scope",
    [
        {"mode": "custom"},
        {"mode": "all", "account_ids": []},
        {"mode": "available", "account_ids": [str(uuid.uuid4())]},
        {"mode": "some"},
        {"mode": "custom", "account_ids": ["not-a-uuid"]},
        {"mode": "custom", "account_ids": [], "collection_id": str(uuid.uuid4())},
        {"mode": "custom", "account_ids": [str(uuid.uuid4()) for _ in range(501)]},
    ],
    ids=["custom without ids", "all with ids", "available with ids", "unknown mode", "bad id", "unknown field", "too many"],
)
async def test_refuses_what_isnt_a_selection(client: AsyncClient, auth_headers, test_workspace, scope):
    body = {"items": [{"id": "ledger", "scope": scope}]}
    response = await client.put(URL, json=body, headers=_in(test_workspace, auth_headers))
    assert response.status_code == 422


async def test_personal_per_member(client: AsyncClient, auth_headers, viewer_auth_headers, test_workspace):
    mine = [{"id": "ledger", "scope": {"mode": "all"}}]
    assert (await client.put(URL, json={"items": mine}, headers=viewer_auth_headers)).status_code == 200
    owner = (await client.get("/api/ui/layouts", headers=_in(test_workspace, auth_headers))).json()
    assert "account_scopes" not in owner


async def test_selecting_never_changes_available_or_collections(
    client: AsyncClient, session: AsyncSession, auth_headers, test_workspace, test_account: Account
):
    headers = _in(test_workspace, auth_headers)
    reserve = Account(
        id=uuid.uuid4(),
        user_id=test_account.user_id,
        workspace_id=test_workspace.id,
        name="Synthetic reserve",
        type="savings",
        balance=0,
        currency="USD",
        include_in_available=False,
    )
    session.add(reserve)
    await session.commit()
    created = await client.post(
        "/api/collections", json={"name": "Synthetic group", "account_ids": [str(test_account.id)]}, headers=headers
    )
    assert created.status_code in (200, 201)

    items = [
        {"id": "dashboard:balance-flow", "scope": {"mode": "custom", "account_ids": [str(reserve.id)]}},
        {"id": "ledger", "scope": {"mode": "custom", "account_ids": [str(reserve.id), str(test_account.id)]}},
    ]
    assert (await client.put(URL, json={"items": items}, headers=headers)).status_code == 200
    assert (await client.delete(URL, headers=headers)).status_code == 204

    accounts = (await client.get("/api/accounts", headers=headers)).json()
    flags = {row["id"]: row.get("include_in_available") for row in accounts}
    assert flags[str(reserve.id)] is False
    assert flags[str(test_account.id)] is True
    collections = (await client.get("/api/collections", headers=headers)).json()
    assert [(c["name"], c["account_ids"]) for c in collections] == [("Synthetic group", [str(test_account.id)])]

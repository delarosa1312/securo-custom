"""#33 over REST: the delete preview and the installment cancellation answer as the MCP tools do, with the
screen's write gate. Synthetic data."""

import uuid

import pytest

import mcp_server.tools  # noqa: F401
from mcp_server.auth import CallContext
from mcp_server.registry import REGISTRY
from tests.fork._delete_data import card, ids, purchase, series_rows, snapshot
from tests.fork._lifecycle_data import other_workspace


@pytest.mark.asyncio
async def test_cancel_preview_then_apply_matches_mcp(client, auth_headers, session, test_user, test_workspace):
    acc = await card(session, test_user, test_workspace)
    rows = await purchase(session, test_user, test_workspace, acc)
    path = f"/api/transactions/{rows[2].id}/cancel-installments"
    before = await snapshot(session, test_workspace)

    preview = await client.post(path, headers=auth_headers, json={"preview": True})
    assert preview.status_code == 200, preview.text
    body = preview.json()
    assert body["amount_cancelled"] == "149.80" and body["applied"] is False
    assert body["apply_body"] == {"transaction_ids": ids(rows[2:])}
    assert body["series_after"] == [{"parcels": 2, "total": "150.07", "reads": "2 charges totaling 150.07", "numbers": [1, 2]}]
    mcp = await REGISTRY["propose_cancel_installments"].handler(
        session=session, ctx=CallContext(user_id=test_user.id, conversation_id=uuid.uuid4()),
        transaction_id=str(rows[2].id),
    )
    assert [r["id"] for r in mcp["deleted"]] == [r["id"] for r in body["deleted"]]
    assert mcp["amount_cancelled"] == float(body["amount_cancelled"])
    assert await snapshot(session, test_workspace) == before

    applied = await client.post(path, headers=auth_headers, json=body["apply_body"])
    assert applied.status_code == 200, applied.text
    assert applied.json()["applied"] is True
    assert sorted(applied.json()["deleted_ids"]) == sorted(ids(rows[2:]))
    assert [r.installment_number for r in await series_rows(session, test_workspace, rows[0].installment_series_id)] == [1, 2]
    gone = await client.post(path, headers=auth_headers, json={})
    assert gone.status_code == 404


@pytest.mark.asyncio
async def test_refusals_and_write_gate(client, auth_headers, viewer_auth_headers, session, test_user, test_workspace):
    acc = await card(session, test_user, test_workspace)
    rows = await purchase(session, test_user, test_workspace, acc)
    before = await snapshot(session, test_workspace)

    posted = await client.post(
        f"/api/transactions/{rows[0].id}/cancel-installments", headers=auth_headers,
        json={"transaction_ids": [str(rows[1].id)]},
    )
    assert posted.status_code == 400 and "Parcel 2 is posted" in posted.text
    viewer = await client.post(f"/api/transactions/{rows[2].id}/cancel-installments", headers=viewer_auth_headers, json={})
    assert viewer.status_code == 403
    impact = await client.get(f"/api/transactions/{rows[1].id}/delete-impact", headers=viewer_auth_headers)
    assert impact.status_code == 200
    assert [r["parcel"] for r in impact.json()["deleted"]] == ["2/4"]
    assert impact.json()["apply_endpoint"] == f"DELETE /api/transactions/{rows[1].id}"
    assert await snapshot(session, test_workspace) == before

    stranger = await other_workspace(session, test_user)
    their_card = await card(session, test_user, stranger, name="Other card")
    theirs = await purchase(session, test_user, stranger, their_card)
    assert (await client.get(f"/api/transactions/{theirs[2].id}/delete-impact", headers=auth_headers)).status_code == 404
    assert (
        await client.post(f"/api/transactions/{theirs[2].id}/cancel-installments", headers=auth_headers, json={})
    ).status_code == 404

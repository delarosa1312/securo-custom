"""#27: pay off the rest of an installment purchase from one pending parcel, on REST and MCP. The issue's example:
"Synthetic Desk", 5 x 100.00 on a card, paid off at parcel 2 for 400.00: parcel 2 posted at 400.00, parcels 3 to 5
gone, the series 2/2, "2 charges totaling 500.00". Synthetic."""

import uuid
from datetime import timedelta
from decimal import Decimal

import pytest
import pytest_asyncio

import mcp_server.tools  # noqa: F401
from app.core.app_clock import app_today
from app.models.transaction import Transaction
from app.services import transaction_service
from mcp_server.auth import CallContext
from mcp_server.registry import REGISTRY
from tests.fork._delete_data import card, purchase, series_rows, snapshot
from tests.fork._lifecycle_data import other_workspace

pytestmark = pytest.mark.asyncio

DESK = (("100.00", "posted"),) + (("100.00", "pending"),) * 4
TOOL = "propose_pay_off_installments"


@pytest_asyncio.fixture
async def ext(test_user) -> CallContext:
    return CallContext(user_id=test_user.id, conversation_id=uuid.uuid4(), external=True)


async def _desk(session, user, ws, acc=None):
    acc = acc or await card(session, user, ws)
    # Parcel 1 twenty days ago (posted), parcel 2 about ten days ahead, 3 to 5 later.
    return await purchase(session, user, ws, acc, DESK, description="Synthetic Desk", start=app_today() - timedelta(days=20))


def _url(row) -> str:
    return f"/api/transactions/{row.id}/pay-off"


async def test_the_issues_example(client, auth_headers, session, test_user, test_workspace):
    rows = await _desk(session, test_user, test_workspace)
    before = await snapshot(session, test_workspace)

    preview = await client.post(_url(rows[1]), headers=auth_headers, json={"preview": True})
    assert preview.status_code == 200, preview.text
    body = preview.json()
    assert body["payment"]["parcel"] == "2/5" and body["payment"]["status"] == "posted"
    assert (body["payment"]["date"], Decimal(body["payment"]["amount"])) == (app_today().isoformat(), Decimal("400.00"))
    assert body["payment"]["was"]["status"] == "pending"
    assert Decimal(body["default_amount"]) == Decimal("400.00")
    assert [r["parcel"] for r in body["removed"]] == ["3/5", "4/5", "5/5"] and body["kept"] == []
    assert body["series_after"]["parcels"] == 2 and Decimal(body["series_after"]["total"]) == Decimal("500.00")
    assert body["series_after"]["numbers"] == [1, 2]
    assert body["apply_body"]["transaction_ids"] == [str(r.id) for r in rows[2:]]
    assert await snapshot(session, test_workspace) == before

    applied = await client.post(_url(rows[1]), headers=auth_headers, json=body["apply_body"])
    assert applied.status_code == 200, applied.text
    assert applied.json()["applied"] is True
    assert sorted(applied.json()["removed_ids"]) == sorted(str(r.id) for r in rows[2:])
    left = await series_rows(session, test_workspace, rows[0].installment_series_id)
    assert [(r.installment_number, r.amount, r.status) for r in left] == [
        (1, Decimal("100.00"), "posted"), (2, Decimal("400.00"), "posted"),
    ]
    assert left[1].date == app_today()
    assert {(r.total_installments, r.installment_total_amount) for r in left} == {(2, Decimal("500.00"))}


async def test_a_discount_and_a_date(client, auth_headers, session, test_user, test_workspace):
    rows = await _desk(session, test_user, test_workspace)
    paid_on = app_today() - timedelta(days=2)
    applied = await client.post(
        _url(rows[1]), headers=auth_headers,
        json={"amount": "350.00", "paid_on": paid_on.isoformat(), "transaction_ids": [str(r.id) for r in rows[2:]]},
    )
    assert applied.status_code == 200, applied.text
    left = await series_rows(session, test_workspace, rows[0].installment_series_id)
    assert [(r.amount, r.date) for r in left][1] == (Decimal("350.00"), paid_on)
    assert {(r.total_installments, r.installment_total_amount) for r in left} == {(2, Decimal("450.00"))}


async def test_a_later_parcel_marked_paid_stays(client, auth_headers, session, test_user, test_workspace):
    rows = await _desk(session, test_user, test_workspace)
    rows[3].is_paid = True  # 4/5 paid ahead
    await session.commit()
    body = (await client.post(_url(rows[1]), headers=auth_headers, json={"preview": True})).json()
    assert [r["parcel"] for r in body["removed"]] == ["3/5", "5/5"]
    assert [(r["parcel"], r["note_code"]) for r in body["kept"]] == [("4/5", "paid")]
    assert Decimal(body["default_amount"]) == Decimal("300.00")
    assert body["series_after"]["numbers"] == [1, 2, 4]
    assert body["series_after"]["parcels"] == 4 and Decimal(body["series_after"]["total"]) == Decimal("500.00")

    assert (await client.post(_url(rows[1]), headers=auth_headers, json=body["apply_body"])).status_code == 200
    left = await series_rows(session, test_workspace, rows[0].installment_series_id)
    assert [(r.installment_number, r.amount, r.status, r.is_paid) for r in left] == [
        (1, Decimal("100.00"), "posted", False), (2, Decimal("300.00"), "posted", False),
        (4, Decimal("100.00"), "pending", True),
    ]
    assert {(r.total_installments, r.installment_total_amount) for r in left} == {(4, Decimal("500.00"))}


async def test_the_last_parcel_is_posted_with_nothing_removed(client, auth_headers, session, test_user, test_workspace):
    rows = await _desk(session, test_user, test_workspace)
    applied = await client.post(_url(rows[4]), headers=auth_headers, json={"amount": "90.00", "transaction_ids": []})
    assert applied.status_code == 200, applied.text
    assert applied.json()["removed_ids"] == []
    left = await series_rows(session, test_workspace, rows[0].installment_series_id)
    assert [(r.amount, r.status) for r in left][4] == (Decimal("90.00"), "posted")
    assert {(r.total_installments, r.installment_total_amount) for r in left} == {(5, Decimal("490.00"))}


async def test_refusals_write_nothing(client, auth_headers, viewer_auth_headers, session, test_user, test_workspace):
    acc = await card(session, test_user, test_workspace)
    rows = await _desk(session, test_user, test_workspace, acc)
    plain = Transaction(
        id=uuid.uuid4(), user_id=test_user.id, workspace_id=test_workspace.id, account_id=acc.id,
        description="Synthetic Coffee", amount=Decimal("9.50"), currency="BRL", date=app_today(), type="debit",
        source="manual", status="pending",
    )
    session.add(plain)
    await session.commit()
    before = await snapshot(session, test_workspace)

    async def refused(row, payload, code=400, headers=auth_headers):
        response = await client.post(_url(row), headers=headers, json=payload)
        assert response.status_code == code, response.text
        return response.json()["detail"]

    assert await refused(rows[0], {"preview": True}) == "Only a pending installment can carry the payoff"
    assert (await refused(plain, {"preview": True})).startswith("Only an installment purchase made in Securo")
    assert await refused(rows[1], {"preview": True, "paid_on": (app_today() + timedelta(days=1)).isoformat()}) == (
        "The payoff date cannot be after today"
    )
    assert await refused(rows[1], {"preview": True, "paid_on": (app_today() - timedelta(days=40)).isoformat()}) == (
        "The payoff date cannot be before the purchase date"
    )
    assert await refused(rows[1], {"transaction_ids": [str(rows[2].id)]}) == (
        "The installments changed since the preview; preview the payoff again"
    )
    await refused(rows[1], {"amount": "0"}, code=422)
    await refused(rows[1], {"preview": True, "amount": "99999999999999.00"}, code=422)
    await refused(rows[1], {"preview": True, "amount": "0.004"}, code=422)
    assert await refused(rows[1], {}) == "Send transaction_ids as the preview's apply_body lists them"
    await refused(rows[1], {}, code=403, headers=viewer_auth_headers)
    assert await refused(type("Row", (), {"id": uuid.uuid4()}), {"preview": True}, code=404) == "Transaction not found"
    assert await snapshot(session, test_workspace) == before


async def test_another_workspace_and_a_bank_purchase(client, auth_headers, session, test_user, test_workspace):
    stranger = await other_workspace(session, test_user)
    theirs = await _desk(session, test_user, stranger, await card(session, test_user, stranger, name="Synthetic Other"))
    response = await client.post(_url(theirs[1]), headers=auth_headers, json={"preview": True})
    assert response.status_code == 404

    rows = await _desk(session, test_user, test_workspace)
    rows[4].source = "sync"
    await session.commit()
    response = await client.post(_url(rows[1]), headers=auth_headers, json={"preview": True})
    assert response.status_code == 400 and "a bank reports its own payoff" in response.json()["detail"]


async def test_a_parcel_posted_after_the_preview_is_refused(client, auth_headers, session, test_user, test_workspace):
    rows = await _desk(session, test_user, test_workspace)
    body = (await client.post(_url(rows[1]), headers=auth_headers, json={"preview": True})).json()
    rows[3].status = "posted"
    await session.commit()
    before = await snapshot(session, test_workspace)
    response = await client.post(_url(rows[1]), headers=auth_headers, json=body["apply_body"])
    assert response.status_code == 400
    assert await snapshot(session, test_workspace) == before


async def test_a_failed_delete_writes_nothing(client, auth_headers, session, test_user, test_workspace, monkeypatch):
    rows = await _desk(session, test_user, test_workspace)
    before = await snapshot(session, test_workspace)
    was = (rows[1].amount, rows[1].date, rows[1].status, rows[1].effective_date, rows[1].amount_primary)

    async def broken(*args, **kwargs):
        raise ValueError("Synthetic delete failure")

    monkeypatch.setattr(transaction_service, "bulk_delete_transactions", broken)
    response = await client.post(
        _url(rows[1]), headers=auth_headers, json={"transaction_ids": [str(r.id) for r in rows[2:]]}
    )
    assert response.status_code == 400 and response.json()["detail"] == "Synthetic delete failure"
    left = await series_rows(session, test_workspace, rows[0].installment_series_id)
    assert (left[1].amount, left[1].date, left[1].status, left[1].effective_date, left[1].amount_primary) == was
    assert await snapshot(session, test_workspace) == before


async def test_a_rollback_asked_inside_aborts_the_whole_payoff(
    client, auth_headers, session, test_user, test_workspace, monkeypatch
):
    rows = await _desk(session, test_user, test_workspace)
    before = await snapshot(session, test_workspace)
    real = transaction_service.bulk_delete_transactions

    async def deadlocked(session_, *args, **kwargs):
        await real(session_, *args, **kwargs)
        await session_.rollback()  # what resync_after_delete does on a database error

    monkeypatch.setattr(transaction_service, "bulk_delete_transactions", deadlocked)
    response = await client.post(
        _url(rows[1]), headers=auth_headers, json={"transaction_ids": [str(r.id) for r in rows[2:]]}
    )
    assert response.status_code == 400
    assert response.json()["detail"] == "The installments changed while paying off; nothing was saved, try again"
    assert await snapshot(session, test_workspace) == before


async def test_mcp_previews_then_applies(session, test_user, test_workspace, ext):
    rows = await _desk(session, test_user, test_workspace)
    before = await snapshot(session, test_workspace)
    preview = await REGISTRY[TOOL].handler(session=session, ctx=ext, transaction_id=str(rows[1].id), amount=380)
    assert "applied" not in preview and "error" not in preview
    assert preview["payment"]["amount"] == 380.0 and preview["series_after"]["reads"] == "2 charges totaling 480.00"
    internal = CallContext(user_id=test_user.id, conversation_id=uuid.uuid4(), external=False)
    viewer = CallContext(user_id=test_user.id, conversation_id=uuid.uuid4(), external=True, role="viewer")
    no_ids = await REGISTRY[TOOL].handler(session=session, ctx=ext, transaction_id=str(rows[1].id), apply=True)
    assert no_ids["error"] == "Send transaction_ids as the preview's apply_body lists them"
    assert preview["apply_body"]["amount"] == 380.0
    for ctx in (internal, viewer):
        assert "applied" not in await REGISTRY[TOOL].handler(
            session=session, ctx=ctx, transaction_id=str(rows[1].id), amount=380, apply=True
        )
    assert await snapshot(session, test_workspace) == before

    body = preview["apply_body"]
    done = await REGISTRY[TOOL].handler(
        session=session, ctx=ext, transaction_id=str(rows[1].id), amount=float(body["amount"]),
        paid_on=body["paid_on"], transaction_ids=body["transaction_ids"], apply=True,
    )
    assert done["applied"] is True and len(done["removed_ids"]) == 3
    assert done["payment"]["amount"] == 380.0
    left = await series_rows(session, test_workspace, rows[0].installment_series_id)
    assert {(r.total_installments, r.installment_total_amount) for r in left} == {(2, Decimal("480.00"))}
    again = await REGISTRY[TOOL].handler(session=session, ctx=ext, transaction_id=str(rows[1].id))
    assert again == {"error": "Only a pending installment can carry the payoff"}


async def test_only_from_a_parcel_still_to_come(client, auth_headers, session, test_user, test_workspace):
    """Q46: a pending parcel dated today or earlier may already be on a bill; one marked paid is paid."""
    rows = await _desk(session, test_user, test_workspace)
    rows[1].date = app_today() - timedelta(days=1)
    rows[2].is_paid = True
    await session.commit()
    for row, detail in (
        (rows[1], "Dated today or earlier, so it may already be on a bill; pay off from 4/5"),
        (rows[2], "Marked paid; pay off from 4/5"),
    ):
        response = await client.post(_url(row), headers=auth_headers, json={"preview": True})
        assert (response.status_code, response.json()["detail"]) == (400, detail)
    rows[3].status = rows[4].status = "posted"
    await session.commit()
    response = await client.post(_url(rows[1]), headers=auth_headers, json={"preview": True})
    assert response.json()["detail"] == (
        "Dated today or earlier, so it may already be on a bill; no installment after it is still to come"
    )


async def test_an_all_installments_rename_keeps_the_payment(client, auth_headers, session, test_user, test_workspace):
    """Q45: the dialog sends the opened row's amount back; an unchanged amount is not sent to the other parcels."""
    rows = await _desk(session, test_user, test_workspace)
    body = (await client.post(_url(rows[1]), headers=auth_headers, json={"preview": True})).json()
    assert (await client.post(_url(rows[1]), headers=auth_headers, json=body["apply_body"])).status_code == 200

    renamed = await client.patch(
        f"/api/transactions/{rows[0].id}", headers=auth_headers,
        json={"description": "Synthetic Standing Desk", "amount": "100.00", "apply_to": "all"},
    )
    assert renamed.status_code == 200, renamed.text
    left = await series_rows(session, test_workspace, rows[0].installment_series_id)
    assert [(r.description, r.amount) for r in left] == [
        ("Synthetic Standing Desk", Decimal("100.00")), ("Synthetic Standing Desk", Decimal("400.00")),
    ]
    assert {r.installment_total_amount for r in left} == {Decimal("500.00")}

    # A typed new amount with "All installments" still reaches every parcel (Q25).
    typed = await client.patch(
        f"/api/transactions/{rows[0].id}", headers=auth_headers, json={"amount": "120.00", "apply_to": "all"}
    )
    assert typed.status_code == 200, typed.text
    left = await series_rows(session, test_workspace, rows[0].installment_series_id)
    assert [r.amount for r in left] == [Decimal("120.00"), Decimal("120.00")]


class _Storage:
    """Records what the payoff deletes from storage."""

    def __init__(self):
        self.deleted: list[str] = []

    async def delete(self, key: str) -> None:
        self.deleted.append(key)


async def _receipt(session, user, ws, row) -> str:
    from app.models.transaction_attachment import TransactionAttachment

    key = f"synthetic/{uuid.uuid4()}.pdf"
    session.add(TransactionAttachment(
        id=uuid.uuid4(), transaction_id=row.id, user_id=user.id, workspace_id=ws.id, filename="receipt.pdf",
        storage_key=key, content_type="application/pdf", size=10,
    ))
    await session.commit()
    return key


async def _receipts(session, keys) -> list[str]:
    from sqlalchemy import select

    from app.models.transaction_attachment import TransactionAttachment

    found = await session.execute(
        select(TransactionAttachment.storage_key).where(TransactionAttachment.storage_key.in_(keys))
        .execution_options(populate_existing=True)
    )
    return list(found.scalars().all())


async def test_an_aborted_payoff_keeps_the_removed_parcels_files(
    client, auth_headers, session, test_user, test_workspace, monkeypatch
):
    from app.services import attachment_service

    storage = _Storage()
    monkeypatch.setattr(attachment_service, "get_storage_provider", lambda: storage)
    rows = await _desk(session, test_user, test_workspace)
    key = await _receipt(session, test_user, test_workspace, rows[3])
    real = transaction_service.bulk_delete_transactions

    async def deadlocked(session_, *args, **kwargs):
        await real(session_, *args, **kwargs)  # upstream's delete runs its file cleanup in here
        await session_.rollback()

    monkeypatch.setattr(transaction_service, "bulk_delete_transactions", deadlocked)
    response = await client.post(
        _url(rows[1]), headers=auth_headers, json={"transaction_ids": [str(r.id) for r in rows[2:]]}
    )
    assert response.status_code == 400
    assert storage.deleted == []
    assert await _receipts(session, [key]) == [key]


async def test_a_payoff_deletes_the_removed_parcels_files_after_it_commits(
    client, auth_headers, session, test_user, test_workspace, monkeypatch
):
    from app.fork import deferred_files
    from app.services import attachment_service

    storage = _Storage()
    monkeypatch.setattr(attachment_service, "get_storage_provider", lambda: storage)
    rows = await _desk(session, test_user, test_workspace)
    key = await _receipt(session, test_user, test_workspace, rows[4])
    committed: list[bool] = []
    real_delete = deferred_files.delete_files

    async def after_commit(keys):
        # The parcel is gone (committed) before any file goes. SQLite keeps the attachment row (no cascade).
        gone = await session.get(Transaction, rows[4].id, populate_existing=True)
        committed.append(gone is None)
        await real_delete(keys)

    monkeypatch.setattr(deferred_files, "delete_files", after_commit)
    response = await client.post(
        _url(rows[1]), headers=auth_headers, json={"transaction_ids": [str(r.id) for r in rows[2:]]}
    )
    assert response.status_code == 200, response.text
    assert storage.deleted == [key] and committed == [True]
    # Outside a payoff, upstream's delete cleans files at once, as before.
    other = await _desk(session, test_user, test_workspace)
    plain = await _receipt(session, test_user, test_workspace, other[4])
    await transaction_service.bulk_delete_transactions(session, test_workspace.id, [other[4].id])
    assert plain in storage.deleted

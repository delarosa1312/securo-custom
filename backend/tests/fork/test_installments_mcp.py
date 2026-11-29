"""#26 over MCP: create an installment purchase, edit it with the screen's scopes, confirm a pending parcel, each
previewed first and applied through upstream's own services. "Synthetic Laptop", 10 x 150.00. Synthetic."""

import uuid
from datetime import timedelta
from decimal import Decimal

import pytest
import pytest_asyncio

import mcp_server.tools  # noqa: F401
from app.core.app_clock import app_today
from app.models.transaction import Transaction
from mcp_server.auth import CallContext
from mcp_server.registry import REGISTRY
from tests.fork._delete_data import card, purchase, series_rows, snapshot

pytestmark = pytest.mark.asyncio

CREATE, UPDATE, POST = "propose_create_installments", "propose_update_installments", "propose_post_installment"
LAPTOP = tuple([("150.00", "posted")] * 3 + [("150.00", "pending")] * 7)


@pytest_asyncio.fixture
async def ext(test_user) -> CallContext:
    return CallContext(user_id=test_user.id, conversation_id=uuid.uuid4(), external=True)


def _call(name):
    return REGISTRY[name].handler


async def _laptop(session, user, ws, acc):
    return await purchase(
        session, user, ws, acc, LAPTOP, description="Synthetic Laptop", start=app_today() - timedelta(days=78)
    )


async def test_tools_are_proposals():
    for name in (CREATE, UPDATE, POST):
        assert REGISTRY[name].is_proposal


async def test_create_previews_every_parcel_then_creates_the_series(session, test_user, test_workspace, ext):
    acc = await card(session, test_user, test_workspace)
    first = app_today().replace(day=12)
    ask = dict(account_id=str(acc.id), description="Synthetic Laptop", amount=150, installments=10, date=first.isoformat())
    before = await snapshot(session, test_workspace)

    preview = await _call(CREATE)(session=session, ctx=ext, **ask)
    assert "error" not in preview and "applied" not in preview
    assert [p["parcel"] for p in preview["parcels"]] == [f"{n}/10" for n in range(1, 11)]
    assert [p["status"] for p in preview["parcels"]] == ["posted"] + ["pending"] * 9
    assert preview["parcels"][1]["date"][8:] == "12" and preview["total"] == 1500.0
    assert await snapshot(session, test_workspace) == before

    internal = CallContext(user_id=test_user.id, conversation_id=uuid.uuid4(), external=False)
    viewer = CallContext(user_id=test_user.id, conversation_id=uuid.uuid4(), external=True, role="viewer")
    for ctx in (internal, viewer):
        assert "applied" not in await _call(CREATE)(session=session, ctx=ctx, apply=True, **ask)
    assert await snapshot(session, test_workspace) == before

    applied = await _call(CREATE)(session=session, ctx=ext, apply=True, **ask)
    assert applied["applied"] is True and len(applied["created_ids"]) == 10
    made = await session.get(Transaction, uuid.UUID(applied["created_ids"][0]))
    rows = await series_rows(session, test_workspace, made.installment_series_id)
    assert [(r.installment_number, r.amount, r.status) for r in rows][:2] == [
        (1, Decimal("150.00"), "posted"), (2, Decimal("150.00"), "pending"),
    ]
    assert {r.installment_total_amount for r in rows} == {Decimal("1500.00")}

    # The same purchase asked again: the first parcel is already recorded and the apply is refused.
    again = await _call(CREATE)(session=session, ctx=ext, apply=True, **ask)
    assert [r["id"] for r in again["already_recorded"]] == [applied["created_ids"][0]]
    assert again["error"].startswith("Already recorded:") and "applied" not in again
    twice = await _call(CREATE)(session=session, ctx=ext, apply=True, allow_duplicate=True, **ask)
    assert twice["applied"] is True


async def test_create_refusals(session, test_user, test_workspace, ext):
    acc = await card(session, test_user, test_workspace)
    ask = dict(account_id=str(acc.id), description="Synthetic Laptop", amount=150, installments=10, date="2026-12-12")
    assert (await _call(CREATE)(session=session, ctx=ext, **{**ask, "account_id": str(uuid.uuid4())})) == {
        "error": "account not found"
    }
    assert (await _call(CREATE)(session=session, ctx=ext, **{**ask, "category_id": str(uuid.uuid4())})) == {
        "error": "Category not found"
    }
    assert "error" in await _call(CREATE)(session=session, ctx=ext, **{**ask, "installments": 1})
    assert (await _call(CREATE)(session=session, ctx=ext, **{**ask, "date": "12/12"})) == {"error": "invalid date"}


async def test_this_and_future_leaves_a_paid_ahead_parcel_at_its_amount(session, test_user, test_workspace, ext):
    acc = await card(session, test_user, test_workspace)
    rows = await _laptop(session, test_user, test_workspace, acc)
    rows[5].status = "posted"  # 6/10 paid ahead
    await session.commit()
    before = await snapshot(session, test_workspace)

    preview = await _call(UPDATE)(session=session, ctx=ext, transaction_id=str(rows[3].id), apply_to="future", amount=140)
    assert [c["parcel"] for c in preview["changed"]] == [f"{n}/10" for n in range(4, 11)]
    assert [c["changes"] for c in preview["changed"]][:3] == [{"amount": 140.0}, {"amount": 140.0}, {}]
    assert [k["parcel"] for k in preview["kept_amount"]] == ["6/10"]
    assert preview["series_after"] == {"parcels": 10, "total": 1440.0}
    assert preview["apply_body"] == {"amount": "140.00", "apply_to": "future"}
    assert await snapshot(session, test_workspace) == before

    applied = await _call(UPDATE)(
        session=session, ctx=ext, transaction_id=str(rows[3].id), apply_to="future", amount=140, apply=True
    )
    assert applied["applied"] is True
    after = await series_rows(session, test_workspace, rows[0].installment_series_id)
    assert [r.amount for r in after] == [Decimal("150.00")] * 3 + [Decimal("140.00")] * 2 + [Decimal("150.00")] + [
        Decimal("140.00")
    ] * 4
    assert {r.installment_total_amount for r in after} == {Decimal("1440.00")}


async def test_all_and_this_scopes(session, test_user, test_workspace, ext):
    acc = await card(session, test_user, test_workspace)
    rows = await _laptop(session, test_user, test_workspace, acc)
    renamed = await _call(UPDATE)(
        session=session, ctx=ext, transaction_id=str(rows[4].id), apply_to="all", description="Synthetic Notebook",
        apply=True,
    )
    assert len(renamed["changed"]) == 10 and renamed["applied"] is True
    assert {r.description for r in await series_rows(session, test_workspace, rows[0].installment_series_id)} == {
        "Synthetic Notebook"
    }
    one = await _call(UPDATE)(session=session, ctx=ext, transaction_id=str(rows[4].id), apply_to="this", notes="gift")
    assert [c["parcel"] for c in one["changed"]] == ["5/10"] and "series_after" not in one


async def test_update_refusals(session, test_user, test_workspace, ext):
    acc = await card(session, test_user, test_workspace)
    rows = await _laptop(session, test_user, test_workspace, acc)
    plain = Transaction(
        id=uuid.uuid4(), user_id=test_user.id, workspace_id=test_workspace.id, account_id=acc.id,
        description="Synthetic Coffee", amount=Decimal("9.50"), currency="BRL", date=app_today(), type="debit",
        source="manual", status="posted",
    )
    session.add(plain)
    await session.commit()
    anchor = str(rows[3].id)
    assert (await _call(UPDATE)(session=session, ctx=ext, transaction_id=anchor, apply_to="all"))["error"] == (
        "no changes provided"
    )
    assert "error" in await _call(UPDATE)(session=session, ctx=ext, transaction_id=anchor, apply_to="some", amount=1)
    assert (await _call(UPDATE)(session=session, ctx=ext, transaction_id=str(plain.id), apply_to="all", amount=1))[
        "error"
    ].startswith("this transaction is not part of an installment purchase")
    assert (await _call(UPDATE)(session=session, ctx=ext, transaction_id=str(uuid.uuid4()), apply_to="all", amount=1)) == {
        "error": "transaction not found"
    }
    assert "error" in await _call(UPDATE)(
        session=session, ctx=ext, transaction_id=anchor, apply_to="all", category_id=str(uuid.uuid4())
    )


async def test_a_synced_parcels_amount_is_refused_before_anything_is_written(session, test_user, test_workspace, ext):
    acc = await card(session, test_user, test_workspace)
    purchased = app_today() - timedelta(days=40)
    phone = [
        Transaction(
            id=uuid.uuid4(), user_id=test_user.id, workspace_id=test_workspace.id, account_id=acc.id,
            description="Synthetic Phone", amount=Decimal("80.00"), currency="BRL",
            date=purchased + timedelta(days=30 * (n - 1)), type="debit", source="sync",
            status="posted" if n == 1 else "pending", installment_number=n, total_installments=3,
            installment_total_amount=Decimal("240.00"), installment_purchase_date=purchased,
        )
        for n in (1, 2, 3)
    ]
    session.add_all(phone)
    await session.commit()
    refused = await _call(UPDATE)(session=session, ctx=ext, transaction_id=str(phone[1].id), apply_to="all", amount=70)
    assert refused == {"error": "Cannot change amount or date on a synchronized transaction"}
    renamed = await _call(UPDATE)(
        session=session, ctx=ext, transaction_id=str(phone[1].id), apply_to="all", description="Synthetic Mobile",
        apply=True,
    )
    assert renamed["applied"] is True and len(renamed["changed"]) == 3
    assert (await _call(POST)(session=session, ctx=ext, transaction_id=str(phone[2].id)))["error"] == refused["error"]


async def test_post_a_pending_parcel_today(session, test_user, test_workspace, ext):
    acc = await card(session, test_user, test_workspace)
    rows = await _laptop(session, test_user, test_workspace, acc)
    before = await snapshot(session, test_workspace)
    preview = await _call(POST)(session=session, ctx=ext, transaction_id=str(rows[4].id))
    assert preview["target"]["parcel"] == "5/10" and preview["target"]["status"] == "pending"
    assert preview["changes"] == {"status": "posted", "date": app_today().isoformat()}
    assert await snapshot(session, test_workspace) == before

    applied = await _call(POST)(session=session, ctx=ext, transaction_id=str(rows[4].id), apply=True)
    assert applied["applied"] is True
    after = await series_rows(session, test_workspace, rows[0].installment_series_id)
    assert (after[4].status, after[4].date) == ("posted", app_today())
    assert [r.status for r in after].count("posted") == 4

    assert (await _call(POST)(session=session, ctx=ext, transaction_id=str(rows[4].id)))["error"] == (
        "this parcel is already posted"
    )

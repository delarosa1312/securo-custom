"""#159: arguments a client adds at the apply because the preview said so (`apply_body`, `acknowledged`,
`allow_duplicate`). A preview without them followed by an apply with them is the flow; the stale check allows it, and
the tools still validate them on the apply. Synthetic data."""

import uuid
from datetime import timedelta

import pytest
import pytest_asyncio
from sqlalchemy import func, select

import mcp_server.tools  # noqa: F401
from app.core.app_clock import app_today
from app.fork import mcp_proposals as mp
from app.models.category import Category
from app.models.transaction import Transaction
from mcp_server.auth import CallContext
from mcp_server.registry import REGISTRY, call_tool
from tests.fork._delete_data import card, ids, purchase
from tests.fork._proposal_store import FakeRedis
from tests.fork._transfer_data import account
from tests.fork.test_category_management import MARKER, _fresh, _tx, _world
from tests.fork.test_installment_recognition import store_run
from tests.fork.test_installment_settlement import _recognized
from unittest.mock import patch


@pytest.fixture
def store():
    fake = FakeRedis()

    async def _get():
        return fake

    with patch("app.core.redis.get_redis", _get):
        yield fake


@pytest_asyncio.fixture
async def ext(test_user, test_workspace, store) -> CallContext:
    return CallContext(user_id=test_user.id, workspace_id=test_workspace.id, external=True)


async def _call(session, ctx, tool, **args):
    return await call_tool(session, ctx, tool, args)


def test_every_listed_argument_exists_on_its_tool():
    for tool, spec in mp.APPLY_ONLY.items():
        properties = REGISTRY[tool].parameters["properties"]
        for name in spec.get("strip", frozenset()) | spec.get("echo", frozenset()):
            assert name in properties, (tool, name)


@pytest.mark.asyncio
async def test_payoff_applies_with_the_preview_apply_body(session, test_user, test_workspace, ext):
    acc = await card(session, test_user, test_workspace)
    rows = await purchase(session, test_user, test_workspace, acc, (("100.00", "posted"),) + (("100.00", "pending"),) * 4,
                          start=app_today() - timedelta(days=20))
    anchor, tail = str(rows[1].id), ids(rows[2:])
    preview = await _call(session, ext, "propose_pay_off_installments", transaction_id=anchor)
    assert preview["status"] == "preview"
    body = preview["apply_body"]
    # A different payment than the one previewed is stale, an echo of the previewed one is not.
    other = await _call(session, ext, "propose_pay_off_installments", transaction_id=anchor, apply=True,
                        proposal_id=preview["proposal_id"], **{**body, "amount": 1.0})
    assert other["error_code"] == "stale_proposal"
    again = await _call(session, ext, "propose_pay_off_installments", transaction_id=anchor)
    done = await _call(session, ext, "propose_pay_off_installments", transaction_id=anchor, apply=True,
                       proposal_id=again["proposal_id"], **body)
    assert done["status"] == "applied" and sorted(done["removed_ids"]) == sorted(tail), done


@pytest.mark.asyncio
async def test_cancel_installments_applies_with_the_selected_ids(session, test_user, test_workspace, ext):
    acc = await card(session, test_user, test_workspace)
    rows = await purchase(session, test_user, test_workspace, acc)
    anchor, tail = str(rows[2].id), ids(rows[2:])
    preview = await _call(session, ext, "propose_cancel_installments", transaction_id=anchor)
    done = await _call(session, ext, "propose_cancel_installments", transaction_id=anchor, apply=True,
                       proposal_id=preview["proposal_id"], transaction_ids=preview["apply_body"]["transaction_ids"])
    assert done["status"] == "applied" and done["deleted_ids"] == sorted(tail), done


@pytest.mark.asyncio
async def test_ids_sent_with_the_preview_must_be_the_ones_applied(session, test_user, test_workspace, ext):
    acc = await card(session, test_user, test_workspace)
    rows = await purchase(session, test_user, test_workspace, acc)
    anchor, tail = str(rows[2].id), ids(rows[2:])
    preview = await _call(session, ext, "propose_cancel_installments", transaction_id=anchor, transaction_ids=tail)
    changed = await _call(session, ext, "propose_cancel_installments", transaction_id=anchor, apply=True,
                          proposal_id=preview["proposal_id"], transaction_ids=tail[:1])
    assert changed["error_code"] == "stale_proposal"


@pytest.mark.asyncio
async def test_merge_categories_echoes_archive(session, test_user, test_workspace, ext):
    _, src, dst, tx, *_ = await _world(session, test_user, test_workspace)
    src_id, dst_id, tx_id = src.id, dst.id, tx.id
    args = {"source_id": str(src_id), "target_id": str(dst_id)}
    preview = await _call(session, ext, "propose_merge_categories", **args)
    done = await _call(session, ext, "propose_merge_categories", **args, archive=True, apply=True, proposal_id=preview["proposal_id"])
    assert done["status"] == "applied"
    assert (await _fresh(session, Transaction, tx_id)).category_id == dst_id


@pytest.mark.asyncio
async def test_merge_that_deletes_instead_of_archiving_was_never_previewed(session, test_user, test_workspace, ext):
    _, src, dst, *_ = await _world(session, test_user, test_workspace)
    src_id = src.id
    args = {"source_id": str(src_id), "target_id": str(dst.id)}
    preview = await _call(session, ext, "propose_merge_categories", **args)
    deleting = await _call(session, ext, "propose_merge_categories", **args, archive=False, apply=True, proposal_id=preview["proposal_id"])
    assert deleting["error_code"] == "stale_proposal"
    assert await _fresh(session, Category, src_id) is not None


@pytest.mark.asyncio
async def test_migrate_tags_applies_with_ids_from_the_preview(session, test_user, test_workspace, ext):
    acc = await card(session, test_user, test_workspace, "Synthetic Tag Card")
    row = await _tx(session, test_user, test_workspace, acc, None, notes=MARKER)
    await session.commit()
    row_id = row.id
    preview = await _call(session, ext, "propose_migrate_imported_tags")
    assert preview["status"] == "preview"
    done = await _call(session, ext, "propose_migrate_imported_tags", transaction_ids=[str(row_id)], apply=True,
                       proposal_id=preview["proposal_id"])
    assert done["status"] == "applied" and done["changed"] == 1, done


@pytest.mark.asyncio
async def test_recognize_applies_with_the_candidates_apply_body(session, test_user, test_workspace, ext):
    acc = await card(session, test_user, test_workspace)
    rows = await store_run(session, test_user, test_workspace, acc)
    row_ids = [str(r.id) for r in rows]
    preview = await _call(session, ext, "propose_recognize_installments")
    candidate = preview["candidates"][0]
    assert candidate["apply_body"]["transaction_ids"] == row_ids
    done = await _call(session, ext, "propose_recognize_installments", apply=True, proposal_id=preview["proposal_id"],
                       transaction_ids=row_ids, estimated_total=candidate["estimated_total"])
    assert done["status"] == "applied" and done["applied"] is True, done


@pytest.mark.asyncio
async def test_settle_previews_the_series_then_applies_the_action(session, test_user, test_workspace, ext):
    acc = await card(session, test_user, test_workspace)
    _, series = await _recognized(session, test_user, test_workspace, acc, ["posted", "posted", "pending", "pending"])
    preview = await _call(session, ext, "propose_settle_installments", series_id=str(series))
    assert preview["status"] == "preview"
    done = await _call(session, ext, "propose_settle_installments", series_id=str(series), action="settle",
                       purchase_total=100, apply=True, proposal_id=preview["proposal_id"])
    assert done["status"] == "applied" and done["settled"] is True, done


async def _count(session, ws_id, description) -> int:
    return (await session.execute(select(func.count()).select_from(Transaction).where(
        Transaction.workspace_id == ws_id, Transaction.description == description))).scalar_one()


@pytest.mark.asyncio
async def test_allow_duplicate_never_bypasses_the_repeat_guard_unless_sent_at_the_apply(
    session, test_user, test_workspace, ext,
):
    checking = await account(session, test_user, test_workspace, "Synthetic Checking")
    await session.commit()
    ws_id = test_workspace.id
    args = {"description": "Synthetic coffee", "amount": 12.5, "type": "debit", "account_id": str(checking.id)}
    first_preview = await _call(session, ext, "propose_create_transaction", **args)
    first = await _call(session, ext, "propose_create_transaction", **args, apply=True, proposal_id=first_preview["proposal_id"])
    assert first["status"] == "applied"

    preview = await _call(session, ext, "propose_create_transaction", **args)
    assert preview["status"] == "preview" and preview.get("already_recorded")
    refused = await _call(session, ext, "propose_create_transaction", **args, apply=True, proposal_id=preview["proposal_id"])
    assert refused["status"] == "rejected" and refused["error_code"] == "duplicate"
    assert await _count(session, ws_id, "Synthetic coffee") == 1
    # The refusal released the id: the same id applies once the user confirms the repeat.
    allowed = await _call(session, ext, "propose_create_transaction", **args, allow_duplicate=True, apply=True,
                          proposal_id=preview["proposal_id"])
    assert allowed["status"] == "applied" and await _count(session, ws_id, "Synthetic coffee") == 2


@pytest.mark.asyncio
async def test_transfer_acknowledged_ids_are_added_at_the_apply(session, test_user, test_workspace, ext):
    checking = await account(session, test_user, test_workspace, "Synthetic Checking", opening="1000.00")
    reserve = await account(session, test_user, test_workspace, "Synthetic Reserve", type_="savings", opening="0")
    await session.commit()
    args = {"description": "Synthetic top-up", "amount": 50.0, "from_account_id": str(checking.id),
            "to_account_id": str(reserve.id)}
    p1 = await _call(session, ext, "propose_create_transfer", **args)
    first = await _call(session, ext, "propose_create_transfer", **args, apply=True, proposal_id=p1["proposal_id"])
    assert first["status"] == "applied"
    p2 = await _call(session, ext, "propose_create_transfer", **args)
    seen = [row["id"] for row in p2["already_recorded"]]
    refused = await _call(session, ext, "propose_create_transfer", **args, apply=True, proposal_id=p2["proposal_id"])
    assert refused["status"] == "rejected" and "Already recorded" in refused["error"]
    second = await _call(session, ext, "propose_create_transfer", **args, acknowledged=seen, apply=True,
                         proposal_id=p2["proposal_id"])
    assert second["status"] == "applied"

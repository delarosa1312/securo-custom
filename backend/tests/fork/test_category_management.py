"""#122: category usage, merge that archives, the exclusion and provision guards, imported-tag migration, MCP.
Synthetic data only."""

import json
import uuid
from datetime import date
from decimal import Decimal

import pytest
import pytest_asyncio
from httpx import AsyncClient
from sqlalchemy import select

import mcp_server.tools  # noqa: F401
from app.fork import category_management as management
from app.fork import tag_migration
from app.fork.models import ForecastCategoryExclusion
from app.models.budget import Budget
from app.models.category import Category
from app.models.recurring_transaction import RecurringTransaction
from app.models.rule import Rule
from app.models.transaction import Transaction
from app.services import category_service
from mcp_server.auth import CallContext
from mcp_server.registry import REGISTRY
from tests.fork._delete_data import card
from tests.fork._lifecycle_data import other_workspace, schedule


@pytest_asyncio.fixture
async def ext(test_user) -> CallContext:
    return CallContext(user_id=test_user.id, conversation_id=uuid.uuid4(), external=True)


def _call(name):
    return REGISTRY[name].handler


async def _cat(session, user, ws, name, **kw) -> Category:
    cat = Category(id=uuid.uuid4(), user_id=user.id, workspace_id=ws.id, name=name, **kw)
    session.add(cat)
    await session.flush()
    return cat


async def _tx(session, user, ws, acc, category_id, notes=None, description="Synthetic Row", on=date(2025, 1, 5)):
    row = Transaction(
        id=uuid.uuid4(), user_id=user.id, workspace_id=ws.id, account_id=acc.id, description=description,
        amount=Decimal("10.00"), amount_primary=Decimal("10.00"), currency=acc.currency, date=on, type="debit",
        status="posted", category_id=category_id, notes=notes, source="manual",
    )
    session.add(row)
    await session.flush()
    return row


async def _world(session, user, ws, *, provision=False):
    acc = await card(session, user, ws)
    src = await _cat(session, user, ws, "Synthetic Source")
    dst = await _cat(session, user, ws, "Synthetic Target")
    tx = await _tx(session, user, ws, acc, src.id)
    session.add(Budget(id=uuid.uuid4(), user_id=user.id, workspace_id=ws.id, category_id=src.id,
                       amount=Decimal("100.00"), month=date(2025, 1, 1), currency="BRL"))
    rec = await schedule(session, user, ws, acc, category_id=src.id)
    rec.is_provision = provision
    rule = Rule(id=uuid.uuid4(), user_id=user.id, workspace_id=ws.id, name="Synthetic Rule", conditions=[],
                actions=[{"op": "set_category", "value": str(src.id)}])
    session.add(rule)
    session.add(ForecastCategoryExclusion(id=uuid.uuid4(), workspace_id=ws.id, category_id=src.id))
    await session.commit()
    return acc, src, dst, tx, rec, rule


async def _fresh(session, model, id_):
    return (await session.execute(select(model).where(model.id == id_).execution_options(populate_existing=True))).scalar_one_or_none()


async def _exclusions(session, ws):
    rows = await session.execute(select(ForecastCategoryExclusion.category_id).where(
        ForecastCategoryExclusion.workspace_id == ws.id).execution_options(populate_existing=True))
    return {r for (r,) in rows.all()}


@pytest.mark.asyncio
async def test_usage_lists_dependents_and_unused(session, test_user, test_workspace):
    _, src, dst, *_ = await _world(session, test_user, test_workspace)
    ws_id = test_workspace.id
    items = {i["id"]: i for i in await management.usage_overview(session, ws_id)}
    s = items[str(src.id)]
    assert (s["transactions"], s["budgets"], s["recurring"], s["rules"], s["forecast_exclusions"]) == (1, 1, 1, 1, 1)
    assert s["unused"] is False and items[str(dst.id)]["unused"] is True
    only = await management.usage_overview(session, ws_id, unused_only=True)
    assert str(src.id) not in {i["id"] for i in only} and str(dst.id) in {i["id"] for i in only}


@pytest.mark.asyncio
async def test_merge_moves_everything_keeps_the_exclusion_and_archives(session, test_user, test_workspace):
    _, src, dst, tx, rec, rule = await _world(session, test_user, test_workspace)
    ws_id, src_id, dst_id, tx_id, rec_id, rule_id = test_workspace.id, src.id, dst.id, tx.id, rec.id, rule.id
    planned = await management.preview_merge(session, ws_id, src_id, dst_id)
    assert planned["blockers"] == [] and planned["moves"]["transactions"] == 1
    assert "exclusion_differs" in planned["notes"]
    before = await _exclusions(session, test_workspace)

    result = await management.apply_merge(session, ws_id, src_id, dst_id)
    assert result["applied"] is True and result["deleted"] is False
    assert (await _fresh(session, Transaction, tx_id)).category_id == dst_id
    assert (await _fresh(session, RecurringTransaction, rec_id)).category_id == dst_id
    assert (await _fresh(session, Rule, rule_id)).actions[0]["value"] == str(dst_id)
    assert (await session.execute(select(Budget.category_id))).scalars().one() == dst_id
    assert before == {src_id}
    assert await _exclusions(session, test_workspace) == {dst_id}  # the defect: it used to be lost
    assert (await _fresh(session, Category, src_id)).is_hidden is True  # archived, not deleted


@pytest.mark.asyncio
async def test_merge_with_delete_keeps_the_exclusion_too(session, test_user, test_workspace):
    _, src, dst, *_ = await _world(session, test_user, test_workspace)
    ws_id, src_id, dst_id = test_workspace.id, src.id, dst.id
    result = await management.apply_merge(session, ws_id, src_id, dst_id, archive=False)
    assert result["deleted"] is True
    assert await _fresh(session, Category, src_id) is None
    assert await _exclusions(session, test_workspace) == {dst_id}


@pytest.mark.asyncio
async def test_upstream_delete_with_destination_repoints_the_exclusion(session, test_user, test_workspace):
    _, src, dst, *_ = await _world(session, test_user, test_workspace)
    ws_id, src_id, dst_id = test_workspace.id, src.id, dst.id
    session.add(ForecastCategoryExclusion(id=uuid.uuid4(), workspace_id=ws_id, category_id=dst_id))
    await session.commit()
    await category_service.delete_category(session, src_id, ws_id, transfer_to_id=dst_id)
    assert await _exclusions(session, test_workspace) == {dst_id}  # one left, no duplicate


@pytest.mark.asyncio
async def test_provision_never_moves_into_a_transfer_or_ignored_category(session, test_user, test_workspace):
    _, src, dst, _, rec, _ = await _world(session, test_user, test_workspace, provision=True)
    ws_id, src_id, dst_id, rec_id = test_workspace.id, src.id, dst.id, rec.id
    dst.treat_as_transfer = True
    await session.commit()
    planned = await management.preview_merge(session, ws_id, src_id, dst_id)
    assert planned["blockers"] == [management.PROVISION_TO_NON_SPENDING]
    with pytest.raises(category_service.CategoryTransferError):
        await management.apply_merge(session, ws_id, src_id, dst_id)
    with pytest.raises(category_service.CategoryTransferError):
        await category_service.delete_category(session, src_id, ws_id, transfer_to_id=dst_id)
    assert (await _fresh(session, RecurringTransaction, rec_id)).category_id == src_id


@pytest.mark.asyncio
async def test_provision_category_cannot_become_transfer_or_ignored(session, test_user, test_workspace):
    from app.schemas.category import CategoryUpdate

    _, src, _, *_ = await _world(session, test_user, test_workspace, provision=True)
    ws_id, src_id = test_workspace.id, src.id
    for data in (CategoryUpdate(treat_as_transfer=True), CategoryUpdate(is_ignored=True)):
        with pytest.raises(category_service.CategoryVisibilityError):
            await category_service.update_category(session, src_id, ws_id, data)
    renamed = await category_service.update_category(session, src_id, ws_id, CategoryUpdate(name="Synthetic Renamed"))
    assert renamed is not None and renamed.name == "Synthetic Renamed"


@pytest.mark.asyncio
async def test_merge_refuses_self_and_other_workspace(session, test_user, test_workspace):
    _, src, dst, *_ = await _world(session, test_user, test_workspace)
    other = await other_workspace(session, test_user)
    foreign = await _cat(session, test_user, other, "Synthetic Foreign")
    await session.commit()
    ws_id, src_id, dst_id, foreign_id = test_workspace.id, src.id, dst.id, foreign.id
    with pytest.raises(category_service.CategoryTransferError):
        await management.preview_merge(session, ws_id, src_id, src_id)
    with pytest.raises(management.CategoryNotFound):
        await management.preview_merge(session, ws_id, src_id, foreign_id)
    assert (await _fresh(session, Category, dst_id)).is_hidden is False


# Tags ---------------------------------------------------------------------------------------------------------------

MARKER = 'Tags (Meu Dinheiro): ["trip 2025", "café", "work"]'


def test_hashtag_and_names():
    assert tag_migration.hashtag("trip 2025") == "#trip-2025"
    assert tag_migration.hashtag("###") is None
    assert tag_migration.imported_names(f"note\n{MARKER}") == ["trip 2025", "café", "work"]
    assert tag_migration.imported_names('Tags (Meu Dinheiro): [not json]') == []


@pytest.mark.asyncio
async def test_tag_migration_preview_exact_idempotent_and_keeps_notes(session, test_user, test_workspace):
    acc = await card(session, test_user, test_workspace)
    original = f"Dinner with friends #work\n{MARKER}"
    a = await _tx(session, test_user, test_workspace, acc, None, notes=original)
    plain = await _tx(session, test_user, test_workspace, acc, None, notes="no tags here")
    await session.commit()
    ws_id, a_id, plain_id = test_workspace.id, a.id, plain.id

    preview = await tag_migration.preview(session, ws_id)
    assert preview["to_change"] == 1 and preview["new_tags"] == ["#café", "#trip-2025"]
    item = preview["items"][0]
    assert item["id"] == str(a_id) and item["add"] == ["#trip-2025", "#café"]  # #work is already there
    assert (await _fresh(session, Transaction, a_id)).notes == original  # preview wrote nothing

    done = await tag_migration.apply(session, ws_id, [a_id])
    assert done == {"applied": True, "changed": 1, "skipped": 0}
    notes = (await _fresh(session, Transaction, a_id)).notes
    assert notes == item["notes_after"] and notes.startswith(original)  # original kept, tags appended
    assert (await _fresh(session, Transaction, plain_id)).notes == "no tags here"
    tags = {t["tag"]: t["transactions"] for t in await tag_migration.list_tags(session, ws_id)}
    assert tags["#trip-2025"] == 1 and tags["#work"] == 1

    again = await tag_migration.preview(session, ws_id)
    assert again["to_change"] == 0 and again["already_done"] == 1 and again["items"] == []
    with pytest.raises(tag_migration.TagMigrationRefused):
        await tag_migration.apply(session, ws_id, [plain_id])  # not a candidate: refused, nothing written
    redo = await tag_migration.apply(session, ws_id, [a_id])
    assert redo["changed"] == 0 and (await _fresh(session, Transaction, a_id)).notes == notes


@pytest.mark.asyncio
async def test_tag_migration_skips_a_note_that_would_pass_the_limit(session, test_user, test_workspace):
    acc = await card(session, test_user, test_workspace)
    filler = "x" * (tag_migration.NOTES_LIMIT - len(MARKER) - 5)
    row = await _tx(session, test_user, test_workspace, acc, None, notes=f"{filler}\n{MARKER}")
    await session.commit()
    preview = await tag_migration.preview(session, test_workspace.id)
    assert preview["too_long"] == 1 and preview["items"] == [] and preview["to_change"] == 0
    assert row.id


# MCP ----------------------------------------------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_mcp_merge_previews_then_applies_only_when_allowed(session, test_user, test_workspace, ext):
    _, src, dst, tx, *_ = await _world(session, test_user, test_workspace)
    src_id, dst_id, tx_id = src.id, dst.id, tx.id
    internal = CallContext(user_id=test_user.id, conversation_id=uuid.uuid4(), external=False)
    args = {"source_id": str(src_id), "target_id": str(dst_id)}

    preview = await _call("propose_merge_categories")(session=session, ctx=ext, **args)
    assert "applied" not in preview and preview["moves"]["transactions"] == 1
    held = await _call("propose_merge_categories")(session=session, ctx=internal, apply=True, **args)
    assert "applied" not in held
    assert (await _fresh(session, Transaction, tx_id)).category_id == src_id

    done = await _call("propose_merge_categories")(session=session, ctx=ext, apply=True, **args)
    assert done["applied"] is True
    assert (await _fresh(session, Transaction, tx_id)).category_id == dst_id
    again = await _call("propose_merge_categories")(session=session, ctx=ext, apply=True, **args)
    assert "error" in again and "applied" not in again  # archived and empty: nothing left to move
    assert (await _call("propose_merge_categories")(session=session, ctx=ext, source_id="nope", target_id="x"))["error"]


@pytest.mark.asyncio
async def test_mcp_usage_update_and_tags(session, test_user, test_workspace, ext):
    _, src, dst, *_ = await _world(session, test_user, test_workspace, provision=True)
    src_id, dst_id = src.id, dst.id
    unused = await _call("list_category_usage")(session=session, ctx=ext, unused_only=True)
    assert [i["id"] for i in unused["items"] if i["id"] in (str(src_id), str(dst_id))] == [str(dst_id)]

    refused = await _call("propose_update_category")(session=session, ctx=ext, category_id=str(src_id), is_ignored=True)
    assert "error" in refused
    preview = await _call("propose_update_category")(session=session, ctx=ext, category_id=str(dst_id), name="Synthetic New")
    assert preview["changes"]["name"]["to"] == "Synthetic New" and "applied" not in preview
    assert (await _fresh(session, Category, dst_id)).name == "Synthetic Target"
    applied = await _call("propose_update_category")(session=session, ctx=ext, category_id=str(dst_id), name="Synthetic New", apply=True)
    assert applied["applied"] is True and (await _fresh(session, Category, dst_id)).name == "Synthetic New"
    assert "error" in await _call("propose_update_category")(session=session, ctx=ext, category_id=str(dst_id))

    acc = await card(session, test_user, test_workspace, "Synthetic Tag Card")
    row = await _tx(session, test_user, test_workspace, acc, None, notes=MARKER)
    await session.commit()
    row_id = row.id
    preview = await _call("propose_migrate_imported_tags")(session=session, ctx=ext)
    assert preview["to_change"] == 1
    held = await _call("propose_migrate_imported_tags")(session=session, ctx=ext, transaction_ids=[str(row_id)])
    assert "applied" not in held and (await _fresh(session, Transaction, row_id)).notes == MARKER
    done = await _call("propose_migrate_imported_tags")(session=session, ctx=ext, transaction_ids=[str(row_id)], apply=True)
    assert done["changed"] == 1
    listed = await _call("list_tags")(session=session, ctx=ext)
    assert "#trip-2025" in {i["tag"] for i in listed["items"]}


# Review findings ---------------------------------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_a_deleted_provision_still_guards_its_category(session, test_user, test_workspace):
    """A deleted provision comes back on restore: its category cannot become a transfer or take a merge into one."""
    from datetime import datetime, timezone

    _, src, dst, _, rec, _ = await _world(session, test_user, test_workspace, provision=True)
    ws_id, src_id, dst_id = test_workspace.id, src.id, dst.id
    rec.deleted_at = datetime.now(timezone.utc)
    dst.is_ignored = True
    await session.commit()
    assert (await management.preview_merge(session, ws_id, src_id, dst_id))["blockers"] == [management.PROVISION_TO_NON_SPENDING]
    overview = {i["id"]: i for i in await management.usage_overview(session, ws_id)}
    assert overview[str(src_id)]["provisions"] == 1 and overview[str(src_id)]["unused"] is False  # delete refuses too


@pytest.mark.asyncio
async def test_mcp_update_preview_is_json_serializable_with_a_group(session, test_user, test_workspace, ext):
    from app.models.category_group import CategoryGroup

    _, src, dst, *_ = await _world(session, test_user, test_workspace)
    group = CategoryGroup(id=uuid.uuid4(), user_id=test_user.id, workspace_id=test_workspace.id, name="Synthetic Group")
    session.add(group)
    await session.flush()
    src.group_id = group.id
    await session.commit()
    result = await _call("propose_update_category")(session=session, ctx=ext, category_id=str(src.id), group_id=None)
    assert json.loads(json.dumps(result))["changes"]["group_id"]["from"] == str(group.id)


def test_a_newline_in_an_imported_name_gives_a_hashtag_that_parses_back():
    notes = r'Tags (Meu Dinheiro): ["a\nb"]'  # JSON escape: the name holds a newline
    found = tag_migration.plan(notes)
    assert found is not None and found["to_add"] == ["#a-b"]
    again = tag_migration.plan(found["new_notes"])
    assert again is not None and again["to_add"] == []  # idempotent


@pytest.mark.asyncio
async def test_rest_merge_statuses_and_roles(client: AsyncClient, auth_headers, viewer_auth_headers, session, test_user, test_workspace):
    _, src, dst, *_ = await _world(session, test_user, test_workspace)
    src_id, dst_id = str(src.id), str(dst.id)
    body = {"source_id": src_id, "target_id": dst_id}
    assert (await client.post("/api/categories/merge", json=body, headers=viewer_auth_headers)).status_code == 403
    assert (await client.post("/api/tags/migrate-imported", json={"transaction_ids": [str(uuid.uuid4())]}, headers=viewer_auth_headers)).status_code == 403
    missing = {"source_id": str(uuid.uuid4()), "target_id": dst_id}
    assert (await client.get("/api/categories/merge-preview", params=missing, headers=auth_headers)).status_code == 404
    assert (await client.get("/api/categories/merge-preview", params={"source_id": src_id, "target_id": src_id}, headers=auth_headers)).status_code == 400
    first = await client.post("/api/categories/merge", json=body, headers=auth_headers)
    assert first.status_code == 200 and first.json()["applied"] is True
    again = await client.post("/api/categories/merge", json=body, headers=auth_headers)
    assert again.status_code == 400  # archived and empty: nothing left to move
    stale = await client.post("/api/tags/migrate-imported", json={"transaction_ids": [str(uuid.uuid4())]}, headers=auth_headers)
    assert stale.status_code == 409
    assert (await client.get("/api/tags", headers=auth_headers)).status_code == 200

"""#159: server-checked MCP proposals, replay and stale protection, and a status on every proposal result. Synthetic."""

import uuid
from unittest.mock import patch

import pytest
import pytest_asyncio
from sqlalchemy import func, select

import mcp_server.tools  # noqa: F401
from app.fork import mcp_proposals as mp
from app.models.payee import Payee
from app.models.transaction import Transaction
from mcp_server.auth import CallContext, ToolAccessDenied
from mcp_server.registry import REGISTRY, call_tool, list_tools
from tests.fork._lifecycle_data import other_workspace
from tests.fork._proposal_store import FakeRedis
from tests.fork._transfer_data import account

PAYEE = {"name": "Synthetic Supplies Ltda", "type": "company", "tax_ids": [{"kind": "cnpj", "value": "11.222.333/0001-81"}]}


@pytest.fixture
def store():
    fake = FakeRedis()

    async def _get():
        return fake

    with patch("app.core.redis.get_redis", _get):
        yield fake


@pytest_asyncio.fixture
async def ext(session, test_user, test_workspace, store) -> CallContext:
    return CallContext(user_id=test_user.id, workspace_id=test_workspace.id, external=True)


async def _payees(session, ws) -> int:
    return (await session.execute(select(func.count()).select_from(Payee).where(Payee.workspace_id == ws.id))).scalar_one()


async def _call(session, ctx, tool, **args):
    return await call_tool(session, ctx, tool, args)


@pytest.mark.asyncio
async def test_every_proposal_tool_lists_proposal_id_and_the_schemas_stay_valid():
    tools = {item["name"]: item for item in list_tools(legacy=False)}
    with_apply = {name for name, item in tools.items() if "apply" in item["inputSchema"]["properties"]}
    assert with_apply == {name for name, spec in REGISTRY.items() if spec.is_proposal}
    for name, item in tools.items():
        schema = item["inputSchema"]  # no jsonschema dependency: the structure MCP clients rely on
        assert schema["type"] == "object" and isinstance(schema["properties"], dict)
        assert set(schema.get("required", [])) <= set(schema["properties"])
        assert all(isinstance(spec, dict) for spec in schema["properties"].values())
        assert ("proposal_id" in item["inputSchema"]["properties"]) == (name in with_apply)
    assert "proposal_id" not in REGISTRY["propose_create_payee"].parameters["properties"]  # the registry copy is untouched


@pytest.mark.asyncio
async def test_preview_writes_nothing_and_hands_out_an_id(session, test_workspace, ext):
    preview = await _call(session, ext, "propose_create_payee", **PAYEE)
    assert preview["status"] == "preview" and preview["proposal_id"].startswith("prp_")
    assert "error_code" not in preview and preview["kind"] == "create_payee"
    assert await _payees(session, test_workspace) == 0


@pytest.mark.asyncio
async def test_apply_with_the_id_writes_once_and_a_replay_returns_the_same_result(session, test_workspace, ext):
    preview = await _call(session, ext, "propose_create_payee", **PAYEE)
    applied = await _call(session, ext, "propose_create_payee", **PAYEE, apply=True, proposal_id=preview["proposal_id"])
    assert applied["status"] == "applied" and applied["applied"] is True and "replayed" not in applied
    assert applied["payee"]["tax_ids"] == [{"kind": "cnpj", "value": "11222333000181"}]

    again = await _call(session, ext, "propose_create_payee", **PAYEE, apply=True, proposal_id=preview["proposal_id"])
    assert again["replayed"] is True and again["payee"] == applied["payee"] and again["status"] == "applied"
    assert await _payees(session, test_workspace) == 1


@pytest.mark.asyncio
async def test_apply_without_an_id_is_refused_with_a_preview_and_a_new_id_that_works(session, test_workspace, ext):
    refused = await _call(session, ext, "propose_create_payee", **PAYEE, apply=True)
    assert (refused["status"], refused["error_code"], refused["applied"]) == ("rejected", "preview_required", False)
    assert refused["kind"] == "create_payee" and refused["error"] and await _payees(session, test_workspace) == 0

    done = await _call(session, ext, "propose_create_payee", **PAYEE, apply=True, proposal_id=refused["proposal_id"])
    assert done["status"] == "applied" and await _payees(session, test_workspace) == 1


@pytest.mark.asyncio
async def test_changed_arguments_are_stale_and_the_old_id_does_not_apply(session, test_workspace, ext):
    preview = await _call(session, ext, "propose_create_payee", **PAYEE)
    other = {**PAYEE, "name": "Synthetic Supplies Other Ltda"}
    stale = await _call(session, ext, "propose_create_payee", **other, apply=True, proposal_id=preview["proposal_id"])
    assert stale["error_code"] == "stale_proposal" and stale["proposal_id"] != preview["proposal_id"]
    assert stale["proposed"]["name"] == other["name"] and await _payees(session, test_workspace) == 0


@pytest.mark.asyncio
async def test_a_changed_row_is_stale(session, test_user, test_workspace, ext):
    checking = await account(session, test_user, test_workspace, "Synthetic Checking")
    row = Transaction(
        id=uuid.uuid4(), user_id=test_user.id, workspace_id=test_workspace.id, account_id=checking.id,
        description="Synthetic invoice", amount=10, amount_primary=10, currency="BRL", type="debit",
        date=mp_today(), effective_date=mp_today(), source="manual", status="posted", notes="first",
    )
    session.add(row)
    await session.commit()
    args = {"transaction_id": str(row.id), "notes": "first (invoice 77)"}
    preview = await _call(session, ext, "propose_update_transaction_notes", **args)
    assert preview["status"] == "preview"
    row.notes = "changed elsewhere"
    await session.commit()
    stale = await _call(session, ext, "propose_update_transaction_notes", **args, apply=True, proposal_id=preview["proposal_id"])
    assert stale["error_code"] == "stale_proposal"
    await session.refresh(row)
    assert row.notes == "changed elsewhere"


def mp_today():
    from app.core.app_clock import app_today

    return app_today()


@pytest.mark.asyncio
async def test_a_second_apply_while_the_first_holds_the_claim_does_not_write(session, test_workspace, ext, store):
    preview = await _call(session, ext, "propose_create_payee", **PAYEE)
    store.data[f"{mp.KEY_PREFIX}{preview['proposal_id']}:claim"] = "1"
    busy = await _call(session, ext, "propose_create_payee", **PAYEE, apply=True, proposal_id=preview["proposal_id"])
    assert busy["error_code"] == "proposal_in_progress" and await _payees(session, test_workspace) == 0


@pytest.mark.asyncio
async def test_a_failed_apply_releases_the_id_so_a_retry_works(session, test_workspace, ext):
    from app.services import payee_service

    preview = await _call(session, ext, "propose_create_payee", **PAYEE)
    real = payee_service.create_payee
    with patch.object(payee_service, "create_payee", side_effect=ValueError("synthetic failure")):
        failed = await _call(session, ext, "propose_create_payee", **PAYEE, apply=True, proposal_id=preview["proposal_id"])
    assert failed["status"] == "rejected" and failed["error"] == "synthetic failure" and failed["error_code"] == "validation"
    await session.refresh(test_workspace)  # the failed apply rolled the session back
    assert await _payees(session, test_workspace) == 0
    with patch.object(payee_service, "create_payee", real):
        done = await _call(session, ext, "propose_create_payee", **PAYEE, apply=True, proposal_id=preview["proposal_id"])
    assert done["status"] == "applied" and await _payees(session, test_workspace) == 1


@pytest.mark.asyncio
async def test_an_exception_while_applying_releases_the_claim(session, ext, store):
    from app.services import payee_service

    preview = await _call(session, ext, "propose_create_payee", **PAYEE)
    with patch.object(payee_service, "create_payee", side_effect=RuntimeError("boom")):
        with pytest.raises(RuntimeError):
            await _call(session, ext, "propose_create_payee", **PAYEE, apply=True, proposal_id=preview["proposal_id"])
    assert not [key for key in store.data if key.endswith(":claim")]


@pytest.mark.asyncio
async def test_read_only_role_cannot_apply_but_can_preview(session, test_user, test_workspace, ext):
    from app.models.workspace import WorkspaceMember

    member = (await session.execute(select(WorkspaceMember).where(WorkspaceMember.user_id == test_user.id))).scalars().first()
    member.role = "viewer"
    await session.commit()
    assert (await _call(session, ext, "propose_create_payee", **PAYEE))["status"] == "preview"
    with pytest.raises(ToolAccessDenied):
        await _call(session, ext, "propose_create_payee", **PAYEE, apply=True, proposal_id="prp_x")
    assert await _payees(session, test_workspace) == 0


@pytest.mark.asyncio
async def test_a_proposal_from_another_workspace_cannot_be_applied(session, test_user, test_workspace, ext):
    business = await other_workspace(session, test_user)
    from app.models.workspace import WorkspaceMember

    session.add(WorkspaceMember(workspace_id=business.id, user_id=test_user.id, role="owner"))
    await session.commit()
    biz_ctx = CallContext(user_id=test_user.id, workspace_id=business.id, external=True)

    preview = await _call(session, biz_ctx, "propose_create_payee", **PAYEE)
    refused = await _call(session, ext, "propose_create_payee", **PAYEE, apply=True, proposal_id=preview["proposal_id"])
    assert refused["error_code"] == "proposal_not_found" and refused["proposal_id"] != preview["proposal_id"]
    assert await _payees(session, test_workspace) == 0 and await _payees(session, business) == 0
    # Another tool with the same id is refused the same way.
    wrong_tool = await _call(
        session, biz_ctx, "propose_create_category", name="Synthetic", apply=True, proposal_id=preview["proposal_id"],
    )
    assert wrong_tool["error_code"] == "proposal_not_found"


@pytest.mark.asyncio
async def test_internal_runtime_is_unchanged(session, test_user, test_workspace, store):
    internal = CallContext(user_id=test_user.id, workspace_id=test_workspace.id, external=False)
    result = await _call(session, internal, "propose_create_payee", **PAYEE, apply=True, proposal_id="prp_ignored")
    assert "status" not in result and "proposal_id" not in result and result["kind"] == "create_payee"
    assert "applied" not in result and await _payees(session, test_workspace) == 0 and not store.data


@pytest.mark.asyncio
async def test_store_down_keeps_previews_and_refuses_applies(session, test_workspace, ext):
    async def _down():
        raise ConnectionError("redis is down")

    with patch("app.core.redis.get_redis", _down):
        preview = await _call(session, ext, "propose_create_payee", **PAYEE)
        assert preview["status"] == "preview" and "proposal_id" not in preview
        refused = await _call(session, ext, "propose_create_payee", **PAYEE, apply=True, proposal_id="prp_x")
    assert refused["error_code"] == "proposal_store_unavailable" and refused["status"] == "rejected"
    assert await _payees(session, test_workspace) == 0


@pytest.mark.asyncio
async def test_a_refusal_has_status_and_code_and_gets_no_id(session, ext):
    first = await _call(session, ext, "propose_create_payee", **PAYEE)
    await _call(session, ext, "propose_create_payee", **PAYEE, apply=True, proposal_id=first["proposal_id"])
    duplicate = await _call(session, ext, "propose_create_payee", **PAYEE)
    assert (duplicate["status"], duplicate["error"], duplicate["error_code"]) == ("rejected", "duplicate_payee_name", "duplicate")
    assert "proposal_id" not in duplicate
    missing = await _call(session, ext, "propose_update_payee", payee_id=str(uuid.uuid4()), name="Synthetic")
    assert missing["status"] == "rejected" and missing["error_code"] == "not_found"


def test_error_codes_map_existing_strings_without_rewording():
    assert mp.error_code_for("payee not found") == "not_found"
    assert mp.error_code_for("duplicate_payee_name") == "duplicate"
    assert mp.error_code_for("category named 'X' already exists") == "duplicate"
    assert mp.error_code_for("the notes already read like that; nothing to change") == "no_change"
    assert mp.error_code_for("Transaction is already part of a transfer") == "conflict"
    assert mp.error_code_for("amount must be greater than zero") == "validation"
    kept = mp.classify({"error": "x changed", "error_code": "changed"})
    assert kept["error_code"] == "changed" and kept["error"] == "x changed"


def test_a_record_status_key_moves_instead_of_being_lost():
    out = mp.envelope({"applied": True, "status": "posted"}, "applied")
    assert out["status"] == "applied" and out["record_status"] == "posted"
    assert mp.envelope(["a list"], "preview") == ["a list"]


@pytest.mark.asyncio
async def test_pending_to_posted_flow(session, test_user, test_workspace, ext):
    checking = await account(session, test_user, test_workspace, "Synthetic Checking")
    row = Transaction(
        id=uuid.uuid4(), user_id=test_user.id, workspace_id=test_workspace.id, account_id=checking.id,
        description="Synthetic pending", amount=10, amount_primary=10, currency="BRL", type="debit",
        date=mp_today(), effective_date=mp_today(), source="manual", status="pending",
    )
    session.add(row)
    await session.commit()
    args = {"transaction_id": str(row.id), "status": "posted"}
    preview = await _call(session, ext, "propose_update_transaction", **args)
    assert preview["status"] == "preview", preview
    done = await _call(session, ext, "propose_update_transaction", **args, apply=True, proposal_id=preview["proposal_id"])
    assert done["status"] == "applied", done
    await session.refresh(row)
    assert row.status == "posted"


@pytest.mark.asyncio
async def test_cross_currency_transfer_keeps_the_pair_rule(session, test_user, test_workspace, ext):
    checking = await account(session, test_user, test_workspace, "Synthetic Checking", opening="1000.00")
    broker = await account(session, test_user, test_workspace, "Synthetic Broker", currency="USD", opening="0")
    await session.commit()
    args = {
        "description": "Synthetic FX top-up", "amount": 200.0, "from_account_id": str(checking.id),
        "to_account_id": str(broker.id), "destination_amount": 37.5,
    }
    preview = await _call(session, ext, "propose_create_transfer", **args)
    assert preview["status"] == "preview", preview
    done = await _call(session, ext, "propose_create_transfer", **args, apply=True, proposal_id=preview["proposal_id"])
    assert done["status"] == "applied" and done["credit_amount"] == 37.5, done
    rows = (await session.execute(select(Transaction).where(Transaction.source == "transfer"))).scalars().all()
    assert len(rows) == 2 and rows[0].transfer_pair_id == rows[1].transfer_pair_id
    replay = await _call(session, ext, "propose_create_transfer", **args, apply=True, proposal_id=preview["proposal_id"])
    assert replay["replayed"] is True
    assert len((await session.execute(select(Transaction).where(Transaction.source == "transfer"))).scalars().all()) == 2


@pytest.mark.asyncio
async def test_recurring_creation_through_the_protocol(session, test_user, test_workspace, ext):
    from app.models.recurring_transaction import RecurringTransaction

    checking = await account(session, test_user, test_workspace, "Synthetic Checking")
    await session.commit()
    args = {"description": "Synthetic subscription", "amount": 55.0, "type": "debit", "frequency": "monthly",
            "day_of_month": 10, "account_id": str(checking.id)}
    preview = await _call(session, ext, "propose_create_recurring_transaction", **args)
    done = await _call(session, ext, "propose_create_recurring_transaction", **args, apply=True, proposal_id=preview["proposal_id"])
    assert done["status"] == "applied", done
    count = (await session.execute(select(func.count()).select_from(RecurringTransaction))).scalar_one()
    assert count == 1


@pytest.mark.asyncio
async def test_a_retry_of_an_applied_id_gets_the_stored_result_even_with_other_spelling(session, test_user, test_workspace, ext):
    from app.models.recurring_transaction import RecurringTransaction

    checking = await account(session, test_user, test_workspace, "Synthetic Checking")
    await session.commit()
    args = {"description": "Synthetic plan", "amount": 55, "type": "debit", "frequency": "monthly",
            "day_of_month": 10, "account_id": str(checking.id)}
    preview = await _call(session, ext, "propose_create_recurring_transaction", **args)
    first = await _call(session, ext, "propose_create_recurring_transaction", **args, apply=True, proposal_id=preview["proposal_id"])
    retry = await _call(session, ext, "propose_create_recurring_transaction", **{**args, "amount": 55.0, "currency": "BRL"},
                        apply=True, proposal_id=preview["proposal_id"])
    assert first["status"] == "applied" and retry["replayed"] is True and retry["id"] == first["id"]
    assert (await session.execute(select(func.count()).select_from(RecurringTransaction))).scalar_one() == 1


@pytest.mark.asyncio
async def test_an_apply_the_server_lost_track_of_is_not_applied_again(session, test_workspace, ext, store):
    preview = await _call(session, ext, "propose_create_payee", **PAYEE)
    key = mp.KEY_PREFIX + preview["proposal_id"]
    import json

    record = json.loads(store.data[key])
    record["state"] = "applying"  # the process died between the marker and the result
    store.data[key] = json.dumps(record)
    lost = await _call(session, ext, "propose_create_payee", **PAYEE, apply=True, proposal_id=preview["proposal_id"])
    assert lost["error_code"] == "proposal_outcome_unknown" and lost["proposal_id"] != preview["proposal_id"]
    assert key not in store.data and await _payees(session, test_workspace) == 0


@pytest.mark.asyncio
async def test_an_exception_while_applying_burns_the_id(session, ext, store):
    from app.services import payee_service

    preview = await _call(session, ext, "propose_create_payee", **PAYEE)
    with patch.object(payee_service, "create_payee", side_effect=RuntimeError("boom")):
        with pytest.raises(RuntimeError):
            await _call(session, ext, "propose_create_payee", **PAYEE, apply=True, proposal_id=preview["proposal_id"])
    assert mp.KEY_PREFIX + preview["proposal_id"] not in store.data


@pytest.mark.asyncio
async def test_a_late_call_cannot_release_a_later_holders_claim(store):
    client = store
    await mp._claim(client, "prp_x", "first")
    store.data.pop(f"{mp.KEY_PREFIX}prp_x:claim")  # expired
    assert await mp._claim(client, "prp_x", "second")
    await mp._release(client, "prp_x", "first")  # the slow first call finishes
    assert store.data[f"{mp.KEY_PREFIX}prp_x:claim"] == "second"


@pytest.mark.asyncio
async def test_apply_must_be_a_real_boolean(session, test_workspace, ext):
    refused = await _call(session, ext, "propose_create_payee", **PAYEE, apply="false", proposal_id="prp_x")
    assert refused["error_code"] == "validation" and await _payees(session, test_workspace) == 0


@pytest.mark.asyncio
async def test_another_user_of_the_same_workspace_cannot_use_the_id(session, test_user, test_workspace, ext):
    from app.models.user import User
    from app.models.workspace import WorkspaceMember

    colleague = User(id=uuid.uuid4(), email="colleague@example.com", hashed_password="x", is_active=True)
    session.add(colleague)
    await session.flush()
    session.add(WorkspaceMember(workspace_id=test_workspace.id, user_id=colleague.id, role="editor"))
    await session.commit()
    other = CallContext(user_id=colleague.id, workspace_id=test_workspace.id, external=True)
    preview = await _call(session, ext, "propose_create_payee", **PAYEE)
    refused = await _call(session, other, "propose_create_payee", **PAYEE, apply=True, proposal_id=preview["proposal_id"])
    assert refused["error_code"] == "proposal_not_found" and await _payees(session, test_workspace) == 0


def test_failure_fields_are_structured_for_external_proposal_calls():
    from mcp_server.main import _failure_fields

    external = CallContext(user_id=uuid.uuid4(), external=True)
    internal = CallContext(user_id=uuid.uuid4(), external=False)
    out = _failure_fields("propose_create_payee", external, "forbidden", "read-only")
    assert out["structuredContent"] == {"status": "rejected", "error_code": "forbidden", "error": "read-only", "applied": False}
    assert _failure_fields("propose_create_payee", internal, "forbidden", "x") == {}
    assert _failure_fields("list_accounts", external, "validation", "x") == {}

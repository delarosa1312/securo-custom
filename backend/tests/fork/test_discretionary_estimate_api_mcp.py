"""F-003 over REST and MCP, and in backups (issue #9). Synthetic data only."""
import uuid
from datetime import date
from decimal import Decimal

import pytest
import pytest_asyncio
from sqlalchemy import select

import mcp_server.tools  # noqa: F401
from app.fork.models import ForecastCategoryExclusion, ForecastSettings, ForecastTransactionExclusion
from app.models.transaction import Transaction
from app.services import backup_service
from mcp_server.auth import CallContext
from mcp_server.registry import REGISTRY

from tests.fork import _budget_data as data
from tests.fork import _estimate_data as ex

D = Decimal
SETTINGS = "/api/forecast/settings"
ESTIMATE = "/api/forecast/discretionary-estimate"


def _marks(tx_id):
    return f"/api/forecast/exclusions/transactions/{tx_id}"


@pytest.fixture
def today(monkeypatch):
    return data.pin_today(monkeypatch)


@pytest_asyncio.fixture
async def ctx(test_user) -> CallContext:
    return CallContext(user_id=test_user.id, conversation_id=uuid.uuid4())


@pytest_asyncio.fixture
async def ext_ctx(test_user) -> CallContext:
    return CallContext(user_id=test_user.id, conversation_id=uuid.uuid4(), external=True)


def _call(name):
    return REGISTRY[name].handler


# ---------------------------------------------------------------------------
# REST
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_settings_default_update_and_validation(client, auth_headers, session, test_user, test_workspace, today):
    example = await ex.example(session, test_user, test_workspace)
    default = (await client.get(SETTINGS, headers=auth_headers)).json()
    assert default == {
        "method": "securo", "lookback_months": 6, "fixed_amount": None, "fixed_currency": None,
        "excluded_category_ids": [], "excluded_transaction_count": 0, "is_default": True,
    }
    refused = await client.put(SETTINGS, json={"method": "fixed"}, headers=auth_headers)
    assert refused.status_code == 422 and "fixed monthly amount" in refused.json()["detail"]
    assert (await client.put(SETTINGS, json={"lookback_months": 25}, headers=auth_headers)).status_code == 422
    assert (await client.put(SETTINGS, json={"method": "average"}, headers=auth_headers)).status_code == 422
    unknown = await client.put(SETTINGS, json={"excluded_category_ids": [str(uuid.uuid4())]}, headers=auth_headers)
    assert unknown.status_code == 422

    saved = await client.put(SETTINGS, json={
        "method": "median", "lookback_months": 4, "excluded_category_ids": [str(example.events.id)],
    }, headers=auth_headers)
    assert saved.status_code == 200
    body = saved.json()
    assert (body["method"], body["lookback_months"], body["is_default"]) == ("median", 4, False)
    assert body["excluded_category_ids"] == [str(example.events.id)]
    fixed = (await client.put(SETTINGS, json={"method": "fixed", "fixed_amount": "1300"}, headers=auth_headers)).json()
    assert (fixed["fixed_amount"], fixed["fixed_currency"], fixed["lookback_months"]) == ("1300.00", "BRL", 4)
    cleared = (await client.put(SETTINGS, json={"excluded_category_ids": []}, headers=auth_headers)).json()
    assert cleared["excluded_category_ids"] == []


@pytest.mark.asyncio
async def test_viewer_reads_but_cannot_write(client, auth_headers, viewer_auth_headers, session, test_user, test_workspace, today):
    example = await ex.example(session, test_user, test_workspace)
    assert (await client.get(SETTINGS, headers=viewer_auth_headers)).status_code == 200
    assert (await client.put(SETTINGS, json={"method": "median"}, headers=viewer_auth_headers)).status_code == 403
    assert (await client.put(_marks(example.catering.id), headers=viewer_auth_headers)).status_code == 403
    assert (await client.delete(_marks(example.catering.id), headers=viewer_auth_headers)).status_code == 403
    assert (await client.get(_marks(example.catering.id), headers=viewer_auth_headers)).json()["excluded"] is False


@pytest.mark.asyncio
async def test_mark_and_unmark_a_transaction(client, auth_headers, session, test_user, test_workspace, today):
    example = await ex.example(session, test_user, test_workspace)
    catering_id = example.catering.id
    before = (await session.execute(select(Transaction).where(Transaction.id == catering_id))).scalar_one()
    snapshot = {c.name: getattr(before, c.name) for c in Transaction.__table__.columns}
    for _ in range(2):  # idempotent
        marked = await client.put(_marks(example.catering.id), headers=auth_headers)
        assert marked.status_code == 200 and marked.json()["excluded"] is True
    listed = (await client.get("/api/forecast/exclusions/transactions", headers=auth_headers)).json()
    assert [(t["description"], t["amount"]) for t in listed] == [("Wedding catering", "5200.00")]
    assert (await client.get(SETTINGS, headers=auth_headers)).json()["excluded_transaction_count"] == 1
    session.expire_all()
    after = (await session.execute(select(Transaction).where(Transaction.id == catering_id))).scalar_one()
    assert {c.name: getattr(after, c.name) for c in Transaction.__table__.columns} == snapshot
    assert (await client.delete(_marks(catering_id), headers=auth_headers)).json()["excluded"] is False
    assert (await client.get(_marks(catering_id), headers=auth_headers)).json()["excluded"] is False
    assert (await client.put(_marks(uuid.uuid4()), headers=auth_headers)).status_code == 404


@pytest.mark.asyncio
async def test_transaction_of_another_workspace_is_not_found(client, auth_headers, session, test_user, test_workspace, today):
    from app.models.workspace import Workspace

    other = await data.add(session, Workspace(
        id=uuid.uuid4(), name="Other", kind="shared", created_by_user_id=test_user.id, default_currency="BRL",
    ))
    foreign_account = await data.account(session, test_user, other)
    foreign = await data.txn(session, test_user, other, foreign_account, "10", date(2026, 10, 1))
    assert (await client.put(_marks(foreign.id), headers=auth_headers)).status_code == 404
    assert (await client.get(_marks(foreign.id), headers=auth_headers)).status_code == 404


@pytest.mark.asyncio
async def test_estimate_route_preview_and_report_agree(client, auth_headers, session, test_user, test_workspace, today):
    await ex.example(session, test_user, test_workspace)
    securo = (await client.get(ESTIMATE, headers=auth_headers)).json()
    assert securo["method"] == "securo" and securo["securo_daily_spending"] is not None
    preview = (await client.get(ESTIMATE, params={"method": "median", "months": 1}, headers=auth_headers)).json()
    assert preview["months"][1]["estimate"] == "1225.00"
    # A preview saves nothing.
    assert (await client.get(SETTINGS, headers=auth_headers)).json()["method"] == "securo"
    await client.put(SETTINGS, json={"method": "median"}, headers=auth_headers)
    report = (await client.get("/api/reports/cash-flow", params={"baseline": "true", "months": 1},
                               headers=auth_headers)).json()
    assert report["discretionary_estimate"]["total"] == preview["total"] == "1550.00"
    predictive = (await client.get(ESTIMATE, params={"view": "predictive", "horizon_days": 41},
                                   headers=auth_headers)).json()
    assert predictive["total"] == "1550.00"
    forecast = (await client.get("/api/forecast/cashflow", params={"horizon_days": 41}, headers=auth_headers)).json()
    assert forecast["discretionary_estimate"]["method"] == "median"


@pytest.mark.asyncio
async def test_preview_counts_unsaved_categories_and_marks(client, auth_headers, session, test_user, test_workspace,
                                                           today):
    example = await ex.example(session, test_user, test_workspace)

    async def mean(**extra):
        params = {"method": "mean", "months": 1, **extra}
        response = await client.get(ESTIMATE, params=params, headers=auth_headers)
        assert response.status_code == 200, response.text
        return response.json()["months"][1]["estimate"]

    counted = await mean()
    assert await mean(leave_out=str(example.catering.id)) == "1213.33"
    assert await mean(excluded_category_ids=str(example.events.id)) == "1213.33"
    await ex.exclude_category(session, test_workspace, example.events)
    assert await mean() == "1213.33"
    assert await mean(no_excluded_categories="true") == counted
    await ex.exclude_transaction(session, test_workspace, example.catering)
    assert await mean(no_excluded_categories="true") == "1213.33"
    assert await mean(put_back=str(example.catering.id), no_excluded_categories="true") == counted
    # Nothing of it was saved.
    saved = (await client.get(SETTINGS, headers=auth_headers)).json()
    assert saved["excluded_category_ids"] == [str(example.events.id)] and saved["excluded_transaction_count"] == 1
    bad = await client.get(ESTIMATE, params={"method": "fixed", "fixed_amount": "12.345"}, headers=auth_headers)
    assert bad.status_code == 422


@pytest.mark.asyncio
async def test_cash_flow_combinations_over_rest(client, auth_headers, session, test_user, test_workspace, today):
    await ex.example(session, test_user, test_workspace)
    both = {"baseline": "true", "budget_forecast": "true"}
    refused = await client.get("/api/reports/cash-flow", params=both, headers=auth_headers)
    assert refused.status_code == 422 and "estimate method" in refused.json()["detail"]
    plain = (await client.get("/api/reports/cash-flow", params={"baseline": "true"}, headers=auth_headers)).json()
    assert "discretionary_estimate" not in plain
    await client.put(SETTINGS, json={"method": "median"}, headers=auth_headers)
    combined = await client.get("/api/reports/cash-flow", params=both, headers=auth_headers)
    assert combined.status_code == 200
    assert {"budget_forecast", "discretionary_estimate"} <= set(combined.json())
    # Over 12 months still needs budgets, as upstream.
    long = await client.get("/api/reports/cash-flow", params={"baseline": "true", "months": 18}, headers=auth_headers)
    assert long.status_code == 422


# ---------------------------------------------------------------------------
# MCP
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_mcp_read_tools(session, ctx, test_user, test_workspace, today):
    example = await ex.example(session, test_user, test_workspace)
    await ex.exclude_transaction(session, test_workspace, example.catering)
    settings = await _call("get_forecast_settings")(session=session, ctx=ctx)
    assert settings["method"] == "securo" and settings["excluded_transaction_count"] == 1
    assert settings["excluded_transactions"][0]["description"] == "Wedding catering"
    preview = await _call("get_discretionary_estimate")(session=session, ctx=ctx, method="mean", months=1)
    assert preview["months"][1]["estimate"] == "1213.33"
    bad = await _call("get_discretionary_estimate")(session=session, ctx=ctx, method="fixed")
    assert "fixed monthly amount" in bad["error"]
    report = await _call("get_cash_flow")(session=session, ctx=ctx, months=1, baseline=True)
    assert report["discretionary_estimate"]["method"] == "securo"
    refused = await _call("get_cash_flow")(session=session, ctx=ctx, baseline=True, budget_forecast=True)
    assert "estimate method" in refused["error"]


@pytest.mark.asyncio
async def test_mcp_propose_settings_previews_then_applies(session, ctx, ext_ctx, test_user, test_workspace, today):
    example = await ex.example(session, test_user, test_workspace)
    tool = _call("propose_update_forecast_settings")
    preview = await tool(session=session, ctx=ext_ctx, method="median", excluded_category_ids=[str(example.events.id)])
    assert preview["kind"] == "update_forecast_settings" and "applied" not in preview
    assert preview["changes"]["method"] == {"from": "securo", "to": "median"}
    assert preview["apply_endpoint"] == "PUT /api/forecast/settings"
    assert (await session.execute(select(ForecastSettings))).scalar_one_or_none() is None
    # The in-app runtime never applies, even with apply=true.
    internal = await tool(session=session, ctx=ctx, method="median", apply=True)
    assert "applied" not in internal
    applied = await tool(session=session, ctx=ext_ctx, method="median", excluded_category_ids=[str(example.events.id)], apply=True)
    assert applied["applied"] is True and applied["settings"]["method"] == "median"
    assert (await tool(session=session, ctx=ext_ctx, method="median"))["error"] == "nothing to change"
    assert "fixed monthly amount" in (await tool(session=session, ctx=ext_ctx, method="fixed"))["error"]
    unknown = await tool(session=session, ctx=ext_ctx, excluded_category_ids=["not-a-uuid"])
    assert unknown["error"] == "Unknown category for this workspace."


@pytest.mark.asyncio
async def test_mcp_propose_exclusion(session, ctx, ext_ctx, test_user, test_workspace, today):
    example = await ex.example(session, test_user, test_workspace)
    tool = _call("propose_exclude_transaction_from_forecast")
    preview = await tool(session=session, ctx=ext_ctx, transaction_id=str(example.catering.id))
    assert preview["kind"] == "exclude_transaction_from_forecast"
    assert preview["target"]["description"] == "Wedding catering"
    assert (await session.execute(select(ForecastTransactionExclusion))).scalar_one_or_none() is None
    applied = await tool(session=session, ctx=ext_ctx, transaction_id=str(example.catering.id), apply=True)
    assert applied["applied"] is True
    assert (await tool(session=session, ctx=ext_ctx, transaction_id=str(example.catering.id)))["error"] == "nothing to change"
    back = await tool(session=session, ctx=ext_ctx, transaction_id=str(example.catering.id), excluded=False, apply=True)
    assert back["kind"] == "include_transaction_in_forecast" and back["applied"] is True
    assert (await tool(session=session, ctx=ext_ctx, transaction_id=str(uuid.uuid4())))["error"] == "Transaction not found"


def test_tools_registered_with_the_right_hints():
    assert REGISTRY["get_forecast_settings"].is_proposal is False
    assert REGISTRY["get_discretionary_estimate"].is_proposal is False
    assert REGISTRY["propose_update_forecast_settings"].is_proposal is True
    assert REGISTRY["propose_exclude_transaction_from_forecast"].is_proposal is True
    assert "baseline" in REGISTRY["get_cash_flow"].parameters["properties"]


# ---------------------------------------------------------------------------
# Backups
# ---------------------------------------------------------------------------


async def _restore(session, user_id, ws, content, mode):
    archive = await backup_service.build_backup_zip(session, ws, content=content)
    return await backup_service.restore_backup_bytes(
        session, data=archive, target_user_id=user_id, current_workspace=ws, content=content, mode=mode,
        confirmation="RESTORE",
    )


@pytest.mark.asyncio
@pytest.mark.parametrize(("content", "mode"), [
    (backup_service.BackupContent.both, backup_service.BackupRestoreMode.new_workspace),
    (backup_service.BackupContent.both, backup_service.BackupRestoreMode.current_workspace),
])
async def test_settings_and_exclusions_survive_a_restore(session, test_user, test_workspace, today, content, mode):
    example = await ex.example(session, test_user, test_workspace)
    await ex.settings(session, test_workspace, method="fixed", fixed="1300")
    await ex.exclude_category(session, test_workspace, example.events)
    await ex.exclude_transaction(session, test_workspace, example.catering)
    result = await _restore(session, test_user.id, test_workspace, content, mode)
    ws_id = getattr(result, "workspace_id", None) or test_workspace.id
    session.expire_all()
    row = (await session.execute(select(ForecastSettings).where(ForecastSettings.workspace_id == ws_id))).scalar_one()
    assert (row.method, row.fixed_amount) == ("fixed", D("1300.00"))
    category = (await session.execute(
        select(ForecastCategoryExclusion).where(ForecastCategoryExclusion.workspace_id == ws_id)
    )).scalar_one()
    mark = (await session.execute(
        select(ForecastTransactionExclusion).where(ForecastTransactionExclusion.workspace_id == ws_id)
    )).scalar_one()
    marked = await session.get(Transaction, mark.transaction_id)
    assert marked.workspace_id == ws_id and marked.description == "Wedding catering"
    assert category.category_id == marked.category_id

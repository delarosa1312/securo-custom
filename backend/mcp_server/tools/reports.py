from __future__ import annotations

from typing import Any

from sqlalchemy.ext.asyncio import AsyncSession

from app.core.app_clock import app_today
from app.services import dashboard_service, report_service
from mcp_server.auth import CallContext
from mcp_server.registry import tool
from mcp_server.tools._helpers import parse_date, resolve_workspace_id
from app.fork.cash_flow_texts import MCP_DESCRIPTION as CASH_FLOW_DESCRIPTION, MONTHS_DESCRIPTION  # fork #85
from mcp_server.tools.fork_budget_forecast import (
    BASELINE_PARAMETER,
    BUDGET_FORECAST_PARAMETER,
    baseline_refusal,
    budget_forecast_on,
)


def _pri_currency(ctx: CallContext) -> str:
    # The user model defaults to USD; reports reach into the DB for the
    # actual primary currency, so the value passed here is just the fallback.
    return "USD"


def _serialize_report(r: Any) -> dict[str, Any]:
    if hasattr(r, "model_dump"):
        return r.model_dump(mode="json")
    return r if isinstance(r, dict) else {"value": str(r)}


@tool(
    name="get_net_worth",
    description="Net worth time series over the last N months. Use to answer 'how is my net worth trending?'",
    parameters={
        "type": "object",
        "properties": {
            "months": {"type": "integer", "minimum": 1, "maximum": 60, "default": 12},
            "interval": {"type": "string", "enum": ["daily", "weekly", "monthly", "yearly"], "default": "monthly"},
        },
        "additionalProperties": False,
    },
    tags=["read", "reports"],
)
async def get_net_worth(
    *,
    session: AsyncSession,
    ctx: CallContext,
    months: int = 12,
    interval: str = "monthly",
) -> dict[str, Any]:
    ws_id = await resolve_workspace_id(session, ctx)
    rep = await report_service.get_net_worth_report(
        session, ws_id, ctx.user_id, months=int(months), interval=interval, currency=_pri_currency(ctx)
    )
    return _serialize_report(rep)


@tool(
    name="get_income_expenses",
    description="Income vs expenses over the last N months. Use for budgeting questions.",
    parameters={
        "type": "object",
        "properties": {
            "months": {"type": "integer", "minimum": 1, "maximum": 60, "default": 12},
            "interval": {"type": "string", "enum": ["daily", "weekly", "monthly", "yearly"], "default": "monthly"},
        },
        "additionalProperties": False,
    },
    tags=["read", "reports"],
)
async def get_income_expenses(
    *,
    session: AsyncSession,
    ctx: CallContext,
    months: int = 12,
    interval: str = "monthly",
) -> dict[str, Any]:
    ws_id = await resolve_workspace_id(session, ctx)
    rep = await report_service.get_income_expenses_report(
        session, ws_id, ctx.user_id, months=int(months), interval=interval, currency=_pri_currency(ctx)
    )
    return _serialize_report(rep)


@tool(
    name="get_cash_flow",
    description=CASH_FLOW_DESCRIPTION,  # fork #85
    parameters={
        "type": "object",
        "properties": {
            "months": {"type": "integer", "minimum": 1, "maximum": 24, "default": 6,
                       "description": MONTHS_DESCRIPTION},  # fork #85
            "interval": {"type": "string", "enum": ["daily", "weekly", "monthly"], "default": "daily"},
            "budget_forecast": BUDGET_FORECAST_PARAMETER,
            "baseline": BASELINE_PARAMETER,  # fork F-003
        },
        "additionalProperties": False,
    },
    tags=["read", "reports"],
)
async def get_cash_flow(
    *,
    session: AsyncSession,
    ctx: CallContext,
    months: int = 6,
    interval: str = "daily",
    budget_forecast: bool = False,
    baseline: bool = False,
) -> dict[str, Any]:
    ws_id = await resolve_workspace_id(session, ctx)
    refused = await baseline_refusal(session, ws_id, baseline, budget_forecast, months)  # fork F-003
    if refused:
        return refused
    rep = await report_service.get_cash_flow_report(
        session, ws_id, ctx.user_id, months=int(months), interval=interval, currency=_pri_currency(ctx),
        budget_forecast=budget_forecast_on(budget_forecast), baseline=budget_forecast_on(baseline),
    )
    return _serialize_report(rep)


@tool(
    name="get_dashboard_snapshot",
    description=(
        "One-call month snapshot: total income/expenses/savings, balances by "
        "currency, top categories. Defaults to the current month."
    ),
    parameters={
        "type": "object",
        "properties": {
            "month": {"type": "string", "format": "date", "description": "Any date inside the target month"},
            # fork #98: the dashboard's account selection (omitted = every account; [] = none)
            "account_ids": {"type": "array", "items": {"type": "string", "format": "uuid"}},
        },
        "additionalProperties": False,
    },
    tags=["read", "dashboard"],
)
async def get_dashboard_snapshot(
    *,
    session: AsyncSession,
    ctx: CallContext,
    month: str | None = None,
    account_ids: list[str] | None = None,  # fork #98
) -> dict[str, Any]:
    from mcp_server.tools.fork_dashboard import account_scope  # fork #98

    target = parse_date(month) or app_today().replace(day=1)
    ws_id = await resolve_workspace_id(session, ctx)
    summary = await dashboard_service.get_summary(
        session, ws_id, ctx.user_id, month=target, account_ids=account_scope(account_ids),  # fork #98
    )
    if hasattr(summary, "model_dump"):
        return summary.model_dump(mode="json")
    return {"value": str(summary)}

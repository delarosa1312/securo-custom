"""Fork #98 MCP tools: the dashboard's per-account balances, bills to pay and receive, month flow.

Read-only; the same services and bodies as `GET /api/dashboard/account-balances`, `/upcoming`,
`/month-flow` and `/categories`.
"""
from __future__ import annotations

from typing import Any

from sqlalchemy.ext.asyncio import AsyncSession

from app.fork.account_projection import projected_balances_by_account
from app.fork.category_breakdown import category_breakdown
from app.fork.dashboard_views_schemas import (
    account_balances_read,
    category_breakdown_read,
    month_flow_read,
    upcoming_read,
)
from app.fork.month_flow import month_flow
from app.fork.upcoming_items import upcoming_items
from mcp_server.auth import CallContext
from mcp_server.registry import tool
from mcp_server.tools._helpers import parse_date, parse_uuid, resolve_workspace_id

_SCOPE = {
    "month": {"type": "string", "format": "date", "description": "Any date inside the month; default this month"},
    "account_ids": {
        "type": "array",
        "items": {"type": "string", "format": "uuid"},
        "description": "Only these accounts; omitted = every account; [] = none",
    },
}


def account_scope(account_ids: list[str] | None):
    """Ids of the selection. A malformed id names no account; an empty list stays empty (nothing, not all)."""
    if account_ids is None:
        return None
    found = []
    for value in account_ids:
        try:
            found.append(parse_uuid(value))
        except (ValueError, TypeError, AttributeError):
            continue
    return found


@tool(
    name="get_account_balances",
    description=(
        "Per account: the confirmed balance (today, or the month's last day for a month that has passed) "
        "and the projected balance at the end of the month (pending and future rows, installments, recurring "
        "occurrences and transfers counted on their own account). Totals: confirmed and projected, split into "
        "available (accounts in the available balance), reserved (checking, savings and wallet accounts switched "
        "off) and other (cards, investments, loans); open invoices only with no account filter. The totals equal "
        "the dashboard card's balances for the same accounts and month; with no account filter they include the "
        "asset values (totals.assets), as the card does."
    ),
    parameters={"type": "object", "properties": _SCOPE, "additionalProperties": False},
    tags=["read", "dashboard"],
)
async def get_account_balances(
    *, session: AsyncSession, ctx: CallContext, month: str | None = None, account_ids: list[str] | None = None,
) -> dict[str, Any]:
    ws_id = await resolve_workspace_id(session, ctx)
    result = await projected_balances_by_account(
        session, ws_id, ctx.user_id, parse_date(month), account_scope(account_ids),
    )
    return account_balances_read(result).model_dump(mode="json")


@tool(
    name="get_upcoming",
    description=(
        "Bills to pay and to receive in a month for the selected accounts: pending and future rows "
        "(installments n/N), recurring occurrences, transfers (in, out, or internal when both accounts are "
        "selected: listed, never totalled), overdue pending rows and overdue recurring occurrences with their "
        "original due date, open invoices (no account filter only), and each card's bill for information "
        "(not totalled: its purchases are items). Totals cover every item whatever the limit. fx_adjustment is "
        "the exchange rate adjustment: what the items move the balance by less their amounts at today's rate."
    ),
    parameters={
        "type": "object",
        "properties": {
            **_SCOPE,
            "direction": {"type": "string", "enum": ["payable", "receivable"]},
            "limit": {"type": "integer", "minimum": 1, "maximum": 500},
        },
        "additionalProperties": False,
    },
    tags=["read", "dashboard"],
)
async def get_upcoming(
    *,
    session: AsyncSession,
    ctx: CallContext,
    month: str | None = None,
    account_ids: list[str] | None = None,
    direction: str | None = None,
    limit: int | None = None,
) -> dict[str, Any]:
    if direction not in (None, "payable", "receivable"):
        return {"error": "direction must be payable or receivable"}
    ws_id = await resolve_workspace_id(session, ctx)
    result = await upcoming_items(session, ws_id, ctx.user_id, parse_date(month), account_scope(account_ids))
    return upcoming_read(result, direction, limit).model_dump(mode="json")


@tool(
    name="get_month_flow",
    description=(
        "A month's cash flow for the selected accounts: the daily running balance (confirmed to today, projected "
        "after), its lowest point from today on and the first day below zero, and the month results confirmed and "
        "projected: income, expenses, net, transfers in and out of the selection (internal ones apart), other "
        "movements (rows outside income and expenses) and the exchange rate adjustment, so that opening + those "
        "parts = closing. Committed figures only (no estimates). Set movements=true for each day's movements."
    ),
    parameters={
        "type": "object",
        "properties": {**_SCOPE, "movements": {"type": "boolean"}},
        "additionalProperties": False,
    },
    tags=["read", "dashboard"],
)
async def get_month_flow(
    *,
    session: AsyncSession,
    ctx: CallContext,
    month: str | None = None,
    account_ids: list[str] | None = None,
    movements: bool = False,
) -> dict[str, Any]:
    ws_id = await resolve_workspace_id(session, ctx)
    result = await month_flow(session, ws_id, ctx.user_id, parse_date(month), account_scope(account_ids))
    return month_flow_read(result, movements=movements).model_dump(mode="json")


@tool(
    name="get_category_breakdown",
    description=(
        "Income and expenses by category for a month, confirmed and projected. A credit in a category nets "
        "against that category's spending first (a refund lowers spending, it is not income)."
    ),
    parameters={"type": "object", "properties": _SCOPE, "additionalProperties": False},
    tags=["read", "dashboard"],
)
async def get_category_breakdown(
    *, session: AsyncSession, ctx: CallContext, month: str | None = None, account_ids: list[str] | None = None,
) -> dict[str, Any]:
    ws_id = await resolve_workspace_id(session, ctx)
    result = await category_breakdown(session, ws_id, ctx.user_id, parse_date(month), account_scope(account_ids))
    return category_breakdown_read(result).model_dump(mode="json")

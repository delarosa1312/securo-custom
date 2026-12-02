from __future__ import annotations

from typing import Any

from sqlalchemy.ext.asyncio import AsyncSession

from app.core.app_clock import app_today
from app.services import budget_service
from mcp_server.auth import CallContext
from mcp_server.registry import tool
from mcp_server.tools._helpers import num, parse_date, resolve_workspace_id


@tool(
    name="get_budget_vs_actual",
    description=(
        "For each budgeted category in the given month, return budget amount, "
        "actual spending, and what remains. Defaults to the current month. "
        "actual_amount is posted spending net of refunds; projected_amount adds what is still scheduled; "
        "remaining is the budget less projected_amount, never below zero."
    ),
    parameters={
        "type": "object",
        "properties": {
            "month": {"type": "string", "format": "date", "description": "Any date inside the target month (YYYY-MM-DD)"},
        },
        "additionalProperties": False,
    },
    tags=["read", "budgets"],
)
async def get_budget_vs_actual(
    *,
    session: AsyncSession,
    ctx: CallContext,
    month: str | None = None,
) -> dict[str, Any]:
    target = parse_date(month) or app_today().replace(day=1)
    ws_id = await resolve_workspace_id(session, ctx)
    rows = await budget_service.get_budget_vs_actual(session, ws_id, ctx.user_id, month=target)
    items = []
    for r in rows:
        # BudgetVsActual is a Pydantic model; serialize defensively.
        d = r.model_dump() if hasattr(r, "model_dump") else r.__dict__
        # #38 (Q47): the REST comparison's figures, zero kept as zero; remaining from the projection, as F-002.
        budget, projected = d.get("budget_amount"), d.get("projected_amount")
        items.append({
            "category_id": str(d.get("category_id")) if d.get("category_id") else None,
            "category_name": d.get("category_name"),
            "budget_amount": num(budget),
            "actual_amount": num(d.get("actual_amount")),
            "projected_amount": num(projected),
            "percentage_used": d.get("percentage_used"),
            # A budget saved as 0 is no budget (the Budgets page shows none), so nothing "remains" of it.
            "remaining": num(max(budget - projected, 0)) if budget and projected is not None else None,
            "currency": d.get("currency"),
        })
    return {"month": target.isoformat(), "items": items, "total": len(items)}

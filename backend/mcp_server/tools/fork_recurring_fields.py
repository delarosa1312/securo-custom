"""#87: schedule fields REST has and the MCP recurring tools share (plain and transfer)."""

from __future__ import annotations

from typing import Any

from sqlalchemy.ext.asyncio import AsyncSession

from app.core.app_clock import app_today
from app.fork import recurring_lifecycle
from app.models.recurring_transaction import RecurringTransaction
from mcp_server.tools._helpers import num

AUTO_GENERATE_FIELD: dict[str, Any] = {
    "type": "boolean",
    "description": (
        "Generate a transaction each time the schedule is due (true, the default on create). False "
        "waits for the real charge (for example from bank sync): the hourly run writes nothing and the "
        "schedule shows as upcoming until then."
    ),
}


async def catch_up_preview(session: AsyncSession, rec: RecurringTransaction, auto_generate: bool | None) -> dict[str, Any]:
    """What switching generation on writes at once: the hourly run catches up every occurrence dated today or
    earlier that is not a row yet (the overdue list, Q12). Nothing when the switch is not turned on."""
    if not auto_generate or rec.auto_generate or rec.is_provision:  # #99: a provision never generates
        return {}
    due = [item for item in await recurring_lifecycle.overdue(session, rec.workspace_id, app_today())
           if item.schedule.id == rec.id]
    return {"generates_when_switched_on": {
        "next_occurrence": rec.next_occurrence.isoformat() if rec.next_occurrence else None,
        "due_dates": [item.date.isoformat() for item in due],
        "count": len(due),
        "total": num(rec.amount * len(due)),
        "currency": rec.currency,
    }}


IS_PROVISION_FIELD: dict[str, Any] = {
    "type": "boolean",
    "description": (
        "Provision (#99): a monthly spending allowance for one expense category (for example Leisure 300). It is "
        "never written as a transaction; each month it counts only what is left: the amount less that month's "
        "posted and pending spending in the category (refunds net), never below zero. Needs an expense schedule "
        "with one category, not split, not a transfer, not weekly or every two weeks. Switching it on stops "
        "generation; transactions already generated stay. Switching it off makes it a plain schedule again."
    ),
}


async def provision_preview(session: AsyncSession, workspace_id: Any, rule: Any) -> dict[str, Any]:
    """What a provision counts for the current month: spent so far in its category and what is left."""
    from app.fork import provisions

    if not getattr(rule, "is_provision", False):
        return {}
    today = app_today()
    ledger = await provisions.load(session, workspace_id, [rule], today, today, today)
    count = ledger.count(rule, today)
    assert count is not None
    return {"provision_this_month": {
        "month": count.month.isoformat()[:7],
        "used": num(count.used),
        "left": num(count.amount),
        "currency": rule.currency,
        "label": count.label,
    }}

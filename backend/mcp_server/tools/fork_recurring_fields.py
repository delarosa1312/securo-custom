"""#87: schedule fields REST has and the MCP recurring tools share (plain and transfer)."""

from __future__ import annotations

from typing import Any

from sqlalchemy.ext.asyncio import AsyncSession

from app.core.app_clock import app_today
from app.fork import recurring_lifecycle
from app.fork.recurring_interval import MAX_INTERVAL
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

# #88: every N frequency units.
INTERVAL_FIELD: dict[str, Any] = {
    "type": "integer",
    "minimum": 1,
    "maximum": MAX_INTERVAL,
    "description": (
        "Repeat every N frequency units (default 1): frequency yearly with interval 2 is every two years "
        "(a biennial renewal), monthly with interval 2 every other month."
    ),
}


def interval_refusal(interval: int | None) -> dict[str, Any] | None:
    if interval is not None and not 1 <= int(interval) <= MAX_INTERVAL:
        return {"error": f"interval must be between 1 and {MAX_INTERVAL}"}
    return None


async def catch_up_preview(session: AsyncSession, rec: RecurringTransaction, auto_generate: bool | None) -> dict[str, Any]:
    """What switching generation on writes at once: the hourly run catches up every occurrence dated today or
    earlier that is not a row yet (the overdue list). Nothing when the switch is not turned on."""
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

INCLUDE_GROUP_FIELD: dict[str, Any] = {
    "type": "boolean",
    "description": (
        "Provision scope (#121). false or absent: the provision counts spending in its exact category only (the "
        "default). true: it counts every category of its category's group (Leisure 300 with Entertainment in the "
        "Leisure group and 100 spent there leaves 200); a category without a group stays exact. A provision of one "
        "category inside the group is never counted twice with it. Only for a provision."
    ),
}


async def provision_preview(session: AsyncSession, workspace_id: Any, rule: Any) -> dict[str, Any]:
    """What a provision counts for the current month: spent so far in its category, what is left and from when
    (nothing when its occurrence this month is not there, or the month has no day after today)."""
    from datetime import timedelta

    from app.fork import provisions

    if not getattr(rule, "is_provision", False):
        return {}
    today = app_today()
    month = today.replace(day=1)
    next_month = (month + timedelta(days=32)).replace(day=1)
    ledger = await provisions.load(session, workspace_id, [rule], month, next_month, today)
    items = provisions.dated(rule, ledger, month, next_month)
    used = ledger.used(rule, today).quantize(provisions.CENT)
    return {"provision_this_month": {
        "month": month.isoformat()[:7],
        "used": num(used),
        "left": num(sum((item.amount for item in items), provisions.ZERO)),
        "counts_from": items[0].on.isoformat() if items else None,
        "currency": rule.currency,
        "label": f"Provision, {used:.2f} used",
        "unconverted_currencies": sorted(ledger.unconverted_currencies),
    }}

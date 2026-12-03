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
    earlier that is not a row yet (the overdue list, Q12). Nothing when the switch is not turned on."""
    if not auto_generate or rec.auto_generate:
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

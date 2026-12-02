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

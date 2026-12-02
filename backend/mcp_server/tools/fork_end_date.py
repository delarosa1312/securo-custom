"""Fork #36: clearing a recurring schedule's end date from the MCP update tools.

An omitted field means "unchanged" in the update proposals, so a missing ``end_date`` cannot also mean "remove
it". Like upstream's ``clear_fx`` on ``propose_update_transaction``, an explicit flag asks for the removal.
"""

from __future__ import annotations

from typing import Any, Optional

CLEAR_END_DATE_FIELD: dict[str, Any] = {
    "type": "boolean",
    "default": False,
    "description": (
        "Remove the end date so the schedule keeps going with no end (shown as end_date: null in the "
        "changes). Cannot be combined with end_date. Leaving both out keeps the end date as it is."
    ),
}


def refuse_end_date_and_clear(end_date: Optional[str], clear_end_date: bool) -> Optional[dict[str, str]]:
    if clear_end_date and end_date is not None:
        return {"error": "clear_end_date cannot be combined with end_date"}
    return None

"""#87: schedule fields REST has and the MCP recurring tools share (plain and transfer)."""

from __future__ import annotations

from typing import Any

AUTO_GENERATE_FIELD: dict[str, Any] = {
    "type": "boolean",
    "description": (
        "Generate a transaction each time the schedule is due (true, the default on create). False "
        "waits for the real charge (for example from bank sync): the hourly run writes nothing and the "
        "schedule shows as upcoming until then."
    ),
}

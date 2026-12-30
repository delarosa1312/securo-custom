"""The module of each fork tool, for upstream's `tool_modules` (#172)."""
from __future__ import annotations

from app.services.module_service import ModuleId

FORK_TOOL_MODULES: dict[str, ModuleId] = dict.fromkeys((
    "list_overdue_occurrences",
    "list_recurring_occurrences",
    "list_transfer_conversions",
    "propose_change_recurring_from",
    "propose_convert_transfer_series",
    "propose_create_recurring_transfer",
    "propose_delete_recurring",
    "propose_end_recurring",
    "propose_link_occurrence",
    "propose_record_occurrence",
    "propose_restore_recurring",
    "propose_skip_occurrence",
    "propose_update_recurring_transfer",
), ModuleId.RECURRING)

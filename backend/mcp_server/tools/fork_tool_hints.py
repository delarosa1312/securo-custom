"""Titles and behaviour hints for MCP tools (fork #158, D-050).

Kept out of `protocol.py` so the upstream file carries only the hook. A hint is
advice to a client, never an access control: authorization stays server side.
"""
from __future__ import annotations

from typing import Any

# Proposals whose apply step only inserts new rows and touches nothing that
# already exists. Listed by name, never matched by prefix:
# `propose_create_rule` can apply the new rule to existing transactions and
# overwrite their categories, and `propose_create_transaction`, whose save can
# pair the new row with an existing one as a transfer leg. A proposal not listed stays on the spec's
# default (`destructiveHint` true), so a tool added later inherits the
# cautious reading until someone reviews it.
ADDITIVE_PROPOSALS = frozenset(
    {
        "propose_create_budget",
        "propose_create_category",
        "propose_create_category_group",
        "propose_create_goal",
        "propose_create_installments",
        "propose_create_manual_account",
        "propose_create_payee",
        "propose_create_payee_rule",
        "propose_create_recurring_transaction",
        "propose_create_recurring_transfer",
        "propose_create_transfer",
    }
)

# Names that read better than their derived title.
TITLE_OVERRIDES = {
    "propose_categorize": "Categorize transactions",
    "propose_set_account_available": "Set account in available balance",
    "propose_set_account_appearance": "Set account icon and color",
    "propose_exclude_transaction_from_forecast": "Exclude transaction from forecast",
    "propose_migrate_imported_tags": "Convert imported tags",
    "propose_stop_detected_payment": "Stop detected payment",
    "propose_end_recurring": "End recurring transaction",
    "propose_delete_recurring": "Delete recurring transaction",
    "propose_restore_recurring": "Restore recurring transaction",
    "propose_pay_off_installments": "Pay off installments",
    "get_cash_flow": "Get cash flow projection",
    "search_all": "Search everything",
    "aggregate": "Aggregate transactions",
}


def tool_title(name: str) -> str:
    """A short human name: `propose_create_payee` is "Create payee"."""
    if name in TITLE_OVERRIDES:
        return TITLE_OVERRIDES[name]
    words = name.removeprefix("propose_").split("_")
    return " ".join([words[0].capitalize(), *words[1:]])


def tool_hints(name: str, *, is_proposal: bool) -> dict[str, Any]:
    """`annotations` for one tool, derived from what it can do.

    - A tool that is not a proposal only reads: `readOnlyHint` true.
    - A proposal can write when an external token applies it, so it is never
      read-only. `destructiveHint` is false exactly for `ADDITIVE_PROPOSALS`;
      every other proposal omits it, which the spec reads as true.
    - A proposal is idempotent: an apply is a no-op for the same `proposal_id`
      (#159 replays the stored result), so `idempotentHint` is true.
    - Nothing reaches outside Securo's own ledger: `openWorldHint` false.
    """
    hints: dict[str, Any] = {"title": tool_title(name), "openWorldHint": False}
    if not is_proposal:
        return {**hints, "readOnlyHint": True}
    hints["readOnlyHint"] = False
    hints["idempotentHint"] = True  # fork #159: a repeated apply of one proposal replays its result
    if name in ADDITIVE_PROPOSALS:
        hints["destructiveHint"] = False
    return hints

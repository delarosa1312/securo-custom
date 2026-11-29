"""Where a month's scheduled budget spending comes from (#34, F-002 criterion 5).

``budget_service.get_budget_vs_actual`` adds, per category, recurring occurrences and pending or future rows to
the posted spending to get its projected figure. While ``collect`` is active (only around the budget-aware Cash
Flow's own calls) each of those amounts is recorded here exactly as the service computed it, so the parts follow
its conversion and share rules without a second copy of them. Outside ``collect`` the hook does nothing.
"""
from __future__ import annotations

from contextlib import contextmanager
from contextvars import ContextVar
from decimal import Decimal
from typing import Generator, Optional

RECURRING = "recurring"
SCHEDULED_PAYMENTS = "scheduled_payments"
POSTED_NET = "posted_net"  # the posted net the projection starts from, before the service floors it

Parts = dict[str, dict[str, Decimal]]  # category id -> part -> amount, in the viewer's currency

_active: ContextVar[Optional[Parts]] = ContextVar("fork_budget_parts", default=None)


@contextmanager
def collect() -> Generator[Parts]:
    parts: Parts = {}
    token = _active.set(parts)
    try:
        yield parts
    finally:
        _active.reset(token)


def add(category_id: str, part: str, amount: Decimal) -> None:
    parts = _active.get()
    if parts is None:
        return
    by_part = parts.setdefault(category_id, {})
    by_part[part] = by_part.get(part, Decimal("0")) + Decimal(str(amount))


def posted_net(net_map: dict[str, Decimal]) -> None:
    for category_id, net in net_map.items():
        add(category_id, POSTED_NET, net)


def row_part(tx) -> str:
    """A pending or future row's part: one a recurring rule generated counts with its rule's occurrences."""
    if tx.source == "recurring" and tx.recurring_transaction_id is not None:
        return RECURRING
    return SCHEDULED_PAYMENTS

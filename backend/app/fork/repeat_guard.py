"""#33 (D-020): an assistant asked to record the same transaction twice (a refund repeated, a retried call).

Matheus, 2026-11-29: the preview of a new transaction flags a row already recorded with the same account, direction,
amount, currency, date and description, and the apply refuses that exact repeat unless the caller says
``allow_duplicate``. Rows of the same account, direction and amount within three days are listed as information
only. The screen keeps letting people type identical rows; this guards the MCP's create, where a repeated apply is
the risk.
"""

import uuid
from dataclasses import dataclass, field
from datetime import date, timedelta
from decimal import ROUND_HALF_UP, Decimal
from typing import Any

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.money import CENTS
from app.models.transaction import Transaction

SIMILAR_DAYS = 3
_LISTED = 10


@dataclass
class Repeats:
    exact: list[Transaction] = field(default_factory=list)
    similar: list[Transaction] = field(default_factory=list)


async def find_repeats(
    session: AsyncSession,
    workspace_id: uuid.UUID,
    *,
    account_id: uuid.UUID,
    type_: str,
    amount: Decimal,
    currency: str,
    on: date,
    description: str,
) -> Repeats:
    # Compared as the row is stored: cents rounded half up, currency trimmed and upper-case, and the text as typed
    # (a rename rule keeps it in original_description).
    amount = amount.quantize(CENTS, rounding=ROUND_HALF_UP)
    currency = currency.strip().upper()
    found = await session.execute(
        select(Transaction)
        .where(
            Transaction.workspace_id == workspace_id,
            Transaction.account_id == account_id,
            Transaction.type == type_,
            Transaction.amount == amount,
            Transaction.date >= on - timedelta(days=SIMILAR_DAYS),
            Transaction.date <= on + timedelta(days=SIMILAR_DAYS),
        )
        .order_by(Transaction.date, Transaction.id)
    )
    rows = list(found.scalars().all())
    text = description.strip().lower()
    exact = [
        row for row in rows
        if row.date == on and row.currency.strip().upper() == currency
        and text in {(value or "").strip().lower() for value in (row.description, row.original_description)}
    ]
    chosen = {row.id for row in exact}
    return Repeats(exact=exact, similar=[row for row in rows if row.id not in chosen])


def _row(row: Transaction) -> dict[str, Any]:
    return {
        "id": str(row.id),
        "date": row.date.isoformat(),
        "description": row.description,
        "amount": float(row.amount),
        "currency": row.currency,
        "status": row.status,
    }


def preview_fields(repeats: Repeats) -> dict[str, Any]:
    """What a create preview adds; nothing when there is nothing alike."""
    out: dict[str, Any] = {}
    if repeats.exact:
        out["already_recorded"] = [_row(row) for row in repeats.exact[:_LISTED]]
    if repeats.similar:
        out["similar_recorded"] = [_row(row) for row in repeats.similar[:_LISTED]]
    return out


def refusal(
    repeats: Repeats, way_through: str = "Pass allow_duplicate=true to add another identical transaction."
) -> str | None:
    if not repeats.exact:
        return None
    first = repeats.exact[0]
    return (
        f"Already recorded: {first.date.isoformat()} {first.description} {first.amount} {first.currency} "
        f"(id {first.id}). {way_through}"
    )

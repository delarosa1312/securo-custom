"""#26: one installment purchase read as one series, on the list route and in MCP.

``installments_of`` names any parcel; the series is found as upstream's scoped edits and deletes find it (the
series id, or the bank's fingerprint for synchronized parcels, which carry no series id). A row that is not an
installment is its own only parcel. A bank purchase is also told apart by its total and type, as the sync does.
"""

import uuid
from typing import Any

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.transaction import Transaction
from app.services import transaction_service


async def parcel_ids(
    session: AsyncSession, workspace_id: uuid.UUID, installments_of: uuid.UUID | None
) -> list[uuid.UUID] | None:
    """The ids to list for ``installments_of``, or None (no filter) when it is not given."""
    if installments_of is None:
        return None
    row = await session.scalar(
        select(Transaction).where(Transaction.id == installments_of, Transaction.workspace_id == workspace_id)
    )
    if row is None or not transaction_service._is_installment(row):
        # Upstream lists every row for an empty list, so an id that is never listed stands in for "nothing".
        return [installments_of]
    rows = await transaction_service._get_series_transactions(session, workspace_id, row, "all")
    if row.installment_series_id is None:
        # Upstream's fallback matches a bank parcel on account, purchase date and count only; two purchases on one
        # card the same day with the same count would list together. The sync's own fingerprint also has the total
        # and the type.
        rows = [
            parcel for parcel in rows
            if parcel.installment_total_amount == row.installment_total_amount and parcel.type == row.type
        ]
    return [parcel.id for parcel in rows]


def installment_fields(row: Any) -> dict[str, Any]:
    """The installment fields MCP's list returns on every row (null on a row that is not a parcel)."""
    total = getattr(row, "installment_total_amount", None)
    purchased = getattr(row, "installment_purchase_date", None)
    series = getattr(row, "installment_series_id", None)
    return {
        "installment_number": getattr(row, "installment_number", None),
        "total_installments": getattr(row, "total_installments", None),
        "installment_total_amount": float(total) if total is not None else None,
        "installment_purchase_date": purchased.isoformat() if purchased else None,
        "installment_series_id": str(series) if series else None,
    }

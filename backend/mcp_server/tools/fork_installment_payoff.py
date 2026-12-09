"""Fork #27 MCP tool: pay off the rest of an installment purchase from one pending parcel.

A proposal as everywhere else: the first call previews and writes nothing, ``apply=true`` from an external client
after the user confirms runs the REST route's own code (``app/fork/installment_payoff.py``).
"""

from __future__ import annotations

import uuid
from decimal import Decimal, InvalidOperation
from typing import Any

from sqlalchemy.ext.asyncio import AsyncSession

from app.fork import installment_payoff as payoff
from mcp_server.auth import CallContext
from mcp_server.registry import tool
from mcp_server.tools._helpers import parse_date, parse_uuid, resolve_workspace_id
from mcp_server.tools.fork_transaction_delete import _plain
from mcp_server.tools.proposals import _APPLY_FIELD, _PROPOSAL_PREFACE, _can_apply

_ID = {"type": "string", "format": "uuid"}


def _uuid(value: Any) -> uuid.UUID | None:
    try:
        return parse_uuid(value)
    except (ValueError, TypeError, AttributeError):
        return None


@tool(
    name="propose_pay_off_installments",
    description=_PROPOSAL_PREFACE
    + (
        "Build a preview for paying off the rest of an installment purchase at once (e.g. 'I paid the remaining "
        "400 of the desk today'). transaction_id is the pending parcel that carries the payment: it is posted with "
        "amount and paid_on (defaults: the sum of that parcel and the parcels removed, and today). The parcels "
        "after it still to come (pending, dated after today, not marked paid) are removed; posted parcels are "
        "never touched, and a later parcel marked paid or dated today or earlier stays (listed with the reason). "
        "Pay less than the default for a discount. The preview shows the purchase's count and total after. To "
        "apply, call again with apply=true and the preview's apply_body (paid_on, amount, transaction_ids), so a "
        "parcel that changed since the preview is refused instead of removed. Only purchases made in Securo: a "
        "bank reports its own payoff."
    ),
    parameters={
        "type": "object",
        "properties": {
            "transaction_id": _ID,
            "amount": {"type": "number", "exclusiveMinimum": 0, "description": "The amount actually paid"},
            "paid_on": {"type": "string", "format": "date", "description": "Not after today"},
            "transaction_ids": {"type": "array", "items": _ID, "description": "Applies only with `apply=true`: the parcels to remove, from the preview's apply_body."},
            "apply": _APPLY_FIELD,
        },
        "required": ["transaction_id"],
        "additionalProperties": False,
    },
    is_proposal=True,
    tags=["propose", "transactions"],
)
async def propose_pay_off_installments(
    *,
    session: AsyncSession,
    ctx: CallContext,
    transaction_id: str,
    amount: float | None = None,
    paid_on: str | None = None,
    transaction_ids: list[str] | None = None,
    apply: bool = False,
) -> dict[str, Any]:
    ws_id = await resolve_workspace_id(session, ctx)
    tx_id = _uuid(transaction_id)
    picked = None if transaction_ids is None else [_uuid(value) for value in transaction_ids]
    if tx_id is None or (picked is not None and any(value is None for value in picked)):
        return {"error": payoff.NOT_FOUND}
    try:
        on = parse_date(paid_on) if paid_on else None
    except (TypeError, ValueError):
        return {"error": "invalid paid_on"}
    try:
        paid = Decimal(str(amount)) if amount is not None else None
    except InvalidOperation:
        return {"error": "invalid amount"}
    try:
        preview = _plain(await payoff.preview_payoff(session, ws_id, tx_id, paid_on=on, amount=paid))
    except ValueError as exc:
        return {"error": str(exc)}
    if not _can_apply(ctx, apply is True):
        return preview
    if picked is None:
        return {**preview, "error": payoff.IDS_REQUIRED}
    try:
        done = await payoff.apply_payoff(
            session, ws_id, ctx.user_id, tx_id, paid_on=on, amount=paid,
            transaction_ids=[value for value in picked if value is not None],
        )
    except ValueError as exc:
        return {**preview, "error": str(exc)}
    return _plain(done)

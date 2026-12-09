"""Fork #33 MCP tools: delete one transaction, cancel the parcels still to come of an installment purchase.

Proposals as everywhere else: the first call previews and writes nothing, ``apply=true`` from an external client
after the user confirms runs upstream's delete service. Preview and apply are the REST routes' own
(``app/fork/transaction_delete_actions.py``).
"""

from __future__ import annotations

import uuid
from decimal import Decimal
from typing import Any

from sqlalchemy.ext.asyncio import AsyncSession

from app.fork import transaction_delete as deletion
from app.fork import transaction_delete_actions as actions
from mcp_server.auth import CallContext
from mcp_server.registry import tool
from mcp_server.tools._helpers import parse_uuid, resolve_workspace_id
from mcp_server.tools.proposals import _APPLY_FIELD, _PROPOSAL_PREFACE, _can_apply

_ID = {"type": "string", "format": "uuid"}


def _uuid(value: Any) -> uuid.UUID | None:
    try:
        return parse_uuid(value)
    except (ValueError, TypeError, AttributeError):
        return None


def _plain(value: Any) -> Any:
    """Amounts as numbers, as the other proposal tools return them."""
    if isinstance(value, Decimal):
        return float(value)
    if isinstance(value, dict):
        return {key: _plain(item) for key, item in value.items()}
    if isinstance(value, list):
        return [_plain(item) for item in value]
    return value


@tool(
    name="propose_delete_transaction",
    description=_PROPOSAL_PREFACE
    + (
        "Build a preview for deleting one transaction, as the Delete button on screen does. The preview "
        "lists what goes (the row and, for a transfer, its other leg) and what follows from it (an invoice "
        "it pays reopens, a bank row may come back on the next sync, an installment purchase's count and "
        "total). Nothing else is deleted: no other parcel of a purchase, no other row than a transfer's "
        "other leg. To cancel the remaining parcels of an installment purchase use "
        "propose_cancel_installments."
    ),
    parameters={
        "type": "object",
        "properties": {"transaction_id": _ID, "apply": _APPLY_FIELD},
        "required": ["transaction_id"],
        "additionalProperties": False,
    },
    is_proposal=True,
    tags=["propose", "transactions"],
)
async def propose_delete_transaction(
    *, session: AsyncSession, ctx: CallContext, transaction_id: str, apply: bool = False
) -> dict[str, Any]:
    ws_id = await resolve_workspace_id(session, ctx)
    tx_id = _uuid(transaction_id)
    if tx_id is None:
        return {"error": deletion.NOT_FOUND}
    try:
        preview = _plain(await actions.preview_delete(session, ws_id, tx_id))
    except deletion.DeleteRefused as exc:
        return {"error": str(exc)}
    if not _can_apply(ctx, apply is True):
        return preview
    try:
        await actions.apply_delete(session, ws_id, tx_id)
    except ValueError as exc:
        return {**preview, "error": str(exc)}
    return {**preview, "applied": True}


@tool(
    name="propose_cancel_installments",
    description=_PROPOSAL_PREFACE
    + (
        "Build a preview for cancelling the parcels still to come of an installment purchase (e.g. the "
        "merchant cancelled the rest after a return): pending, dated after today and not marked paid. "
        "transaction_id is any parcel of the purchase. Without transaction_ids every parcel still to come "
        "from that one on is cancelled; with transaction_ids exactly those. Posted parcels, and pending ones "
        "dated today or earlier (they may already be on a bill), stay; the preview lists what goes, what "
        "stays and why, and the purchase's count and total after. To apply, call again with apply=true and "
        "transaction_ids set to the preview's apply_body.transaction_ids, so a parcel that changed since the "
        "preview is refused instead of skipped. Refunds of paid parcels are recorded separately as credits "
        "(propose_create_transaction)."
    ),
    parameters={
        "type": "object",
        "properties": {
            "transaction_id": _ID,
            "transaction_ids": {"type": "array", "items": _ID, "minItems": 1, "description": "Optional: cancel exactly these parcels. On apply, the preview's apply_body.transaction_ids, so a parcel that changed since the preview is refused. If sent with the preview, the apply must send the same ids."},
            "apply": _APPLY_FIELD,
        },
        "required": ["transaction_id"],
        "additionalProperties": False,
    },
    is_proposal=True,
    tags=["propose", "transactions"],
)
async def propose_cancel_installments(
    *,
    session: AsyncSession,
    ctx: CallContext,
    transaction_id: str,
    transaction_ids: list[str] | None = None,
    apply: bool = False,
) -> dict[str, Any]:
    ws_id = await resolve_workspace_id(session, ctx)
    anchor = _uuid(transaction_id)
    chosen = None if transaction_ids is None else [_uuid(value) for value in transaction_ids]
    if anchor is None or (chosen is not None and any(value is None for value in chosen)):
        return {"error": deletion.NOT_FOUND}
    picked = None if chosen is None else [value for value in chosen if value is not None]
    try:
        preview = _plain(await actions.preview_cancel(session, ws_id, anchor, picked))
    except deletion.DeleteRefused as exc:
        return {"error": str(exc)}
    if not _can_apply(ctx, apply is True):
        return preview
    try:
        done = await actions.apply_cancel(session, ws_id, anchor, picked)
    except ValueError as exc:  # DeleteRefused included
        return {**preview, "error": str(exc)}
    return {**_plain(done), "apply_endpoint": preview["apply_endpoint"], "apply_body": preview["apply_body"]}

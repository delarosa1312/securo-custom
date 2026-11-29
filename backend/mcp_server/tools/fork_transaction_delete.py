"""Fork #33 MCP tools: delete one transaction, cancel the pending parcels of an installment purchase.

Proposals as everywhere else: the first call previews and writes nothing, ``apply=true`` from an external client
after the user confirms runs upstream's delete service (``app/fork/transaction_delete.py`` picks the rows).
"""

from __future__ import annotations

import uuid
from typing import Any

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.fork import transaction_delete as deletion
from app.models.account import Account
from app.models.transaction import Transaction
from app.services import transaction_service
from mcp_server.auth import CallContext
from mcp_server.registry import tool
from mcp_server.tools._helpers import num, parse_uuid, resolve_workspace_id
from mcp_server.tools.proposals import _APPLY_FIELD, _PROPOSAL_PREFACE, _can_apply

_ID = {"type": "string", "format": "uuid"}


def _uuid(value: Any) -> uuid.UUID | None:
    try:
        return parse_uuid(value)
    except (ValueError, TypeError, AttributeError):
        return None


async def _account_names(session: AsyncSession, rows: list[Transaction]) -> dict[uuid.UUID, str]:
    ids = {row.account_id for row in rows}
    found = await session.execute(select(Account.id, Account.name).where(Account.id.in_(ids)))
    return {account_id: name for account_id, name in found.all()}


def _row(row: Transaction, accounts: dict[uuid.UUID, str], warnings: dict[uuid.UUID, list[str]]) -> dict[str, Any]:
    out: dict[str, Any] = {
        "id": str(row.id),
        "date": row.date.isoformat(),
        "description": row.description,
        "amount": num(row.amount),
        "currency": row.currency,
        "type": row.type,
        "status": row.status,
        "account": accounts.get(row.account_id),
    }
    if row.installment_number is not None:
        out["parcel"] = f"{row.installment_number}/{row.total_installments}"
    codes = warnings.get(row.id)
    if codes:
        out["warnings"] = [deletion.WARNINGS[code] for code in codes]
    return out


async def _preview(session: AsyncSession, plan: deletion.DeletePlan, kind: str) -> dict[str, Any]:
    accounts = await _account_names(session, [*plan.deleted, *plan.kept])
    out: dict[str, Any] = {
        "kind": kind,
        "deleted": [_row(row, accounts, plan.warnings) for row in plan.deleted],
    }
    if plan.kept:
        out["kept"] = [_row(row, accounts, {}) for row in plan.kept]
        for item, row in zip(out["kept"], plan.kept):
            if row.id in plan.held:
                item["note"] = plan.held[row.id]
    if plan.after:
        out["series_after"] = [
            {"parcels": item.count, "total": num(item.total), "reads": f"{item.count} charges totaling {item.total}"}
            for item in plan.after
        ]
    return out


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
        plan = await deletion.plan_delete(session, ws_id, tx_id)
    except deletion.DeleteRefused as exc:
        return {"error": str(exc)}
    preview = {
        **await _preview(session, plan, "delete_transaction"),
        "apply_endpoint": f"DELETE /api/transactions/{tx_id}",
    }
    if not _can_apply(ctx, apply is True):
        return preview
    # Upstream's service reads the row under its lock; emptying the identity map makes that read return what is
    # stored now, not the preview's objects as loaded (the session does not expire them on commit).
    session.expunge_all()
    try:
        deleted = await transaction_service.delete_transaction(session, tx_id, ws_id, "this")
    except ValueError as exc:
        return {**preview, "error": str(exc)}
    if not deleted:
        return {**preview, "error": deletion.NOT_FOUND}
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
            "transaction_ids": {"type": "array", "items": _ID, "minItems": 1},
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
        plan = await deletion.plan_cancel(session, ws_id, anchor, picked)
    except deletion.DeleteRefused as exc:
        return {"error": str(exc)}
    ids = [str(row.id) for row in plan.deleted]
    preview = {
        **await _preview(session, plan, "cancel_installments"),
        "amount_cancelled": num(sum(row.amount for row in plan.deleted)),
        "apply_endpoint": "POST /api/transactions/bulk-delete",
        "apply_body": {"transaction_ids": ids},
    }
    if not _can_apply(ctx, apply is True):
        return preview
    # Picked again under the series lock, and the response describes that pick: a parcel posted since is kept.
    try:
        locked = await deletion.plan_cancel(session, ws_id, anchor, picked, lock=True)
        targets = [row.id for row in locked.deleted]
        result = {
            **await _preview(session, locked, "cancel_installments"),
            "amount_cancelled": num(sum(row.amount for row in locked.deleted)),
            "applied": True,
            "deleted_ids": sorted(str(value) for value in targets),
        }
        # Upstream's service and the recompute read whole rows; they must not get the objects loaded above.
        session.expunge_all()
        await transaction_service.bulk_delete_transactions(session, ws_id, targets)
    except (deletion.DeleteRefused, ValueError) as exc:
        await session.rollback()
        return {**preview, "error": str(exc)}
    return result

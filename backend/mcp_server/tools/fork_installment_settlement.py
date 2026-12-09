"""Fork #121 MCP tools: settle a recognized installment purchase, cancel its stale pending parcels on confirm, stop a
detected payment from projecting. The same code as the REST routes (`app/fork/installment_settlement.py`); preview
first, `apply=true` from an external token with a write role performs the change."""

from __future__ import annotations

from decimal import Decimal
from typing import Any

from sqlalchemy.ext.asyncio import AsyncSession

from app.fork import installment_settlement as settlement
from mcp_server.auth import CallContext
from mcp_server.registry import tool
from mcp_server.tools._helpers import resolve_workspace_id
from mcp_server.tools.fork_transaction_delete import _plain, _uuid
from mcp_server.tools.proposals import _APPLY_FIELD, _PROPOSAL_PREFACE, _can_apply

_ID = {"type": "string", "format": "uuid"}


def _refused(exc: settlement.SettlementRefused, **extra: Any) -> dict[str, Any]:
    return {**extra, "error": str(exc), "error_code": exc.code}


@tool(
    name="propose_settle_installments",
    description=_PROPOSAL_PREFACE
    + (
        "Settle an installment purchase recognized in Securo (propose_recognize_installments), or review one. Without "
        "series_id it lists recognized purchases that are settled or paid up to the purchase total the user gave, "
        "each with its stale pending parcels (pending, dated after today, not marked paid). With series_id and no "
        "action it previews that purchase. action=settle marks it paid off (optional purchase_total, the total the "
        "user gave: the remaining is that total less the payments recorded, so 160 with payments 40, 40 and 80 leaves "
        "0) and the forecast then projects no more parcels of it; action=unsettle reverts that (clear_total=true also forgets the total given); action=cancel_stale "
        "deletes exactly the stale pending parcels in transaction_ids (the preview's cancel_body) and never a posted "
        "one. A parcel marker alone never settles or cancels anything. Only the recognition record changes on settle."
    ),
    parameters={
        "type": "object",
        "properties": {
            "series_id": _ID,
            "action": {"type": "string", "enum": ["settle", "unsettle", "cancel_stale"], "description": "Applies only with `apply=true`: what to do with the purchase."},
            "purchase_total": {"type": "number", "exclusiveMinimum": 0, "description": "Applies only with `apply=true` and action=settle: the total the user gave."},
            "clear_total": {"type": "boolean", "description": "Applies only with `apply=true` and action=unsettle: also forgets the total given."},
            "transaction_ids": {"type": "array", "items": _ID, "minItems": 1, "description": "Applies only with `apply=true` and action=cancel_stale: the stale pending parcels in the preview's cancel_body."},
            "apply": _APPLY_FIELD,
        },
        "additionalProperties": False,
    },
    is_proposal=True,
    tags=["propose", "transactions"],
)
async def propose_settle_installments(
    *,
    session: AsyncSession,
    ctx: CallContext,
    series_id: str | None = None,
    action: str | None = None,
    purchase_total: float | None = None,
    clear_total: bool = False,
    transaction_ids: list[str] | None = None,
    apply: bool = False,
) -> dict[str, Any]:
    ws_id = await resolve_workspace_id(session, ctx)
    if series_id is None:
        return {"series": _plain(await settlement.settlement_state(session, ws_id))}
    sid = _uuid(series_id)
    if sid is None:
        return {"error": settlement.UNDONE_OR_UNKNOWN, "error_code": "not_recognized"}
    try:
        view = _plain(await settlement.preview_stale(session, ws_id, sid))
    except settlement.SettlementRefused as exc:
        return _refused(exc)
    if action is None:
        return {"series": view}
    if not _can_apply(ctx, apply is True):
        return {"preview": view, "action": action}
    if purchase_total is not None and purchase_total <= 0:
        return {"preview": view, "error": "The purchase total must be above zero", "error_code": "invalid"}
    total = None if purchase_total is None else Decimal(str(purchase_total)).quantize(Decimal("0.01"))
    try:
        if action == "settle":
            return _plain(await settlement.settle(session, ws_id, sid, total))
        if action == "unsettle":
            return _plain(await settlement.unsettle(session, ws_id, sid, clear_total))
        ids = [_uuid(value) for value in transaction_ids or []]
        if not ids or None in ids:
            return {"preview": view, "error": settlement.NOT_STALE, "error_code": "changed"}
        return _plain(await settlement.cancel_stale(session, ws_id, sid, [value for value in ids if value]))
    except settlement.SettlementRefused as exc:
        return _refused(exc, preview=view)


@tool(
    name="propose_stop_detected_payment",
    description=_PROPOSAL_PREFACE
    + (
        "Stop the forecast from projecting one payment pattern detected from history (a wrong inferred future payment), "
        "without disabling detection for anything else. Without normalized_key it lists the patterns already stopped. "
        "normalized_key is the pattern's key as get_cashflow_forecast with explain=true or the detected patterns "
        "name it, direction is inflow or outflow. action=stop (default) or action=resume. History and every "
        "transaction stay as they are; with explain=true the forecast reports the stopped patterns."
    ),
    parameters={
        "type": "object",
        "properties": {
            "normalized_key": {"type": "string", "minLength": 1, "maxLength": 255},
            "direction": {"type": "string", "enum": ["inflow", "outflow"]},
            "action": {"type": "string", "enum": ["stop", "resume"]},
            "apply": _APPLY_FIELD,
        },
        "additionalProperties": False,
    },
    is_proposal=True,
    tags=["propose", "forecast"],
)
async def propose_stop_detected_payment(
    *,
    session: AsyncSession,
    ctx: CallContext,
    normalized_key: str | None = None,
    direction: str | None = None,
    action: str = "stop",
    apply: bool = False,
) -> dict[str, Any]:
    ws_id = await resolve_workspace_id(session, ctx)
    if normalized_key is None:
        return {"stopped": await settlement.list_suppressed(session, ws_id)}
    if direction not in ("inflow", "outflow") or action not in ("stop", "resume"):
        return {"error": "direction (inflow or outflow) and action (stop or resume) are required", "error_code": "invalid"}
    if not _can_apply(ctx, apply is True):
        return {"proposal": {"normalized_key": normalized_key.strip().lower(), "direction": direction, "action": action}}
    try:
        if action == "resume":
            return await settlement.unsuppress(session, ws_id, normalized_key, direction)
        return await settlement.suppress(session, ws_id, normalized_key, direction)
    except settlement.SettlementRefused as exc:
        return _refused(exc)

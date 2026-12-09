"""Fork #28 MCP tool: recognize installment purchases among imported rows, preview first, one series at a time.

The same preview, apply and undo as the REST routes (`app/fork/installment_recognition.py`).
"""

from __future__ import annotations

from decimal import Decimal
from typing import Any

from sqlalchemy.ext.asyncio import AsyncSession

from app.fork import installment_recognition as recognition
from mcp_server.auth import CallContext
from mcp_server.registry import tool
from mcp_server.tools._helpers import resolve_workspace_id
from mcp_server.tools.fork_transaction_delete import _plain, _uuid
from mcp_server.tools.proposals import _APPLY_FIELD, _PROPOSAL_PREFACE, _can_apply

_ID = {"type": "string", "format": "uuid"}


@tool(
    name="propose_recognize_installments",
    description=_PROPOSAL_PREFACE
    + (
        "Find installment purchases among imported rows whose description or note carries the parcel "
        "(\"PARC 03/10\", \"Parcela 2 de 6\", a note line \"Parcela (...): 3/10\"), as the Recognize installments "
        "screen does. Without transaction_ids it lists every candidate (rows of one account, one purchase text "
        "and one count, a month apart) with the count the export names, the parcels recorded, the parcels "
        "after the last recorded and what they add up to, and the series recognized so far. Nothing is ever "
        "converted on its own: to apply one candidate call again with apply=true, transaction_ids set to "
        "that candidate's apply_body.transaction_ids and estimated_total to its estimated_total; only the "
        "installment fields and a series id are set on exactly those rows. A candidate with extends_series_id "
        "is the next part of a purchase recognized before and joins that series. A candidate's combine_with lists "
        "other candidates of the same purchase that split from it (an irregular amount, like a fee on the first "
        "parcel): to make them one series call with combine=true, transaction_ids set to that entry's "
        "apply_body.transaction_ids and estimated_total to its estimated_total; candidates with a parcel number in "
        "common are never combined. To undo a recognized series pass undo_series_id with apply=true. Rows already "
        "in a series, synchronized rows and rows without a marker are never proposed."
    ),
    parameters={
        "type": "object",
        "properties": {
            "transaction_ids": {"type": "array", "items": _ID, "minItems": 1, "description": "Applies only with `apply=true`: the rows of one candidate, from its apply_body."},
            "estimated_total": {"type": "number", "description": "Applies only with `apply=true`: the candidate's estimated_total."},
            "combine": {"type": "boolean", "description": "Applies only with `apply=true`: combines candidates listed in combine_with into one series."},
            "cross_account": {"type": "boolean"},
            "purchase_total": {"type": "number", "exclusiveMinimum": 0, "description": "Applies only with `apply=true`: the total the user gave for the purchase."},
            "undo_series_id": {**_ID, "description": "The recognized series to undo; with it the call previews the undo, and applies it with `apply=true`."},
            "apply": _APPLY_FIELD,
        },
        "additionalProperties": False,
    },
    is_proposal=True,
    tags=["propose", "transactions"],
)
async def propose_recognize_installments(
    *,
    session: AsyncSession,
    ctx: CallContext,
    transaction_ids: list[str] | None = None,
    estimated_total: float | None = None,
    combine: bool = False,
    cross_account: bool = False,
    purchase_total: float | None = None,
    undo_series_id: str | None = None,
    apply: bool = False,
) -> dict[str, Any]:
    ws_id = await resolve_workspace_id(session, ctx)
    if purchase_total is not None and purchase_total <= 0:
        return {"error": "The purchase total must be above zero", "error_code": "invalid"}
    total = None if purchase_total is None else Decimal(str(purchase_total)).quantize(Decimal("0.01"))
    found = _plain(await recognition.preview(session, ws_id))
    if transaction_ids is not None and undo_series_id is not None:
        return {"error": "Pass transaction_ids to apply a candidate or undo_series_id to undo, not both"}
    if undo_series_id is not None:
        series_id = _uuid(undo_series_id)
        target = next((s for s in found["recognized"] if s["series_id"] == str(series_id)), None)
        if series_id is None or target is None:
            return {"error": recognition.NOT_RECOGNIZED, "error_code": "not_recognized"}
        if not _can_apply(ctx, apply is True):
            return {"undo": target}
        try:
            return await recognition.undo(session, ws_id, series_id)
        except recognition.RecognitionRefused as exc:
            return {"undo": target, "error": str(exc), "error_code": exc.code}
    if transaction_ids is None:
        return found
    ids = [_uuid(value) for value in transaction_ids]
    wanted = {str(value) for value in ids if value is not None}
    if None in ids or len(wanted) != len(ids):
        return {"error": recognition.CHANGED, "error_code": "changed"}
    if combine:
        try:
            candidate = _plain(await recognition.combination(
                session, ws_id, [value for value in ids if value is not None], cross_account, total
            ))
        except recognition.RecognitionRefused as exc:
            return {"error": str(exc), "error_code": exc.code}
        key = "combined"
    else:
        candidate = next((c for c in found["candidates"] if set(c["apply_body"]["transaction_ids"]) == wanted), None)
        if candidate is None:
            return {"error": recognition.CHANGED, "error_code": "changed"}
        key = "candidate"
    if not _can_apply(ctx, apply is True):
        return {key: candidate, "apply_endpoint": recognition.APPLY_ENDPOINT}
    expected = None if estimated_total is None else Decimal(str(estimated_total)).quantize(Decimal("0.01"))
    try:
        return _plain(await recognition.apply(
            session, ws_id, [value for value in ids if value is not None], expected, combine=combine,
            cross_account=cross_account, purchase_total=total,
        ))
    except recognition.RecognitionRefused as exc:
        return {key: candidate, "error": str(exc), "error_code": exc.code}

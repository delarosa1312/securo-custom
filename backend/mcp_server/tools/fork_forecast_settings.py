"""Fork F-003 MCP tools: how the spending estimate is made, and what it leaves out.

Reads: `get_forecast_settings`, `get_discretionary_estimate`. Writes are proposals (preview first,
`apply=true` from an external client after the user confirms), each the same service as its REST
route. The Cash Flow tool `get_cash_flow` takes `baseline` to include the estimate.
"""

from __future__ import annotations

from decimal import Decimal, InvalidOperation
from typing import Any, Optional, cast

from fastapi import HTTPException
from pydantic import ValidationError
from sqlalchemy.ext.asyncio import AsyncSession

from app.fork import discretionary_estimate_service as service
from app.fork.discretionary_estimate import MAX_LOOKBACK_MONTHS, METHODS, MIN_LOOKBACK_MONTHS
from app.fork.discretionary_estimate_schemas import ForecastSettingsUpdate, MethodName
from app.fork.discretionary_estimate_views import (
    apply_update,
    cash_flow_explanation,
    predictive_explanation,
)
from app.models.workspace import Workspace
from mcp_server.auth import CallContext
from mcp_server.registry import tool
from mcp_server.tools._helpers import parse_uuid, resolve_workspace_id
from mcp_server.tools.proposals import _APPLY_FIELD, _PROPOSAL_PREFACE, _can_apply

_METHOD_HELP = (
    "securo = Securo's default (Cash Flow: mean of all income and spending replacing the recurring rules, "
    "up to 12 months; predictive: debits of the last 90 days / 90); mean, median (of monthly totals), "
    "trimmed_mean (without the highest and lowest 20% of months) = estimates of spending no schedule or "
    "budget covers, from the last lookback_months complete months, added as spending on top of the "
    "scheduled rows; fixed = fixed_amount per month; budgets = the remaining budgets only. "
    # #84: what a chosen method's monthly amount covers (D-016).
    "A chosen method's amount covers every category not excluded, not one envelope: in the current month, "
    "spending already posted and pending or future-dated one-off rows in those categories come off it (never "
    "below zero); recurring rules and parcels of an installment series kept or recognized here do not (parcels synced from a bank do). To scope it, exclude the categories it should "
    "not cover (for example taxes or appliances) or mark a row 'Leave out of forecasts'. Pause a provision rule "
    "the estimate already covers, or it counts twice."
)


def _uuid_or_none(value: Any):
    try:
        return parse_uuid(value)
    except (ValueError, TypeError, AttributeError):
        return None


def _dump(model: Any) -> dict[str, Any]:
    return model.model_dump(mode="json")


@tool(
    name="get_forecast_settings",
    description=(
        "How this workspace estimates ordinary spending that no schedule or budget covers: the method, "
        "the period, the fixed amount, the categories left out and how many transactions are left out. "
        + _METHOD_HELP
    ),
    parameters={"type": "object", "properties": {}, "additionalProperties": False},
    tags=["read", "forecast"],
)
async def get_forecast_settings(*, session: AsyncSession, ctx: CallContext) -> dict[str, Any]:
    ws_id = await resolve_workspace_id(session, ctx)
    settings = await service.load_settings(session, ws_id)
    result = _dump(service.settings_read(settings))
    result["excluded_transactions"] = [
        _dump(t) for t in await service.list_transaction_exclusions(session, ws_id, limit=100)
    ]
    return result


@tool(
    name="get_discretionary_estimate",
    description=(
        "Explains the spending estimate of the Cash Flow report (view=cash_flow, the default) or of "
        "get_cashflow_forecast (view=predictive): method, window, each history month (spending, rows "
        "schedules carry, what was left out, refunds netted, counted) and the amount per future month. "
        "For cash_flow, method / lookback_months / fixed_amount preview other settings without saving."
    ),
    parameters={
        "type": "object",
        "properties": {
            "view": {"type": "string", "enum": ["cash_flow", "predictive"], "default": "cash_flow"},
            "months": {"type": "integer", "minimum": 1, "maximum": 24, "default": 6},
            "horizon_days": {"type": "integer", "minimum": 7, "maximum": 730, "default": 90},
            "budget_forecast": {"type": "boolean", "default": False},
            "method": {"type": "string", "enum": list(METHODS)},
            "lookback_months": {"type": "integer", "minimum": MIN_LOOKBACK_MONTHS, "maximum": MAX_LOOKBACK_MONTHS},
            "fixed_amount": {"type": "number", "minimum": 0},
        },
        "additionalProperties": False,
    },
    tags=["read", "forecast", "reports"],
)
async def get_discretionary_estimate(
    *,
    session: AsyncSession,
    ctx: CallContext,
    view: str = "cash_flow",
    months: int = 6,
    horizon_days: int = 90,
    budget_forecast: bool = False,
    method: Optional[str] = None,
    lookback_months: Optional[int] = None,
    fixed_amount: Optional[float] = None,
) -> dict[str, Any]:
    ws_id = await resolve_workspace_id(session, ctx)
    if view == "predictive":
        return _dump(await predictive_explanation(session, ws_id, ctx.user_id, int(horizon_days)))
    preview = None
    if method is not None or lookback_months is not None or fixed_amount is not None:
        try:
            preview = ForecastSettingsUpdate(
                method=cast(Optional[MethodName], method),
                lookback_months=lookback_months,
                fixed_amount=Decimal(str(fixed_amount)) if fixed_amount is not None else None,
            )
        except (ValidationError, InvalidOperation) as exc:
            return {"error": str(exc)}
    try:
        explanation = await cash_flow_explanation(
            session, ws_id, ctx.user_id, int(months), None, budget_forecast is True, preview,
        )
    except HTTPException as exc:
        return {"error": exc.detail}
    return _dump(explanation)


@tool(
    name="propose_update_forecast_settings",
    description=_PROPOSAL_PREFACE
    + (
        "Build a preview for changing how ordinary spending is estimated (the Cash Flow report's "
        "'Include estimate' and get_cashflow_forecast). Fields left out keep their value. "
        "excluded_category_ids replaces the whole list. Nothing in history or reports changes. "
        + _METHOD_HELP
    ),
    parameters={
        "type": "object",
        "properties": {
            "method": {"type": "string", "enum": list(METHODS)},
            "lookback_months": {"type": "integer", "minimum": MIN_LOOKBACK_MONTHS, "maximum": MAX_LOOKBACK_MONTHS},
            "fixed_amount": {"type": "number", "minimum": 0},
            "fixed_currency": {"type": "string", "minLength": 3, "maxLength": 3},
            "excluded_category_ids": {"type": "array", "items": {"type": "string", "format": "uuid"}},
            "apply": _APPLY_FIELD,
        },
        "additionalProperties": False,
    },
    is_proposal=True,
    tags=["propose", "forecast"],
)
async def propose_update_forecast_settings(
    *,
    session: AsyncSession,
    ctx: CallContext,
    method: Optional[str] = None,
    lookback_months: Optional[int] = None,
    fixed_amount: Optional[float] = None,
    fixed_currency: Optional[str] = None,
    excluded_category_ids: Optional[list[str]] = None,
    apply: bool = False,
) -> dict[str, Any]:
    ws_id = await resolve_workspace_id(session, ctx)
    try:
        fields: dict[str, Any] = {
            "method": cast(Optional[MethodName], method),
            "lookback_months": lookback_months,
            "fixed_amount": Decimal(str(fixed_amount)) if fixed_amount is not None else None,
            "fixed_currency": fixed_currency,
            "excluded_category_ids": (
                [u for value in excluded_category_ids if (u := _uuid_or_none(value)) is not None]
                if excluded_category_ids is not None else None
            ),
        }
        # Only what the caller gave counts as a change (model_fields_set).
        update = ForecastSettingsUpdate(**{key: value for key, value in fields.items() if value is not None})
    except (ValidationError, InvalidOperation) as exc:
        return {"error": str(exc)}
    if excluded_category_ids is not None and len(update.excluded_category_ids or []) != len(excluded_category_ids):
        return {"error": "Unknown category for this workspace."}
    current = await service.load_settings(session, ws_id)
    try:
        await service.validate_update(session, ws_id, update, current)
    except HTTPException as exc:
        return {"error": exc.detail}
    workspace = await session.get(Workspace, ws_id)
    default_currency = workspace.default_currency if workspace else "USD"
    after = service.settings_read(apply_update(current, update, default_currency))
    before = service.settings_read(current)
    changes = {
        key: {"from": _dump(before)[key], "to": value}
        for key, value in _dump(after).items()
        if key in update.model_fields_set and _dump(before)[key] != value
    }
    if not changes:
        return {"error": "nothing to change"}
    preview = {
        "kind": "update_forecast_settings",
        "target": _dump(before),
        "changes": changes,
        "apply_endpoint": "PUT /api/forecast/settings",
        "apply_body": update.model_dump(mode="json", exclude_unset=True),
    }
    if _can_apply(ctx, apply):
        try:
            result = await service.update_settings(session, ws_id, update, default_currency)
        except HTTPException as exc:
            return {**preview, "error": exc.detail}
        return {**preview, "applied": True, "settings": _dump(result)}
    return preview


@tool(
    name="propose_exclude_transaction_from_forecast",
    description=_PROPOSAL_PREFACE
    + (
        "Build a preview for leaving one transaction out of the spending estimate (an exceptional expense: "
        "a wedding, a renovation, a reimbursed purchase), or putting it back with excluded=false. The "
        "transaction, its category and every report stay exactly as they are."
    ),
    parameters={
        "type": "object",
        "properties": {
            "transaction_id": {"type": "string", "format": "uuid"},
            "excluded": {"type": "boolean", "default": True},
            "apply": _APPLY_FIELD,
        },
        "required": ["transaction_id"],
        "additionalProperties": False,
    },
    is_proposal=True,
    tags=["propose", "forecast", "transactions"],
)
async def propose_exclude_transaction_from_forecast(
    *,
    session: AsyncSession,
    ctx: CallContext,
    transaction_id: str,
    excluded: bool = True,
    apply: bool = False,
) -> dict[str, Any]:
    if not isinstance(excluded, bool):
        return {"error": "excluded must be true or false"}
    ws_id = await resolve_workspace_id(session, ctx)
    tx_id = _uuid_or_none(transaction_id)
    if tx_id is None:
        return {"error": "Transaction not found"}
    try:
        tx = await service.check_transaction(session, ws_id, tx_id)
        current = await service.is_transaction_excluded(session, ws_id, tx_id)
    except HTTPException as exc:
        return {"error": exc.detail}
    if current == excluded:
        return {"error": "nothing to change"}
    preview = {
        "kind": "exclude_transaction_from_forecast" if excluded else "include_transaction_in_forecast",
        "target": {
            "id": str(tx.id), "date": tx.date.isoformat(), "description": tx.description,
            "amount": str(abs(tx.amount)), "currency": tx.currency, "excluded": current,
        },
        "changes": {"excluded": {"from": current, "to": excluded}},
        "apply_endpoint": f"{'PUT' if excluded else 'DELETE'} /api/forecast/exclusions/transactions/{tx.id}",
    }
    if _can_apply(ctx, apply):
        try:
            await service.set_transaction_exclusion(session, ws_id, tx_id, excluded)
        except HTTPException as exc:
            return {**preview, "error": exc.detail}
        return {**preview, "applied": True}
    return preview

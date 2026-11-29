"""Discretionary estimate settings, exclusions and explanations (F-003, issue #9).

Under `/api/forecast`, beside upstream's forecast routes. Writes need a write role.
"""
from __future__ import annotations

import uuid
from typing import Literal, Optional

from fastapi import APIRouter, Depends, Query
from pydantic import BaseModel
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.database import get_async_session
from app.core.workspace_context import WorkspaceContext, current_workspace, current_writable_workspace
from app.fork import discretionary_estimate_service as service
from app.fork.discretionary_estimate import MAX_LOOKBACK_MONTHS, MIN_LOOKBACK_MONTHS
from app.fork.discretionary_estimate_schemas import (
    DiscretionaryEstimateExplanation,
    ExcludedTransaction,
    ForecastSettingsRead,
    ForecastSettingsUpdate,
    MethodName,
)
from app.fork.discretionary_estimate_views import cash_flow_explanation, predictive_explanation

router = APIRouter(prefix="/api/forecast", tags=["forecast"])


class TransactionExclusionRead(BaseModel):
    transaction_id: uuid.UUID
    excluded: bool


@router.get("/settings", response_model=ForecastSettingsRead)
async def read_forecast_settings(
    ctx: WorkspaceContext = Depends(current_workspace),
    session: AsyncSession = Depends(get_async_session),
):
    return service.settings_read(await service.load_settings(session, ctx.workspace.id))


@router.put("/settings", response_model=ForecastSettingsRead)
async def update_forecast_settings(
    body: ForecastSettingsUpdate,
    ctx: WorkspaceContext = Depends(current_writable_workspace),
    session: AsyncSession = Depends(get_async_session),
):
    return await service.update_settings(session, ctx.workspace.id, body, ctx.workspace.default_currency)


@router.get("/exclusions/transactions", response_model=list[ExcludedTransaction])
async def list_excluded_transactions(
    ctx: WorkspaceContext = Depends(current_workspace),
    session: AsyncSession = Depends(get_async_session),
):
    return await service.list_transaction_exclusions(session, ctx.workspace.id)


@router.get("/exclusions/transactions/{transaction_id}", response_model=TransactionExclusionRead)
async def read_transaction_exclusion(
    transaction_id: uuid.UUID,
    ctx: WorkspaceContext = Depends(current_workspace),
    session: AsyncSession = Depends(get_async_session),
):
    excluded = await service.is_transaction_excluded(session, ctx.workspace.id, transaction_id)
    return TransactionExclusionRead(transaction_id=transaction_id, excluded=excluded)


@router.put("/exclusions/transactions/{transaction_id}", response_model=TransactionExclusionRead)
async def exclude_transaction(
    transaction_id: uuid.UUID,
    ctx: WorkspaceContext = Depends(current_writable_workspace),
    session: AsyncSession = Depends(get_async_session),
):
    await service.set_transaction_exclusion(session, ctx.workspace.id, transaction_id, True)
    return TransactionExclusionRead(transaction_id=transaction_id, excluded=True)


@router.delete("/exclusions/transactions/{transaction_id}", response_model=TransactionExclusionRead)
async def include_transaction(
    transaction_id: uuid.UUID,
    ctx: WorkspaceContext = Depends(current_writable_workspace),
    session: AsyncSession = Depends(get_async_session),
):
    await service.set_transaction_exclusion(session, ctx.workspace.id, transaction_id, False)
    return TransactionExclusionRead(transaction_id=transaction_id, excluded=False)


@router.get("/discretionary-estimate", response_model=DiscretionaryEstimateExplanation)
async def read_discretionary_estimate(
    view: Literal["cash_flow", "predictive"] = Query("cash_flow"),
    months: int = Query(6, ge=1, le=24, description="Cash Flow horizon in months"),
    horizon_days: int = Query(90, ge=7, le=365, description="Predictive horizon in days"),
    account_ids: Optional[list[uuid.UUID]] = Query(None),
    budget_forecast: bool = Query(False, description="Cash Flow with Include budgets"),
    method: Optional[MethodName] = Query(None, description="Preview another method without saving it"),
    lookback_months: Optional[int] = Query(None, ge=MIN_LOOKBACK_MONTHS, le=MAX_LOOKBACK_MONTHS),
    fixed_amount: Optional[float] = Query(None, ge=0),
    ctx: WorkspaceContext = Depends(current_workspace),
    session: AsyncSession = Depends(get_async_session),
):
    """How the spending estimate of a view is made: method, window, each month and what was left out."""
    if view == "predictive":
        return await predictive_explanation(session, ctx.workspace.id, ctx.user_id, horizon_days)
    preview = None
    if method is not None or lookback_months is not None or fixed_amount is not None:
        from decimal import Decimal

        preview = ForecastSettingsUpdate(
            method=method, lookback_months=lookback_months,
            fixed_amount=Decimal(str(fixed_amount)) if fixed_amount is not None else None,
        )
    return await cash_flow_explanation(
        session, ctx.workspace.id, ctx.user_id, months, account_ids, budget_forecast, preview,
    )

from fastapi import APIRouter, Depends, Query
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.database import get_async_session
from app.core.workspace_context import WorkspaceContext, current_workspace
from app.schemas.forecast import CardRecurringResponse, CashflowForecastResponse, RecurringDetectionResponse
from app.services import card_recurring_service, cashflow_forecast_service, recurring_detector_service
from app.fork.discretionary_estimate_schemas import CashflowForecastEstimateResponse  # fork F-003
from app.fork.predictive_commitments_schemas import (  # fork #84
    INCLUDE_DETECTED_HELP,
    SOURCE_HELP,
    CashflowForecastExplainedResponse,
)

router = APIRouter(prefix="/api/forecast", tags=["forecast"])


@router.get("/recurring", response_model=RecurringDetectionResponse)
async def get_detected_recurring_transactions(
    min_occurrences: int = Query(2, ge=2, le=20, description="Minimum occurrences to classify as recurring"),
    lookback_days: int = Query(365, ge=30, le=730, description="Number of days to analyze historical stream"),
    ctx: WorkspaceContext = Depends(current_workspace),
    session: AsyncSession = Depends(get_async_session),
):
    """Detect recurring expenses, subscriptions, and periodic income streams using interval clustering."""
    return await recurring_detector_service.detect_recurring_patterns(
        session=session,
        workspace_id=ctx.workspace.id,
        min_occurrences=min_occurrences,
        lookback_days=lookback_days,
    )


@router.get("/card-recurring", response_model=CardRecurringResponse)
async def get_card_recurring(
    ctx: WorkspaceContext = Depends(current_workspace),
    session: AsyncSession = Depends(get_async_session),
):
    """Subscriptions and habits on credit cards over the last 12 months."""
    return await card_recurring_service.detect_card_recurring(session=session, workspace_id=ctx.workspace.id)


@router.get(  # fork F-003, #84
    "/cashflow",
    response_model=CashflowForecastExplainedResponse | CashflowForecastEstimateResponse | CashflowForecastResponse,
)
async def get_cashflow_forecast(
    horizon_days: int = Query(90, ge=7, le=730, description="Forecast horizon in days (e.g. 30, 60, 90)"),  # fork #84
    include_discretionary: bool = Query(True, description="Include 90-day daily discretionary baseline burn"),
    include_detected: bool = Query(True, description=INCLUDE_DETECTED_HELP),  # fork #84
    explain: bool = Query(False, description="Add each event's source: " + SOURCE_HELP),  # fork #84
    ctx: WorkspaceContext = Depends(current_workspace),
    session: AsyncSession = Depends(get_async_session),
):
    """Generate day-by-day predictive cashflow simulation and calculate liquidity runway."""
    return await cashflow_forecast_service.generate_cashflow_forecast(
        session=session,
        workspace_id=ctx.workspace.id,
        horizon_days=horizon_days,
        include_discretionary_burn=include_discretionary,
        user_id=ctx.user_id,  # fork F-003
        include_detected=include_detected,  # fork #84
        explain=explain,  # fork #84
    )

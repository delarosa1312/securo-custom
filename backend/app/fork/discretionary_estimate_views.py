"""The estimate of one view, read on its own (F-003, issue #9): REST and MCP share these.

The Cash Flow explanation runs the same code the report runs (`CashFlowEstimate.add`), so the
figure a settings preview shows is the one the report will subtract.
"""
from __future__ import annotations

import calendar
import dataclasses
import uuid
from datetime import timedelta
from decimal import Decimal
from typing import Optional

from sqlalchemy.ext.asyncio import AsyncSession

from app.core.app_clock import app_today
from app.fork import discretionary_estimate_service as service
from app.fork.discretionary_estimate_hooks import PREDICTIVE_SECURO_DAYS, CashFlowEstimate
from app.fork.discretionary_estimate_schemas import (
    DiscretionaryEstimateExplanation,
    ForecastSettingsUpdate,
)
from app.models.user import User


def apply_update(settings: service.Settings, update: ForecastSettingsUpdate, default_currency: str) -> service.Settings:
    """Settings as they would be after ``update``, in memory only (a preview)."""
    fixed_amount = update.fixed_amount if update.fixed_amount is not None else settings.fixed_amount
    # As update_settings stores it: a currency is filled in only once there is an amount.
    currency = update.fixed_currency or settings.fixed_currency
    if currency is None and update.fixed_amount is not None:
        currency = default_currency
    preview = service.Settings(
        method=update.method or settings.method,
        lookback_months=update.lookback_months or settings.lookback_months,
        fixed_amount=fixed_amount.quantize(Decimal("0.01")) if fixed_amount is not None else None,
        fixed_currency=currency.upper() if currency else None,
        excluded_category_ids=(
            set(update.excluded_category_ids) if update.excluded_category_ids is not None
            else set(settings.excluded_category_ids)
        ),
        excluded_transaction_ids=set(settings.excluded_transaction_ids),
        provision_category_ids=set(settings.provision_category_ids),  # #99
    )
    return preview


async def cash_flow_explanation(
    session: AsyncSession,
    workspace_id: uuid.UUID,
    user_id: uuid.UUID,
    months: int = 6,
    account_ids: Optional[list[uuid.UUID]] = None,
    budget_forecast: bool = False,
    preview: Optional[ForecastSettingsUpdate] = None,
    marks: Optional[dict[uuid.UUID, bool]] = None,
) -> DiscretionaryEstimateExplanation:
    """The Cash Flow's estimate explained; ``preview`` and ``marks`` (transaction id: left out) show unsaved
    settings. A mark of another workspace's transaction changes nothing: history reads this workspace only."""
    from app.fork.budget_forecast_service import build_budget_forecast
    from app.services.admin_service import get_credit_card_accounting_mode
    from app.services.fx_rate_service import get_rate
    from app.services.report_service import _add_months, _get_baseline_projection
    from app.services.viewer_currency import viewer_currency

    user = await session.get(User, user_id)
    primary = user.primary_currency if user else "USD"
    settings = await service.load_settings(session, workspace_id)
    if preview is not None:
        from app.models.workspace import Workspace

        await service.validate_update(session, workspace_id, preview, settings)
        workspace = await session.get(Workspace, workspace_id)
        # The same default currency update_settings stores.
        settings = apply_update(settings, preview, workspace.default_currency if workspace else primary)
    if marks:
        excluded = set(settings.excluded_transaction_ids)
        excluded |= {tx_id for tx_id, out in marks.items() if out}
        excluded -= {tx_id for tx_id, out in marks.items() if not out}
        settings = dataclasses.replace(settings, excluded_transaction_ids=excluded)
    today = app_today()
    end_month = _add_months(today.replace(day=1), months)
    end = end_month.replace(day=calendar.monthrange(end_month.year, end_month.month)[1])
    mode = await get_credit_card_accounting_mode(session)
    rates: dict[str, Decimal] = {primary: Decimal("1")}

    async def to_primary(amount: Decimal, currency: str) -> float:
        # As the Cash Flow report converts: the latest rate.
        if currency not in rates:
            rates[currency] = await get_rate(session, currency, primary)
        return float((amount * rates[currency]).quantize(Decimal("0.01")))

    if not settings.chosen:
        projections, lookback_days = await _get_baseline_projection(
            session, workspace_id, today, today + timedelta(days=1), primary, to_primary, account_ids, mode,
            await viewer_currency(session, primary),
        )
        explanation = await service.securo_explanation(session, workspace_id, settings, primary, lookback_days, today)
        assert explanation is not None
        for proj in projections:
            amount = Decimal(str(proj["amount"])).quantize(Decimal("0.01"))
            if proj["type"] == "credit":
                explanation.securo_daily_income = amount
            else:
                explanation.securo_daily_spending = amount
        return explanation

    budget_plan = None
    if budget_forecast or settings.method == "budgets":
        budget_plan = await build_budget_forecast(session, workspace_id, user_id, today, end)
    estimate = CashFlowEstimate(settings=settings, baseline=True, user_id=user_id)
    await estimate.add(
        session, workspace_id, today, end, primary, to_primary, account_ids, mode, budget_plan,
        lambda *_: None, lambda *_: None, {},
    )
    assert estimate.explanation is not None
    return estimate.explanation


async def predictive_explanation(
    session: AsyncSession, workspace_id: uuid.UUID, user_id: uuid.UUID, horizon_days: int = 90,
) -> DiscretionaryEstimateExplanation:
    from app.services.cashflow_forecast_service import generate_cashflow_forecast

    forecast = await generate_cashflow_forecast(
        session, workspace_id, horizon_days=horizon_days, include_discretionary_burn=True, user_id=user_id,
    )
    explanation = getattr(forecast, "discretionary_estimate", None)
    if explanation is None:
        from app.core.config import get_settings
        from app.models.workspace import Workspace

        workspace = await session.get(Workspace, workspace_id)
        currency = workspace.default_currency if workspace else get_settings().default_currency
        settings = await service.load_settings(session, workspace_id)
        explanation = await service.securo_explanation(
            session, workspace_id, settings, currency, PREDICTIVE_SECURO_DAYS, forecast.summary.start_date,
        )
        assert explanation is not None
    if explanation.method == "securo" and len(forecast.daily_trajectory) > 1:
        explanation.securo_daily_spending = forecast.daily_trajectory[1].discretionary_burn
    return explanation

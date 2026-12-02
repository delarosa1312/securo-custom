"""Request and response shapes of the discretionary estimate (F-003, issue #9)."""
from __future__ import annotations

import uuid
from datetime import date
from decimal import Decimal
from typing import Literal, Optional

from pydantic import BaseModel, Field

from app.fork.budget_forecast_schemas import CashFlowBudgetResponse
from app.fork.cash_flow_summary_schemas import CashFlowReportResponse
from app.fork.discretionary_estimate import MAX_LOOKBACK_MONTHS, MIN_LOOKBACK_MONTHS
from app.schemas.forecast import CashflowForecastResponse

MethodName = Literal["securo", "mean", "median", "trimmed_mean", "fixed", "budgets"]


class ForecastSettingsRead(BaseModel):
    method: MethodName
    lookback_months: int
    fixed_amount: Optional[Decimal] = None
    fixed_currency: Optional[str] = None
    excluded_category_ids: list[uuid.UUID]
    excluded_transaction_count: int
    # True while nothing is set: every estimate is upstream's.
    is_default: bool


class ForecastSettingsUpdate(BaseModel):
    """Fields left out keep their value."""

    method: Optional[MethodName] = None
    lookback_months: Optional[int] = Field(None, ge=MIN_LOOKBACK_MONTHS, le=MAX_LOOKBACK_MONTHS)
    fixed_amount: Optional[Decimal] = Field(None, ge=0, max_digits=15, decimal_places=2)
    fixed_currency: Optional[str] = Field(None, min_length=3, max_length=3)
    excluded_category_ids: Optional[list[uuid.UUID]] = None


class ExcludedTransaction(BaseModel):
    transaction_id: uuid.UUID
    date: date
    description: str
    amount: Decimal
    currency: str
    category_id: Optional[uuid.UUID] = None


class ExcludedCategory(BaseModel):
    category_id: uuid.UUID
    name: str


class EstimateHistoryMonth(BaseModel):
    month: str  # YYYY-MM
    spending: Decimal  # every P&L debit in the view's scope that month
    scheduled: Decimal  # rows a schedule or a running installment series carries forward
    left_out_transactions: Decimal
    left_out_categories: Decimal
    budgeted: Decimal  # categories the budget layer carries (first month of the horizon)
    refunds: Decimal  # credits netted against their category's spending
    counted: Decimal


class EstimateMonth(BaseModel):
    month: str  # YYYY-MM
    estimate: Decimal  # the method's monthly amount
    spent_so_far: Decimal  # current month: counted spending up to today
    scheduled: Decimal = Decimal("0")  # same-kind spending already in the projection (pending, dated ahead)
    forecast: Decimal  # what the projection adds over this month's days
    spread_from: Optional[str] = None
    spread_to: Optional[str] = None
    days: int


class LargeExpense(BaseModel):
    transaction_id: uuid.UUID
    date: date
    description: str
    category_id: Optional[uuid.UUID] = None
    category_name: Optional[str] = None
    amount: Decimal  # in the view's currency
    left_out: bool


class DiscretionaryEstimateExplanation(BaseModel):
    """How the spending estimate of a view was made, line by line."""

    method: MethodName
    currency: str
    lookback_months: Optional[int] = None  # chosen methods
    lookback_days: Optional[int] = None  # `securo`: upstream's window
    window_from: Optional[str] = None  # YYYY-MM
    window_to: Optional[str] = None
    months_used: int = 0
    fixed_amount: Optional[Decimal] = None
    refund_rule: Literal["category_month"] = "category_month"
    current_month_rule: Literal["remaining"] = "remaining"
    history: list[EstimateHistoryMonth] = []
    months: list[EstimateMonth] = []
    total: Decimal = Decimal("0")
    excluded_categories: list[ExcludedCategory] = []
    excluded_transactions: list[ExcludedTransaction] = []
    largest_expenses: list[LargeExpense] = []
    budgets_in_view: bool = False
    # A fixed amount has no account: with an account filter it is shown here and not subtracted (as budgets, Q5).
    placement: Literal["subtracted", "apart"] = "subtracted"
    # `securo` read through GET /api/forecast/discretionary-estimate: upstream's mean per day.
    securo_daily_spending: Optional[Decimal] = None
    securo_daily_income: Optional[Decimal] = None


class CashFlowEstimateResponse(CashFlowReportResponse):
    """The Cash Flow report with "Include estimate" on and F-003 settings in effect."""

    discretionary_estimate: DiscretionaryEstimateExplanation


class CashflowForecastEstimateResponse(CashflowForecastResponse):
    """The predictive forecast with F-003 settings in effect."""

    discretionary_estimate: DiscretionaryEstimateExplanation


class CashFlowBudgetEstimateResponse(CashFlowBudgetResponse):
    """The Cash Flow report with both "Include budgets" and a chosen estimate method."""

    discretionary_estimate: DiscretionaryEstimateExplanation


# What `GET /api/reports/cash-flow` may return: upstream's body, or it plus the fork's explanations
# (D-009). Most specific first.
CashFlowResponseModel = CashFlowBudgetEstimateResponse | CashFlowEstimateResponse | CashFlowBudgetResponse | CashFlowReportResponse

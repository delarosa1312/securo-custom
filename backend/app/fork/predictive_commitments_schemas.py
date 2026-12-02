"""Fields the predictive forecast adds with ``explain`` (#84, D-029). Upstream's body is unchanged without it."""
from __future__ import annotations

from datetime import date
from decimal import Decimal
from typing import Optional

from pydantic import BaseModel, Field

from app.fork.discretionary_estimate_schemas import DiscretionaryEstimateExplanation
from app.schemas.forecast import CashflowForecastResponse, DailyForecastPoint

SOURCE_HELP = (
    "schedule (a recurring rule), transfer_schedule (a recurring transfer crossing the edge of available money), "
    "installment (a parcel row), pending_row, overdue_row (a pending row dated today or earlier, counted "
    "tomorrow), future_row (a posted row dated after today), detected (a pattern inferred from history), "
    "detected_late (a detected outflow past its expected date), estimate (the daily spending estimate)"
)

INCLUDE_DETECTED_HELP = (
    "Include patterns detected from transaction history (default true, upstream). False keeps only explicit "
    "commitments: recurring rules, recurring transfers, pending and future-dated rows, installment parcels"
)
MCP_FORECAST_NOTE = (
    "Horizon up to 730 days (365 = 12 months, 730 = 24 months). By default it also projects patterns detected "
    "from history: inferences, not commitments; include_detected=false leaves them out. explain=true labels each "
    "event's source and reports overdue recurring occurrences not recorded yet (list_overdue_occurrences), which "
    "count in no figure."
)


class ExplainedForecastPoint(DailyForecastPoint):
    # One per event, same order.
    event_sources: list[str] = Field(default_factory=list)


class SourceTotal(BaseModel):
    source: str
    count: int
    inflow: Decimal
    outflow: Decimal


class OverdueOccurrences(BaseModel):
    """Recurring occurrences dated today or earlier that are not rows yet. Not in any figure (Q12)."""

    count: int
    inflow: Decimal
    outflow: Decimal
    oldest_date: Optional[date] = None
    unconverted_currencies: list[str] = Field(default_factory=list)


class ForecastCommitments(BaseModel):
    include_detected: bool
    by_source: list[SourceTotal]
    overdue: OverdueOccurrences


class CashflowForecastExplainedResponse(CashflowForecastResponse):
    """The predictive forecast with each event's source (``explain``)."""

    daily_trajectory: list[ExplainedForecastPoint]  # ty: ignore[incompatible-attribute-override]
    discretionary_estimate: Optional[DiscretionaryEstimateExplanation] = None
    commitments: ForecastCommitments
